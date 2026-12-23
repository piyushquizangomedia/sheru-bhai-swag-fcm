"""Build FCM HTTP v1 payloads for every notification in the CSV.

Usage:
    python build_payloads.py --image-base-url https://cdn.example.com/push --topic all_users

Writes payloads.json next to this script. Re-run whenever you change the CSV
or move the images to a different host.
"""
import argparse
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
CSV_PATH = HERE / "sheru_bhai_trending_notifications.csv"

# ---- Scheduling rules (by notification id) ---------------------------------
# slot: only send in that hour (IST). Slots are "07:00", "08:00" ... "23:00".
SLOT_ONLY = {
    12: "07:00",   # Tadban Tadban… Subah Ho Gayi
    98: "08:00",   # Good Morning, Sheru Bhai
    99: "18:00",   # Shaam Ki Sawari?
    55: "23:00",   # Duniya So Rahi Hai… Hum Aage Hain
    100: "22:00",  # Raat Ke Raja
}
# Only on Saturday / Sunday.
WEEKEND_ONLY = {13, 108}
# Only in these months.
MONTHS_ONLY = {107: [12, 1, 2]}  # winter
# Sent once on a fixed date, in the first send at or after the slot. (MM-DD, slot)
DATED = {
    105: ("12-25", "09:00"),  # Christmas
    23: ("12-31", "21:00"),   # Tadban Tadban… 2027 Aa Raha Hai
    106: ("01-01", "09:00"),  # 2027 Mein Bhai Ka Raaj
    109: ("01-14", "13:00"),  # Patang Udao (Makar Sankranti)
    110: ("01-26", "09:00"),  # Republic Day
}
# Win-back messages: they only make sense for players who stopped playing,
# so they go to a separate topic and are not part of the daily rotation.
LAPSED = {22, 95, 96, 97}


def build(image_base_url: str, topic: str, lapsed_topic: str):
    rows = list(csv.DictReader(CSV_PATH.open(encoding="utf-8")))
    out = []
    for r in rows:
        nid = int(r["id"])
        image_url = f"{image_base_url.rstrip('/')}/{r['image_file']}"
        target_topic = lapsed_topic if nid in LAPSED else topic
        message = {
            "message": {
                "topic": target_topic,
                "notification": {
                    "title": r["title"],
                    "body": r["body"],
                    "image": image_url,
                },
                "android": {
                    "priority": "high",
                    # No click_action: a tap then opens the game's launcher activity.
                    "notification": {"image": image_url},
                },
                "apns": {
                    "payload": {"aps": {"mutable-content": 1}},
                    "fcm_options": {"image": image_url},
                },
                "data": {
                    "notification_id": str(nid),
                    "theme": r["trend_theme"],
                    "keyword": r["trending_keyword"],
                },
            }
        }
        schedule = {"type": "rotation"}
        if nid in LAPSED:
            schedule = {"type": "lapsed_users"}
        elif nid in DATED:
            schedule = {"type": "dated", "date": DATED[nid][0], "slot": DATED[nid][1]}
        else:
            if nid in SLOT_ONLY:
                schedule["slot"] = SLOT_ONLY[nid]
            if nid in WEEKEND_ONLY:
                schedule["weekend_only"] = True
            if nid in MONTHS_ONLY:
                schedule["months"] = MONTHS_ONLY[nid]
        out.append({"id": nid, "schedule": schedule, "fcm": message})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image-base-url", default="https://YOUR-CDN.example.com/push",
                    help="Public HTTPS folder where the images_jpg files are hosted")
    ap.add_argument("--topic", default="all_users")
    ap.add_argument("--lapsed-topic", default="lapsed_users")
    a = ap.parse_args()
    data = build(a.image_base_url, a.topic, a.lapsed_topic)
    (HERE / "payloads.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(data)} payloads to payloads.json")


if __name__ == "__main__":
    main()
