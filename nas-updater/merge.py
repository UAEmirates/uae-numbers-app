"""Same rules as numbers/build/merge2.py, working on the rows list in memory.

upd: list of dicts {seller, number, price (int or None), status, carrier, posted_iso, score, why}
carrier comes from the post (logo or caption): 'e&', 'du' or 'unknown'.
Newest post wins for price/status, rows whose newest post is before `cutoff` are dropped,
cross-listings are retagged, inrange is recomputed from the budget.
A row that turns Sold gets sold_at (UTC time of this run): the app shows it with a red Sold tag for one day.
"""
import datetime
from collections import defaultdict


def _mon(iso):
    d = datetime.date.fromisoformat(iso)
    return d.strftime('%b ') + str(d.day)


def carrier(u, old=None):
    """The carrier read from the post. When the post does not show it, keep what the row already had, else guess
    from the prefix (only a guess: numbers move between carriers). The seller is never used."""
    c = u.get('carrier')
    if c in ('e&', 'du'):
        return c
    if old:
        return old
    return 'e&' if u['number'][:3] in ('050', '054', '056') else 'du'


def close(a, b, most=2):
    """True when two full numbers (no hidden X) have the same prefix and differ in 1..most digits."""
    if 'X' in a + b or a[:3] != b[:3] or len(a) != len(b):
        return False
    return 0 < sum(1 for x, y in zip(a, b) if x != y) <= most


def near_twins(rows, sold):
    """A sold post names a number that is not an available row, but an available row of the same seller, at the
    same price, is one or two digits away: likely one of the two was misread. Returned for a manual check."""
    out = []
    for u in sold:
        for x in rows:
            if (x['seller'] == u['seller'] and x['status'] != 'Sold' and close(x['number'], u['number'])
                    and u['price'] and u['price'] == x['price']):
                out.append((u['seller'], x['number'], u['number'], x['price'] or u['price']))
    return out


def merge(rows, upd, cutoff, bmin, bmax):
    now = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    idx = {(x['seller'], x['number']): x for x in rows}
    known = {x['number'] for x in rows}
    added, changed = [], []
    for u in sorted(upd, key=lambda u: u['posted_iso']):
        s, n, p, st, iso = u['seller'], u['number'], u['price'] or None, u['status'], u['posted_iso']
        k = (s, n)
        if k in idx:
            x = idx[k]
            if iso < x['posted_iso']:
                continue
            newp = p if st != 'Sold' else (p or x['price'])
            if (x['price'], x['status']) != (newp, st):
                changed.append((s, n, x['price'], x['status'], newp, st))
            if newp and x['price'] and newp != x['price']:
                x['was'] = x['price']
            if st != 'Sold':
                x.pop('sold_at', None)
            elif x['status'] != 'Sold':
                x['sold_at'] = now
            x['price'] = newp
            x['status'] = st
            x['carrier'] = carrier(u, x.get('carrier'))
            if x['posted_iso'] != iso:
                first = x['posted'].split(' / ')[-1]
                x['posted'] = _mon(iso) + ('' if first == _mon(iso) else ' / ' + first)
                x['posted_iso'] = iso
        elif st == 'Sold':
            continue  # a "sold" post for a number we never listed: nothing to show
        else:
            x = dict(number=n, carrier=carrier(u), price=p, was=None, status=st, posted=_mon(iso),
                     score=int(u['score']), why=u['why'], hidden='X' in n, inrange=False, seller=s,
                     posted_iso=iso)
            x['_new'] = n not in known
            rows.append(x)
            idx[k] = x
            added.append(x)
    twins = near_twins(rows, [u for u in upd if u['status'] == 'Sold'])
    gone = [x for x in rows if x['posted_iso'] < cutoff]
    rows = [x for x in rows if x['posted_iso'] >= cutoff]
    by = defaultdict(list)
    for x in rows:
        by[x['number']].append(x)
    for x in rows:
        x['why'] = x['why'].split(' | Also listed by')[0]
        for o in by[x['number']]:
            if o is not x:
                x['why'] += ' | Also listed by %s at %s' % (
                    o['seller'], '{:,}'.format(o['price']) if o['price'] else 'ask price')
        x['inrange'] = bool(x['price'] and bmin <= x['price'] <= bmax)
    alert = []
    for x in added:
        if x.pop('_new', False) and x['status'] == 'Available' and x['score'] >= 9 and x['inrange']:
            alert.append(x)
    return rows, dict(added=added, changed=changed, removed=gone, alert=alert, twins=twins)
