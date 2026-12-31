# Changelog

## 1.4.0 (2026-12-31)
- **Several items at once**: `update_watch.py --basket` finds the cheapest split across stores with shipping, against buying it all at one store.
- **Check-price event**: a price under 60% of the usual (wrong model, used, or a misread page) is held for a second look instead of being announced or saved as the new low.
- **Fixed**: the first check already under target was reported as "started", not a hit; refurbished offers could win a watch for a new item; "$299.00" was not read as a price.
- Shorter instructions; 5 back-test cases in `tests/test_backtest.py`, 1 new eval.

## 1.3.0 (2026-12-24)
- **Real cost**: coupons, shipping, member prices, cashback and gift cards on each offer. `update_watch.py --compare` shows what you pay today, the cost after rewards, and the price per unit for different pack sizes.
- **Memberships**: a Costco or Prime price only wins if you have that membership (`settings.memberships`).
- New tests, 1 new eval.

## 1.2.0 (2026-12-10)
- **Buy now or wait**: every check returns a `verdict` (buy / fair / wait / unknown) from the watch's own price history; `update_watch.py --verdict` answers "is this a good price?". Shown on the dashboard.
- **Back-in-stock alerts**: a new `back-in-stock` event when an out-of-stock watch is available again.
- **Price protection**: bought watches with `boughtPrice`, `boughtAt` and `protectUntil` raise `price-adjust` when the price falls 1% or more below what was paid, so the user can ask for the difference.
- Added tests, `tools/build.py` (reproducible dist + `--check`), CI and evals. SKILL.md tightened.

## 1.1.0 (2026-11-24)
- Version line, `VERSION` file and a once-per-chat update check (`scripts/check_update.py`, or a web fetch of `VERSION` without code) that tells you when to re-download the zip.
- Search rules: only dated prices count as "today", price-tracker pages first, warehouse-club prices never guessed, price-history answers from dated data only.
- Shorter Quick start.

## 1.0.0 (2026-11-24)
- `/price-watch <product>`: lowest price across the top stores (US, India, UK and more) with shipping, star rating, stock and buy links.
- At most two questions (variant, country). Works on every Claude plan with skills, Free included; 2 searches and 3 page opens per lookup.
- Optional watching: Price Watch dashboard artifact, alerts on every new low, scheduled checks where available.
- Safe buying: allowed stores, per-order cap, landed cost, duplicate-cart check, and no order without a live yes.
