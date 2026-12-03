"""
Newsletter Bot — Web dashboard and API server.

Dashboard:  manage senders, edit LLM prompts, trigger runs, adjust settings.
API:        POST /api/run  — trigger from cron-job.org for daily automation.

Deploy to Render or Railway, then use cron-job.org to POST /api/run daily.
"""

import os
import json
import threading
from datetime import datetime
from pathlib import Path

from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET", "newsletter-bot-secret-change-me")

CONFIG_PATH = Path(__file__).parent / "config.json"

# Track last run
last_run_status = {"time": None, "result": None, "running": False, "details": None}


def load_config():
    with open(CONFIG_PATH) as f:
        return json.load(f)


def save_config(config):
    with open(CONFIG_PATH, "w") as f:
        json.dump(config, f, indent=2)


def run_digest_background(hours_back=24):
    """Run the digest in a background thread."""
    global last_run_status
    last_run_status["running"] = True
    last_run_status["time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    last_run_status["details"] = None

    try:
        from main import run_digest
        run_digest(hours_back=hours_back)
        last_run_status["result"] = "success"
        last_run_status["details"] = f"Processed newsletters from the last {hours_back} hours"
    except Exception as e:
        last_run_status["result"] = "error"
        last_run_status["details"] = str(e)
    finally:
        last_run_status["running"] = False


# ── Dashboard ────────────────────────────────────────────────

@app.route("/")
def dashboard():
    config = load_config()
    return render_template(
        "dashboard.html",
        senders_count=len(config["senders"]),
        hours_back=config.get("check_hours_back", 24),
        last_run_status=last_run_status,
    )


@app.route("/run", methods=["POST"])
def run_now():
    if last_run_status["running"]:
        flash("A digest is already running — please wait.", "error")
        return redirect(url_for("dashboard"))

    hours = int(request.form.get("hours", 24))
    thread = threading.Thread(target=run_digest_background, args=(hours,), daemon=True)
    thread.start()
    flash(f"Digest started — processing last {hours} hours of newsletters.", "success")
    return redirect(url_for("dashboard"))


# ── Senders management ───────────────────────────────────────

@app.route("/senders")
def senders_list():
    config = load_config()
    return render_template("senders.html", senders=config["senders"])


@app.route("/senders/add", methods=["GET", "POST"])
def sender_add():
    if request.method == "POST":
        config = load_config()
        new_sender = {
            "email": request.form["email"].strip(),
            "name": request.form["name"].strip(),
            "instructions": request.form.get("instructions", "").strip(),
        }

        # Check for duplicates
        existing_emails = [s["email"] for s in config["senders"]]
        if new_sender["email"] in existing_emails:
            flash(f"Sender '{new_sender['email']}' already exists.", "error")
            return render_template("sender_form.html", sender=new_sender)

        config["senders"].append(new_sender)
        save_config(config)
        flash(f"Added '{new_sender['name']}'.", "success")
        return redirect(url_for("senders_list"))

    return render_template("sender_form.html", sender=None)


@app.route("/senders/edit/<int:index>", methods=["GET", "POST"])
def sender_edit(index):
    config = load_config()
    if index >= len(config["senders"]):
        flash("Sender not found.", "error")
        return redirect(url_for("senders_list"))

    if request.method == "POST":
        config["senders"][index] = {
            "email": request.form["email"].strip(),
            "name": request.form["name"].strip(),
            "instructions": request.form.get("instructions", "").strip(),
        }
        save_config(config)
        flash(f"Updated '{config['senders'][index]['name']}'.", "success")
        return redirect(url_for("senders_list"))

    return render_template("sender_form.html", sender=config["senders"][index])


@app.route("/senders/delete/<int:index>", methods=["POST"])
def sender_delete(index):
    config = load_config()
    if index < len(config["senders"]):
        removed = config["senders"].pop(index)
        save_config(config)
        flash(f"Removed '{removed['name']}'.", "success")
    return redirect(url_for("senders_list"))


# ── Settings ─────────────────────────────────────────────────

@app.route("/settings")
def settings_page():
    config = load_config()
    env_status = {
        "GMAIL_ADDRESS": bool(os.getenv("GMAIL_ADDRESS")),
        "GMAIL_APP_PASSWORD": bool(os.getenv("GMAIL_APP_PASSWORD")),
        "GROQ_API_KEY": bool(os.getenv("GROQ_API_KEY")),
        "TELEGRAM_BOT_TOKEN": bool(os.getenv("TELEGRAM_BOT_TOKEN")),
        "TELEGRAM_CHAT_ID": bool(os.getenv("TELEGRAM_CHAT_ID")),
    }
    return render_template("settings.html", config=config, env_status=env_status)


@app.route("/settings/defaults", methods=["POST"])
def settings_defaults():
    config = load_config()
    config["default_instructions"] = request.form["default_instructions"].strip()
    save_config(config)
    flash("Default instructions updated.", "success")
    return redirect(url_for("settings_page"))


@app.route("/settings/digest", methods=["POST"])
def settings_digest():
    config = load_config()
    config["drafts_count"] = int(request.form.get("drafts_count", 3))
    config["check_hours_back"] = int(request.form.get("check_hours_back", 24))
    save_config(config)
    flash("Digest settings updated.", "success")
    return redirect(url_for("settings_page"))


# ── API endpoints (for cron-job.org) ─────────────────────────

@app.route("/api/run", methods=["POST"])
def api_run():
    """Trigger a digest run via API — use this with cron-job.org."""
    if last_run_status["running"]:
        return jsonify({"error": "Already running"}), 409

    config = load_config()
    hours = config.get("check_hours_back", 24)
    thread = threading.Thread(target=run_digest_background, args=(hours,), daemon=True)
    thread.start()
    return jsonify({"message": "Digest started", "hours": hours}), 202


@app.route("/api/status")
def api_status():
    """Health check endpoint."""
    config = load_config()
    return jsonify({
        "status": "running" if last_run_status["running"] else "idle",
        "senders": len(config["senders"]),
        "last_run": last_run_status["time"],
        "last_result": last_run_status["result"],
    })


# ── Run ──────────────────────────────────────────────────────

if __name__ == "__main__":
    port = int(os.getenv("PORT", 8080))
    print(f"\n📰 Newsletter Bot running on http://localhost:{port}\n")
    app.run(host="0.0.0.0", port=port, debug=True)
