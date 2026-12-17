"""Creates App Store version VERSION, sets What's New, attaches TestFlight build BUILD and submits it for review.
Runs only from the [asc-release] workflow; each step is skipped if already done."""
import os, re, time, json, urllib.request, jwt

VERSION = "1.3"
BUILD = "29"
NOTES = {"ar": "تحسينات وإصلاحات لبعض المميزات في التطبيق.",
         "en": "Improvements and fixes to some app features."}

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

# 2. What's New
for loc in call("GET", f"/v1/appStoreVersions/{vid}/appStoreVersionLocalizations")["data"]:
    lang = loc["attributes"]["locale"]
    text = NOTES["ar"] if lang.startswith("ar") else NOTES["en"]
    call("PATCH", f"/v1/appStoreVersionLocalizations/{loc['id']}", {"data": {"type": "appStoreVersionLocalizations", "id": loc["id"], "attributes": {"whatsNew": text}}})
    print("WHATS NEW", lang, "=", text)

# 3. build (wait for processing)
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

# 4. submit for review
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
