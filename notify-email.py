#!/usr/bin/env python3
"""Send a short email notification through Gmail.

Usage: notify-email.py [-c CONFIG] [-s SUBJECT] BODY

Meant for the CPU temperature monitor's trigger commands. The settings are
in the [email] section of RPi-cpu-temp-monitor.conf (next to this script,
or the file given with -c). The Gmail app password is NOT in that file: it
is read from password_file, which only you should be able to read:

    mkdir -p ~/.config/notify-email
    install -m 600 /dev/null ~/.config/notify-email/gmail-app-password
    nano ~/.config/notify-email/gmail-app-password   # paste the app password

To get an app password, turn on 2-Step Verification for the Google account,
then create one at https://myaccount.google.com/apppasswords. Spaces in it
are ignored.

Exit status: 0 when the email was sent, or when email is not set up (no
recipient or no password file), so an unconfigured script never counts as
a failed trigger; 1 when sending failed (wrong password, no network, ...).
The reason goes to stderr, which the monitor writes to alert_file when
log_level = DEBUG. Uses only the Python standard library.
"""
import argparse
import configparser
import os
import smtplib
import socket
import ssl
import stat
import sys
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).resolve().parent / "RPi-cpu-temp-monitor.conf"


def fail(msg, status):
    print(f"email notification {'skipped' if status == 0 else 'failed'}: {msg}",
          file=sys.stderr)
    sys.exit(status)


def load_settings(path):
    cp = configparser.ConfigParser(interpolation=None)
    if not cp.read(path, encoding="utf-8"):
        fail(f"cannot read config file {path}", 1)
    if not cp.has_section("email"):
        fail(f"no [email] section in {path}", 0)
    s = cp["email"]
    return {
        "smtp_host": s.get("smtp_host", "smtp.gmail.com"),
        "smtp_port": s.getint("smtp_port", 587),
        "username": s.get("username", "").strip(),
        "password_file": os.path.expanduser(s.get("password_file", "").strip()),
        "from": s.get("from", "").strip(),
        "to": [a.strip() for a in s.get("to", "").split(",") if a.strip()],
        "subject_prefix": s.get("subject_prefix", "").strip(),
        "timeout": s.getfloat("timeout", 15),
    }


def read_password(path):
    if not path:
        fail("password_file is not set in [email]", 0)
    p = Path(path)
    if not p.is_file():
        fail(f"password file {path} does not exist", 0)
    if p.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        print(f"warning: {path} can be read by other users; "
              f"run: chmod 600 {path}", file=sys.stderr)
    # Google shows app passwords in groups of four with spaces.
    password = "".join(p.read_text().split())
    if not password:
        fail(f"password file {path} is empty", 0)
    return password


def main():
    ap = argparse.ArgumentParser(description="Send an email notification via Gmail.")
    ap.add_argument("-c", "--config", default=str(DEFAULT_CONFIG),
                    help="config file with an [email] section (default: %(default)s)")
    ap.add_argument("-s", "--subject", default="Notification",
                    help="subject line (default: %(default)s)")
    ap.add_argument("body", help="message text")
    args = ap.parse_args()

    cfg = load_settings(args.config)
    if not cfg["to"]:
        fail("no recipient: set 'to' in [email]", 0)
    if not cfg["username"]:
        fail("no Gmail account: set 'username' in [email]", 0)
    password = read_password(cfg["password_file"])

    host = socket.gethostname()
    subject = args.subject
    if cfg["subject_prefix"]:
        subject = f"{cfg['subject_prefix']} {subject}"

    msg = EmailMessage()
    msg["From"] = cfg["from"] or cfg["username"]
    msg["To"] = ", ".join(cfg["to"])
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid()
    msg.set_content(f"{args.body}\n\n-- \nSent by notify-email.py on {host}\n")

    step = f"connecting to {cfg['smtp_host']}:{cfg['smtp_port']}"
    try:
        with smtplib.SMTP(cfg["smtp_host"], cfg["smtp_port"],
                          timeout=cfg["timeout"]) as smtp:
            step = "starting TLS"
            smtp.starttls(context=ssl.create_default_context())
            step = f"logging in as {cfg['username']}"
            smtp.login(cfg["username"], password)
            step = "sending"
            smtp.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        fail(f"Gmail rejected the login for {cfg['username']}: check the app "
             "password (a normal Google password does not work here)", 1)
    except (smtplib.SMTPException, OSError) as e:
        hint = (" (check username and the app password)"
                if step.startswith("logging in") else "")
        fail(f"{step}: {type(e).__name__}: {e}{hint}", 1)

    print(f"email sent to {', '.join(cfg['to'])}: {subject}", file=sys.stderr)


if __name__ == "__main__":
    main()
