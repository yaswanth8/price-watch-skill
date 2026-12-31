"""Back-test: everyday cases the 1.3.0 release got wrong, plus the commands added in 1.4.0."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(os.environ.get("SKILL_ROOT") or Path(__file__).resolve().parent.parent)
SCRIPTS = ROOT / "price-watch" / "scripts"


def run(script, *args, stdin=None, **files):
    """Run a script in a fresh folder holding `files` (name__ext=content); return its text."""
    with tempfile.TemporaryDirectory() as d:
        for name, content in files.items():
            text = content if isinstance(content, str) else json.dumps(content)
            (Path(d) / name.replace("__", ".")).write_text(text)
        r = subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)], cwd=d, input=stdin,
                           capture_output=True, text=True)
        out = r.stdout + "".join(p.read_text() for p in Path(d).glob("*.ics"))
        return out if r.returncode in (0, 1) and out else out + r.stderr


def data(*args, **kw):
    return json.loads(run(*args, **kw))


W = {"name": "TV", "currency": "USD", "status": "watching", "condition": "new", "lowest": 300,
     "history": [{"t": "2026-12-01", "p": 300}, {"t": "2026-12-02", "p": 305}]}


def check(watch, *offers):
    return data("update_watch.py", "w.json", "r.json", w__json=watch, r__json={"offers": [
        {"store": s, "url": f"https://{s}", "price": p, "in_stock": True, **kw} for s, p, kw in offers]})


class Fixes(unittest.TestCase):
    def test_first_price_under_target_is_a_hit(self):
        self.assertEqual(check({"name": "TV", "currency": "USD", "target": 300, "status": "new", "history": []},
                               ("target.com", 280, {}))["event"], "hit")

    def test_refurbished_never_wins_a_watch_for_new(self):
        r = check(W, ("a.com", 250, {"condition": "refurbished"}), ("b.com", 299, {}))
        self.assertEqual(r["doc"]["store"], "b.com")

    def test_a_misread_price_is_not_announced_or_saved(self):
        r = check(W, ("b.com", 29.9, {}))
        self.assertEqual(r["event"], "check-price")
        self.assertEqual(r["doc"]["lowest"], 300)
        self.assertNotEqual(check(W, ("b.com", 29.9, {"confirmed": True}))["event"], "check-price")

    def test_price_with_a_dollar_sign(self):
        self.assertEqual(check(W, ("b.com", "$299.00", {}))["doc"]["price"], 299)


class Features(unittest.TestCase):
    def test_basket_counts_shipping(self):
        items = [{"name": n, "offers": [{"store": "a.com", "price": a, "shipping": 0, "in_stock": True},
                                        {"store": "b.com", "price": b, "shipping": 8, "in_stock": True}]}
                 for n, a, b in (("Mouse", 30, 27), ("Cable", 12, 10))]
        out = run("update_watch.py", "--basket", "b.json", b__json={"currency": "USD", "items": items})
        self.assertIn("42", out)
        self.assertIn("a.com", out)


if __name__ == "__main__":
    unittest.main()
