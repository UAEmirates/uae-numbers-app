import unittest

from plates_merge import merge

CUT = '2026-10-25'


def ev(day, seller='@a', price=1000, sold=False, code='W', num='123', em='DXB'):
    return dict(seller=seller, em=em, code=code, num=num, price=price, sold=sold, posted_iso=day, post='x')


class MergeTest(unittest.TestCase):
    def one(self, *events, rows=()):
        out, rep = merge(list(rows), list(events), CUT)
        self.assertEqual(len(out), 1)
        return out[0]

    def test_cheapest_offer_first(self):
        r = self.one(ev('2026-12-01', price=900), ev('2026-12-02', '@b', 800))
        self.assertEqual((r['price'], r['offers'][0]['seller'], r['posted_iso']), (800, '@b', '2026-12-02'))

    def test_price_drop_and_missing_price(self):
        r = self.one(ev('2026-12-01', price=900), ev('2026-12-02', price=700), ev('2026-12-03', price=None))
        self.assertEqual((r['price'], r['offers'][0]['was'], r['status']), (700, 900, 'Available'))

    def test_older_post_does_not_win(self):
        first = self.one(ev('2026-12-05', price=900))
        self.assertEqual(self.one(ev('2026-12-01', price=500), rows=[first])['price'], 900)

    def test_sold_same_day_and_by_other_seller(self):
        self.assertEqual(self.one(ev('2026-12-01', sold=True), ev('2026-12-01'))['status'], 'Sold')
        r = self.one(ev('2026-12-01'), ev('2026-12-02', '@b', sold=True), ev('2026-12-05', '@c'))
        self.assertEqual(r['status'], 'Sold')

    def test_reopen(self):
        self.assertEqual(self.one(ev('2026-12-01'), ev('2026-12-02', sold=True), ev('2026-12-03'))['status'], 'Available')
        self.assertEqual(self.one(ev('2026-12-01'), ev('2026-12-02', sold=True), ev('2026-12-12', '@b'))['status'], 'Available')

    def test_unknown_sold_is_skipped_and_old_removed(self):
        self.assertEqual(merge([], [ev('2026-12-01', sold=True)], CUT)[0], [])
        rows, rep = merge(merge([], [ev('2026-10-24')], '2026-10-01')[0], [], CUT)
        self.assertEqual((rows, len(rep['removed'])), ([], 1))

    def test_hidden_code(self):
        self.assertEqual(self.one(ev('2026-12-01'), ev('2026-12-02', code=''))['code'], 'W')
        self.assertEqual(self.one(ev('2026-12-01', code=''), ev('2026-12-02'))['code'], 'W')
        self.assertEqual(len(merge([], [ev('2026-12-01'), ev('2026-12-02', '@b', code='')], CUT)[0]), 2)

    def test_big_jump_is_reported(self):
        rep = merge([], [ev('2026-12-01', price=9000), ev('2026-12-02', price=900)], CUT)[1]
        self.assertEqual(rep['check'][0]['old'], 9000)


if __name__ == '__main__':
    unittest.main()
