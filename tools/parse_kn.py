"""Подготовка объявлений kn.kz (продажа квартир в Алматы), собранных 04.12.2026.

Сбор: в браузере пройдены выдачи https://www.kn.kz/almaty/prodazha-kvartir по каждому из 8 районов и каждому
состоянию квартиры (фильтры district[] и state[], до 20 страниц на сочетание); из карточки выдачи взяты
комнаты, этаж/этажность, площадь, год постройки, материал стен, цена и название ЖК, координаты дома —
со страницы «Расположение» объявления (/card/map/<id>). Телефоны, имена и тексты продавцов не сохранялись.

Вход:  data/raw/kn_almaty_2026-12-04.txt (id;district;state;rooms;floor;floors_total;area;year;wall;price;lat;lon;zk)
Выход: data/kn_almaty_2026-12-04.csv — признаки в формате модели (стены и ремонт приведены к трём категориям).
"""
import csv
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
RAW = BASE / "data" / "raw" / "kn_almaty_2026-12-04.txt"
OUT = BASE / "data" / "kn_almaty_2026-12-04.csv"

WALL = {"монолитно-каркасный": "монолит", "монолитный": "монолит", "кирпичный": "кирпич",
        "панельный": "панель", "блочный": "кирпич"}            # деревянные дома не берём
RENOV = {"дорогой ремонт": "евроремонт", "хороший ремонт": "евроремонт",
         "косметический ремонт": "средний", "чистовая отделка": "средний",
         "без ремонта": "требует ремонта", "предчистовая отделка": "требует ремонта",
         "черновая отделка": "требует ремонта"}
NEED = ("rooms", "floor", "floors_total", "area", "year", "price", "lat", "lon")


def main():
    rows = list(csv.DictReader(RAW.open(encoding="utf-8"), delimiter=";"))
    out, skipped = [], {}
    for r in rows:
        wall = WALL.get(r["wall"].lower())
        reason = (not wall and "стены") or (r["state"] not in RENOV and "ремонт") or next((k for k in NEED if not r[k]), None)
        if reason:
            skipped[reason] = skipped.get(reason, 0) + 1
            continue
        out.append(dict(id=r["id"], district=r["district"], area=r["area"], rooms=min(int(r["rooms"]), 4),
                        floor=r["floor"], floors_total=r["floors_total"], year=r["year"], wall=wall,
                        renov=RENOV[r["state"]], price=r["price"], lat=r["lat"], lon=r["lon"], zk=r["zk"], source="kn.kz"))
    with OUT.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    print(f"подготовлено {len(out)} из {len(rows)}; пропущено: {skipped}")


if __name__ == "__main__":
    main()
