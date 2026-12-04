"""Сборка данных v3.0 из нескольких источников (запуск: python tools/build_catalog.py).

Источники (data/raw/):
  krisha_almaty_2026-11.json            — 263 объявления вторичного рынка и новостроек Krisha.kz (22.11.2026, версия 2.1);
  krisha_newbuilds_2026-12-04.txt       — раздел «Новостройки» Krisha.kz: 99 ЖК с ценами по комнатности (04.12.2026);
  krisha_newbuilds_details_2026-12-04.txt — страницы ЖК: застройщик, срок сдачи, класс жилья;
  olx_almaty_2026-12-04_part*.csv       — 1001 объявление OLX.kz (продажа квартир, г. Алматы, 04.12.2026),
                                          в part2 — только строки с заполненными полями;
  ../kn_almaty_2026-12-04.csv           — объявления kn.kz с координатами (готовит tools/parse_kn.py).
Результат:
  data/catalog.json      — объявления для подбора ЖК (поле s — источник);
  data/newbuilds.json    — новостройки для вкладки «Новостройки»;
  data/real_listings.csv — объявления в формате загрузчика (train.py --data) для пробного обучения на реальных данных.
Персональные данные продавцов (имена, телефоны) не собирались.
"""
import csv
import json
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
RAW = BASE / "data" / "raw"
sys.path.insert(0, str(BASE))

DIST = {"Н": "Наурызбайский", "Л": "Алмалинский", "М": "Медеуский", "Б": "Бостандыкский",
        "А": "Ауэзовский", "Т": "Турксибский", "Ж": "Жетысуский", "З": "Алатауский"}
WALL = {"м": "монолит", "к": "кирпич", "п": "панель"}
RENOV = {"е": "евроремонт", "с": "средний", "т": "требует ремонта"}
Q = {"I": 1, "II": 2, "III": 3, "IV": 4}


def money(s: str) -> int | None:
    """«от17191956» → 17191956; «95.5–148.4млн» → 95 500 000 (нижняя граница)."""
    s = s.replace("от", "").replace(" ", "")
    m = re.match(r"([\d.]+)(?:–[\d.]+)?млн", s)
    if m:
        return round(float(m.group(1)) * 1e6)
    m = re.match(r"(\d+)", s)
    return int(m.group(1)) if m else None


def ppm(s: str) -> int | None:
    s = s.replace(",", ".")
    m = re.match(r"([\d.]+)(тыс|млн)?", s)
    if not m:
        return None
    v = float(m.group(1))
    return round(v * (1e6 if m.group(2) == "млн" else 1e3 if m.group(2) == "тыс" else 1))


def deadline_sort(s: str) -> float | None:
    m = re.match(r"(IV|III|II|I) кв\. (20\d\d)", s or "")
    return int(m.group(2)) + Q[m.group(1)] / 4 if m else None


def lines(p: Path):
    return [l.rstrip("\n") for l in p.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]


def build():
    krisha = json.loads((BASE / "data" / "krisha_almaty_2026-11.json").read_text(encoding="utf-8"))
    det = {}
    for l in lines(RAW / "krisha_newbuilds_details_2026-12-04.txt"):
        a, dev, dl, kl = l.split("^")
        det[a] = dict(developer=dev.strip(), deadline=dl, klass=kl)
    items = [dict(it, s="krisha") for it in krisha["items"]]
    newbuilds, nb_items = [], 0
    for l in lines(RAW / "krisha_newbuilds_2026-12-04.txt"):
        alias, name, district, st, pm, flats = l.split("^")
        slug = alias.split("/")[-1]
        if "townhouse" in slug:
            continue
        d = det.get(slug, {})
        year = int(d["deadline"][-4:]) if d.get("deadline") else None
        rooms_set, areas, pmin = set(), [], None
        for fl in filter(None, flats.split("|")):
            left, right = fl.split("~")
            m = re.match(r"(\d)-комн\.([\d.]+)м²", left)
            if not m:
                continue
            r, a, p = int(m.group(1)), float(m.group(2)), money(right)
            if not p:
                continue
            rooms_set.add(min(r, 4)); areas.append(a); pmin = p if pmin is None else min(pmin, p)
            if r <= 4:
                items.append(dict(z=name, d=district, r=r, a=a, p=p, ot=True, y=year, s="krisha_nb")); nb_items += 1
        rs = sorted(rooms_set)
        newbuilds.append(dict(
            name=name, district=district,
            # Krisha.kz помечает часть ЖК как «Строящийся», хотя срок последней очереди давно прошёл (например, 2015 г.);
            # такие объекты показываем как сданные
            status="construction" if st == "T" and (deadline_sort(d.get("deadline")) or 9999) > 2026 else "done",
            deadline=d.get("deadline"), deadline_sort=deadline_sort(d.get("deadline")),
            price_from=pmin, ppm_from=ppm(pm),
            rooms=(str(rs[0]) if len(rs) == 1 else f"{rs[0]}–{rs[-1]}").replace("4", "4+") if rs else None,
            area=(f"{min(areas):g}–{max(areas):g}" if len(areas) > 1 else f"{areas[0]:g}") if areas else None,
            developer=d.get("developer"), klass=d.get("klass"),
            url=f"https://krisha.kz/complex/show/{alias if '/' in alias else 'almaty/' + alias}/",
            source="krisha", source_label="Krisha.kz · 04.12.2026"))
    # OLX: в каталог ЖК идут только объявления с названием ЖК, в обучающий набор — все полные строки
    olx_rows, olx_raw, olx_cat = [], 0, 0
    for part in sorted(RAW.glob("olx_almaty_2026-12-04_part*.csv")):
        for f in csv.reader(part.open(encoding="utf-8")):
            olx_raw += 1
            f += [""] * (11 - len(f))
            d, r, a, fl, ft, y, w, rn, p, nb, zhk = f[:11]
            row = dict(district=DIST.get(d), rooms=r, area=a, floor=fl, floors_total=ft, year=y,
                       wall=WALL.get(w), renov=RENOV.get(rn), price=int(float(p) * 1000) if p else None)
            if all(row.values()) and r in ("1", "2", "3", "4"):
                olx_rows.append(row)
                if zhk:
                    items.append(dict(z=zhk.strip(), d=row["district"], r=int(r), a=float(a), p=row["price"],
                                      ot=False, y=int(y), s="olx")); olx_cat += 1
    # пробное обучение: Krisha (134 полные строки) + OLX
    real = list(csv.DictReader((BASE / "data" / "krisha_almaty_2026-11.csv").open(encoding="utf-8")))
    fields = ["district", "area", "rooms", "floor", "floors_total", "year", "wall", "renov", "price", "source"]
    with (BASE / "data" / "real_listings.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields); w.writeheader()
        for r in real:
            w.writerow(r | {"source": "krisha"})
        for r in olx_rows:
            w.writerow(r | {"source": "olx"})
    # kn.kz (04.12.2026): объявления в жилых комплексах — в каталог подбора ЖК; координаты домов — для карты
    import statistics
    kn = list(csv.DictReader((BASE / "data" / "kn_almaty_2026-12-04.csv").open(encoding="utf-8")))
    ppms = sorted(float(r["price"]) / float(r["area"]) for r in kn)
    lo_p, hi_p = ppms[len(ppms) // 100], ppms[len(ppms) * 99 // 100]
    names, pts = {}, {}
    for it in items:
        names.setdefault(it["z"].lower(), it["z"])
    n_kn = 0
    for r in kn:
        z = (r["zk"] or "").strip()
        if not z:
            continue
        key = z.lower()
        pts.setdefault(key, []).append((float(r["lat"]), float(r["lon"])))
        a_, p_ = float(r["area"]), int(float(r["price"]))
        if not (12 <= a_ <= 250 and lo_p <= p_ / a_ <= hi_p):
            continue
        items.append(dict(z=names.setdefault(key, z), d=r["district"], r=int(r["rooms"]), a=a_, p=p_, ot=False,
                          y=int(r["year"]), s="kn"))
        n_kn += 1
    # координаты ЖК — медиана координат его объявлений на kn.kz (если ЖК там есть)
    coords = {names[k]: [round(statistics.median(a for a, _ in v), 5), round(statistics.median(b for _, b in v), 5)]
              for k, v in pts.items() if k in names}
    for x in newbuilds:
        c = coords.get(names.get(x["name"].lower(), ""))
        if c:
            x["lat"], x["lon"] = c
    zk = len({(i["z"], i["d"]) for i in items})
    n_k, n_nb, n_o = len(krisha["items"]), nb_items, olx_cat
    meta = {"date": "2026-12-04", "listings": len(items), "complexes": zk,
            "sources": {"krisha": n_k, "krisha_newbuilds": n_nb, "olx": n_o, "kn": n_kn},
            "sources_text": (f"kn.kz · 04.12.2026 · {n_kn}; Krisha.kz · 22.11.2026 · {n_k}; "
                             f"Krisha.kz, новостройки · 04.12.2026 · {n_nb}; OLX.kz · 04.12.2026 · {n_o}"),
            "coords": coords,
            "note": "Цены — как в объявлениях; «от» — стартовая цена застройщика."}
    (BASE / "data" / "catalog.json").write_text(json.dumps({"meta": meta, "items": items}, ensure_ascii=False, indent=0), encoding="utf-8")
    nb_meta = {"date": "2026-12-04", "sources_text": "Krisha.kz, раздел «Новостройки» и страницы ЖК · 04.12.2026",
               "total_on_site": 735, "with_prices": len(newbuilds)}
    (BASE / "data" / "newbuilds.json").write_text(json.dumps({"meta": nb_meta, "items": newbuilds}, ensure_ascii=False, indent=1), encoding="utf-8")
    return dict(catalog=len(items), complexes=zk, krisha=n_k, krisha_nb=n_nb, olx_catalog=n_o, kn=n_kn, coords=len(coords),
                newbuilds_on_map=sum("lat" in x for x in newbuilds),
                newbuilds=len(newbuilds), construction=sum(x["status"] == "construction" for x in newbuilds),
                olx_raw=olx_raw, olx_complete=len(olx_rows), real_total=len(real) + len(olx_rows))


if __name__ == "__main__":
    print(json.dumps(build(), ensure_ascii=False))
