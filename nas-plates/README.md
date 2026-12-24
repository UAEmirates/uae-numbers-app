# plates-updater (Synology NAS)

Updates `data/plates.json` at 3 PM and 9 PM (Abu Dhabi). Separate container and state from `nas-updater`, so the phone numbers update does not change.
It reuses `updater.py` (Instagram, GitHub, Telegram), `settings.env`, the Docker image and a copy of the browser login from `/docker/numbers-updater`.

- `plates.py`: reads new posts, asks Claude to read the plates, publishes, sends the Telegram summary.
- `plates_merge.py`: merge rules. Tests: `python -m unittest test_plates_merge`.
- `data/state.json`: posts already read. `data/archive/posts.jsonl`: what was read from each post.
- Run now: put a file called `run-now` in `data/` (options at the top of `plates.py`).

`plates.json`: `{updated, sellers:{"@x":{wa, license}}, rows:[{em, code, num, status, price, posted_iso, sold_iso?, offers:[{seller, price, posted_iso, was?}]}]}`
