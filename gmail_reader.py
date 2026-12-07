"""
Gmail IMAP reader — fetches newsletter emails from configured senders.
"""

import imaplib
import email
import email.message
from email.header import decode_header
from datetime import datetime, timedelta
from typing import Optional
import html2text
from bs4 import BeautifulSoup


def connect_gmail(address: str, app_password: str) -> imaplib.IMAP4_SSL:
    """Connect to Gmail via IMAP."""
    mail = imaplib.IMAP4_SSL("imap.gmail.com")
    mail.login(address, app_password)
    return mail


def decode_header_value(value: str) -> str:
    """Decode an email header value that might be encoded."""
    if value is None:
        return ""
    decoded_parts = decode_header(value)
    result = []
    for part, charset in decoded_parts:
        if isinstance(part, bytes):
            result.append(part.decode(charset or "utf-8", errors="replace"))
        else:
            result.append(part)
    return " ".join(result)


def extract_text_from_email(msg: email.message.Message) -> str:
    """Extract readable text from an email message (handles HTML and plain text)."""
    text_parts = []
    html_parts = []

    if msg.is_multipart():
        for part in msg.walk():
            content_type = part.get_content_type()
            content_disposition = str(part.get("Content-Disposition", ""))

            # Skip attachments
            if "attachment" in content_disposition:
                continue

            try:
                body = part.get_payload(decode=True)
                if body is None:
                    continue
                charset = part.get_content_charset() or "utf-8"
                decoded_body = body.decode(charset, errors="replace")

                if content_type == "text/plain":
                    text_parts.append(decoded_body)
                elif content_type == "text/html":
                    html_parts.append(decoded_body)
            except Exception:
                continue
    else:
        content_type = msg.get_content_type()
        try:
            body = msg.get_payload(decode=True)
            if body:
                charset = msg.get_content_charset() or "utf-8"
                decoded_body = body.decode(charset, errors="replace")
                if content_type == "text/plain":
                    text_parts.append(decoded_body)
                elif content_type == "text/html":
                    html_parts.append(decoded_body)
        except Exception:
            pass

    # Prefer plain text; fall back to converting HTML
    if text_parts:
        return "\n".join(text_parts).strip()
    elif html_parts:
        converter = html2text.HTML2Text()
        converter.ignore_links = False
        converter.ignore_images = True
        converter.body_width = 0  # No wrapping
        full_html = "\n".join(html_parts)
        return converter.handle(full_html).strip()

    return "(No readable content found)"


def extract_links_from_email(msg: email.message.Message) -> list[str]:
    """Extract all URLs from the email HTML."""
    links = []

    for part in (msg.walk() if msg.is_multipart() else [msg]):
        if part.get_content_type() == "text/html":
            try:
                body = part.get_payload(decode=True)
                if body:
                    charset = part.get_content_charset() or "utf-8"
                    soup = BeautifulSoup(
                        body.decode(charset, errors="replace"), "html.parser"
                    )
                    for a_tag in soup.find_all("a", href=True):
                        href = a_tag["href"].strip()
                        # Skip mailto, tel, and tracking pixel links
                        if href and not href.startswith(("mailto:", "tel:", "#")):
                            links.append(href)
            except Exception:
                continue

    # Deduplicate while preserving order
    seen = set()
    unique_links = []
    for link in links:
        if link not in seen:
            seen.add(link)
            unique_links.append(link)

    return unique_links


def fetch_emails_from_sender(
    mail: imaplib.IMAP4_SSL,
    sender_email: str,
    hours_back: int = 24,
) -> list[dict]:
    """Fetch emails from a specific sender within the last N hours."""
    mail.select("INBOX", readonly=True)

    # IMAP date search (date only, not time — we filter more precisely after)
    since_date = (datetime.now() - timedelta(hours=hours_back)).strftime("%d-%b-%Y")
    search_criteria = f'(FROM "{sender_email}" SINCE "{since_date}")'

    status, message_ids = mail.search(None, search_criteria)
    if status != "OK" or not message_ids[0]:
        return []

    emails = []
    for msg_id in message_ids[0].split():
        status, msg_data = mail.fetch(msg_id, "(RFC822)")
        if status != "OK":
            continue

        raw_email = msg_data[0][1]
        msg = email.message_from_bytes(raw_email)

        # Parse the date
        date_str = msg.get("Date", "")
        try:
            parsed_date = email.utils.parsedate_to_datetime(date_str)
        except Exception:
            parsed_date = datetime.now()

        # Only include emails within the actual time window
        cutoff = datetime.now(parsed_date.tzinfo) - timedelta(hours=hours_back)
        if parsed_date < cutoff:
            continue

        subject = decode_header_value(msg.get("Subject", "(No subject)"))
        sender = decode_header_value(msg.get("From", ""))
        body_text = extract_text_from_email(msg)
        links = extract_links_from_email(msg)

        emails.append(
            {
                "subject": subject,
                "sender": sender,
                "date": parsed_date.strftime("%Y-%m-%d %H:%M"),
                "body": body_text,
                "links": links[:20],  # Cap at 20 most relevant links
            }
        )

    return emails


def fetch_all_newsletters(
    address: str,
    app_password: str,
    senders: list[dict],
    hours_back: int = 24,
) -> dict[str, list[dict]]:
    """Fetch newsletter emails from all configured senders.

    Returns a tuple: (results_dict, run_log)
      results_dict: {sender_name: {"emails": [...], "instructions": ""}}
      run_log: list of dicts describing each email found — processed, skipped, or errored
    """
    from dedup import load_processed, is_processed, mark_processed, save_processed

    mail = connect_gmail(address, app_password)
    results = {}
    run_log = []
    processed = load_processed()

    for sender_config in senders:
        sender_email = sender_config["email"]
        sender_name = sender_config["name"]

        try:
            all_emails = fetch_emails_from_sender(mail, sender_email, hours_back)

            if not all_emails:
                run_log.append({
                    "sender": sender_name,
                    "subject": None,
                    "status": "no_messages",
                    "reason": f"No emails from {sender_email} in the last {hours_back}h"
                })
                continue

            new_emails = []
            for em in all_emails:
                subj = em.get("subject", "")
                date = em.get("date", "")

                if is_processed(sender_email, subj, date, processed):
                    run_log.append({
                        "sender": sender_name,
                        "subject": subj,
                        "date": date,
                        "status": "skipped",
                        "reason": "Already processed in a previous run"
                    })
                else:
                    new_emails.append(em)
                    run_log.append({
                        "sender": sender_name,
                        "subject": subj,
                        "date": date,
                        "status": "processing",
                        "reason": "New email, sending to LLM"
                    })
                    # Mark it now so if the run crashes partway, we don't re-process
                    mark_processed(sender_email, subj, date, processed, sender_name)

            if new_emails:
                results[sender_name] = {
                    "emails": new_emails,
                    "instructions": sender_config.get("instructions", ""),
                }
            elif all_emails:
                # Had emails but all were already processed
                run_log.append({
                    "sender": sender_name,
                    "subject": None,
                    "status": "all_skipped",
                    "reason": f"All {len(all_emails)} email(s) already processed"
                })

        except Exception as e:
            run_log.append({
                "sender": sender_name,
                "subject": None,
                "status": "error",
                "reason": f"Fetch error: {type(e).__name__}: {str(e)[:150]}"
            })
            print(f"  Error fetching from {sender_name}: {e}", flush=True)

    mail.logout()

    # Save updated dedup state
    save_processed(processed)

    return results, run_log
