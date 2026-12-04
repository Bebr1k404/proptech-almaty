"""Подготовка снимка объявлений Krisha.kz (Алматы) для PropTech Platform 2.1.

Вход:  data/krisha_raw_2026-11-22.txt — карточки объявлений, переписанные со страниц
       https://krisha.kz/prodazha/kvartiry/almaty/ 22.11.2026 (поля карточки без изменений).
Выход: data/krisha_almaty_2026-11.json — каталог для подбора ЖК по бюджету (встраивается в страницу);
       data/krisha_almaty_2026-11.csv  — строки с полным набором признаков в формате train.py --data.

Запуск: python tools/prepare_krisha.py
"""
import csv
import json
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
RAW = BASE / "data" / "krisha_raw_2026-11-22.txt"
DISTRICTS = {"Алатауский", "Алмалинский", "Ауэзовский", "Бостандыкский",
             "Жетысуский", "Медеуский", "Наурызбайский", "Турксибский"}
WALL = {"монолитный": "монолит", "кирпичный": "кирпич", "панельный": "панель"}
# Состояние в карточке Krisha → категория ремонта модели
RENOV = {"свежий ремонт": "евроремонт", "не новый, но аккуратный ремонт": "средний",
         "требует ремонта": "требует ремонта", "черновая отделка": "требует ремонта",
         "в черновом варианте": "требует ремонта", "свободная планировка": "требует ремонта"}
SNAPSHOT_DATE = "2026-11-22"


def num(s):
    s = s.strip()
    return None if s in ("", "-") else float(s)


def main():
    rows = []
    for line in RAW.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        src, rooms, area, floor, ft, zhk, dist, addr, price, ot, year, wall, cond = line.split("|")
        rows.append(dict(src=src, rooms=int(rooms), area=num(area), floor=num(floor), ft=num(ft),
                         zhk=None if zhk == "-" else zhk.strip(), district=None if dist == "-" else dist,
                         address=addr.strip(), price=int(price), ot=ot == "OT", year=num(year),
                         wall=WALL.get(wall.strip().lower()), cond=cond.strip().lower()))
    stats = Counter(raw=len(rows))

    # Район для ЖК, у которых он не указан в отдельной карточке, берём из других карточек того же ЖК
    zhk_district = {r["zhk"]: r["district"] for r in rows if r["zhk"] and r["district"]}
    for r in rows:
        if not r["district"] and r["zhk"] in zhk_district:
            r["district"] = zhk_district[r["zhk"]]; stats["district_restored"] += 1

    seen, clean = set(), []
    for r in rows:
        if r["district"] not in DISTRICTS:
            stats["drop_not_almaty_district"] += 1; continue
        key = (r["rooms"], r["area"], r["price"], r["district"])
        if key in seen:  # страницы выдачи сдвигаются, одно объявление может попасть дважды
            stats["drop_duplicate"] += 1; continue
        seen.add(key)
        ppm = r["price"] / r["area"]
        if r["area"] < 15 or not 250_000 <= ppm <= 3_500_000:
            stats["drop_implausible"] += 1; continue  # например, 73,7 м² за 10 млн ₸ (вероятно, взнос)
        clean.append(r)
    stats["clean"] = len(clean)

    catalog = [dict(z=r["zhk"], d=r["district"], r=min(r["rooms"], 4), a=r["area"], p=r["price"],
                    ot=r["ot"], y=int(r["year"]) if r["year"] else None)
               for r in clean if r["zhk"]]
    catalog.sort(key=lambda x: x["p"])
    meta = dict(source="https://krisha.kz/prodazha/kvartiry/almaty/", date=SNAPSHOT_DATE,
                listings=len(catalog), complexes=len({c["z"] for c in catalog}),
                note="Снимок карточек объявлений Krisha.kz (г. Алматы). Цены — как в объявлениях, "
                     "«от» — стартовая цена застройщика. Перед покупкой уточняйте на сайте.")
    out = BASE / "data" / "krisha_almaty_2026-11.json"
    out.write_text(json.dumps(dict(meta=meta, items=catalog), ensure_ascii=False, separators=(",", ":")),
                   encoding="utf-8")

    # CSV для обучения: только сданные дома (год ≤ 2026) и полные карточки
    train_rows = []
    for r in clean:
        renov = RENOV.get(r["cond"])
        if r["ot"] or not (r["wall"] and renov and r["floor"] and r["ft"] and r["year"]) or r["year"] > 2026:
            stats["csv_incomplete"] += 1; continue
        train_rows.append(dict(district=r["district"], area=r["area"], rooms=r["rooms"], floor=int(r["floor"]),
                               floors_total=int(r["ft"]), year=int(r["year"]), wall=r["wall"], renov=renov,
                               price=r["price"]))
    with (BASE / "data" / "krisha_almaty_2026-11.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(train_rows[0]))
        w.writeheader(); w.writerows(train_rows)
    stats["csv_rows"] = len(train_rows)
    print(json.dumps(dict(stats=stats, meta=meta), ensure_ascii=False, indent=1))
    print("по районам (каталог):", Counter(c["d"] for c in catalog))


if __name__ == "__main__":
    main()
