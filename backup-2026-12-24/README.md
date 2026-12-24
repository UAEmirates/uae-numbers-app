# UAE Numbers (05X) backup, 2026-12-24, before the car plates section

- `code/iphone`: iPhone app (branch claude/project-thread-gxxgq9, App Store 1.3 / build 29 code)
- `code/android`: Android app (branch play-store)
- `code/android-unreleased-changes`: play-store + forced update, WhatsApp message, Arabic fixes (claude/project-thread-6awwqp)
- `code/github-main`: main, with that day's numbers.json and app.json
- `server/`: NAS updater (merge.py from god05c, updater.py from bjucww), NAS dashboard, page build scripts
- `apk/`: APK and AAB files already built
- `full-history.bundle`: every branch and tag of the repository; `versions.txt` lists each branch's commit

Not included: passwords and keys (NAS settings.env, Android signing key) and the NAS's own live data.

## Restore
    git clone full-history.bundle restored
    cd restored && git checkout play-store     # or any branch in versions.txt

To undo in the live repository, make a new commit that restores the files from the commit in versions.txt.
Do not force-push main: the NAS writes the daily numbers there. Leave data/ as it is.
Do not push tags or branches of the iPhone code casually: its workflows run on push.
