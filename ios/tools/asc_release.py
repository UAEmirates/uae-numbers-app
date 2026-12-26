"""Prepares App Store version VERSION as a draft: name, texts, screenshots, What's New.
Runs only from the [asc-release] workflow. It attaches BUILD and submits for review ONLY when the commit message
also has [asc-submit]; without that nothing leaves the draft. Safe to run again."""
import os, re, sys, glob, time, json, hashlib, urllib.request, jwt

VERSION = "1.4"
BUILD = "45"  # the TestFlight build to submit
SUBMIT = "[asc-submit]" in os.environ.get("COMMIT_MSG", "")
NAMES = {"ar": "أرقام الإمارات: هواتف ولوحات", "en": "UAE Numbers: Phones & Plates"}
# Approved edits to the live description: each old sentence must be there (or already replaced).
EDITS = {
 "en": [("05X gathers the numbers listed by", "UAE Numbers gathers the phone numbers and car plates listed by"),
        ("WHY 05X", "WHY UAE NUMBERS"),
        ("No sign-up, no ads, no tracking. Favorites and alerts stay on your phone.",
         "Sign-in is optional, and there are no ads. Sign in to keep your favorites and settings in your account, or continue as a guest and they stay on your phone."),
        ("05X lists numbers from sellers; it does not sell numbers.", "UAE Numbers shows sellers' listings; it does not sell numbers or plates.")],
 "ar": [("تطبيق 05X يجمع لك الأرقام اللي", "تطبيق أرقام الإمارات يجمع لك أرقام الهواتف ولوحات السيارات اللي"),
        ("ليش 05X", "ليش أرقام الإمارات"),
        ("بدون تسجيل، بدون إعلانات، بدون تتبّع. المفضلة والتنبيهات تبقى في جوالك.",
         "تسجيل الدخول اختياري، وبدون إعلانات. إذا سجلت دخولك تُحفظ مفضلتك وإعداداتك في حسابك، وإذا استمريت كضيف تبقى في جوالك.")]}
SHOTS = {"APP_IPHONE_61": "iphone", "APP_IPHONE_DUO": "duo"}
NOTES = {"ar": "تحسينات وإصلاحات لبعض المميزات في التطبيق.",
         "en": "Improvements and fixes to some app features."}

# The old review notes said "no login, no analytics"; keep them true for this version.
REVIEW = [
 ("2. Purpose and audience: UAE Numbers", "2. New in 1.4: optional sign-in with Apple or Google, car plate listings next to phone numbers, and a new logo.\n\nPurpose and audience: UAE Numbers"),
 ("No account or login is needed. Open the app",
  "No account is needed: tap \"Continue as guest\" on the first screen and every feature works. Sign-in with Apple or Google is optional and only keeps favorites and settings across devices. To delete an account: Settings, Account, Delete account. Open the app"),
 ("The only one is a public GitHub repository that hosts the daily-updated list of numbers (JSON) that the app downloads. No analytics, ads, payments, login or AI services. No user data is collected.",
  "(a) A public GitHub repository hosts the daily-updated lists (JSON) that the app downloads. (b) Firebase Authentication and Cloud Firestore, only for people who choose to sign in: name, email, user ID, favorites and settings. (c) Aptabase, anonymous usage statistics. No ads, tracking, payments or AI services."),
]

def key():
    t = os.environ["ASC_KEY_P8"].replace("\\n", "\n")
    body = re.sub(r"[^A-Za-z0-9+/=]", "", re.sub(r"-----[^-]+-----", "", t))
    return "-----BEGIN PRIVATE KEY-----\n" + "\n".join(body[i:i+64] for i in range(0, len(body), 64)) + "\n-----END PRIVATE KEY-----\n"

def tok():
    return jwt.encode({"iss": os.environ["ASC_ISSUER_ID"], "iat": int(time.time()), "exp": int(time.time()) + 600, "aud": "appstoreconnect-v1"},
                      key(), algorithm="ES256", headers={"kid": os.environ["ASC_KEY_ID"]})

def call(method, path, body=None):
    req = urllib.request.Request("https://api.appstoreconnect.apple.com" + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + tok(), "Content-Type": "application/json"})
    try:
        r = urllib.request.urlopen(req).read()
        return json.loads(r) if r else {}
    except urllib.error.HTTPError as e:
        raise SystemExit(f"HTTP {e.code} {method} {path}\n{e.read().decode()[:1500]}")

aid = call("GET", "/v1/apps?filter[bundleId]=com.dunestudio.uaenumbers")["data"][0]["id"]
print("APP", aid)

# 1. version
vers = call("GET", f"/v1/apps/{aid}/appStoreVersions?limit=10")["data"]
v = next((x for x in vers if x["attributes"]["versionString"] == VERSION), None)
if not v:
    v = call("POST", "/v1/appStoreVersions", {"data": {"type": "appStoreVersions",
        "attributes": {"platform": "IOS", "versionString": VERSION, "releaseType": "AFTER_APPROVAL"},
        "relationships": {"app": {"data": {"type": "apps", "id": aid}}}}})["data"]
    print("CREATED VERSION", VERSION)
vid = v["id"]; print("VERSION", VERSION, v["attributes"].get("appStoreState"))
if v["attributes"].get("appStoreState") not in (None, "PREPARE_FOR_SUBMISSION", "DEVELOPER_REJECTED", "REJECTED", "METADATA_REJECTED"):
    print("Version is already past preparation; nothing to do."); raise SystemExit

# 2. name (needs the draft app info that comes with the new version)
short = lambda loc: "ar" if loc.startswith("ar") else "en"
info = next(x for x in call("GET", f"/v1/apps/{aid}/appInfos")["data"]
            if (x["attributes"].get("state") or x["attributes"].get("appStoreState")) not in ("READY_FOR_DISTRIBUTION", "READY_FOR_SALE"))
for loc in call("GET", f"/v1/appInfos/{info['id']}/appInfoLocalizations")["data"]:
    n = NAMES[short(loc["attributes"]["locale"])]
    if loc["attributes"]["name"] != n:
        call("PATCH", f"/v1/appInfoLocalizations/{loc['id']}", {"data": {"type": "appInfoLocalizations", "id": loc["id"], "attributes": {"name": n}}})
    print("NAME", loc["attributes"]["locale"], "=", n)

# 3. description, What's New, screenshots
def upload(set_id, path):
    d = open(path, "rb").read()
    r = call("POST", "/v1/appScreenshots", {"data": {"type": "appScreenshots", "attributes": {"fileName": os.path.basename(path), "fileSize": len(d)},
        "relationships": {"appScreenshotSet": {"data": {"type": "appScreenshotSets", "id": set_id}}}}})["data"]
    for op in r["attributes"]["uploadOperations"]:
        urllib.request.urlopen(urllib.request.Request(op["url"], method=op["method"], data=d[op["offset"]:op["offset"] + op["length"]],
                                                      headers={h["name"]: h["value"] for h in op["requestHeaders"]})).read()
    call("PATCH", f"/v1/appScreenshots/{r['id']}", {"data": {"type": "appScreenshots", "id": r["id"],
        "attributes": {"uploaded": True, "sourceFileChecksum": hashlib.md5(d).hexdigest()}}})
    return r["id"]

root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "store-screenshots")
for loc in call("GET", f"/v1/appStoreVersions/{vid}/appStoreVersionLocalizations")["data"]:
    lang, at = short(loc["attributes"]["locale"]), loc["attributes"]
    desc = at["description"]
    for old, new in EDITS[lang]:
        if new in desc: continue
        if old not in desc: raise SystemExit(f"Description ({lang}) no longer has: {old}")
        desc = desc.replace(old, new)
    if "05X" in desc: raise SystemExit("05X is still in the description")
    call("PATCH", f"/v1/appStoreVersionLocalizations/{loc['id']}", {"data": {"type": "appStoreVersionLocalizations", "id": loc["id"],
        "attributes": {"description": desc, "whatsNew": NOTES[lang]}}})
    print("TEXTS", at["locale"], "saved")
    sets = {x["attributes"]["screenshotDisplayType"]: x["id"] for x in call("GET", f"/v1/appStoreVersionLocalizations/{loc['id']}/appScreenshotSets")["data"]}
    for kind, folder in SHOTS.items():
        files = sorted(glob.glob(f"{root}/{folder}/{lang}-*.png"))
        if len(files) != 6: raise SystemExit(f"Expected 6 pictures in {folder}/{lang}, found {len(files)}")
        if kind not in sets:
            sets[kind] = call("POST", "/v1/appScreenshotSets", {"data": {"type": "appScreenshotSets", "attributes": {"screenshotDisplayType": kind},
                "relationships": {"appStoreVersionLocalization": {"data": {"type": "appStoreVersionLocalizations", "id": loc["id"]}}}}})["data"]["id"]
        old = call("GET", f"/v1/appScreenshotSets/{sets[kind]}/appScreenshots")["data"]
        if [x["attributes"].get("sourceFileChecksum") for x in old] == [hashlib.md5(open(f, "rb").read()).hexdigest() for f in files]:
            print("SHOTS", lang, kind, "already up to date"); continue
        for x in old: call("DELETE", f"/v1/appScreenshots/{x['id']}")
        ids = [upload(sets[kind], f) for f in files]
        call("PATCH", f"/v1/appScreenshotSets/{sets[kind]}/relationships/appScreenshots", {"data": [{"type": "appScreenshots", "id": i} for i in ids]})
        for _ in range(20):
            st = [x["attributes"]["assetDeliveryState"]["state"] for x in call("GET", f"/v1/appScreenshotSets/{sets[kind]}/appScreenshots")["data"]]
            if all(x in ("COMPLETE", "FAILED") for x in st): break
            time.sleep(5)
        print("SHOTS", lang, kind, st)
        if "FAILED" in st: raise SystemExit("A picture was refused")

# review notes (their text is private, so it is never printed)
rd = call("GET", f"/v1/appStoreVersions/{vid}/appStoreReviewDetail")["data"]
rn = rd["attributes"].get("notes") or ""
for old, new in REVIEW:
    if new in rn: continue
    if old not in rn: raise SystemExit(f"Review notes no longer have: {old[:40]}")
    rn = rn.replace(old, new)
call("PATCH", f"/v1/appStoreReviewDetails/{rd['id']}", {"data": {"type": "appStoreReviewDetails", "id": rd["id"], "attributes": {"notes": rn}}})
print("REVIEW NOTES saved", len(rn))

if not SUBMIT:
    print("DRAFT READY, nothing submitted"); raise SystemExit
if not BUILD: raise SystemExit("Set BUILD before submitting")

# 4. build (wait for processing)
for i in range(60):
    bs = call("GET", f"/v1/builds?filter[app]={aid}&filter[version]={BUILD}&limit=5")["data"]
    st = bs[0]["attributes"]["processingState"] if bs else "NOT_UPLOADED"
    print("BUILD", BUILD, st)
    if st == "VALID": break
    if st in ("FAILED", "INVALID"): raise SystemExit("Build failed processing")
    time.sleep(30)
else:
    raise SystemExit("Build not ready in time")
bid = bs[0]["id"]
call("PATCH", f"/v1/appStoreVersions/{vid}/relationships/build", {"data": {"type": "builds", "id": bid}})
print("BUILD ATTACHED", BUILD)

# 5. submit for review
subs = call("GET", f"/v1/reviewSubmissions?filter[app]={aid}&filter[platform]=IOS&limit=10")["data"]
s = next((x for x in subs if x["attributes"]["state"] == "READY_FOR_REVIEW"), None)
if not s:
    s = call("POST", "/v1/reviewSubmissions", {"data": {"type": "reviewSubmissions", "attributes": {"platform": "IOS"},
        "relationships": {"app": {"data": {"type": "apps", "id": aid}}}}})["data"]
sid = s["id"]
items = call("GET", f"/v1/reviewSubmissions/{sid}/items")["data"]
if not items:
    call("POST", "/v1/reviewSubmissionItems", {"data": {"type": "reviewSubmissionItems", "relationships": {
        "reviewSubmission": {"data": {"type": "reviewSubmissions", "id": sid}},
        "appStoreVersion": {"data": {"type": "appStoreVersions", "id": vid}}}}})
r = call("PATCH", f"/v1/reviewSubmissions/{sid}", {"data": {"type": "reviewSubmissions", "id": sid, "attributes": {"submitted": True}}})
print("SUBMITTED", r["data"]["attributes"].get("state"))
