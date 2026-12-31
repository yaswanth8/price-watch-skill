#!/usr/bin/env python3
"""Fold one check (offers from several stores) into a watch and decide what happens next.

Usage:
    python3 update_watch.py watch.json reading.json [settings.json] > updated.json
    python3 update_watch.py --verdict watch.json       buy now or wait, from the watch's history
    python3 update_watch.py --basket basket.json       several items: cheapest split across stores against one-stop shopping
    python3 update_watch.py --compare reading.json [settings.json]
                                                       Markdown table of the real cost at each store

watch.json    the `watches/<id>` document from the dashboard
reading.json  {"offers": [
                 {"store": "bestbuy.com", "url": "https://...", "price": 279.99, "shipping": 0,
                  "tax": 0, "in_stock": true, "seller": "Best Buy", "condition": "new"},
                 ...],
               "name": "...", "sku": "...", "note": "..."}
              Every offer must be the SAME product (identity checked before it gets here).
              Optional per offer: "coupon": 20 or "coupon_pct": 10 (money off at checkout, seen on the
              page), "needs": "costco" (membership or store card the price requires), "cashback_pct": 5,
              "gift_card": 25 (value that comes later), "qty": 24 and "unit": "can" (pack size).
              "confirmed": true when you opened the page and checked a price that looked too low.
              A check that found nothing: {"offers": [], "error": "why"}.
              Old single-store form {"price": .., "in_stock": .., "shipping": ..} still works.
basket.json   {"currency": "USD", "items": [{"name": "Monitor", "qty": 1, "offers": [offers as above]}],
               "shipping": {"bestbuy.com": {"fee": 5.99, "freeOver": 35}}}   shipping is per store order, optional
settings.json the `meta/settings` document (maxPerOrder, allowedStores, currency,
              memberships: ["costco", "prime"]), optional

Prints {"doc": <updated watch>, "event": <what happened>, "message": <one line for the user>}.

The watch's price is the BEST offer: the lowest landed cost (price - coupon + shipping + tax when
known) among in-stock offers the user can actually get (a price that "needs" a membership they
have not listed never wins). Cashback and gift cards arrive later, so they only lower "net". `offers` keeps every store's offer, cheapest first, with its buy link.

event:
  first          first check: report the best price and where to buy (a target already met is a hit)
  check-price    the best price is under 60% of what this item has cost: open the page and check the model,
                 condition and seller. Nothing is recorded; run again with "confirmed": true if it is real
  hit            best offer is at or under the user's target
  new-low        no target set, and the best offer beat the lowest price seen so far by at least 1%
  hit-buy        hit / new-low on a watch in buy mode, at an allowed store, under the cap:
                 prepare the cart, then ask (never place the order)
  over-cap       would be hit-buy, but over the per-order cap
  store-blocked  would be hit-buy, but no allowed store has it at that price
  dropped        cheaper than last check, not a hit
  no-change      nothing worth telling
  out-of-stock   no store has it in stock
  failed         check failed (3 in a row -> status needs-attention)
  back-in-stock  was out of stock everywhere, now a store has it
  price-adjust   bought watch inside its price-protection window (protectUntil) and the best price
                 is at least 1% under what the user paid (boughtPrice): ask the store for the difference

Every result also carries "verdict" once there is history: {"call": "buy" | "wait" | "fair" | "unknown",
"why": one line}, from where today's price sits against the lowest and the 90-day median.

history keeps the last 90 best prices as {"t", "p", "s": store}. A watch already alerting only
fires again when the price falls at least 1% further, so daily checks don't repeat themselves.
"""
import json
import re
import sys
from datetime import datetime, timezone
from urllib.parse import urlparse

HISTORY_CAP = 90
OFFERS_CAP = 8


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def host(url):
    h = urlparse(url or "").hostname or ""
    return h[4:] if h.startswith("www.") else h


def allowed(store, stores):
    if not stores:
        return True
    h = (store or "").lower().removeprefix("www.")
    return any(h == s or h.endswith("." + s) for s in (x.strip().lower().removeprefix("www.") for x in stores))


def money(cur, v):
    return f"{cur} {v:,.2f}".strip()


def verdict(w, now=None):
    """Buy now or wait, from dated history only. Never invents a trend."""
    hist = [h for h in w.get("history") or [] if isinstance(h.get("p"), (int, float))]
    price = w.get("price")
    cur = w.get("currency") or ""
    if not isinstance(price, (int, float)) or len(hist) < 3:
        return {"call": "unknown", "why": "Not enough price history yet to judge; check again in a week or two."}
    low = min(min(h["p"] for h in hist), w.get("lowest") or float("inf"))
    recent = sorted(h["p"] for h in hist[-90:])
    med = recent[len(recent) // 2]
    low_at = next((h.get("t", "")[:10] for h in reversed(hist) if h["p"] == low), "")
    if price <= low * 1.03:
        return {"call": "buy", "why": f"{money(cur, price)} is at or within 3% of the lowest tracked ({money(cur, low)})."}
    if price > med * 1.05:
        return {"call": "wait", "why": f"{money(cur, price)} is above its usual {money(cur, med)}; it was {money(cur, low)}"
                + (f" on {low_at}" if low_at else "") + "."}
    return {"call": "fair", "why": f"{money(cur, price)} is about its usual price ({money(cur, med)}); the lowest tracked was {money(cur, low)}."}


def price_of(v):
    """A price as a number, also from "$1,299.00"."""
    if isinstance(v, str):
        try:
            v = float(re.sub(r"[^\d.]", "", v))
        except ValueError:
            return None
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else 0.0


def normalise(w, r, s=None):
    member = {str(m).strip().lower() for m in (s or {}).get("memberships") or []}
    offers = r.get("offers")
    if offers is None and r.get("price") is not None:  # old single-store reading
        offers = [{"store": w.get("store") or host(w.get("url")), "url": w.get("url"), "price": r["price"],
                   "shipping": r.get("shipping"), "tax": r.get("tax"), "in_stock": r.get("in_stock"),
                   "seller": r.get("seller"), "condition": r.get("condition")}]
    out = []
    for o in offers or []:
        o = dict(o, price=price_of(o.get("price")))
        if o["price"] is None:
            continue
        url = o.get("url") if str(o.get("url") or "").startswith("https://") else None
        coupon = min(num(o.get("coupon")) + float(o["price"]) * num(o.get("coupon_pct")) / 100, float(o["price"]))
        landed = float(o["price"]) - coupon + float(o.get("shipping") or 0) + float(o.get("tax") or 0)
        later = (float(o["price"]) - coupon) * num(o.get("cashback_pct")) / 100 + num(o.get("gift_card"))
        needs = str(o.get("needs") or "").strip()
        extra = {"confirmed": True} if o.get("confirmed") else {}
        want = str(w.get("condition") or "").lower()
        if want and (o.get("condition") or want).lower() != want:
            continue  # refurbished or used is a different product
        if coupon:
            extra["coupon"] = round(coupon, 2)
        if later:
            extra["net"] = round(landed - later, 2)
        if needs:
            extra["needs"], extra["locked"] = needs, needs.lower() not in member
        if num(o.get("qty")):
            extra["perUnit"], extra["unit"] = round(landed / float(o["qty"]), 4), o.get("unit") or "each"
        out.append({"store": o.get("store") or host(url), "url": url, "price": round(float(o["price"]), 2),
                    "shipping": o.get("shipping"), "landed": round(landed, 2), "inStock": o.get("in_stock"),
                    "seller": o.get("seller"), "condition": o.get("condition") or "new", **extra})
    out.sort(key=lambda o: (o["inStock"] is False, o.get("locked", False), o["landed"]))
    return out


def compare(r, s):
    """Real cost per store. Pack sizes differ -> ranked by price per unit; else by what is paid today."""
    offers = normalise({}, r, s)
    if not offers:
        return "No prices to compare."
    cur = r.get("currency") or s.get("currency") or ""
    by_unit = all("perUnit" in o for o in offers) and len({o["unit"] for o in offers}) == 1
    if by_unit:
        offers.sort(key=lambda o: (o["inStock"] is False, o.get("locked", False), o["perUnit"]))
    has_net = any("net" in o for o in offers)
    head = ["Store", "Price", "Coupon", "Shipping", "Pay today"] + (["After cashback / gift card"] if has_net else []) + ([f"Per {offers[0]['unit']}"] if by_unit else [])
    lines = ["| " + " | ".join(head) + " |", "|---" * len(head) + "|"]
    for o in offers:
        ship = "?" if o["shipping"] is None else ("free" if not o["shipping"] else money(cur, o["shipping"]))
        row = [o["store"] or "?", money(cur, o["price"]), "-" + money(cur, o["coupon"]) if o.get("coupon") else "–", ship, money(cur, o["landed"])]
        row += ([money(cur, o["net"]) if "net" in o else "–"] if has_net else []) + ([f"{cur} {o['perUnit']:.3g}".strip()] if by_unit else [])
        notes = [x for x in ("out of stock" if o["inStock"] is False else "", f"needs {o['needs']}" if o.get("locked") else "") if x]
        row[0] += f" ({', '.join(notes)})" if notes else ""
        lines.append("| " + " | ".join(row) + " |")
    open_ = [o for o in offers if o["inStock"] is not False and not o.get("locked")]
    if open_:
        b = open_[0]
        lines += ["", f"Best: {b['store']}, {money(cur, b['landed'])} today" + (f" ({cur} {b['perUnit']:.3g} per {b['unit']})".replace("( ", "(") if by_unit else "") + "."]
        n = min(open_, key=lambda o: o.get("net", o["landed"]))
        if n is not b and not by_unit and n.get("net", n["landed"]) < b.get("net", b["landed"]):
            lines.append(f"{n['store']} ends up cheaper ({money(cur, n['net'])}) if you will use the cashback or gift card.")
        lock = [o for o in offers if o.get("locked") and o["inStock"] is not False and o["landed"] < b["landed"]]
        if lock:
            lines.append(f"With {lock[0]['needs']}: {money(cur, lock[0]['landed'])} at {lock[0]['store']}.")
    return "\n".join(lines)


def basket(b, s=None):
    """Cheapest way to buy several things: the best store for each item, and the best single store."""
    fees, items = b.get("shipping") or {}, []
    for it in b.get("items") or []:
        qty = int(num(it.get("qty")) or 1)
        by = {}
        for o in normalise({"condition": "new"}, it, s):
            if o["inStock"] is not False and not o.get("locked"):
                by.setdefault(o["store"], round(o["landed"] * qty, 2))
        items.append({"name": it.get("name"), "by": by})
    missing = [i["name"] for i in items if not i["by"]]
    items = [i for i in items if i["by"]]

    def total(pick):
        sums = {}
        for i, st in zip(items, pick):
            sums[st] = sums.get(st, 0) + i["by"][st]
        ship = sum(num(fees.get(st, {}).get("fee")) for st, v in sums.items()
                   if fees.get(st) and not (num(fees[st].get("freeOver")) and v >= num(fees[st]["freeOver"])))
        return round(sum(sums.values()) + ship, 2)

    stores = sorted({st for i in items for st in i["by"]})
    single = sorted((total([st] * len(items)), st) for st in stores if all(st in i["by"] for i in items))
    pick = [min(i["by"], key=i["by"].get) for i in items]
    improved = True
    while improved and items:  # move one item, or empty one store, while that lowers the total with shipping
        improved = False
        tries = [pick[:k] + [st] + pick[k + 1:] for k, i in enumerate(items) for st in i["by"]]
        tries += [[(to if p == frm and to in i["by"] else p) for p, i in zip(pick, items)] for frm in set(pick) for to in stores]
        best = min(tries, key=total)
        if total(best) < total(pick) - 0.004:
            pick, improved = best, True
    if single and items and single[0][0] <= total(pick):
        pick = [single[0][1]] * len(items)
    return {"currency": b.get("currency") or "", "split": {"total": total(pick) if items else 0, "items": [{"name": i["name"], "store": p, "cost": i["by"][p]} for i, p in zip(items, pick)]},
            "oneStore": {"store": single[0][1], "total": single[0][0]} if single else None, "missing": missing}


def basket_md(r):
    cur, sp, one = r["currency"], r["split"], r["oneStore"]
    if not sp["items"]:
        return "No prices to compare."
    n = len({i["store"] for i in sp["items"]})
    out = [f"Cheapest: {money(cur, sp['total'])} from {n} store{'s' if n != 1 else ''}, shipping included where known.", "", "| Item | Store | Cost |", "|---|---|---:|"]
    out += [f"| {i['name']} | {i['store']} | {money(cur, i['cost'])} |" for i in sp["items"]]
    if n > 1:
        out += ["", f"All from {one['store']}: {money(cur, one['total'])}, {money(cur, one['total'] - sp['total'])} more for one order." if one else "No single store has everything."]
    if r["missing"]:
        out += ["", f"No price found: {', '.join(r['missing'])}."]
    return "\n".join(out)


def main(argv):
    if len(argv) >= 2 and argv[0] == "--basket":
        print(basket_md(basket(load(argv[1]), load(argv[2]) if len(argv) > 2 else {})))
        return 0
    if len(argv) >= 2 and argv[0] == "--compare":
        print(compare(load(argv[1]), load(argv[2]) if len(argv) > 2 else {}))
        return 0
    if len(argv) == 2 and argv[0] == "--verdict":
        print(json.dumps(verdict(load(argv[1])), ensure_ascii=False))
        return 0
    if len(argv) < 2:
        print(__doc__)
        return 1
    w = dict(load(argv[0]))
    r = load(argv[1])
    s = load(argv[2]) if len(argv) > 2 else {}
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    w["lastChecked"] = now
    for k in ("name", "sku", "currency"):
        if r.get(k) and not w.get(k):
            w[k] = r[k]
    cur = w.get("currency") or s.get("currency") or ""
    name = w.get("name") or w.get("url") or "This product"

    offers = normalise(w, r, s)
    if not offers:
        w["fails"] = int(w.get("fails") or 0) + 1
        w["note"] = r.get("error") or "Could not read a price from any store."
        if w["fails"] >= 3:
            w["status"] = "needs-attention"
        return out(w, "failed", f"Couldn't read prices for {name}: {w['note']}")

    w["fails"] = 0
    before = w.get("offers")
    w["offers"] = offers[:OFFERS_CAP]
    in_stock = [o for o in offers if o["inStock"] is not False and not o.get("locked")]
    if r.get("note"):
        w["note"] = r["note"]
    else:
        w.pop("note", None)
    was_out = w.get("inStock") is False or w.get("status") == "out-of-stock"
    if not in_stock:
        w["inStock"] = False
        if w.get("status") not in ("paused", "bought"):
            w["status"] = "out-of-stock"
        gated = [o for o in offers if o["inStock"] is not False]
        return out(w, "out-of-stock", f"{name} is only available with {gated[0]['needs']} right now ({money(cur, gated[0]['landed'])} at {gated[0]['store']})."
                   if gated else f"{name} is out of stock at every store checked.")

    best = in_stock[0]
    hist = list(w.get("history") or [])
    past = sorted(h["p"] for h in hist if isinstance(h.get("p"), (int, float)))
    if past and best["landed"] < 0.6 * past[len(past) // 2] and not best.get("confirmed"):
        w["offers"] = before or []
        return out(w, "check-price", f"{money(cur, best['landed'])} at {best['store']} for {name} looks too low (usually about "
                   f"{money(cur, past[len(past) // 2])}). Check the model, condition and seller on the page before trusting it.")
    prev = hist[-1]["p"] if hist else None
    prev_low = w.get("lowest") if isinstance(w.get("lowest"), (int, float)) else (min(h["p"] for h in hist) if hist else None)
    hist.append({"t": now, "p": best["landed"], "s": best["store"]})
    w["history"] = hist[-HISTORY_CAP:]
    w.update(price=best["landed"], store=best["store"], url=best["url"] or w.get("url"), inStock=True,
             lowest=round(min(best["landed"], prev_low) if prev_low is not None else best["landed"], 2))
    where = f"{best['store']}" + (f" ({best['url']})" if best["url"] else "")
    others = len(in_stock) - 1

    if w.get("status") == "bought":
        paid, until = w.get("boughtPrice"), str(w.get("protectUntil") or "")
        if isinstance(paid, (int, float)) and until >= now[:10] and best["landed"] <= paid * 0.99:
            last = w.get("adjustAlertedAt")
            if not (isinstance(last, (int, float)) and best["landed"] > last * 0.99):
                w["adjustAlertedAt"] = best["landed"]
                return out(w, "price-adjust", f"{name} is now {money(cur, best['landed'])} at {where}, "
                           f"{money(cur, paid - best['landed'])} under the {money(cur, paid)} you paid. Ask "
                           f"{w.get('boughtAt') or 'the store'} for a price adjustment before {until}.")
        return out(w, "no-change", "")
    if w.get("status") == "paused":
        return out(w, "no-change", "")
    target = w.get("target") if isinstance(w.get("target"), (int, float)) else None
    if prev is None and not (target is not None and best["landed"] <= target):
        w["status"] = "watching"
        return out(w, "first", f"Best price for {name}: {money(cur, best['landed'])} at {where}"
                   + (f", lowest of {len(in_stock)} stores." if others else "."))

    was_alerting = w.get("status") in ("alert", "cart-ready")
    if w.get("status") in (None, "new", "out-of-stock", "needs-attention"):
        w["status"] = "watching"

    if target is not None:
        is_hit, kind, why = best["landed"] <= target, "hit", f"at or under your {money(cur, target)} target"
    else:
        is_hit = prev_low is not None and best["landed"] <= prev_low * 0.99
        kind, why = "new-low", f"the lowest since you started watching (was {money(cur, prev_low or 0)})"

    if is_hit:
        last = w.get("alertedAt")
        if was_alerting and isinstance(last, (int, float)) and best["landed"] > last * 0.99:
            return out(w, "no-change", "")
        w["status"], w["alertedAt"] = "alert", best["landed"]
        if w.get("mode") == "buy":
            ok = [o for o in in_stock if allowed(o["store"], s.get("allowedStores"))
                  and (target is None or o["landed"] <= target)]
            if not ok:
                return out(w, "store-blocked", f"{name} is {money(cur, best['landed'])} at {where}, {why}, "
                           f"but that store isn't on your allowed list, so nothing was prepared.")
            pick = ok[0]
            cap = s.get("maxPerOrder")
            if isinstance(cap, (int, float)) and pick["landed"] > cap:
                return out(w, "over-cap", f"{name} is {money(cur, pick['landed'])} at {pick['store']}, {why}, "
                           f"but that's over your {money(cur, cap)} per-order cap.")
            w["buyAt"] = pick
            return out(w, "hit-buy", f"{name} is {money(cur, pick['landed'])} at {pick['store']}, {why}. "
                       f"Getting the cart ready; nothing is ordered until you say yes.")
        return out(w, kind, f"{name} is {money(cur, best['landed'])} at {where}, {why}.")

    if was_out:
        return out(w, "back-in-stock", f"{name} is back in stock: {money(cur, best['landed'])} at {where}.")
    if was_alerting:
        w["status"] = "watching"
        w.pop("alertedAt", None)
    if best["landed"] < prev - 0.005:
        return out(w, "dropped", f"{name} dropped from {money(cur, prev)} to {money(cur, best['landed'])} at {best['store']}.")
    return out(w, "no-change", "")


def out(doc, event, message):
    res = {"doc": doc, "event": event, "message": message}
    if doc.get("history"):
        res["verdict"] = doc["verdict"] = verdict(doc)
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
