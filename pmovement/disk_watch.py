#!/usr/bin/env python3
"""Disk-space tripwire (installed 2026-12-11 after the 98%-full scare that once made
the elections collector die with 'database or disk is full').

Alerts on root-filesystem free space crossing thresholds, on BOTH channels:
  - email via pmv_lib (same digest path the reports use)
  - Telegram via Adrbarocbot (~/.config/opencode-telegram-bot/.env, read at runtime)

Behaviour: stateful (state file next to the script) — an alert fires on THRESHOLD
CROSSING and repeats every REPEAT_H while the condition persists; recovery is
announced too. Thresholds: warn < 2000 MB, critical < 750 MB.

Usage: python3 disk_watch.py [--force]   (cron: every 30 min; --force sends the
current state regardless of state memory, used for the install test)
"""
import json
import os
import subprocess
import time
import urllib.parse
import urllib.request

import pmv_lib as L

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "disk_watch_state.json")
WARN_MB, CRIT_MB, REPEAT_H = 2000, 750, 12


def free_mb():
    st = os.statvfs("/")
    return st.f_bavail * st.f_frsize // (1 << 20)


def telegram(text):
    he = os.path.expanduser("~/.config/opencode-telegram-bot/.env")  # Adrbarocbot

    def env(path, key):
        try:
            for line in open(path):
                s = line.strip()
                if s.startswith(key + "=") and not s.startswith("#"):
                    return s.split("=", 1)[1].strip().strip('"').strip("'")
        except OSError:
            pass
        return ""

    token = env(he, "TELEGRAM_BOT_TOKEN")
    chat = (env(he, "TELEGRAM_ALLOWED_USER_ID") or env(he, "TELEGRAM_HOME_CHANNEL")
            or env(he, "TELEGRAM_ALLOWED_USERS").split(",")[0])
    if not (token and chat):
        print("telegram: not configured")
        return False
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage",
                                 data=data)
    try:
        return bool(json.load(urllib.request.urlopen(req, timeout=30)).get("ok"))
    except Exception as e:  # noqa: BLE0001
        print(f"telegram error: {str(e)[:120]}")
        return False


def top_suspects():
    """a quick 'where did it go' hint for the alert body (best-effort)."""
    try:
        out = subprocess.run(
            "du -xh --max-depth=1 /home/hermes 2>/dev/null | sort -rh | head -6",
            shell=True, capture_output=True, text=True, timeout=120).stdout.strip()
        return out
    except Exception:  # noqa: BLE0001
        return "(du timed out)"


def main(force=False):
    mb = free_mb()
    level = "CRITICAL" if mb < CRIT_MB else "WARN" if mb < WARN_MB else "OK"
    try:
        st = json.load(open(STATE)) if os.path.exists(STATE) else {}
    except Exception:  # noqa: BLE0001
        st = {}
    prev, last_sent = st.get("level", "OK"), st.get("last_sent_ts", 0)
    now = int(time.time())
    due = (force or level != prev
           or (level != "OK" and now - last_sent > REPEAT_H * 3600))
    json.dump({"level": level, "last_sent_ts": st.get("last_sent_ts", 0),
               "last_check_ts": now}, open(STATE, "w"))
    if not due:
        print(f"disk {mb} MB free, level {level}, no alert due")
        return
    if level == "OK":
        if prev == "OK" and not force:
            print(f"disk {mb} MB free, OK, nothing to send")
            return
        head = (f"Disk watcher status: {mb} MB free on /, healthy "
                f"(warn < {WARN_MB} MB, critical < {CRIT_MB} MB)."
                + (" This is the install test / status ping." if prev == "OK" else
                   " Recovered from the previous alert state."))
        subject = "✅ [disk] status OK" if prev == "OK" else "✅ [disk] recovered"
    else:
        icon = "🔴" if level == "CRITICAL" else "🟠"
        subject = f"{icon} [disk {level}] {mb} MB free on /"
        head = (f"{icon} Disk {level}: **{mb} MB free** on / (warn {WARN_MB} MB, "
                f"critical {CRIT_MB} MB).")
    body_lines = [head, "", "Biggest home dirs:", top_suspects(),
                  "", "Actions pending on owner queue: backups rotation done; "
                  "git-gc hermes-agent, elections-DB downsampler, venv dedup."]
    plain = "\n".join(body_lines)
    html = "<pre>" + plain + "</pre>"
    ok_mail = L.send_email(subject, html, plain)
    ok_tg = telegram(plain[:3800])
    json.dump({"level": level, "last_sent_ts": now, "last_check_ts": now},
              open(STATE, "w"))
    print(f"disk {mb} MB free level {level}: email={ok_mail} telegram={ok_tg}")


if __name__ == "__main__":
    import sys
    main(force="--force" in sys.argv)
