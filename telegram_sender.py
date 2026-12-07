"""
Telegram Sender - Sends formatted newsletter digests via Telegram Bot API
Message structure: Index → per newsletter (Summary + Quick Share + Deep Share)
"""

import os
import time
import requests
import json
from datetime import datetime

MAX_TELEGRAM_LENGTH = 4096
MESSAGE_DELAY = 0.5  # seconds between messages
NEWSLETTER_DELAY = 1.5  # seconds between different newsletters


def send_telegram_message(text, parse_mode="Markdown"):
    """Send a single message via Telegram Bot API. Falls back to plain text if Markdown fails."""
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")

    if not bot_token or not chat_id:
        print("[Telegram] Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID", flush=True)
        return False

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"

    # Split long messages
    chunks = split_message(text)

    for chunk in chunks:
        payload = {
            "chat_id": chat_id,
            "text": chunk,
            "disable_web_page_preview": True
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode

        try:
            response = requests.post(url, json=payload, timeout=30)

            if response.status_code != 200:
                # Markdown failed, try plain text
                if parse_mode:
                    print(f"[Telegram] Markdown failed ({response.status_code}), retrying as plain text", flush=True)
                    payload.pop("parse_mode", None)
                    response = requests.post(url, json=payload, timeout=30)

                if response.status_code != 200:
                    print(f"[Telegram] Send failed: {response.status_code} - {response.text[:200]}", flush=True)
                    return False

            time.sleep(MESSAGE_DELAY)

        except Exception as e:
            print(f"[Telegram] Error: {type(e).__name__}: {e}", flush=True)
            return False

    return True


def split_message(text, max_length=MAX_TELEGRAM_LENGTH):
    """Split long text into chunks at paragraph boundaries."""
    if len(text) <= max_length:
        return [text]

    chunks = []
    current = ""

    for paragraph in text.split('\n'):
        if len(current) + len(paragraph) + 1 > max_length:
            if current:
                chunks.append(current.strip())
                current = paragraph
            else:
                # Single paragraph too long, force split
                while len(paragraph) > max_length:
                    chunks.append(paragraph[:max_length])
                    paragraph = paragraph[max_length:]
                current = paragraph
        else:
            current += '\n' + paragraph if current else paragraph

    if current.strip():
        chunks.append(current.strip())

    return chunks


def send_index_message(results, date_str=None):
    """
    Send the index/table-of-contents message listing all newsletters processed.

    results: list of dicts with 'sender_name' and 'extraction' keys
    """
    if not date_str:
        date_str = datetime.now().strftime("%A, %d %B %Y")

    lines = []
    lines.append(f"📬 DAILY NEWSLETTER DIGEST")
    lines.append(f"📅 {date_str}")
    lines.append("")
    lines.append(f"Today's digest covers {len(results)} source{'s' if len(results) != 1 else ''}:")
    lines.append("")

    for i, result in enumerate(results, 1):
        name = result.get("sender_name", "Unknown")
        email_count = result.get("email_count", 1)
        # Extract first line of WHAT HAPPENED as the topic summary
        extraction = result.get("extraction", "")
        topic_line = _extract_topic_line(extraction)

        count_label = f" ({email_count} emails)" if email_count > 1 else ""
        lines.append(f"{i}. {name}{count_label}")
        if topic_line:
            lines.append(f"   → {topic_line}")
        lines.append("")

    lines.append("Each newsletter has 3 messages below:")
    lines.append("📊 Summary → 💬 Quick Share → 📖 Deep Share")
    lines.append("")
    lines.append("━━━━━━━━━━━━━━━━━━━━━")

    text = '\n'.join(lines)
    return send_telegram_message(text, parse_mode=None)


def send_newsletter_summary(result, index, total):
    """
    Send the summary/analysis message for one newsletter.

    result: dict from process_newsletter with 'extraction', 'sender_name', 'email_count'
    """
    name = result.get("sender_name", "Unknown")
    email_count = result.get("email_count", 1)
    extraction = result.get("extraction", "No extraction available")

    lines = []
    lines.append(f"📊 [{index}/{total}] {name}")
    if email_count > 1:
        lines.append(f"📧 {email_count} emails combined")
    lines.append("")
    lines.append(extraction)
    lines.append("")
    lines.append("━━━━━━━━━━━━━━━━━━━━━")

    text = '\n'.join(lines)
    return send_telegram_message(text, parse_mode=None)


def send_quick_share(result, index, total):
    """Send the quick share draft for one newsletter."""
    name = result.get("sender_name", "Unknown")
    quick = result.get("quick_share", "")

    if not quick:
        return True  # Skip if empty

    lines = []
    lines.append(f"💬 [{index}/{total}] QUICK SHARE — {name}")
    lines.append("(Copy-paste ready for your group chats)")
    lines.append("")
    lines.append(quick)
    lines.append("")
    lines.append("━━━━━━━━━━━━━━━━━━━━━")

    text = '\n'.join(lines)
    return send_telegram_message(text, parse_mode=None)


def send_deep_share(result, index, total):
    """Send the deep share draft for one newsletter."""
    name = result.get("sender_name", "Unknown")
    deep = result.get("deep_share", "")

    if not deep:
        return True  # Skip if empty

    lines = []
    lines.append(f"📖 [{index}/{total}] DEEP SHARE — {name}")
    lines.append("(Full breakdown for deeper discussions)")
    lines.append("")
    lines.append(deep)
    lines.append("")
    lines.append("━━━━━━━━━━━━━━━━━━━━━")

    text = '\n'.join(lines)
    return send_telegram_message(text, parse_mode=None)


def send_newsletter_digest(results):
    """
    Send the complete digest: index message, then per-newsletter messages.

    results: list of dicts from process_newsletter
    """
    if not results:
        return send_telegram_message("📬 No newsletters found for today's digest.")

    total = len(results)

    # Send index message first
    print(f"[Telegram] Sending index message ({total} newsletters)...", flush=True)
    send_index_message(results)
    time.sleep(NEWSLETTER_DELAY)

    # Send per-newsletter messages
    for i, result in enumerate(results, 1):
        name = result.get("sender_name", "Unknown")
        print(f"[Telegram] Sending newsletter {i}/{total}: {name}", flush=True)

        # Summary
        send_newsletter_summary(result, i, total)
        time.sleep(MESSAGE_DELAY)

        # Quick Share
        send_quick_share(result, i, total)
        time.sleep(MESSAGE_DELAY)

        # Deep Share
        send_deep_share(result, i, total)

        # Longer pause between different newsletters
        if i < total:
            time.sleep(NEWSLETTER_DELAY)

    # End message
    end_text = f"✅ Digest complete — {total} newsletter{'s' if total != 1 else ''} processed.\n\nForward the 💬 Quick Share messages to your communities!"
    send_telegram_message(end_text, parse_mode=None)

    print(f"[Telegram] Full digest sent ({total} newsletters)", flush=True)
    return True


def send_error_report(errors):
    """Send error details to Telegram."""
    if not errors:
        return

    lines = ["⚠️ DIGEST ERRORS", ""]
    for err in errors:
        lines.append(f"• {err}")

    text = '\n'.join(lines)
    send_telegram_message(text, parse_mode=None)


def _extract_topic_line(extraction):
    """Extract a short topic line from the extraction text for the index."""
    if not extraction:
        return ""

    # Look for WHAT HAPPENED section and grab first sentence
    match = re.search(r'WHAT\s+HAPPENED\s*:?\s*\n(.*?)(?=\n\n|WHY|LOCAL|KEY|TOP|\Z)', extraction, re.DOTALL | re.IGNORECASE)
    if match:
        text = match.group(1).strip()
        # Get first sentence
        first_sentence = text.split('.')[0].strip()
        if len(first_sentence) > 100:
            first_sentence = first_sentence[:97] + "..."
        return first_sentence + ("." if not first_sentence.endswith(".") else "")

    # Fallback: first non-empty line
    for line in extraction.split('\n'):
        line = line.strip()
        if line and not line.startswith(('WHAT', 'WHY', 'LOCAL', 'KEY', 'TOP', '---', '===')):
            if len(line) > 100:
                line = line[:97] + "..."
            return line

    return ""


# Need re for _extract_topic_line
import re
