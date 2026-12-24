"""Run with: python3 -m unittest discover tests"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(ROOT, "price-watch", "scripts")


def run(script, *args):
    r = subprocess.run([sys.executable, "-I", os.path.join(S, script), *args], capture_output=True, text=True, check=True)
    return r.stdout


class Watch(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.t.cleanup()

    def f(self, name, data):
        p = os.path.join(self.t.name, name)
        with open(p, "w") as fh:
            json.dump(data, fh)
        return p

    def check(self, watch, offers, settings=None):
        args = [self.f("w.json", watch), self.f("r.json", {"offers": offers})]
        if settings:
            args.append(self.f("s.json", settings))
        return json.loads(run("update_watch.py", *args))

    def offer(self, store, price, stock=True):
        return {"store": store, "url": f"https://{store}/p", "price": price, "shipping": 0, "in_stock": stock}

    def hist(self, *prices):
        return [{"t": f"2026-11-{10 + i:02d}T00:00:00+00:00", "p": p, "s": "amazon.com"} for i, p in enumerate(prices)]

    def test_first_and_best_offer(self):
        r = self.check({"name": "X", "currency": "USD", "history": []}, [self.offer("a.com", 120), self.offer("b.com", 99)])
        self.assertEqual((r["event"], r["doc"]["price"], r["doc"]["store"]), ("first", 99, "b.com"))

    def test_new_low_and_target_hit(self):
        w = {"name": "X", "currency": "USD", "history": self.hist(100), "lowest": 100, "status": "watching"}
        self.assertEqual(self.check(w, [self.offer("a.com", 95)])["event"], "new-low")
        self.assertEqual(self.check(dict(w, target=90), [self.offer("a.com", 89)])["event"], "hit")

    def test_back_in_stock(self):
        w = {"name": "X", "currency": "USD", "history": self.hist(100), "lowest": 100, "status": "out-of-stock", "inStock": False}
        r = self.check(w, [self.offer("a.com", 104)])
        self.assertEqual((r["event"], r["doc"]["status"]), ("back-in-stock", "watching"))

    def test_price_adjust_inside_protection_window(self):
        w = {"name": "X", "currency": "USD", "history": self.hist(100), "lowest": 100, "status": "bought",
             "boughtPrice": 100, "boughtAt": "Best Buy", "protectUntil": "2099-01-01"}
        r = self.check(w, [self.offer("bestbuy.com", 89)])
        self.assertEqual(r["event"], "price-adjust")
        self.assertIn("11.00 under", r["message"])
        self.assertEqual(self.check(r["doc"], [self.offer("bestbuy.com", 89)])["event"], "no-change")
        expired = dict(w, protectUntil="2020-01-01")
        self.assertEqual(self.check(expired, [self.offer("bestbuy.com", 80)])["event"], "no-change")

    def test_verdict(self):
        base = {"currency": "USD", "lowest": 80}
        v = lambda p, h: json.loads(run("update_watch.py", "--verdict", self.f("v.json", dict(base, price=p, history=self.hist(*h)))))
        self.assertEqual(v(82, [100, 80, 100, 100])["call"], "buy")
        self.assertEqual(v(110, [100, 80, 100, 100])["call"], "wait")
        self.assertEqual(v(100, [100, 80, 100, 100])["call"], "fair")
        self.assertEqual(v(100, [100])["call"], "unknown")

    def test_coupon_and_membership(self):
        reading = {"offers": [{"store": "costco.com", "price": 200, "shipping": 0, "needs": "costco"},
                              {"store": "amazon.com", "price": 250, "shipping": 0, "coupon_pct": 10},
                              {"store": "target.com", "price": 230, "shipping": 0, "gift_card": 20}]}
        w = self.f("w.json", {"name": "Vac", "currency": "USD", "status": "new", "history": []})
        r = json.loads(run("update_watch.py", w, self.f("r.json", reading)))
        self.assertEqual((r["doc"]["store"], r["doc"]["price"]), ("amazon.com", 225.0))
        m = json.loads(run("update_watch.py", w, self.f("r.json", reading), self.f("s.json", {"memberships": ["Costco"]})))
        self.assertEqual((m["doc"]["store"], m["doc"]["price"]), ("costco.com", 200.0))
        table = run("update_watch.py", "--compare", self.f("r.json", dict(reading, currency="USD")))
        self.assertIn("Best: amazon.com, USD 225.00 today.", table)
        self.assertIn("target.com ends up cheaper (USD 210.00)", table)
        self.assertIn("With costco: USD 200.00", table)

    def test_compare_by_unit(self):
        table = run("update_watch.py", "--compare", self.f("r.json", {"currency": "USD", "offers": [
            {"store": "a.com", "price": 10, "shipping": 0, "qty": 10, "unit": "roll"},
            {"store": "b.com", "price": 24, "shipping": 0, "qty": 30, "unit": "roll"}]}))
        self.assertIn("Best: b.com, USD 24.00 today (USD 0.8 per roll).", table)


class Extract(unittest.TestCase):
    def test_jsonld(self):
        page = '<script type="application/ld+json">{"@type":"Product","name":"Sony WH-1000XM5","offers":{"@type":"Offer","price":"279.99","priceCurrency":"USD","availability":"https://schema.org/InStock"}}</script>'
        r = json.loads(subprocess.run([sys.executable, "-I", os.path.join(S, "extract_price.py"), "-"], input=page,
                                      capture_output=True, text=True, check=True).stdout)
        self.assertEqual((r["price"], r["currency"]), (279.99, "USD"))


class Version(unittest.TestCase):
    def test_versions_agree(self):
        v = open(os.path.join(ROOT, "price-watch", "VERSION")).read().strip()
        self.assertIn(f"Version: {v} ", open(os.path.join(ROOT, "price-watch", "SKILL.md")).read())


if __name__ == "__main__":
    unittest.main()
