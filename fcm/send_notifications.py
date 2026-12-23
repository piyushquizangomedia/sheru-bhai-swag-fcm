"""Send one Sheru Bhai FCM notification per hour, 07:00 to 23:59 IST (17 a day).

Two ways to run it:

  1. Daemon (keeps running, sends at the start of each hour):
         python send_notifications.py --daemon

  2. One-shot, triggered at any time (run it as often as you like; it sends at
     most once per hour and never between 00:00 and 07:00):
         python send_notifications.py --slot auto

Other options:
  --dry-run              print what would be sent, send nothing
  --slot 09:00           pick a slot by hand (07:00 ... 23:00)
  --force                send even if this hour was already sent
  --send-lapsed ID       send one win-back notification (ids 22, 95, 96, 97) to the lapsed topic
  --test-token TOKEN     send to one device token instead of the topic (for testing)

Needs: pip install firebase-admin
and a service-account key (Firebase console > Project settings > Service accounts),
path given by --credentials or the GOOGLE_APPLICATION_CREDENTIALS env var.
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
PAYLOADS = HERE / "payloads.json"
STATE = HERE / "send_state.json"
LOG = HERE / "send_log.jsonl"
TZ = ZoneInfo("Asia/Kolkata")
SLOTS = [f"{h:02d}:00" for h in range(7, 24)]  # one per hour; "07:00" means 07:00-07:59


# ---------------------------------------------------------------- state ----
def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {"cycle_sent": [], "dated_sent": [], "slots_done": []}


def save_state(s):
    s["slots_done"] = s["slots_done"][-50:]
    STATE.write_text(json.dumps(s, indent=2), encoding="utf-8")


# -------------------------------------------------------------- picking ----
def eligible(item, now, slot):
    sch = item["schedule"]
    if sch["type"] != "rotation":
        return False
    if "slot" in sch and sch["slot"] != slot:
        return False
    if sch.get("weekend_only") and now.weekday() < 5:
        return False
    if "months" in sch and now.month not in sch["months"]:
        return False
    return True


def pick(items, state, now, slot):
    # 1. A dated notification for today wins, from its hour on (so a missed
    #    hour delays it instead of losing it).
    today = now.strftime("%m-%d")
    for it in items:
        sch = it["schedule"]
        key = f"{now.year}-{it['id']}"
        if sch["type"] == "dated" and sch["date"] == today and slot >= sch["slot"] \
                and key not in state["dated_sent"]:
            return it, "dated"
    # 2. Next unsent rotation item, in CSV order. Slot-specific items are
    #    preferred in their own slot so they aren't skipped forever.
    pool = [it for it in items if eligible(it, now, slot) and it["id"] not in state["cycle_sent"]]
    if not pool:
        state["cycle_sent"] = []  # every eligible item sent: start a new cycle
        pool = [it for it in items if eligible(it, now, slot)]
    if not pool:
        return None, None
    # Items that can only go out in this slot, or only at weekends, come first
    # so a new cycle never starts with them still unsent.
    restricted = [it for it in pool
                  if it["schedule"].get("slot") == slot or it["schedule"].get("weekend_only")]
    return (restricted or pool)[0], "rotation"


# -------------------------------------------------------------- sending ----
def init_firebase(cred_path):
    import firebase_admin
    from firebase_admin import credentials
    if not firebase_admin._apps:
        cred = credentials.Certificate(cred_path) if cred_path else credentials.ApplicationDefault()
        firebase_admin.initialize_app(cred)


def to_message(payload, token=None):
    from firebase_admin import messaging
    m = payload["message"]
    n = m["notification"]
    return messaging.Message(
        topic=None if token else m["topic"],
        token=token,
        notification=messaging.Notification(title=n["title"], body=n["body"], image=n["image"]),
        android=messaging.AndroidConfig(
            priority="high",
            notification=messaging.AndroidNotification(
                image=m["android"]["notification"]["image"],
                click_action=m["android"]["notification"].get("click_action"),
            ),
        ),
        apns=messaging.APNSConfig(
            payload=messaging.APNSPayload(aps=messaging.Aps(mutable_content=True)),
            fcm_options=messaging.APNSFCMOptions(image=m["apns"]["fcm_options"]["image"]),
        ),
        data=m["data"],
    )


def send(item, args):
    n = item["fcm"]["message"]["notification"]
    target = args.test_token[:12] + "…" if args.test_token else item["fcm"]["message"]["topic"]
    print(f"[{datetime.now(TZ):%Y-%m-%d %H:%M}] #{item['id']} -> {target}: {n['title']}")
    if args.dry_run and not args.fcm_dry_run:
        return "dry-run"
    from firebase_admin import messaging
    msg_id = messaging.send(to_message(item["fcm"], args.test_token), dry_run=args.fcm_dry_run)
    if args.fcm_dry_run:
        print("FCM accepted the message (validated only, not delivered):", msg_id)
        return msg_id
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"time": datetime.now(TZ).isoformat(), "id": item["id"],
                            "target": target, "fcm_id": msg_id}, ensure_ascii=False) + "\n")
    return msg_id


def run_slot(slot, items, args):
    now = datetime.now(TZ)
    state = load_state()
    slot_key = f"{now:%Y-%m-%d} {slot}"
    if slot_key in state["slots_done"] and not args.dry_run and not args.force:
        print(f"Slot {slot_key} already sent; skipping (use --force to resend).")
        return
    item, kind = pick(items, state, now, slot)
    if not item:
        print("Nothing eligible to send.")
        return
    send(item, args)
    if args.dry_run:
        return
    if kind == "dated":
        state["dated_sent"].append(f"{now.year}-{item['id']}")
    else:
        state["cycle_sent"].append(item["id"])
    state["slots_done"].append(slot_key)
    save_state(state)


def auto_slot(now):
    s = f"{now.hour:02d}:00"
    return s if s in SLOTS else None


def next_slot_time(now):
    for day in (0, 1):
        for s in SLOTS:
            h, m = map(int, s.split(":"))
            t = (now + timedelta(days=day)).replace(hour=h, minute=m, second=0, microsecond=0)
            if t > now:
                return t, s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--daemon", action="store_true")
    ap.add_argument("--slot", help="07:00 ... 23:00 | auto (the current hour)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--fcm-dry-run", action="store_true",
                    help="like --dry-run, but FCM validates the message (needs credentials; delivers nothing)")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--credentials", default=os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"))
    ap.add_argument("--test-token")
    ap.add_argument("--send-lapsed", type=int)
    args = ap.parse_args()
    if args.fcm_dry_run:
        args.dry_run = True

    items = json.loads(PAYLOADS.read_text(encoding="utf-8"))
    if not args.dry_run or args.fcm_dry_run:
        init_firebase(args.credentials)

    if args.send_lapsed:
        item = next((i for i in items if i["id"] == args.send_lapsed), None)
        if not item or item["schedule"]["type"] != "lapsed_users":
            sys.exit("Not a win-back notification id (use 22, 95, 96 or 97).")
        send(item, args)
        return

    if args.daemon:
        print("Daemon started. Slots (IST):", ", ".join(SLOTS))
        while True:
            t, s = next_slot_time(datetime.now(TZ))
            print(f"Next: {t:%Y-%m-%d %H:%M} IST")
            while (wait := (t - datetime.now(TZ)).total_seconds()) > 0:
                time.sleep(min(wait, 60))
            try:
                run_slot(s, items, args)
            except Exception as e:  # keep the daemon alive
                print("Send failed:", e)
        return

    if not args.slot:
        sys.exit("Use --daemon or --slot (07:00 ... 23:00 | auto).")
    slot = auto_slot(datetime.now(TZ)) if args.slot == "auto" else args.slot
    if slot is None:
        print("Quiet hours (00:00-06:59 IST); nothing sent.")
        return
    if slot not in SLOTS:
        sys.exit("Unknown slot; use 07:00 ... 23:00 or auto.")
    run_slot(slot, items, args)


if __name__ == "__main__":
    main()
