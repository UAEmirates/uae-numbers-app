"""Car plates update for the UAE Numbers app. Runs in its own container next to numbers-updater on the NAS.

At PLATES_RUN_TIMES (Abu Dhabi time, default 15:00 and 21:00) it reads the new posts of the plate sellers, asks Claude to
read the private plates in the images, merges them into data/plates.json on GitHub and sends a Telegram summary.
Instagram, GitHub and Telegram code is shared with updater.py (mounted read-only from the numbers-updater folder).
It works on a copy of that updater's browser profile, so the phone numbers update is never touched.

Run by hand: put a file data/run-now next to this one. Empty = normal run. JSON options:
{"dry": true} publishes nothing and writes data/preview.json; {"days": 2} looks back N days;
{"reread": true} also reads posts that were read before.
"""
import base64
import datetime as dt
import json
import os
import re
import shutil
import time
import traceback

import anthropic
from playwright.sync_api import sync_playwright

import updater as u
from plates_merge import CODES, merge

SELLERS = {  # WhatsApp from their profiles; license = the account says it is licensed
    '@numra_plates': ('971507744336', True), '@arqaam.ad': ('971581333331', True),
    '@plates_ad': ('971507777594', True), '@almulla_plates': ('971543383383', True),
    '@t13': ('971505022250', False), '@dp_uae': ('971545774977', False)}
RUN_TIMES = u.E('PLATES_RUN_TIMES', '15:00,21:00')
PATH = 'data/plates.json'
NUMBERS_PROFILE = '/numbers-profile'
STATE, READS, PREVIEW, SEED, RUN_NOW = (os.path.join(u.DATA, f) for f in (
    'state.json', 'archive/posts.jsonl', 'preview.json', 'seed-plates.json', 'run-now'))
MAX_IMAGES = int(u.E('PLATES_MAX_IMAGES', '20'))  # price lists come as long carousels
EM = {'AUH': 'Abu Dhabi', 'DXB': 'Dubai', 'SHJ': 'Sharjah', 'AJM': 'Ajman', 'UMQ': 'Umm Al Quwain',
      'RAK': 'Ras Al Khaimah', 'FUJ': 'Fujairah'}

SCHEMA = {
    'type': 'object',
    'properties': {'plates': {'type': 'array', 'items': {
        'type': 'object',
        'properties': {
            'emirate': {'type': 'string', 'enum': list(EM) + ['unknown']},
            'kind': {'type': 'string', 'enum': ['private', 'classic', 'motorcycle', 'other']},
            'code': {'type': 'string'},
            'number': {'type': 'string'},
            'price': {'type': 'integer'},
            'sold': {'type': 'boolean'}},
        'required': ['emirate', 'kind', 'code', 'number', 'price', 'sold'],
        'additionalProperties': False}}},
    'required': ['plates'],
    'additionalProperties': False}

SYSTEM = """You read Instagram posts from UAE car plate sellers and list every car plate offered or marked sold.
Rules:
- Go through every image. A post can show one plate or a price list with many plates: list all of them, each once.
- emirate: from the name or logo on the plate, a heading, or the caption (AUH Abu Dhabi, DXB Dubai, SHJ Sharjah, AJM Ajman, UMQ Umm Al Quwain, RAK Ras Al Khaimah, FUJ Fujairah). "unknown" when nothing shows it.
- code: the small letter(s) or number beside the plate number. Codes that exist: """ + '; '.join(
    f'{k} {" ".join(sorted(v, key=lambda c: (len(c), c)))}' for k, v in CODES.items()) + """. Use "" when the seller hides or leaves out the code. Never move a digit between the code and the number.
- number: the plate number, 1 to 5 digits, exactly as shown. Digits the seller hides become X.
- price: the full asking price in AED as a whole number (20K = 20000, 1.2M = 1200000). When an old price is crossed out, use the new one. Use the cash price, never an instalment or deposit. 0 when no price is shown or it says to ask.
- sold: true when the plate is marked sold, booked, reserved or transferred to a buyer (sale receipts too).
- kind: "private" for normal car plates, "classic" for classic car plates, "motorcycle" for motorcycle plates, "other" for anything else.
- Skip mobile numbers, SIM cards, the seller's contact number, plates the seller wants to buy, and plates that only appear on a car as decoration.
- When the post has no plates, return an empty list. Never guess characters you cannot read."""


# ---------------------------------------------------------------- Instagram
FEED_KEY = 'xdt_api__v1__feed__user_timeline_graphql_connection'


def feed_edges(obj):
    """Every post inside a JSON answer of the profile page, wherever Instagram nests it."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == FEED_KEY and isinstance(v, dict):
                yield from (e['node'] for e in v.get('edges') or [] if (e or {}).get('node'))
            else:
                yield from feed_edges(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from feed_edges(v)


def read_seller(page, seller, since):
    """Posts newer than `since`, taken from the data the profile page loads for itself: all carousel images and the
    full caption. updater.read_seller is not used: its feed address answers 404 and its page grid has only covers."""
    nodes, texts = {}, []

    def on_response(r):
        if '/graphql' in r.url or '/api/v1/feed/' in r.url:
            try:
                texts.append(r.text())
            except Exception:
                pass  # body already gone

    def collect():
        n = len(nodes)
        while texts:
            t = texts.pop(0)
            if FEED_KEY in t:
                for line in t.splitlines():  # some answers are several JSON documents, one per line
                    try:
                        nodes.update((x['code'], x) for x in feed_edges(json.loads(line)) if x.get('code'))
                    except ValueError:
                        pass
        return len(nodes) - n

    page.on('response', on_response)
    try:
        page.goto(f'https://www.instagram.com/{seller.lstrip("@")}/?hl=en', wait_until='domcontentloaded')
        u.pause(6, 9)
        if '/accounts/login' in page.url or '/challenge' in page.url:
            raise RuntimeError('Instagram asked to log in again or showed a security check')
        texts += page.evaluate("() => [...document.querySelectorAll('script[type=\"application/json\"]')].map(s => s.textContent)")
        collect()
        idle = 0
        for _ in range(20):
            last = list(nodes.values())[-24:]  # the grid is not strictly in date order, so look well past the limit
            if idle >= 3 or (len(last) == 24 and all(ts_of(x) < since for x in last)):
                break
            page.mouse.wheel(0, 3000)
            u.pause(2.5, 4.5)
            idle = 0 if collect() else idle + 1
    finally:
        page.remove_listener('response', on_response)
    if not nodes:
        u.log(seller, 'no posts on the page:', u.page_info(page))
        raise RuntimeError('the profile page showed no posts')
    u.log(seller, len(nodes), 'posts seen, oldest', dt.datetime.fromtimestamp(min(map(ts_of, nodes.values())), u.TZ).date())
    posts = []
    for x in nodes.values():
        if ts_of(x) >= since:
            imgs = [u.best(m.get('image_versions2')) for m in x.get('carousel_media') or []] or [u.best(x.get('image_versions2'))]
            posts.append(dict(code=x['code'], ts=ts_of(x), caption=(x.get('caption') or {}).get('text') or '',
                              images=[i for i in imgs if i][:MAX_IMAGES]))
    return posts


def signed_in(page):
    """Instagram keeps the session cookie after it ended the session, so look at the page and not at the cookie."""
    page.goto('https://www.instagram.com/?hl=en', wait_until='domcontentloaded')
    u.pause(5, 8)
    return '/accounts/login' not in page.url and '/challenge' not in page.url \
        and not page.locator('input[type="password"]').count()


def sign_in(ctx, page):
    if signed_in(page):
        return
    sid = u.E('IG_SESSIONID')
    if sid:
        u.log('saved login has ended, trying IG_SESSIONID from settings.env')
        ctx.clear_cookies(name='sessionid')
        ctx.add_cookies([{'name': 'sessionid', 'value': sid, 'domain': '.instagram.com', 'path': '/',
                          'secure': True, 'httpOnly': True}])
        if signed_in(page):
            return
    u.log('not signed in:', u.page_info(page))
    raise RuntimeError('The Instagram login of the second account has ended. '
                       'Put a new IG_SESSIONID in numbers-updater/settings.env.')


def ts_of(node):
    return node.get('taken_at') or u.shortcode_ts(node['code'])


# ---------------------------------------------------------------- Claude
def download(ctx, post):
    out = []
    for url in post['images']:
        r = ctx.request.get(url, timeout=60000)
        if not r.ok:
            raise RuntimeError(f'image not loaded ({r.status})')  # the post is tried again next run
        mt = (r.headers.get('content-type') or 'image/jpeg').split(';')[0]
        out.append({'type': 'image', 'source': {
            'type': 'base64', 'data': base64.standard_b64encode(r.body()).decode(),
            'media_type': mt if mt in ('image/jpeg', 'image/png', 'image/webp', 'image/gif') else 'image/jpeg'}})
    return out


def ask(client, images, text):
    resp = client.beta.messages.create(
        model=u.MODEL, max_tokens=20000, system=SYSTEM,
        betas=['server-side-fallback-2026-07-01'], fallbacks='default',
        output_config={'effort': 'medium', 'format': {'type': 'json_schema', 'schema': SCHEMA}},
        messages=[{'role': 'user', 'content': images + [{'type': 'text', 'text': text}]}])
    if resp.stop_reason == 'max_tokens':  # a very long list: read it in two halves
        if len(images) < 2:
            raise RuntimeError('list too long to read')
        h = len(images) // 2
        return ask(client, images[:h], text) + ask(client, images[h:], text)
    if resp.stop_reason == 'refusal':
        raise RuntimeError('Claude declined the post')
    return json.loads(next(b.text for b in resp.content if b.type == 'text'))['plates']


def clean(found, seller, post):
    """Keep private plates that can really exist. Returns (events, rejected)."""
    day = dt.datetime.fromtimestamp(post['ts'], u.TZ).date().isoformat()
    events, bad = {}, []
    for p in found:
        code, num = p['code'].strip().upper(), re.sub(r'[\s,.-]', '', p['number']).upper()
        if p['kind'] != 'private' or 'X' in num:
            continue
        if p['emirate'] not in CODES or not re.fullmatch(r'[1-9]\d{0,4}', num) or (code and code not in CODES[p['emirate']]):
            bad.append(f"{p['emirate']} {code} {num}")
            continue
        ev = dict(seller=seller, em=p['emirate'], code=code, num=num, price=p['price'] if p['price'] > 0 else None,
                  sold=p['sold'], posted_iso=day, post=post['code'])
        old = events.get((ev['em'], code, num))
        if old:  # shown twice in one post, e.g. a cover and a list
            ev.update(price=ev['price'] or old['price'], sold=ev['sold'] or old['sold'])
        events[ev['em'], code, num] = ev
    return list(events.values()), bad


# ---------------------------------------------------------------- files
def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def save_json(path, obj):
    with open(path + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(path + '.tmp', path)


def load_reads():
    """What earlier runs read from each post, so a post is never paid for twice after a failed or test run."""
    out = {}
    if os.path.exists(READS):
        with open(READS, encoding='utf-8') as f:
            for line in f:
                r = json.loads(line)
                out[r['code']] = r['plates']
    return out


def add_read(post, seller, found):
    os.makedirs(os.path.dirname(READS), exist_ok=True)
    with open(READS, 'a', encoding='utf-8') as f:
        f.write(json.dumps(dict(code=post['code'], seller=seller, plates=found, posted=dt.datetime.fromtimestamp(
            post['ts'], u.TZ).date().isoformat()), ensure_ascii=False) + '\n')


def load_doc():
    try:
        j = u.gh('GET', f'/repos/{u.REPO}/contents/{PATH}', params={'ref': u.BRANCH})
    except RuntimeError as e:
        if ': 404 ' not in str(e):
            raise
        return load_json(SEED, {'rows': []}), None  # first run: start from the list collected by hand
    return json.loads(base64.b64decode(j['content'])), j['sha']


def to_text(doc):
    return json.dumps(doc, ensure_ascii=False, separators=(',', ':')).replace('},{"em"', '},\n{"em"') + '\n'


def save_doc(doc, sha, msg):
    u.gh('PUT', f'/repos/{u.REPO}/contents/{PATH}', json={
        'message': msg, 'branch': u.BRANCH, 'content': base64.b64encode(to_text(doc).encode()).decode(),
        'committer': {'name': 'UAEmirates', 'email': '250325677+UAEmirates@users.noreply.github.com'},
        **({'sha': sha} if sha else {})})


def copy_profile():
    if not os.path.isdir(NUMBERS_PROFILE):
        raise RuntimeError('browser profile of numbers-updater not found')
    to = '/tmp/profile'
    shutil.rmtree(to, ignore_errors=True)
    shutil.copytree(NUMBERS_PROFILE, to, symlinks=True, ignore=shutil.ignore_patterns(
        'Singleton*', 'Cache', 'Code Cache', 'GPUCache', '*ShaderCache', 'Crash*', 'Service Worker'))
    return to


# ---------------------------------------------------------------- run
def run(opt):
    dry = bool(opt.get('dry')) or u.DRY
    st = load_json(STATE, {'seen': {}, 'last_ok': {}})
    reads = load_reads()
    now = time.time()
    today = dt.datetime.now(u.TZ).date()
    cutoff = (today - dt.timedelta(days=u.WINDOW_DAYS)).isoformat()
    doc, sha = load_doc()
    client = anthropic.Anthropic()
    events, problems, bad, new_posts, ok = [], [], [], 0, []

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            copy_profile(), headless=True, locale='en-US', timezone_id='Asia/Dubai',
            viewport={'width': 1280, 'height': 900},
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
                       'Chrome/131.0.0.0 Safari/537.36')
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        sign_in(ctx, page)
        for seller in SELLERS:
            last = st['last_ok'].get(seller, now - 86400)
            since = now - opt['days'] * 86400 if opt.get('days') else max(
                min(now - 3 * 86400, last - 86400), now - u.WINDOW_DAYS * 86400)
            try:
                posts = read_seller(page, seller, since)
            except Exception as e:
                problems.append(f'{seller}: {e}')
                u.log(seller, 'error', e)
                if 'log in' in str(e) or 'security' in str(e):
                    break
                continue
            fresh = [q for q in posts if opt.get('reread') or q['code'] not in st['seen']]
            u.log(seller, len(posts), 'posts in range,', len(fresh), 'to read')
            for q in sorted(fresh, key=lambda q: q['ts']):
                try:
                    found = reads.get(q['code'])
                    if found is None:
                        when = dt.datetime.fromtimestamp(q['ts'], u.TZ).strftime('%Y-%m-%d')
                        images = download(ctx, q)
                        found = ask(client, images, f'Seller {seller}, posted {when}.\nCaption:\n{q["caption"][:3000]}') \
                            if images or q['caption'].strip() else []
                        add_read(q, seller, found)
                except Exception as e:  # not marked as read, so the next run tries it again
                    problems.append(f'{seller} post {q["code"]}: {str(e)[:200]}')
                    u.log('  ', q['code'], 'error', e)
                    continue
                got, wrong = clean(found, seller, q)
                events += got
                bad += [f'{w} ({q["code"]})' for w in wrong]
                new_posts += 1
                st['seen'][q['code']] = dt.datetime.fromtimestamp(q['ts'], u.TZ).date().isoformat()
                u.log('  ', q['code'], [(g['em'], g['code'], g['num'], g['price'], 'sold' if g['sold'] else '') for g in got],
                      'not accepted: ' + ', '.join(wrong) if wrong else '')
            ok.append(seller)
            u.pause(5, 12)
        ctx.close()

    if not ok:
        raise RuntimeError('no seller could be read. ' + '; '.join(problems)[:500])
    rows, rep = merge(doc['rows'], events, cutoff)
    doc = {'updated': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
           'sellers': {s: {'wa': w, 'license': l} for s, (w, l) in SELLERS.items()}, 'rows': rows}
    if dry:
        save_json(PREVIEW, dict(doc=doc, events=events, not_accepted=bad, problems=problems))
        u.log('dry run: nothing published')
    else:
        save_doc(doc, sha, f'Car plates update {today} (NAS)')
        u.log('pushed', len(rows), 'plates')
        old = (today - dt.timedelta(days=u.WINDOW_DAYS + 10)).isoformat()
        st['seen'] = {k: v for k, v in st['seen'].items() if v >= old}
        st['last_ok'].update({s: now for s in ok})
        save_json(STATE, st)
    msg = summary(today, new_posts, rep, rows, problems, bad, dry)
    u.tg(msg, html=True)
    u.log(msg)


def name(r):
    return u.esc(f"{EM[r['em']]} {r['code'] + ' ' if r['code'] else ''}{r['num']}")


def summary(today, new_posts, rep, rows, problems, bad, dry, limit=8):
    L = [f'✅ <b>Car plates update</b>{" (test, not published)" if dry else ""}',
         f'📅 {today.strftime("%A %-d %B")}', '',
         f'📥 New posts: <b>{new_posts}</b>',
         f'➕ New plates: <b>{len(rep["added"])}</b>',
         f'✏️ Price or status changed: <b>{len(rep["changed"])}</b>',
         f'🗑️ Removed (older than {u.window_en()}): <b>{len(rep["removed"])}</b>', '',
         f'🚗 For sale now: <b>{sum(r["status"] != "Sold" for r in rows)}</b>',
         f'📋 Total in list: <b>{len(rows)}</b>']

    def block(title, items):
        if items:
            L.extend(['', f'<b>{title}</b>'] + [f'• {x}' for x in items[:limit]])
            if len(items) > limit:
                L.append(f'… and {len(items) - limit} more')
    block('➕ New plates:', [f'{name(r)}  |  {u.price_en(r["price"])}' for r in rep['added']])
    block('✏️ Changes:', [f'{name(r)}  |  ' + (f'{s} ➡️ {r["status"]}' if s != r['status'] else
                                               f'{u.price_en(p)} ➡️ {u.price_en(r["price"])}') for r, s, p in rep['changed']])
    block('🔎 Big price jumps, worth a check:', [
        f'{name(e)}  |  {u.price_en(e["old"])} ➡️ {u.price_en(e["price"])}  https://www.instagram.com/p/{e["post"]}/'
        for e in rep['check']])
    block('🚫 Left out, not a valid plate:', [u.esc(b) for b in bad])
    block('⚠️ Notes:', [u.esc(x) for x in problems])
    return '\n'.join(L)


def safe_run(opt):
    try:
        run(opt)
    except Exception as e:
        traceback.print_exc()
        u.tg(f'❌ <b>Car plates update failed</b>\n\nReason:\n{u.esc(e)}', html=True)


def take_run_now():
    if not os.path.exists(RUN_NOW):
        return None
    try:
        with open(RUN_NOW, encoding='utf-8') as f:
            opt = json.loads(f.read().strip() or '{}')
    except Exception as e:
        u.log('run-now not understood:', e)
        opt = None
    os.remove(RUN_NOW)
    return opt


def main():
    while True:
        t = u.next_run(RUN_TIMES)
        u.log('next run at', t.strftime('%Y-%m-%d %H:%M'), '(Abu Dhabi)')
        opt = None
        while opt is None and dt.datetime.now(u.TZ) < t:
            time.sleep(min(20, max(1, (t - dt.datetime.now(u.TZ)).total_seconds())))
            opt = take_run_now()
        safe_run(opt or {})


if __name__ == '__main__':
    main()
