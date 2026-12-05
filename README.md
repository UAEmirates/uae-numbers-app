# UAE Numbers

Android app that lists memorable UAE mobile numbers from sellers, scored and easy to filter.

- **Install / update:** download [UAE-Numbers.apk](https://github.com/UAEmirates/uae-numbers-app/releases/latest/download/UAE-Numbers.apk) on the phone and open it.
- **Data:** the app reads `data/numbers.json` from this repository each time it opens. Updating that file updates every phone; no new APK is needed.
- **Favorites** are saved on the phone only.

`data/numbers.json` format: `{"updated": "<ISO time>", "rows": [...], "wa": {"@seller": "9715..."}}` (`wa` optional, adds or changes a seller's WhatsApp number). Each row: seller, number, carrier, price, was, status, posted, posted_iso, score, why, hidden, inrange.

Pushing changes to anything except `data/` and this README rebuilds the APK (GitHub Actions) and attaches it to the `latest` release.

`data/app.json` controls update prompts: `{"android": {"latest": "1.N", "min": "1.N"}, "ios": {...}}`. A phone older than `latest` sees a dismissible "New update available" card; older than `min` sees a full-screen "Please update" screen. Empty values turn them off. Versions are the app's versionName (Android: `1.<build number>`).

## iPhone

`ios/` holds the iPhone app: it shows the same page (`app/src/main/assets/index.html`). GitHub Actions builds it on macOS for every change; a commit whose message contains `[testflight]` (or a manual run) also uploads it to TestFlight using the Apple secrets.
