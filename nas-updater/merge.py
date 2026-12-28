"""Same rules as numbers/build/merge2.py, working on the rows list in memory.

upd: list of dicts {seller, number, price (int or None), status, posted_iso, score, why}
Newest post wins for price/status, rows whose newest post is before `cutoff` are dropped,
cross-listings are retagged, inrange is recomputed from the budget.
"""
import datetime
from collections import defaultdict


def _mon(iso):
    d = datetime.date.fromisoformat(iso)
    return d.strftime('%b ') + str(d.day)


def carrier(seller, number):
    return 'e&' if seller == '@050numbers_' or number[:3] in ('050', '054', '056') else 'du'


def merge(rows, upd, cutoff, bmin, bmax):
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
            x['price'] = newp
            x['status'] = st
            if x['posted_iso'] != iso:
                first = x['posted'].split(' / ')[-1]
                x['posted'] = _mon(iso) + ('' if first == _mon(iso) else ' / ' + first)
                x['posted_iso'] = iso
        elif st == 'Sold':
            continue  # a "sold" post for a number we never listed: nothing to show
        else:
            x = dict(number=n, carrier=carrier(s, n), price=p, was=None, status=st, posted=_mon(iso),
                     score=int(u['score']), why=u['why'], hidden='X' in n, inrange=False, seller=s,
                     posted_iso=iso)
            x['_new'] = n not in known
            rows.append(x)
            idx[k] = x
            added.append(x)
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
    return rows, dict(added=added, changed=changed, removed=gone, alert=alert)
