"""Daily numbers update, made to run in Docker on a Synology NAS.

Every day at RUN_TIMES (Abu Dhabi time, default 12:00 and 18:00) it:
 1. opens Instagram in a hidden Chromium with a secondary account,
 2. reads the newest posts of each seller,
 3. asks Claude to read the numbers / prices / SOLD marks from each new post,
 4. merges them into data/numbers.json of the app repo (newest post wins, older than WINDOW_DAYS dropped),
 5. pushes the file to GitHub (the app reads it from there),
 6. sends a Telegram message: alerts for new 9+ numbers in budget, a short summary, or the error.
"""
import base64
import datetime as dt
import json
import os
import random
import re
import sys
import time
import traceback
from zoneinfo import ZoneInfo

import anthropic
import requests
from playwright.sync_api import Error as PlaywrightError, sync_playwright

from merge import merge

E = os.environ.get
DATA = '/data'
TZ = ZoneInfo('Asia/Dubai')
STATE = os.path.join(DATA, 'state.json')
RUN_NOW = os.path.join(DATA, 'run-now')  # put a file with this name in data/ to start an update right away
POST_LOG = os.path.join(DATA, 'archive', 'posts.jsonl')
PROFILE = os.path.join(DATA, 'browser-profile')
SELLERS = [s.strip() for s in E('SELLERS', '@050instarqam3,@050.dubai,@050numbers_,@vipnumbers05x,'
           '@vip_numbers_055_050,@buydubai,@05050x').split(',') if s.strip()]
REPO = E('GITHUB_REPO', 'UAEmirates/uae-numbers-app')
BRANCH = E('GITHUB_BRANCH', 'main')
DATA_PATH = E('DATA_PATH', 'data/numbers.json')
MODEL = E('CLAUDE_MODEL', 'claude-opus-5-5')
DRY = E('DRY_RUN', '0') == '1'
MAX_IMAGES = int(E('MAX_IMAGES_PER_POST', '6'))
FIRST_RUN_DAYS = int(E('FIRST_RUN_DAYS', '3'))
WINDOW_DAYS = int(E('WINDOW_DAYS', '60'))      # keep numbers posted in the last N days
BACKFILL_STEP = int(E('BACKFILL_STEP_DAYS', '10'))  # how many older days to add per run when the window grows


def log(*a):
    print(dt.datetime.now(TZ).strftime('%Y-%m-%d %H:%M:%S'), *a, flush=True)


# ---------------------------------------------------------------- Telegram
def tg(text, html=False):
    tok, chat = E('TELEGRAM_BOT_TOKEN'), E('TELEGRAM_CHAT_ID')
    if not tok or not chat:
        log('telegram not set:', text)
        return
    for wait in (5, 30, 0):  # an alert must not get lost to a short network problem
        try:
            r = requests.post(f'https://api.telegram.org/bot{tok}/sendMessage',
                              data={'chat_id': chat, 'text': text[:4000], 'disable_web_page_preview': 'true',
                                    **({'parse_mode': 'HTML'} if html else {})},
                              timeout=30)
            if r.ok:
                return
            log('telegram refused the message:', r.status_code, r.text[:200])
        except Exception as e:  # never fail the run because of an alert
            log('telegram error', type(e).__name__)
        time.sleep(wait)


# ---------------------------------------------------------------- GitHub
def gh(method, path, **kw):
    h = {'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28'}
    if E('GITHUB_TOKEN'):
        h['Authorization'] = 'Bearer ' + E('GITHUB_TOKEN')
    r = requests.request(method, 'https://api.github.com' + path, headers=h, timeout=60, **kw)
    if r.status_code >= 300:
        raise RuntimeError(f'GitHub {method} {path}: {r.status_code} {r.text[:300]}')
    return r.json()


def load_numbers():
    j = gh('GET', f'/repos/{REPO}/contents/{DATA_PATH}', params={'ref': BRANCH})
    return json.loads(base64.b64decode(j['content'])), j['sha']


def save_numbers(doc, sha, msg):
    body = json.dumps(doc, ensure_ascii=False).encode()
    gh('PUT', f'/repos/{REPO}/contents/{DATA_PATH}', json={
        'message': msg, 'branch': BRANCH, 'sha': sha, 'content': base64.b64encode(body).decode(),
        'committer': {'name': 'UAEmirates', 'email': '250325677+UAEmirates@users.noreply.github.com'}})


# ---------------------------------------------------------------- Instagram
def shortcode_ts(code):
    """Post time from the shortcode (same trick as the README): id >> 23 = ms since 2011-08-24."""
    a = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_'
    n = 0
    for ch in code[:11]:
        n = n * 64 + a.index(ch)
    return ((n >> 23) + 1314220021721) / 1000


def pause(a=2.5, b=6.0):
    time.sleep(random.uniform(a, b))


def logged_in(ctx):
    return any(c['name'] == 'sessionid' and c['value'] for c in ctx.cookies('https://www.instagram.com'))


def page_info(page):
    try:
        url = page.url.split('?')[0]
        text = ' '.join(page.inner_text('body').split())[:400]
        return f'{url} | {text}'
    except Exception as e:
        return f'(page not readable: {e})'


CODE_INPUT = ('input[autocomplete="one-time-code"], input[name*="code" i], input[aria-label*="code" i], '
              'input[inputmode="numeric"], input[name="verificationCode"], input[name="security_code"]')


def tg_wait_code(minutes=15):
    """Ask on Telegram for the Instagram security code and wait for a reply with 6-8 digits."""
    tok, chat = E('TELEGRAM_BOT_TOKEN'), E('TELEGRAM_CHAT_ID')
    if not tok or not chat:
        return None
    api = f'https://api.telegram.org/bot{tok}/'
    try:
        old = requests.get(api + 'getUpdates', params={'timeout': 0}, timeout=30).json().get('result', [])
        offset = old[-1]['update_id'] + 1 if old else None
    except Exception:
        offset = None
    tg('🔐 Instagram sent a security code to the second account (check its email or SMS). '
       'Reply here with the code only, within 15 minutes.')
    end = time.time() + minutes * 60
    while time.time() < end:
        try:
            r = requests.get(api + 'getUpdates', params={'timeout': 30, 'offset': offset}, timeout=40).json()
        except Exception:
            time.sleep(5)
            continue
        for u in r.get('result', []):
            offset = u['update_id'] + 1
            m = u.get('message') or {}
            if str((m.get('chat') or {}).get('id')) == str(chat):
                code = re.sub(r'\D', '', m.get('text') or '')
                if 6 <= len(code) <= 8:
                    return code
    return None


def security_code(ctx, page):
    """Instagram often asks a new device for a code sent by email/SMS. Ask for it on Telegram."""
    log('no session yet, page:', page_info(page))
    box = page.locator(CODE_INPUT).first
    for _ in range(3):
        try:
            box.wait_for(state='visible', timeout=15000)
            break
        except Exception:
            clicked = False
            for name in ('Send security code', 'Send code', 'Continue', 'Next', 'Get code'):
                b = page.get_by_role('button', name=re.compile(name, re.I))
                if b.count():
                    b.first.click()
                    clicked = True
                    log('clicked', name)
                    pause(3, 5)
                    break
            if not clicked:
                break
    if not box.is_visible():
        return
    code = tg_wait_code()
    if not code:
        raise RuntimeError('No Instagram security code received on Telegram')
    box.fill(code)
    pause(0.5, 1.5)
    box.press('Enter')
    for _ in range(40):
        time.sleep(1)
        if logged_in(ctx):
            tg('✅ Instagram login done, the update continues.')
            return
    for name in ('Confirm', 'Submit', 'Continue', 'Next'):
        b = page.get_by_role('button', name=re.compile('^' + name, re.I))
        if b.count():
            b.first.click()
            break
    for _ in range(30):
        time.sleep(1)
        if logged_in(ctx):
            tg('✅ Instagram login done, the update continues.')
            return


class LoginEnded(RuntimeError):
    """The second Instagram account is signed out or blocked. str() is the reason, in plain words."""


BLOCKED = {  # part of the address -> what it means
    '/accounts/login': 'Instagram asks to log in again (the session expired or was ended)',
    '/challenge': 'Instagram asks to confirm the account (security check)',
    '/checkpoint': 'Instagram asks to confirm the account (security check)',
    '/auth_platform': 'Instagram asks for a security code or a robot check',
    '/two_factor': 'Instagram asks for a two-step login code',
    '/accounts/suspended': 'the account is suspended',
    '/accounts/disabled': 'the account is disabled'}
LOGIN_FORM = ('input[type="password"], a[href*="/accounts/login"], a[href*="/accounts/emailsignup"], '
              'form[action*="/accounts/login"]')


def check_login(page):
    """Raise LoginEnded unless the open Instagram page is shown to a signed-in account. The cookie alone proves
    nothing: it stays after Instagram ends the session."""
    for part, reason in BLOCKED.items():
        if part in page.url:
            raise LoginEnded(reason)
    if page.locator(LOGIN_FORM).count() or page.get_by_role(
            'button', name=re.compile(r'^(log in|log into|sign up|continue as)', re.I)).count():
        raise LoginEnded(BLOCKED['/accounts/login'])
    if not logged_in(page.context):
        raise LoginEnded('Instagram removed the saved login')


def open_home(page):
    page.goto('https://www.instagram.com/?hl=en', wait_until='domcontentloaded')
    pause(5, 8)
    check_login(page)


def sign_in(ctx, page):
    """Open Instagram signed in, or raise LoginEnded. IG_SESSIONID is tried once when the saved login has ended."""
    try:
        return open_home(page)
    except LoginEnded as e:
        log('saved login does not work:', e)
    try:
        ctx.clear_cookies(name='sessionid')
        login(ctx, page)
        open_home(page)
    except LoginEnded:
        log('not signed in:', page_info(page))
        raise
    except Exception as e:
        log('not signed in:', page_info(page))
        raise LoginEnded(str(e)) from e


def login_alert(what, reason):
    tg(f'🔑 <b>Instagram login needed</b>\n\n'
       f'{esc(what)} stopped: the second account is signed out.\nReason: {esc(reason)}\n\n'
       f'1. Log in with the second account in an Incognito window (and finish any check it asks for).\n'
       f'2. Put the new sessionid in numbers-updater/settings.env (IG_SESSIONID).\n'
       f'3. Tell Claude in the project, so both updates are restarted.\n\n'
       f'Missed posts are read after that. This message repeats at every update until the login works.', html=True)


def login(ctx, page):
    if logged_in(ctx):
        return
    sid = E('IG_SESSIONID')
    if sid:
        ctx.add_cookies([{'name': 'sessionid', 'value': sid, 'domain': '.instagram.com', 'path': '/',
                          'secure': True, 'httpOnly': True}])
        return
    user, pw = E('IG_USERNAME'), E('IG_PASSWORD')
    if not user or not pw:
        raise RuntimeError('Instagram account is missing in settings.env (IG_USERNAME / IG_PASSWORD)')
    log('logging in to Instagram as', user)
    page.goto('https://www.instagram.com/accounts/login/?hl=en', wait_until='domcontentloaded')
    pause()
    for label in ('Allow all cookies', 'Decline optional cookies'):
        b = page.get_by_role('button', name=label)
        if b.count():
            b.first.click()
            pause(1, 2)
    try:
        pwd = page.locator('input[type="password"]').first
        pwd.wait_for(state='visible', timeout=60000)
        page.locator('input[name="username"], input[name="email"], input[autocomplete*="username"], '
                     'input[type="text"], input[type="email"], input[type="tel"]').first.fill(user)
        pause(0.5, 1.5)
        pwd.fill(pw)
        pause(0.5, 1.5)
        pwd.press('Enter')
    except Exception:
        page.screenshot(path=os.path.join(DATA, 'login-problem.png'))
        raise RuntimeError('Instagram login page did not show the expected fields. Screenshot: data/login-problem.png')
    for _ in range(30):
        time.sleep(1)
        if logged_in(ctx):
            break
    if not logged_in(ctx):
        security_code(ctx, page)
    if not logged_in(ctx):
        page.screenshot(path=os.path.join(DATA, 'login-problem.png'))
        log('login page now:', page_info(page))
        raise RuntimeError('Instagram login did not finish (wrong password or a security check). '
                           'Page: ' + page_info(page)[:300])
    pause()
    for label in ('Not now', 'Not Now'):
        b = page.get_by_role('button', name=label)
        if b.count():
            b.first.click()
            break
    log('login ok')


GRID_JS = """() => [...document.querySelectorAll('a[href*="/p/"], a[href*="/reel/"]')].map(a => {
  const img = a.querySelector('img');
  return {href: a.getAttribute('href'), src: img ? img.src : '', alt: img ? img.alt : ''};
})"""


def best(iv):
    c = (iv or {}).get('candidates') or []
    return max(c, key=lambda x: x.get('width', 0))['url'] if c else None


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
    full caption. The page grid, which has only covers, is used when that data is missing."""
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
        pause(6, 9)
        check_login(page)
        texts += page.evaluate("() => [...document.querySelectorAll('script[type=\"application/json\"]')].map(s => s.textContent)")
        collect()
        idle = 0
        for _ in range(20):
            last = list(nodes.values())[-24:]  # the grid is not strictly in date order, so look well past the limit
            if idle >= 3 or (len(last) == 24 and all(ts_of(x) < since for x in last)):
                break
            page.mouse.wheel(0, 3000)
            pause(2.5, 4.5)
            idle = 0 if collect() else idle + 1
    finally:
        page.remove_listener('response', on_response)
    if not nodes:
        log(seller, 'no post data on the page, using the page grid instead:', page_info(page))
        return read_grid(page, since)
    log(seller, len(nodes), 'posts seen, oldest', dt.datetime.fromtimestamp(min(map(ts_of, nodes.values())), TZ).date())
    posts = []
    for x in nodes.values():
        if ts_of(x) >= since:
            imgs = [best(m.get('image_versions2')) for m in x.get('carousel_media') or []] or [best(x.get('image_versions2'))]
            posts.append(dict(code=x['code'], ts=ts_of(x), caption=(x.get('caption') or {}).get('text') or '',
                              images=[i for i in imgs if i][:MAX_IMAGES]))
    return posts


def ts_of(node):
    return node.get('taken_at') or shortcode_ts(node['code'])


def read_grid(page, since):
    seen, posts = set(), []
    for _ in range(8):
        for g in page.evaluate(GRID_JS):
            m = re.search(r'/(?:p|reel)/([A-Za-z0-9_-]+)', g['href'])
            if not m or m.group(1) in seen:
                continue
            seen.add(m.group(1))
            ts = shortcode_ts(m.group(1))
            if ts >= since and g['src']:
                posts.append(dict(code=m.group(1), ts=ts, caption=g['alt'], images=[g['src']]))
        page.mouse.wheel(0, 2500)
        pause(2, 4)
    return posts


# ---------------------------------------------------------------- Claude
SCHEMA = {
    'type': 'object',
    'properties': {'numbers': {'type': 'array', 'items': {
        'type': 'object',
        'properties': {
            'number': {'type': 'string'},
            'price': {'type': 'integer'},
            'status': {'type': 'string', 'enum': ['Available', 'Sold', 'Ask price']},
            'carrier': {'type': 'string', 'enum': ['e&', 'du', 'unknown']},
            'score': {'type': 'integer'},
            'why': {'type': 'string'}},
        'required': ['number', 'price', 'status', 'carrier', 'score', 'why'],
        'additionalProperties': False}}},
    'required': ['numbers'],
    'additionalProperties': False}

SYSTEM = """You read Instagram posts from UAE mobile number resellers and list every mobile number offered.
Rules:
- Only UAE mobile numbers: 10 digits starting 05 (050, 052, 054, 055, 056, 058). Skip car plates, landlines, the seller's own contact/WhatsApp number, and anything that is not offered for sale.
- Write each number as "05X XXXXXXX" (prefix, space, seven digits). Digits the seller hides become X.
- price: the asking price in AED as a whole number (20K = 20000). 0 when no price is shown.
- status: "Sold" when marked sold, booked, reserved or taken; "Ask price" when there is no price; otherwise "Available".
- carrier: "e&" when the image shows the Etisalat / e& logo or the post says Etisalat (اتصالات) for this number, "du" when it shows the du logo or says du (دو). Numbers can move between carriers, so never decide from the prefix (050, 052...) or from the seller. When the post does not show it, "unknown".
- score 1-10 for how memorable the number is for an Instagram seller: repeats, few distinct digits and a sayable rhythm score high; hidden X digits lower the score. 10 is rare (e.g. 055 5555555). Use the examples below to stay consistent.
- why: a few English words on what makes it memorable (e.g. "Triple 6 run, 6-7-8 ending").
- When the post lists no numbers, return an empty list. Never guess digits you cannot read: read every digit of every number twice, and use X for a digit you are not sure of."""


def examples(rows):
    pick, used = {}, set()
    for x in sorted(rows, key=lambda x: (-x['score'], x['number'])):
        if not x['hidden'] and x['number'] not in used and len(pick.get(x['score'], [])) < 2:
            used.add(x['number'])
            pick.setdefault(x['score'], []).append(x)
    return '\n'.join(f"{x['number']} -> score {x['score']}: {x['why'].split(' | ')[0]}"
                     for s in sorted(pick, reverse=True) for x in pick[s])


class ImageNotLoaded(RuntimeError):
    """An image still fails after the retries. The post stays unread, so the next run tries it again."""


def load_image(ctx, url, waits=(3, 10, 0)):
    """(content type, bytes) of a post image, or None when Instagram says it does not exist. Dropped connections,
    timeouts and temporary server errors are tried again after a short wait."""
    for n, wait in enumerate(waits, 1):
        try:
            r = ctx.request.get(url, timeout=60000)
            if r.ok:
                return r.headers.get('content-type') or 'image/jpeg', r.body()
            if r.status != 429 and r.status < 500:
                return None
            reason = f'status {r.status}'
        except PlaywrightError as e:
            reason = str(e).split('\n')[0]  # the other lines are the long image address
        log('   image not loaded, try', n, 'of', len(waits), '-', reason)
        time.sleep(wait)
    raise ImageNotLoaded(reason)


def read_post(client, ctx, post, seller, ex):
    content = []
    for url in post['images']:
        img = load_image(ctx, url)
        if not img:
            continue
        mt = img[0].split(';')[0]
        if mt not in ('image/jpeg', 'image/png', 'image/webp', 'image/gif'):
            mt = 'image/jpeg'
        content.append({'type': 'image', 'source': {'type': 'base64', 'media_type': mt,
                                                    'data': base64.standard_b64encode(img[1]).decode()}})
    if not content and not post['caption'].strip():
        return []
    when = dt.datetime.fromtimestamp(post['ts'], TZ).strftime('%Y-%m-%d')
    content.append({'type': 'text', 'text': f"Seller {seller}, posted {when}.\nCaption:\n{post['caption'][:3000]}\n\n"
                                            f"Score examples from the current list:\n{ex}"})
    return read_checked(client, content, seller, when, post['code'])


READ_EFFORT = E('READ_EFFORT', 'high')


def read_once(client, content, seller, when):
    """One reading of the post by Claude: {number: row}."""
    resp = client.beta.messages.create(
        model=MODEL, max_tokens=16000, system=SYSTEM,
        betas=['server-side-fallback-2026-07-01'], fallbacks='default',
        output_config={'effort': READ_EFFORT, 'format': {'type': 'json_schema', 'schema': SCHEMA}},
        messages=[{'role': 'user', 'content': content}])
    if resp.stop_reason == 'refusal':
        return None
    text = next((b.text for b in resp.content if b.type == 'text'), '{"numbers": []}')
    out = {}
    for n in json.loads(text)['numbers']:
        d = re.sub(r'[^0-9X]', '', n['number'].upper())
        if not re.fullmatch(r'05[0-9][0-9X]{7}', d):
            continue
        out[d[:3] + ' ' + d[3:]] = dict(
            seller=seller, number=d[:3] + ' ' + d[3:], price=max(0, n['price']) or None,
            status=n['status'], carrier=n.get('carrier') or 'unknown', posted_iso=when,
            score=max(1, min(10, n['score'])), why=n['why'].strip()[:120] or 'Mixed digits')
    return out


DOUBTS = []  # numbers the readings did not agree on in this run, sent to Telegram for a manual check


def read_checked(client, content, seller, when, code):
    """Read the post twice and keep only the numbers both readings agree on. When they differ, a third reading
    decides: a number is kept when at least two of the three readings have it. The rest is not added and is sent
    to Telegram to check by hand. The carrier is kept only when the readings that have the number agree on it."""
    reads = []
    for _ in range(2):
        r = read_once(client, content, seller, when)
        if r is None:
            log('claude declined post', code)
            return []
        reads.append(r)
    if set(reads[0]) != set(reads[1]):
        r = read_once(client, content, seller, when)
        reads.append(r if r is not None else {})
    need = 2
    out, doubt = [], []
    for num in sorted(set().union(*reads)):
        have = [r[num] for r in reads if num in r]
        if len(have) < need:
            doubt.append(num)
            continue
        x = dict(have[0])
        cars = {h['carrier'] for h in have}
        x['carrier'] = cars.pop() if len(cars) == 1 else 'unknown'
        prices = [h['price'] for h in have]
        x['price'] = max(set(prices), key=prices.count)
        sts = [h['status'] for h in have]
        x['status'] = max(set(sts), key=sts.count)
        out.append(x)
    if doubt:
        log('   readings differ on', doubt, 'kept', [x['number'] for x in out])
        DOUBTS.append(dict(seller=seller, code=code, numbers=doubt, kept=[x['number'] for x in out]))
    return out


def log_post(post, seller, got):
    """Remember which post each number came from, for the private archive on the NAS (numbers-dashboard)."""
    try:
        os.makedirs(os.path.dirname(POST_LOG), exist_ok=True)
        with open(POST_LOG, 'a', encoding='utf-8') as f:
            f.write(json.dumps(dict(
                code=post['code'], seller=seller, posted=dt.datetime.fromtimestamp(post['ts'], TZ).date().isoformat(),
                numbers=[{k: g[k] for k in ('number', 'price', 'status', 'carrier', 'score', 'why')} for g in got],
                doubtful=next((d['numbers'] for d in DOUBTS if d['code'] == post['code']), [])),
                ensure_ascii=False) + '\n')
    except Exception as e:  # never fail the run because of the archive
        log('post log error', e)


# ---------------------------------------------------------------- run
def load_state():
    try:
        return json.load(open(STATE))
    except Exception:
        return {'seen': {}, 'last_ok': None}


def run():
    for k in ('ANTHROPIC_API_KEY', 'GITHUB_TOKEN', 'BUDGET_MIN', 'BUDGET_MAX'):
        if not E(k) and not (DRY and k == 'GITHUB_TOKEN'):
            raise RuntimeError(f'{k} is missing in settings.env')
    bmin, bmax = int(E('BUDGET_MIN')), int(E('BUDGET_MAX'))
    st = load_state()
    now = time.time()
    today = dt.datetime.now(TZ).date()
    cutoff = (today - dt.timedelta(days=WINDOW_DAYS)).isoformat()
    # How far back to look on Instagram this run. When the window grows (e.g. 1 -> 2 months) the older
    # posts are read a few days at a time (BACKFILL_STEP per run) so the account does not look like a bot.
    covered = min(WINDOW_DAYS, st.get('covered_days', 31) + BACKFILL_STEP)
    if covered >= WINDOW_DAYS and st.get('covered_days', 0) >= WINDOW_DAYS and st.get('last_ok'):
        back = max(3 * 86400, now - st['last_ok'] + 2 * 86400)  # normal day: only since the last run
        month_ago = max(now - back, now - (WINDOW_DAYS + 1) * 86400)
    else:
        month_ago = now - (covered + 1) * 86400
    log('reading posts from the last', round((now - month_ago) / 86400, 1), 'days; keeping', WINDOW_DAYS, 'days')
    first = not st['seen']
    read_from = now - FIRST_RUN_DAYS * 86400 if first else month_ago

    doc, sha = load_numbers()
    rows = doc['rows']
    ex = examples(rows)
    client = anthropic.Anthropic()
    upd, problems, new_posts, signed_out = [], [], 0, None
    DOUBTS.clear()

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            PROFILE, headless=True, locale='en-US', timezone_id='Asia/Dubai',
            viewport={'width': 1280, 'height': 900},
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
                       'Chrome/131.0.0.0 Safari/537.36')
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        sign_in(ctx, page)
        for seller in SELLERS:
            try:
                posts = read_seller(page, seller, month_ago)
            except LoginEnded as e:  # signed out in the middle of the run
                log(seller, 'signed out:', e)
                problems.append(f'Stopped at {seller}: signed out of Instagram')
                signed_out = str(e)
                break
            except Exception as e:
                problems.append(f'{seller}: {e}')
                log(seller, 'error', e)
                continue
            fresh = [q for q in posts if q['code'] not in st['seen']]
            log(seller, len(posts), 'posts in range,', len(fresh), 'not read yet')
            for q in sorted(fresh, key=lambda q: q['ts']):
                if q['ts'] >= read_from:
                    try:
                        got = read_post(client, ctx, q, seller, ex)
                    except anthropic.APIError as e:
                        problems.append(f'{seller} post {q["code"]}: Claude error {e}')
                        continue
                    except ImageNotLoaded as e:
                        problems.append(f'{seller} post {q["code"]} skipped, will be tried again: image not loaded ({e})')
                        log('  ', q['code'], 'skipped:', e)
                        continue
                    upd += got
                    if not DRY:
                        log_post(q, seller, got)
                    new_posts += 1
                    log('  ', q['code'], [(g['number'], g['price'], g['status']) for g in got])
                st['seen'][q['code']] = dt.datetime.fromtimestamp(q['ts'], TZ).date().isoformat()
            pause(5, 12)
        ctx.close()

    rows, rep = merge(rows, upd, cutoff, bmin, bmax)
    doc.update(rows=rows, updated=dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
    if DRY:
        log('DRY_RUN: not pushing')
        json.dump(doc, open(os.path.join(DATA, 'numbers-preview.json'), 'w'), ensure_ascii=False)
    else:
        save_numbers(doc, sha, f'Daily numbers update {today} (NAS)')
        log('pushed', len(rows), 'rows')
    # forget seen posts older than ~5 weeks
    old = (today - dt.timedelta(days=WINDOW_DAYS + 10)).isoformat()
    st['seen'] = {k: v for k, v in st['seen'].items() if v >= old}
    if not signed_out:  # otherwise the next run looks back to the last complete one
        st['last_ok'] = now
    st['covered_days'] = max(st.get('covered_days', 0), covered)
    json.dump(st, open(STATE, 'w'))

    for x in rep['alert']:
        tg(f"🔔 <b>New number worth a look!</b>\n\n"
           f"📱 Number: {ltr(x['number'])}\n"
           f"💵 Price: {x['price']:,} AED\n"
           f"⭐ Score: {x['score']}/10\n"
           f"🏪 Seller: {ltr(x['seller'])}\n"
           f"📝 {esc(x['why'])}\n\n"
           f"https://www.instagram.com/{x['seller'].lstrip('@')}/", html=True)
    avail = len({x['number'] for x in rows if x['inrange'] and x['status'] == 'Available'})
    msg = summary(today, new_posts, rep, avail, len(rows), problems)
    tg(msg, html=True)
    log(msg)
    if signed_out:
        login_alert('Numbers update', signed_out)


# ---------------------------------------------------------------- Telegram summary
def esc(t):
    return str(t).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def ltr(t):
    return esc(t)


def window_en():
    m = round(WINDOW_DAYS / 30)
    return ('1 month' if m == 1 else f'{m} months') if WINDOW_DAYS % 30 == 0 else f'{WINDOW_DAYS} days'


def price_en(p):
    return f'{p:,} AED' if p else 'Ask price'


def summary(today, new_posts, rep, avail, total, problems, limit=8):
    day = today.strftime('%A %-d %B')
    L = [f'✅ <b>Numbers update</b>{" (test, not pushed)" if DRY else ""}',
         f'📅 {day}',
         '',
         f'📥 New posts: <b>{new_posts}</b>',
         f'➕ New numbers: <b>{len(rep["added"])}</b>',
         f'✏️ Price or status changed: <b>{len(rep["changed"])}</b>',
         f'🗑️ Removed (older than {window_en()}): <b>{len(rep["removed"])}</b>',
         '',
         f'💰 Available in your budget: <b>{avail}</b>',
         f'📋 Total in list: <b>{total}</b>']
    if rep['added']:
        L += ['', '<b>➕ New numbers:</b>']
        for x in sorted(rep['added'], key=lambda x: -x['score'])[:limit]:
            L.append(f'• {esc(x["number"])}  |  {price_en(x["price"])}  |  ⭐ {x["score"]}')
        if len(rep['added']) > limit:
            L.append(f'… and {len(rep["added"]) - limit} more')
    if rep['changed']:
        L += ['', '<b>✏️ Changes:</b>']
        for s, n, p0, st0, p1, st1 in rep['changed'][:limit]:
            what = f'{st0} ➡️ {st1}' if st0 != st1 else f'{price_en(p0)} ➡️ {price_en(p1)}'
            L.append(f'• {esc(n)}  |  {what}')
        if len(rep['changed']) > limit:
            L.append(f'… and {len(rep["changed"]) - limit} more')
    if DOUBTS or rep.get('twins'):
        L += ['', '<b>🔎 Please check (possible misreading):</b>']
        for d in DOUBTS[:limit]:
            L.append(f'• {esc(d["seller"])}: readings differ on {esc(", ".join(d["numbers"]))}, not added'
                     f' (https://www.instagram.com/p/{d["code"]}/)')
        for s, avail, sold, p in rep.get('twins', [])[:limit]:
            L.append(f'• {esc(s)}: sold {esc(sold)} looks like available {esc(avail)} ({price_en(p)})')
    if problems:
        L += ['', '<b>⚠️ Notes:</b>'] + [f'• {esc(x)}' for x in problems[:5]]
    return '\n'.join(L)

def next_run(at):
    """at: 'HH:MM' or several separated by commas, e.g. '12:00,18:00'."""
    now = dt.datetime.now(TZ)
    best = None
    for one in at.split(','):
        h, m = map(int, one.strip().split(':'))
        t = now.replace(hour=h, minute=m, second=0, microsecond=0)
        t = t if t > now else t + dt.timedelta(days=1)
        best = t if best is None or t < best else best
    return best


def safe_run():
    try:
        run()
    except LoginEnded as e:
        log('login ended:', e)
        login_alert('Numbers update', e)
    except Exception as e:
        traceback.print_exc()
        tg(f'❌ <b>Numbers update failed</b>\n\nReason:\n{esc(e)}', html=True)


def take_run_now():
    if not os.path.exists(RUN_NOW):
        return False
    os.remove(RUN_NOW)
    log('run-now file found: running now')
    return True


def main():
    os.makedirs(DATA, exist_ok=True)
    if '--once' in sys.argv:
        return safe_run()
    at = E('RUN_TIMES', '12:00,18:00')  # (old RUN_AT in settings.env is no longer used)
    st = load_state()
    if not st.get('last_ok') or time.time() - st['last_ok'] > 20 * 3600:
        log('no successful run in the last 20 hours: running now')
        safe_run()
    while True:
        t = next_run(at)
        log('next run at', t.strftime('%Y-%m-%d %H:%M'), '(Abu Dhabi)')
        while dt.datetime.now(TZ) < t and not take_run_now():
            time.sleep(min(20, max(1, (t - dt.datetime.now(TZ)).total_seconds())))
        safe_run()


if __name__ == '__main__':
    main()
