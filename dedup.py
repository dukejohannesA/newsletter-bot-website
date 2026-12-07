"""
Email Deduplication — tracks which emails have already been processed.
Uses a JSON file (processed_emails.json) to persist state across runs.
Each entry is keyed by a hash of sender + subject + date.
"""

import os
import json
import hashlib
from datetime import datetime, timedelta

DEDUP_FILE = os.path.join(os.path.dirname(__file__), "processed_emails.json")

# How many days of history to keep (older entries are pruned on each save)
RETENTION_DAYS = 30


def _make_key(sender_email: str, subject: str, date_str: str) -> str:
    """Create a unique key for an email based on sender, subject, and date."""
    raw = f"{sender_email.lower().strip()}|{subject.strip()}|{date_str.strip()}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def load_processed() -> dict:
    """Load the set of already-processed email keys with their metadata."""
    if not os.path.exists(DEDUP_FILE):
        return {}
    try:
        with open(DEDUP_FILE, "r") as f:
            return json.load(f)
    except Exception as e:
        print(f"[Dedup] Warning: could not load {DEDUP_FILE}: {e}", flush=True)
        return {}


def save_processed(data: dict):
    """Save processed emails, pruning entries older than RETENTION_DAYS."""
    cutoff = (datetime.now() - timedelta(days=RETENTION_DAYS)).isoformat()

    # Prune old entries
    pruned = {k: v for k, v in data.items() if v.get("processed_at", "") >= cutoff}

    try:
        with open(DEDUP_FILE, "w") as f:
            json.dump(pruned, f, indent=2)
    except Exception as e:
        print(f"[Dedup] Warning: could not save {DEDUP_FILE}: {e}", flush=True)


def is_processed(sender_email: str, subject: str, date_str: str, processed: dict) -> bool:
    """Check whether this email has already been processed."""
    key = _make_key(sender_email, subject, date_str)
    return key in processed


def mark_processed(sender_email: str, subject: str, date_str: str, processed: dict, sender_name: str = ""):
    """Mark an email as processed."""
    key = _make_key(sender_email, subject, date_str)
    processed[key] = {
        "sender_email": sender_email,
        "sender_name": sender_name,
        "subject": subject,
        "email_date": date_str,
        "processed_at": datetime.now().isoformat()
    }


def get_stats(processed: dict) -> dict:
    """Get basic stats about the dedup store."""
    return {
        "total_tracked": len(processed),
        "file_path": DEDUP_FILE,
        "retention_days": RETENTION_DAYS
    }
