"""
Newsletter Digest Bot
=====================
Reads newsletter emails from Gmail, processes them with Groq (Llama),
and sends formatted draft messages to your Telegram.

Usage:
    python main.py              # Run once (check last 24 hours)
    python main.py --hours 48   # Check last 48 hours
    python main.py --test       # Test Telegram connection only
    python main.py --list       # List configured senders
    python main.py --add        # Add a new sender interactively
"""

import os
import sys
import json
import argparse
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from gmail_reader import fetch_all_newsletters
from llm_processor import create_groq_client, process_newsletter
from telegram_sender import (
    send_newsletter_digest,
    send_no_newsletters_message,
    send_error_message,
    send_telegram_message,
)


# Load environment variables
load_dotenv()

CONFIG_PATH = Path(__file__).parent / "config.json"


def load_config() -> dict:
    """Load the configuration file."""
    with open(CONFIG_PATH) as f:
        return json.load(f)


def save_config(config: dict) -> None:
    """Save the configuration file."""
    with open(CONFIG_PATH, "w") as f:
        json.dump(config, f, indent=2)


def validate_env() -> dict:
    """Validate that all required environment variables are set."""
    required = {
        "GMAIL_ADDRESS": os.getenv("GMAIL_ADDRESS"),
        "GMAIL_APP_PASSWORD": os.getenv("GMAIL_APP_PASSWORD"),
        "GROQ_API_KEY": os.getenv("GROQ_API_KEY"),
        "TELEGRAM_BOT_TOKEN": os.getenv("TELEGRAM_BOT_TOKEN"),
        "TELEGRAM_CHAT_ID": os.getenv("TELEGRAM_CHAT_ID"),
    }

    missing = [k for k, v in required.items() if not v]
    if missing:
        print("ERROR: Missing environment variables:")
        for var in missing:
            print(f"  - {var}")
        print("\nCopy .env.example to .env and fill in your credentials.")
        sys.exit(1)

    return required


def run_digest(hours_back: int = 24) -> None:
    """Main digest flow: fetch emails, process with LLM, send to Telegram."""
    env = validate_env()
    config = load_config()

    print(f"\n{'='*60}")
    print(f"  Newsletter Digest Bot — {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print(f"  Checking last {hours_back} hours")
    print(f"{'='*60}\n")

    # Step 1: Fetch emails
    print("Step 1: Fetching emails from Gmail...")
    senders = config["senders"]
    print(f"  Checking {len(senders)} newsletter senders...")

    newsletters = fetch_all_newsletters(
        address=env["GMAIL_ADDRESS"],
        app_password=env["GMAIL_APP_PASSWORD"],
        senders=senders,
        hours_back=hours_back,
    )

    if not newsletters:
        print("  No new newsletter emails found.")
        send_no_newsletters_message(
            env["TELEGRAM_BOT_TOKEN"], env["TELEGRAM_CHAT_ID"]
        )
        return

    total_emails = sum(len(n["emails"]) for n in newsletters.values())
    print(f"  Found {total_emails} email(s) from {len(newsletters)} sender(s):")
    for name, data in newsletters.items():
        print(f"    • {name}: {len(data['emails'])} email(s)")

    # Step 2: Process each newsletter with Groq
    print("\nStep 2: Processing with Groq (Llama)...")
    groq_client = create_groq_client(env["GROQ_API_KEY"])
    model = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
    drafts_count = config.get("drafts_count", 3)

    processed_newsletters = []
    for sender_name, data in newsletters.items():
        print(f"  Processing: {sender_name}...")
        try:
            result = process_newsletter(
                client=groq_client,
                model=model,
                sender_name=sender_name,
                emails=data["emails"],
                custom_instructions=data["instructions"]
                or config.get("default_instructions", ""),
                drafts_count=drafts_count,
            )
            processed_newsletters.append(result)
            print(f"    ✓ Generated {len(result['drafts'])} drafts")
        except Exception as e:
            print(f"    ✗ Error: {e}")

    if not processed_newsletters:
        print("\nNo newsletters could be processed.")
        send_error_message(
            env["TELEGRAM_BOT_TOKEN"],
            env["TELEGRAM_CHAT_ID"],
            "All newsletter processing failed. Check the Groq API key and model.",
        )
        return

    # Step 3: Send to Telegram
    print("\nStep 3: Sending to Telegram...")

    # Opening message
    sender_summary = "\n".join(
        f"  • {p['sender_name']} ({p['email_count']} email{'s' if p['email_count'] > 1 else ''})"
        for p in processed_newsletters
    )
    opening = (
        f"🗞️ *Daily Newsletter Digest*\n"
        f"📅 {datetime.now().strftime('%A, %d %B %Y')}\n\n"
        f"Today's newsletters:\n{sender_summary}\n\n"
        f"Each newsletter has 3 draft messages + a full extraction.\n"
        f"Pick a draft, edit it, and forward to your group."
    )
    send_telegram_message(env["TELEGRAM_BOT_TOKEN"], env["TELEGRAM_CHAT_ID"], opening)

    for processed in processed_newsletters:
        print(f"  Sending: {processed['sender_name']}...")
        try:
            send_newsletter_digest(
                env["TELEGRAM_BOT_TOKEN"],
                env["TELEGRAM_CHAT_ID"],
                processed,
            )
            print(f"    ✓ Sent")
        except Exception as e:
            print(f"    ✗ Error sending: {e}")

    print(f"\n{'='*60}")
    print(f"  Done! Check your Telegram.")
    print(f"{'='*60}\n")


def test_telegram() -> None:
    """Test the Telegram bot connection."""
    env = validate_env()
    print("Testing Telegram connection...")
    success = send_telegram_message(
        env["TELEGRAM_BOT_TOKEN"],
        env["TELEGRAM_CHAT_ID"],
        "🤖 *Newsletter Bot Test*\n\nConnection successful! Your bot is working.",
    )
    if success:
        print("✓ Message sent! Check your Telegram.")
    else:
        print("✗ Failed to send. Check your bot token and chat ID.")


def list_senders() -> None:
    """List all configured newsletter senders."""
    config = load_config()
    print(f"\nConfigured newsletter senders ({len(config['senders'])}):\n")
    for i, sender in enumerate(config["senders"], 1):
        print(f"  {i}. {sender['name']}")
        print(f"     Email: {sender['email']}")
        print(f"     Instructions: {sender['instructions'][:80]}...")
        print()


def add_sender() -> None:
    """Interactively add a new sender to the configuration."""
    config = load_config()

    print("\nAdd a new newsletter sender:\n")
    email_addr = input("  Email address: ").strip()
    name = input("  Display name: ").strip()
    instructions = input(
        "  Custom instructions (what to extract — or press Enter for default): "
    ).strip()

    if not email_addr or not name:
        print("Email and name are required.")
        return

    new_sender = {
        "email": email_addr,
        "name": name,
        "instructions": instructions or "",
    }

    config["senders"].append(new_sender)
    save_config(config)
    print(f"\n✓ Added '{name}' ({email_addr})")
    print(f"  Total senders: {len(config['senders'])}")


def remove_sender() -> None:
    """Interactively remove a sender from the configuration."""
    config = load_config()
    list_senders()

    try:
        idx = int(input("Enter the number to remove (0 to cancel): "))
    except ValueError:
        print("Invalid number.")
        return

    if idx == 0:
        return

    if 1 <= idx <= len(config["senders"]):
        removed = config["senders"].pop(idx - 1)
        save_config(config)
        print(f"\n✓ Removed '{removed['name']}' ({removed['email']})")
    else:
        print("Number out of range.")


def main():
    parser = argparse.ArgumentParser(description="Newsletter Digest Bot")
    parser.add_argument(
        "--hours",
        type=int,
        default=None,
        help="Check emails from the last N hours (default: from config)",
    )
    parser.add_argument(
        "--test", action="store_true", help="Test Telegram connection"
    )
    parser.add_argument(
        "--list", action="store_true", help="List configured senders"
    )
    parser.add_argument(
        "--add", action="store_true", help="Add a new sender"
    )
    parser.add_argument(
        "--remove", action="store_true", help="Remove a sender"
    )

    args = parser.parse_args()

    if args.test:
        test_telegram()
    elif args.list:
        list_senders()
    elif args.add:
        add_sender()
    elif args.remove:
        remove_sender()
    else:
        config = load_config()
        hours = args.hours or config.get("check_hours_back", 24)
        run_digest(hours_back=hours)


if __name__ == "__main__":
    main()
