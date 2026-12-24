"""Merge newly read plate posts into the rows of data/plates.json (format: see README.md). No network, easy to test.

A plate is one physical thing: (emirate, code, number) is one row, with one offer per seller.
- Newest post wins. A post without a price keeps the seller's last known price.
- A "sold" post by any seller marks the plate Sold. It opens again only when the same seller lists it on a later day,
  or another seller lists it more than REOPEN_DAYS later (sellers share stock, and some never mark sold plates).
- Offers whose last post is before the cutoff are dropped; a plate without offers is removed.
"""
import copy
import datetime as dt

REOPEN_DAYS = 7
CODES = {
    'AUH': '1 2 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 50',
    'DXB': 'A B C D E F G H I J K L M N O P Q R S T U V W X Y Z AA BB CC DD EE FF GG HH II MM NN',
    'SHJ': '1 2 3 4 5', 'AJM': 'A B C D E F H K', 'UMQ': 'A B C D E F G H I J K L M N X Z',
    'RAK': 'A B C D G I K M N P S U V X Y Z', 'FUJ': 'A B C D E F G H I J K L M N O P R S T U V X Y Z'}
CODES = {k: set(v.split()) for k, v in CODES.items()}


def _days(a, b):
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


def _offer(row, seller):
    return next((o for o in row['offers'] if o['seller'] == seller), None)


def _refresh(row):
    row['offers'].sort(key=lambda o: (o['price'] is None, o['price'] or 0, o['seller']))
    row['price'] = row['offers'][0]['price']
    row['posted_iso'] = max([o['posted_iso'] for o in row['offers']] + [row.get('sold_iso') or ''])
    row['status'] = 'Sold' if row.get('sold_iso') else 'Available' if row['price'] else 'Ask price'


def _find(rows, ev):
    """The row of this plate. Sellers sometimes hide the code: match those by the same seller's listing."""
    em, code, num, seller = ev['em'], ev['code'], ev['num'], ev['seller']
    exact = next((r for r in rows if (r['em'], r['code'], r['num']) == (em, code, num)), None)
    same = [r for r in rows if r['em'] == em and r['num'] == num and _offer(r, seller)]
    if code == '':
        coded = [r for r in same if r['code']]
        return coded[0] if len(coded) == 1 and not exact else exact
    if not exact:
        blank = [r for r in same if r['code'] == '']
        if len(blank) == 1 and len(blank[0]['offers']) == 1:
            blank[0]['code'] = code
            return blank[0]
    return exact


def merge(rows, events, cutoff):
    """events: {seller, em, code, num, price|None, sold, posted_iso, post}. Returns (rows, report)."""
    rows = copy.deepcopy(rows)
    key = lambda r: (r['em'], r['code'], r['num'])
    before = {key(r): (r['status'], r['price']) for r in rows}
    check = []
    for ev in sorted(events, key=lambda e: (e['posted_iso'], e['sold'])):  # same day: sold is applied last
        row, day, seller = _find(rows, ev), ev['posted_iso'], ev['seller']
        if ev['sold']:
            if row and not (_offer(row, seller) and _offer(row, seller)['posted_iso'] > day):
                row['sold_iso'] = max(row.get('sold_iso') or '', day)
                _refresh(row)
            continue  # a sold plate that was never listed: nothing to show
        if not row:
            row = dict(em=ev['em'], code=ev['code'], num=ev['num'], status='', price=None, posted_iso=day, offers=[])
            rows.append(row)
        o = _offer(row, seller)
        sold = row.get('sold_iso')
        if sold:
            gap = _days(sold, day)
            if gap > REOPEN_DAYS or (gap > 0 and o):
                del row['sold_iso']
            else:
                continue
        if not o:
            row['offers'].append(dict(seller=seller, price=ev['price'], posted_iso=day))
        elif day >= o['posted_iso']:
            old, new = o['price'], ev['price'] or o['price']
            if old and new and old != new:
                if max(old, new) >= 3 * min(old, new):
                    check.append(dict(ev, old=old))
                was = max(old, o.get('was') or 0)
                o.pop('was', None)
                if was > new:
                    o['was'] = was
            o.update(price=new, posted_iso=day)
        _refresh(row)
    kept, removed = [], []
    for r in rows:
        if r.get('sold_iso'):
            live = r['sold_iso'] >= cutoff
        else:
            r['offers'] = [o for o in r['offers'] if o['posted_iso'] >= cutoff] or r['offers'][:0]
            live = bool(r['offers'])
            if live:
                _refresh(r)
        (kept if live else removed).append(r)
    kept.sort(key=lambda r: (r['posted_iso'], r['em'], r['code'], r['num']), reverse=True)
    added = [r for r in kept if key(r) not in before]
    changed = [(r, *before[key(r)]) for r in kept if key(r) in before and before[key(r)] != (r['status'], r['price'])]
    return kept, dict(added=added, changed=changed, removed=removed, check=check)
