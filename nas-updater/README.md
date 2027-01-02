# numbers-updater (Synology NAS)

Daily 6 PM (Abu Dhabi) update of the UAE Numbers data without a computer:
Instagram (secondary account, headless Chromium) -> Claude reads each new post -> merge (same rules as numbers/build/merge2.py) -> data/numbers.json in UAEmirates/uae-numbers-app -> Telegram summary + 9+ in-budget alerts.

Files: Dockerfile, docker-compose.yml, updater.py, merge.py, settings.env (fill in the values).
State lives in ./data (browser login, list of posts already read). First run reads only the last 3 days of posts and marks the rest of the month as read.
Manual run inside the container: `python /app/updater.py --once`.
Run now without a terminal: put an empty file called `run-now` in `data/`; it starts within 20 seconds.
A post image that does not load is tried 3 times; if it still fails the post is skipped, stays unread and is tried again on the next run.
