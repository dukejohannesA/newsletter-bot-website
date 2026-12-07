"""
Newsletter Digest Bot - Main orchestration
Fetches newsletters from Gmail, processes with Groq LLM, sends digest to Telegram.
"""

import os
import sys
import json
import time
from datetime import datetime
from dotenv import load_dotenv

# Load .env file (local dev only; on Render, env vars are set in dashboard)
load_dotenv()

def load_config():
    """Load configuration from config.json"""
    config_path = os.path.join(os.path.dirname(__file__), "config.json")
    try:
        with open(config_path, "r") as f:
            return json.load(f)
    except Exception as e:
        print(f"[Config] Error loading config.json: {e}", flush=True)
        return None

def validate_env():
    """Check that all required environment variables are set."""
    required = ["GMAIL_ADDRESS", "GMAIL_APP_PASSWORD", "GROQ_API_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"]
    missing = [v for v in required if not os.getenv(v)]
    if missing:
        print(f"[Env] Missing required environment variables: {', '.join(missing)}", flush=True)
        return False
    return True

def group_newsletters(config, fetched_newsletters):
    """
    Group newsletters by their 'group' field in config.
    Senders with the same group are merged into one entry.
    Senders without a group are kept as individual entries.

    Returns list of dicts: [
        {
            "group_name": "Display Name",
            "emails": [list of all emails],
            "instructions": "combined instructions"
        }
    ]
    """
    senders_config = config.get("senders", [])

    # Build a map of sender_name -> group info
    sender_groups = {}
    for s in senders_config:
        name = s.get("name", "")
        group = s.get("group", None)
        sender_groups[name] = {
            "group": group,
            "instructions": s.get("custom_instructions", "")
        }

    # Group the fetched newsletters
    grouped = {}  # group_key -> { group_name, emails, instructions }
    ungrouped = []

    for sender_name, data in fetched_newsletters.items():
        emails = data.get("emails", [])
        if not emails:
            continue

        info = sender_groups.get(sender_name, {})
        group = info.get("group")
        instructions = info.get("instructions", data.get("instructions", ""))

        if group:
            if group not in grouped:
                grouped[group] = {
                    "group_name": group,
                    "emails": [],
                    "instructions": instructions
                }
            grouped[group]["emails"].extend(emails)
            # Combine instructions if different
            if instructions and instructions not in grouped[group]["instructions"]:
                grouped[group]["instructions"] += " " + instructions
        else:
            ungrouped.append({
                "group_name": sender_name,
                "emails": emails,
                "instructions": instructions
            })

    # Merge: grouped first, then ungrouped
    result = list(grouped.values()) + ungrouped
    return result


def run_digest(hours_back=24, stop_flag=None):
    """
    Main digest flow:
    1. Validate environment
    2. Load config
    3. Fetch emails from Gmail (with dedup)
    4. Group newsletters by topic
    5. Process each group with Groq LLM (checking stop flag between each)
    6. Send formatted digest to Telegram

    stop_flag: a dict with a "stop_requested" key — checked between steps.
    Returns a detailed result dict including run_log for the dashboard.
    """
    print(f"\n{'='*50}", flush=True)
    print(f"[Digest] Starting at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", flush=True)
    print(f"{'='*50}", flush=True)

    run_log = []  # Collects per-email status for dashboard display

    def _stopped():
        return stop_flag and stop_flag.get("stop_requested", False)

    # Step 1: Validate
    if not validate_env():
        return {"success": False, "error": "Missing environment variables", "run_log": run_log}

    # Step 2: Load config
    config = load_config()
    if not config:
        return {"success": False, "error": "Failed to load config.json", "run_log": run_log}

    hours = config.get("check_hours_back", hours_back)
    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
    print(f"[Digest] Looking back {hours} hours, using model: {model}", flush=True)

    if _stopped():
        return {"success": False, "error": "Stopped before fetching emails", "run_log": run_log}

    # Step 3: Fetch emails (now returns a tuple with run_log)
    from gmail_reader import fetch_all_newsletters

    gmail_address = os.getenv("GMAIL_ADDRESS")
    gmail_app_password = os.getenv("GMAIL_APP_PASSWORD")
    senders = config.get("senders", [])

    print(f"[Digest] Fetching newsletters from Gmail ({len(senders)} senders)...", flush=True)
    fetched, fetch_log = fetch_all_newsletters(gmail_address, gmail_app_password, senders, hours_back=hours)
    run_log.extend(fetch_log)

    if not fetched:
        print("[Digest] No new newsletters found", flush=True)
        from telegram_sender import send_telegram_message

        # Build a summary of what was skipped
        skipped = [e for e in run_log if e["status"] in ("skipped", "all_skipped")]
        no_msg = [e for e in run_log if e["status"] == "no_messages"]

        summary_parts = ["📬 No new newsletters to process."]
        if skipped:
            skip_count = sum(1 for e in run_log if e["status"] == "skipped")
            summary_parts.append(f"📌 {skip_count} email(s) skipped (already processed).")
        if no_msg:
            names = [e["sender"] for e in no_msg]
            summary_parts.append(f"📭 No messages from: {', '.join(names)}")

        send_telegram_message("\n".join(summary_parts), parse_mode=None)
        return {"success": True, "newsletters": 0, "run_log": run_log}

    total_emails = sum(len(d.get("emails", [])) for d in fetched.values())
    print(f"[Digest] Found {total_emails} new emails from {len(fetched)} senders", flush=True)

    if _stopped():
        return {"success": False, "error": "Stopped before LLM processing", "run_log": run_log}

    # Step 4: Group newsletters
    newsletter_groups = group_newsletters(config, fetched)
    print(f"[Digest] Grouped into {len(newsletter_groups)} digest entries", flush=True)

    # Step 5: Process each group with LLM
    from llm_processor import process_newsletter

    results = []
    errors = []

    for group in newsletter_groups:
        # Check stop flag before each LLM call
        if _stopped():
            remaining = [g["group_name"] for g in newsletter_groups if g not in newsletter_groups[:newsletter_groups.index(group)]]
            print(f"[Digest] STOPPED by user. Remaining unprocessed: {remaining}", flush=True)
            run_log.append({
                "sender": group["group_name"],
                "subject": None,
                "status": "stopped",
                "reason": "Run stopped by user before LLM processing"
            })
            break

        name = group["group_name"]
        emails = group["emails"]
        instructions = group.get("instructions", "")

        print(f"\n[Digest] Processing: {name} ({len(emails)} emails)...", flush=True)

        try:
            result = process_newsletter(
                sender_name=name,
                emails=emails,
                custom_instructions=instructions,
                model=model
            )
            results.append(result)
            # Update run_log entries for this sender to "processed"
            for entry in run_log:
                if entry.get("sender") == name and entry.get("status") == "processing":
                    entry["status"] = "processed"
                    entry["reason"] = "LLM extraction and drafts generated"
            print(f"[Digest] Done: {name}", flush=True)

            # Small delay between LLM calls to respect rate limits
            time.sleep(1)

        except Exception as e:
            error_msg = f"{name}: {type(e).__name__} - {str(e)[:200]}"
            errors.append(error_msg)
            # Update run_log entries for this sender to "llm_error"
            for entry in run_log:
                if entry.get("sender") == name and entry.get("status") == "processing":
                    entry["status"] = "llm_error"
                    entry["reason"] = f"LLM error: {type(e).__name__}: {str(e)[:100]}"
            print(f"[Digest] ERROR processing {name}: {error_msg}", flush=True)

    # Step 6: Send to Telegram
    from telegram_sender import send_newsletter_digest, send_error_report

    if results and not _stopped():
        print(f"\n[Digest] Sending digest to Telegram ({len(results)} newsletters)...", flush=True)
        send_newsletter_digest(results)

    if errors:
        print(f"[Digest] Sending error report ({len(errors)} errors)...", flush=True)
        send_error_report(errors)

    was_stopped = _stopped()
    status_label = "stopped" if was_stopped else "complete"

    print(f"\n{'='*50}", flush=True)
    print(f"[Digest] {status_label.title()}: {len(results)} processed, {len(errors)} errors", flush=True)
    print(f"{'='*50}\n", flush=True)

    return {
        "success": not was_stopped,
        "stopped": was_stopped,
        "newsletters": len(results),
        "errors": len(errors),
        "error_details": errors,
        "run_log": run_log
    }


if __name__ == "__main__":
    # CLI usage
    hours = 24
    if len(sys.argv) > 1:
        try:
            hours = int(sys.argv[1])
        except ValueError:
            print(f"Usage: python main.py [hours_back]", flush=True)
            sys.exit(1)

    result = run_digest(hours_back=hours)

    if result.get("success"):
        print(f"\nDigest sent: {result.get('newsletters', 0)} newsletters", flush=True)
    else:
        print(f"\nDigest failed: {result.get('error', 'Unknown error')}", flush=True)
        sys.exit(1)
