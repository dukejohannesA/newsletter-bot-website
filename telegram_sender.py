"""
Telegram Bot sender — delivers newsletter digests to your personal chat.
"""

import requests
import time


MAX_TELEGRAM_LENGTH = 4096


def send_telegram_message(
    bot_token: str,
    chat_id: str,
    text: str,
    parse_mode: str = "Markdown",
) -> bool:
    """Send a message via Telegram Bot API.

    Automatically splits long messages and falls back to plain text
    if Markdown parsing fails.
    """
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"

    # Split into chunks if too long
    chunks = split_message(text, MAX_TELEGRAM_LENGTH)

    for chunk in chunks:
        payload = {
            "chat_id": chat_id,
            "text": chunk,
            "parse_mode": parse_mode,
            "disable_web_page_preview": True,
        }

        response = requests.post(url, json=payload, timeout=30)

        if response.status_code != 200:
            # Retry without Markdown if parsing fails
            if "can't parse entities" in response.text.lower():
                payload["parse_mode"] = None
                response = requests.post(url, json=payload, timeout=30)

            if response.status_code != 200:
                print(f"  Telegram send failed: {response.text}")
                return False

        # Small delay between chunks to avoid rate limiting
        if len(chunks) > 1:
            time.sleep(0.5)

    return True


def split_message(text: str, max_length: int) -> list[str]:
    """Split a long message into chunks at paragraph boundaries."""
    if len(text) <= max_length:
        return [text]

    chunks = []
    current_chunk = ""

    for line in text.split("\n"):
        if len(current_chunk) + len(line) + 1 > max_length:
            if current_chunk:
                chunks.append(current_chunk.strip())
            current_chunk = line
        else:
            current_chunk += "\n" + line if current_chunk else line

    if current_chunk.strip():
        chunks.append(current_chunk.strip())

    return chunks


def send_newsletter_digest(
    bot_token: str,
    chat_id: str,
    processed: dict,
) -> None:
    """Send a full newsletter digest: header, 3 drafts, and the full extraction."""
    sender_name = processed["sender_name"]
    email_count = processed["email_count"]
    subjects = processed["subjects"]

    # Header message
    subject_list = "\n".join(f"  • {s}" for s in subjects[:5])
    header = (
        f"📬 *Newsletter Digest: {sender_name}*\n"
        f"({email_count} email{'s' if email_count > 1 else ''} found)\n\n"
        f"Subjects:\n{subject_list}\n\n"
        f"3 draft messages below — pick one, edit if needed, forward to your group.\n"
        f"{'─' * 30}"
    )
    send_telegram_message(bot_token, chat_id, header)
    time.sleep(0.5)

    # Send each draft
    for i, draft in enumerate(processed["drafts"], 1):
        draft_header = f"📝 *DRAFT {i} of 3*\n{'─' * 20}\n\n"
        send_telegram_message(bot_token, chat_id, draft_header + draft)
        time.sleep(0.5)

    # Send the full extraction as the reference document
    full_header = (
        f"📄 *FULL EXTRACTION — {sender_name}*\n"
        f"(Complete record of everything in the newsletter)\n"
        f"{'─' * 20}\n\n"
    )
    send_telegram_message(bot_token, chat_id, full_header + processed["full_extraction"])
    time.sleep(0.5)

    # Divider between newsletters
    send_telegram_message(
        bot_token,
        chat_id,
        f"{'═' * 30}\n✅ End of {sender_name} digest\n{'═' * 30}",
    )


def send_no_newsletters_message(bot_token: str, chat_id: str) -> None:
    """Send a message when no new newsletters were found."""
    send_telegram_message(
        bot_token,
        chat_id,
        "📭 *Newsletter Bot*\n\nNo new newsletter emails found in the last check period.",
    )


def send_error_message(bot_token: str, chat_id: str, error: str) -> None:
    """Send an error notification."""
    send_telegram_message(
        bot_token,
        chat_id,
        f"⚠️ *Newsletter Bot Error*\n\n{error}\n\nCheck the logs for details.",
    )
