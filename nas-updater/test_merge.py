"""python3 test_merge.py: sold_at is set once when a row turns Sold and cleared when it is for sale again."""
from merge import merge


def up(st, iso, n='051 1111111', price=12000):
    return dict(seller='@a', number=n, price=price, status=st, carrier='du', posted_iso=iso, score=8, why='x')


def go(rows, *upd):
    return merge(rows, list(upd), '2026-11-01', 1, 2)[0]


rows = go([], up('Available', '2027-01-01'))
assert 'sold_at' not in rows[0]
rows = go(rows, up('Sold', '2027-01-02', price=None))
assert rows[0]['sold_at'].endswith('Z') and rows[0]['price'] == 12000
rows[0]['sold_at'] = 'first'
rows = go(rows, up('Sold', '2027-01-03'))
assert rows[0]['sold_at'] == 'first', 'a second sold post does not restart the day'
rows = go(rows, up('Available', '2027-01-04'))
assert 'sold_at' not in rows[0] and rows[0]['status'] == 'Available'
old = [dict(rows[0], status='Sold')]
assert 'sold_at' not in go(old, up('Sold', '2027-01-05'))[0], 'rows sold before this change stay hidden'
assert go([], up('Sold', '2027-01-05')) == []
print('ok')
