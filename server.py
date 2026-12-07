"""
Flask Web Dashboard and API for Newsletter Digest Bot
Provides web UI for managing senders and settings,
plus API endpoints for cron-job.org triggering.
"""

import os
import json
import threading
import time
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, jsonify
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)

# Track background digest runs — keys match what dashboard.html template expects
digest_status = {
    "running": False,
    "stop_requested": False,
    "time": None,       # last run timestamp string
    "result": None,     # "success", "error", or "stopped"
    "details": None,    # extra info (error message, newsletters processed, etc.)
    "run_log": [],      # per-email log from the last run
}

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")


def load_config():
    try:
        with open(CONFIG_PATH, "r") as f:
            return json.load(f)
    except:
        return {"senders": [], "drafts_count": 2, "check_hours_back": 24}

def save_config(config):
    with open(CONFIG_PATH, "w") as f:
        json.dump(config, f, indent=4)


# ============================================================
# API ENDPOINTS (for cron-job.org and external triggers)
# ============================================================

@app.route("/cron", methods=["GET"])
def cron_trigger():
    """
    Lightweight endpoint for cron-job.org.
    Returns a tiny response (under 1KB) to avoid 'output too large' errors.
    Accepts GET since cron-job.org free tier uses GET by default.
    """
    if digest_status["running"]:
        return "RUNNING", 200

    # Start digest in background
    digest_status["running"] = True
    digest_status["stop_requested"] = False
    thread = threading.Thread(target=run_digest_background, daemon=True)
    thread.start()

    # Return minimal response — this is what cron-job.org sees
    return "OK", 200


@app.route("/run", methods=["POST"])
def run_from_dashboard():
    """
    Dashboard form submits here (POST /run).
    Reads the 'hours' field, starts digest in background, redirects back to dashboard.
    """
    if not digest_status["running"]:
        # Read hours from form (dashboard sends it)
        hours = request.form.get("hours", None)
        if hours:
            try:
                config = load_config()
                config["check_hours_back"] = int(hours)
                save_config(config)
            except ValueError:
                pass

        digest_status["running"] = True
        digest_status["stop_requested"] = False
        digest_status["run_log"] = []
        thread = threading.Thread(target=run_digest_background, daemon=True)
        thread.start()

    return redirect(url_for("dashboard"))


@app.route("/api/run", methods=["POST", "GET"])
def api_run():
    """
    Trigger a digest run. Accepts both POST and GET.
    Returns 202 immediately and runs the digest in the background.
    """
    if digest_status["running"]:
        return jsonify({"status": "already_running"}), 200

    digest_status["running"] = True
    digest_status["stop_requested"] = False
    digest_status["run_log"] = []
    thread = threading.Thread(target=run_digest_background, daemon=True)
    thread.start()

    return jsonify({"status": "started"}), 202


@app.route("/api/status", methods=["GET"])
def api_status():
    """Health check endpoint. Also useful as a wake-up ping."""
    return jsonify({
        "status": "ok",
        "running": digest_status["running"],
        "last_run": digest_status["time"],
        "last_result": digest_status["result"],
        "details": digest_status["details"]
    }), 200


def run_digest_background():
    """Run the digest in a background thread, passing the stop flag."""
    try:
        print(f"\n[Server] Background digest started at {datetime.now()}", flush=True)

        from main import run_digest
        # Pass digest_status itself as the stop flag — run_digest checks stop_requested
        result = run_digest(stop_flag=digest_status)

        digest_status["time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        digest_status["run_log"] = result.get("run_log", [])

        if result.get("stopped"):
            digest_status["result"] = "stopped"
            digest_status["details"] = f"Stopped by user. {result.get('newsletters', 0)} newsletters processed before stop."
        elif result.get("success"):
            digest_status["result"] = "success"
            n = result.get("newsletters", 0)
            e = result.get("errors", 0)
            digest_status["details"] = f"{n} newsletter(s) processed, {e} error(s)"
        else:
            digest_status["result"] = "error"
            digest_status["details"] = result.get("error", "Unknown error")

        print(f"[Server] Background digest completed: {result}", flush=True)

    except Exception as e:
        error_msg = f"{type(e).__name__}: {str(e)}"
        print(f"[Server] Background digest FAILED: {error_msg}", flush=True)

        digest_status["time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        digest_status["result"] = "error"
        digest_status["details"] = error_msg

        # Try to send error to Telegram
        try:
            from telegram_sender import send_telegram_message
            send_telegram_message(f"⚠️ Digest failed: {error_msg}", parse_mode=None)
        except:
            pass

    finally:
        digest_status["running"] = False
        digest_status["stop_requested"] = False


# ============================================================
# WEB DASHBOARD
# ============================================================

@app.route("/")
def dashboard():
    config = load_config()
    senders = config.get("senders", [])
    return render_template("dashboard.html",
        senders=senders,
        senders_count=len(senders),
        hours_back=config.get("check_hours_back", 24),
        last_run_status=digest_status,
        run_log=digest_status.get("run_log", []),
        config=config
    )

@app.route("/senders")
def senders_list():
    config = load_config()
    return render_template("senders.html", senders=config.get("senders", []))

@app.route("/senders/add", methods=["GET", "POST"])
def add_sender():
    if request.method == "POST":
        config = load_config()
        new_sender = {
            "email": request.form.get("email", "").strip(),
            "name": request.form.get("name", "").strip(),
            "custom_instructions": request.form.get("custom_instructions", "").strip()
        }
        group = request.form.get("group", "").strip()
        if group:
            new_sender["group"] = group

        if new_sender["email"] and new_sender["name"]:
            config["senders"].append(new_sender)
            save_config(config)
        return redirect(url_for("senders_list"))

    return render_template("sender_form.html", sender=None, index=None)

@app.route("/senders/edit/<int:index>", methods=["GET", "POST"])
def edit_sender(index):
    config = load_config()
    senders = config.get("senders", [])

    if index < 0 or index >= len(senders):
        return redirect(url_for("senders_list"))

    if request.method == "POST":
        senders[index] = {
            "email": request.form.get("email", "").strip(),
            "name": request.form.get("name", "").strip(),
            "custom_instructions": request.form.get("custom_instructions", "").strip()
        }
        group = request.form.get("group", "").strip()
        if group:
            senders[index]["group"] = group

        save_config(config)
        return redirect(url_for("senders_list"))

    return render_template("sender_form.html", sender=senders[index], index=index)

@app.route("/senders/delete/<int:index>", methods=["POST"])
def delete_sender(index):
    config = load_config()
    senders = config.get("senders", [])

    if 0 <= index < len(senders):
        senders.pop(index)
        save_config(config)

    return redirect(url_for("senders_list"))

@app.route("/stop", methods=["POST"])
def stop_digest():
    """Stop a running digest (sets the flag so the next step exits)."""
    digest_status["stop_requested"] = True
    return redirect(url_for("dashboard"))


@app.route("/settings")
def settings():
    config = load_config()
    # Build env status for the template
    env_vars = ["GMAIL_ADDRESS", "GMAIL_APP_PASSWORD", "GROQ_API_KEY",
                "GROQ_MODEL", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"]
    env_status = {var: bool(os.getenv(var)) for var in env_vars}
    return render_template("settings.html", config=config, env_status=env_status)


@app.route("/settings/defaults", methods=["POST"])
def settings_defaults():
    config = load_config()
    config["default_instructions"] = request.form.get("default_instructions", "").strip()
    save_config(config)
    return redirect(url_for("settings"))


@app.route("/settings/digest", methods=["POST"])
def settings_digest():
    config = load_config()
    try:
        config["check_hours_back"] = int(request.form.get("check_hours_back", 24))
        config["drafts_count"] = int(request.form.get("drafts_count", 2))
    except ValueError:
        pass
    save_config(config)
    return redirect(url_for("settings"))


# ============================================================
# ENTRY POINT
# ============================================================

if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    debug = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="0.0.0.0", port=port, debug=debug)
