# UAE Numbers

Android app that lists memorable UAE mobile numbers from Instagram sellers, scored and filtered for a 10,000–15,000 AED budget.

- **Install / update:** download [UAE-Numbers.apk](https://github.com/UAEmirates/uae-numbers-app/releases/latest/download/UAE-Numbers.apk) on the phone and open it.
- **Data:** the app reads `data/numbers.json` from this repository each time it opens. Updating that file updates every phone; no new APK is needed.
- **Favorites** are saved on the phone only.

`data/numbers.json` format: `{"updated": "<ISO time>", "rows": [...], "wa": {"@seller": "9715..."}}` (`wa` optional, adds or changes a seller's WhatsApp number). Each row: seller, number, carrier, price, was, status, posted, posted_iso, score, why, hidden, inrange.

Pushing changes to anything except `data/` and this README rebuilds the APK (GitHub Actions) and attaches it to the `latest` release.
