"""Prints the App Store review status of the app (read-only App Store Connect API calls)."""
import os, re, time, json, urllib.request, jwt

def key():
    t = os.environ["ASC_KEY_P8"].replace("\\n", "\n")
    body = re.sub(r"[^A-Za-z0-9+/=]", "", re.sub(r"-----[^-]+-----", "", t))
    return "-----BEGIN PRIVATE KEY-----\n" + "\n".join(body[i:i+64] for i in range(0, len(body), 64)) + "\n-----END PRIVATE KEY-----\n"

tok = jwt.encode({"iss": os.environ["ASC_ISSUER_ID"], "iat": int(time.time()), "exp": int(time.time()) + 600, "aud": "appstoreconnect-v1"},
                 key(), algorithm="ES256", headers={"kid": os.environ["ASC_KEY_ID"]})

def get(path):
    req = urllib.request.Request("https://api.appstoreconnect.apple.com" + path, headers={"Authorization": "Bearer " + tok})
    try:
        return json.load(urllib.request.urlopen(req))
    except urllib.error.HTTPError as e:
        print("HTTP", e.code, path, e.read().decode()[:400]); return {"data": []}

apps = get("/v1/apps?filter[bundleId]=com.dunestudio.uaenumbers")["data"]
if not apps: print("No app with bundle id com.dunestudio.uaenumbers"); raise SystemExit
app = apps[0]; aid = app["id"]; print("APP", app["attributes"]["name"], aid)
for v in get(f"/v1/apps/{aid}/appStoreVersions?limit=10")["data"]:
    a = v["attributes"]
    print("VERSION", a.get("versionString"), "| state:", a.get("appStoreState"), "| appVersionState:", a.get("appVersionState"), "| created:", a.get("createdDate"), "| release:", a.get("releaseType"))
    b = get(f"/v1/appStoreVersions/{v['id']}/build")["data"]
    if b: print("  BUILD", b["attributes"].get("version"), b["attributes"].get("processingState"))
for s in get(f"/v1/reviewSubmissions?filter[app]={aid}&limit=10")["data"]:
    a = s["attributes"]; print("SUBMISSION", a.get("state"), "| submitted:", a.get("submittedDate"), "| platform:", a.get("platform"))
    for it in get(f"/v1/reviewSubmissions/{s['id']}/items")["data"]:
        print("  ITEM", it["attributes"].get("state"))
for b in get(f"/v1/builds?filter[app]={aid}&sort=-uploadedDate&limit=5")["data"]:
    a = b["attributes"]; print("TESTFLIGHT BUILD", a.get("version"), a.get("processingState"), a.get("uploadedDate"))
# Tue Dec  8 06:37:23 UTC 2026
# Wed Dec  9 12:41:43 UTC 2026
# Thu Dec 10 12:08:28 UTC 2026
# Thu Dec 10 18:02:48 UTC 2026
# Fri Dec 11 07:37:13 UTC 2026
# Thu Dec 17 14:01:14 UTC 2026
# Thu Dec 17 14:24:50 UTC 2026

# Listing texts (public in the store) and screenshot sets of the newest version
for inf in get(f"/v1/apps/{aid}/appInfos")["data"]:
    print("APPINFO", inf["id"], inf["attributes"].get("state") or inf["attributes"].get("appStoreState"))
    for l in get(f"/v1/appInfos/{inf['id']}/appInfoLocalizations")["data"]:
        a = l["attributes"]; print("  NAME", json.dumps({k: a.get(k) for k in ("locale", "name", "subtitle", "privacyPolicyUrl")}, ensure_ascii=False))
v = get(f"/v1/apps/{aid}/appStoreVersions?limit=1")["data"][0]
for l in get(f"/v1/appStoreVersions/{v['id']}/appStoreVersionLocalizations")["data"]:
    a = l["attributes"]; print("TEXTS", json.dumps({k: a.get(k) for k in ("locale", "description", "keywords", "promotionalText", "whatsNew")}, ensure_ascii=False))
    for s in get(f"/v1/appStoreVersionLocalizations/{l['id']}/appScreenshotSets")["data"]:
        shots = get(f"/v1/appScreenshotSets/{s['id']}/appScreenshots")["data"]
        print("  SHOTS", s["attributes"]["screenshotDisplayType"], [x["attributes"]["fileName"] for x in shots])
