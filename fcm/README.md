# Sheru Bhai – FCM notification kit

111 push notifications (title, body, image) plus a sender that sends **one per hour from 07:00 to 23:59 IST (17 a day)**.

## What's in here

| File | What it is |
|---|---|
| `sheru_bhai_trending_notifications.csv` | All 111 notifications (title, body, image file, image prompt) |
| `images_jpg/` | 111 images, 1024×512 JPG, under 170 KB each |
| `payloads.json` | FCM HTTP v1 payload for every notification, with its schedule rule |
| `build_payloads.py` | Rebuilds `payloads.json` (run after hosting the images) |
| `send_notifications.py` | Picks and sends the right notification for each slot |
| `requirements.txt` | `firebase-admin` |

## Setup (once)

1. **Host the images.** Upload `images_jpg/` to any public HTTPS host (Firebase Storage, S3, Cloudflare R2, your CDN).
2. **Rebuild the payloads** with that address:
   ```
   python build_payloads.py --image-base-url https://YOUR-CDN/push --topic all_users
   ```
3. **Install the SDK:** `pip install -r requirements.txt`
4. **Service account key:** Firebase console → Project settings → Service accounts → *Generate new private key*. Keep the file private, outside this folder.
5. **Subscribe users in the app** (Android):
   ```kotlin
   FirebaseMessaging.getInstance().subscribeToTopic("all_users")
   ```
6. **Test on your own phone first:**
   ```
   python send_notifications.py --slot 09:00 --credentials key.json --test-token <DEVICE_FCM_TOKEN> --force
   ```

## Running it every hour

**Option A – daemon** (one long-running process, e.g. on a VPS):
```
python send_notifications.py --daemon --credentials /path/key.json
```

**Option B – cron (Linux server, server clock in IST):**
```
0 7-23 * * * cd /path/fcm && python3 send_notifications.py --slot auto --credentials /path/key.json >> cron.log 2>&1
```
If the server runs in UTC, add a line `CRON_TZ=Asia/Kolkata` above it.

**Option C – Windows Task Scheduler:**
```
schtasks /Create /TN "SheruBhaiFCM" /SC HOURLY /ST 00:05 /TR "python C:\path\fcm\send_notifications.py --slot auto --credentials C:\path\key.json"
```

`--slot auto` sends for the current IST hour, at most once per hour, and nothing between 00:00 and 07:00, so extra triggers don't spam users.

## How notifications are picked

- **Rotation:** goes through the list in order (the original-dialogue notifications come first). No repeats until every notification has gone out, then it starts again. At 17 a day, one full cycle takes about 6 days.
- **Time-specific:** #12 at 07:00, #98 at 08:00, #99 at 18:00, #100 at 22:00, #55 at 23:00.
- **Weekend-only:** #13 and #108 go out only on Saturday or Sunday.
- **Winter only:** #107 is sent in Dec–Feb.
- **Fixed dates** (sent in the first send at or after the hour):
  Christmas 25 Dec 09:00 (#105) · New Year's Eve 31 Dec 21:00 (#23) · 1 Jan 09:00 (#106) · Makar Sankranti 14 Jan 13:00 (#109) · Republic Day 26 Jan 09:00 (#110)
- **Win-back (#22, #95, #96, #97):** not in the rotation, because they'd be wrong for active players. They go to the `lapsed_users` topic:
  `python send_notifications.py --send-lapsed 95`
  For real targeting, use a Firebase Console campaign aimed at a Google Analytics audience of users inactive for 1, 3 or 7 days.

Progress is saved in `send_state.json`; each send is logged to `send_log.jsonl`. Add `--dry-run` to any command to see what would be sent without sending.

To change the rules, edit the dictionaries at the top of `build_payloads.py` and rebuild.

## Hourly timing on GitHub Actions

GitHub's own cron runs hours late, so `.github/workflows/hourly-timer.yml` keeps time: each run waits on the `hourly-timer` environment's **wait timer (30 minutes)**, queues the next run, then starts `send-fcm.yml`. Two checks per hour, one send at most.

- **Stop it:** Actions → Hourly timer → `…` → Disable workflow, then cancel the waiting run. Disable `Sheru Bhai Swag FCM` too to stop all sends.
- **Start it again:** enable the workflow, then Run workflow once.
- **Don't delete the environment or its wait timer** (Settings → Environments); the timer stops itself without it.
