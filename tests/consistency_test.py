"""Совпадение сервера (core.py) и браузера (JS) на 100 случайных объектах.

Версия 2.1: дополнительно сверяются вердикт и отклонение цены объявления (I-01, по 7 ценам на объект,
включая обе границы диапазона и ±1 ₸ от них), позиция относительно среднего по району (I-02)
и подбор ЖК по бюджету (I-06).
"""
import json, random, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import core
from playwright.sync_api import sync_playwright
html = str(Path(__file__).resolve().parents[1] / "static_index.html")
rnd = random.Random(3); flats = []
for k in range(100):
    ft = rnd.randint(1, core.FLOORS_MAX); rooms = rnd.randint(1, 4)
    geo = dict(lat=round(rnd.uniform(43.15, 43.35), 5), lon=round(rnd.uniform(76.75, 77.05), 5)) if k % 2 else {}
    flats.append(core.Flat(district=rnd.choice(core.DISTRICTS), wall=rnd.choice(core.WALLS), renov=rnd.choice(core.RENOVATIONS),
                           area=round(rnd.uniform(max(core.AREA_MIN, rooms * core.MIN_AREA_PER_ROOM), 250), 1), rooms=rooms,
                           floor=rnd.randint(1, ft), floors_total=ft, year=rnd.randint(core.YEAR_MIN, 2026), **geo))
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"]); pg = b.new_page(); pg.goto("file://" + html)
    diffs = []; verdict_mismatch = dev_mismatch = district_mismatch = checks = geo_mismatch = 0
    for f in flats:
        x = core.to_vector(f)
        la, lo_ = core.location(f)
        geo_mismatch += pg.evaluate("([a,b])=>geoF(a,b)", [la, lo_]) != core.geo_features(la, lo_)
        js = pg.evaluate("x=>{const s=shap(x);return [Math.exp(s.full), s.phi]}", x)
        phi, base, full = core.shap_values(x)
        r = core.estimate(f, with_factors=False)
        diffs.append((abs(js[0] - r["price"]), max(abs(a - b) for a, b in zip(js[1], phi))))
        price, (lo, hi) = r["price"], r["interval"]
        listings = [lo - 1, lo, hi, hi + 1, price, round(price * rnd.uniform(0.5, 1.6)), round(price * rnd.uniform(0.5, 1.6))]
        js_v = pg.evaluate("""([x,area,L])=>{const P=Math.exp(pred(x)),price=Math.round(P),lo=Math.round(P*Math.exp(M.q[0])),
                hi=Math.round(P*Math.exp(M.q[1]));return L.map(l=>verdict(price,lo,hi,l))}""", [x, f.area, listings])
        for L, jv in zip(listings, js_v):
            pv = core.listing_verdict(price, [lo, hi], L); checks += 1
            verdict_mismatch += pv["verdict"] != jv["verdict"] or pv["verdict_code"] != jv["verdict_code"]
            dev_mismatch += pv["deviation_pct"] != jv["deviation_pct"]
        jd = pg.evaluate("([x,a,d])=>districtPos(Math.exp(pred(x))/a,d)", [x, f.area, f.district])
        pd = r["district_compare"]
        district_mismatch += (jd["text"], jd["diff_pct"], jd["avg_ppm"]) != (pd["text"], pd["diff_pct"], pd["avg_ppm"])
    zk_mismatch = 0; budgets = [rnd.uniform(8e6, 250e6) for _ in range(60)]
    # v3.0: подбор методом ближайших соседей — район, площадь и год запроса, соседние районы
    for bud in budgets:
        for rooms in (None, 1, 2, 3, 4):
            dist = rnd.choice([None] + core.DISTRICTS); area = round(rnd.uniform(25, 140), 1); year = rnd.randint(1975, 2027)
            jz = pg.evaluate("([b,r,d,a,y])=>matchComplexes(b,r,d,a,y)", [bud, rooms or 0, dist, area, year])
            pz = core.match_complexes(bud, rooms=rooms, district=dist, area=area, year=year)
            key = lambda z, k: [(c["name"], c["similarity"]) for c in z[k]]
            zk_mismatch += (key(jz, "complexes") != key(pz, "complexes") or key(jz, "nearby") != key(pz, "nearby")
                            or jz["range"] != pz["range"] or (jz["next_above"] or {}).get("price") != (pz["next_above"] or {}).get("price"))
    b.close()
print(json.dumps(dict(geo_mismatch=geo_mismatch, max_price_diff_tenge=max(d[0] for d in diffs), max_shap_diff=max(d[1] for d in diffs),
                      listing_checks=checks, verdict_mismatch=int(verdict_mismatch), deviation_mismatch=int(dev_mismatch),
                      district_mismatch=int(district_mismatch), complexes_queries=len(budgets) * 5,
                      complexes_mismatch=int(zk_mismatch)), ensure_ascii=False))
