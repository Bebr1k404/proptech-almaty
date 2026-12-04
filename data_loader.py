"""Загрузчик реальных объявлений для обучения модели (PropTech Platform 2.1, улучшение I-03).

Используется командой  python train.py --data path.csv  и тестами (tests/test_v21.py).
Колонки CSV: district, area, rooms, floor, floors_total, year, wall, renov, price (+ любые другие,
например note — они игнорируются). Подробно о сборе данных — data/README.md.
"""
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

REQUIRED = ["district", "area", "rooms", "floor", "floors_total", "year", "wall", "renov", "price"]
DISTRICTS = ["Алатауский", "Алмалинский", "Ауэзовский", "Бостандыкский",
             "Жетысуский", "Медеуский", "Наурызбайский", "Турксибский"]
WALLS = ["кирпич", "монолит", "панель"]
RENOVATIONS = ["евроремонт", "средний", "требует ремонта"]
CURRENT_YEAR = 2026
MIN_ROWS = 30  # меньше — обучать бессмысленно


def _reason(r) -> str | None:
    """Причина, по которой строка отбрасывается, или None, если строка корректна."""
    if "пример" in str(r.get("note", "")).lower():
        return "строка-пример из шаблона"
    if any(pd.isna(r[c]) or str(r[c]).strip() == "" for c in REQUIRED):
        return "пустые значения"
    if r["district"] not in DISTRICTS:
        return "недопустимый район"
    if r["wall"] not in WALLS:
        return "недопустимый материал стен"
    if r["renov"] not in RENOVATIONS:
        return "недопустимое состояние ремонта"
    try:
        area, rooms, floor, ft, year, price = (float(r[c]) for c in
                                               ("area", "rooms", "floor", "floors_total", "year", "price"))
    except (TypeError, ValueError):
        return "нечисловое значение"
    if not 15 <= area <= 250:
        return "площадь вне 15–250 м²"
    if rooms < 1 or rooms != int(rooms):
        return "некорректное число комнат"
    if not (1 <= ft <= 40 and ft == int(ft)):
        return "этажность вне 1–40"
    if not (1 <= floor <= ft and floor == int(floor)):
        return "этаж вне диапазона 1…этажность"
    if not (1960 <= year <= CURRENT_YEAR and year == int(year)):
        return f"год постройки вне 1960–{CURRENT_YEAR}"
    if price <= 0:
        return "цена не больше 0"
    if area / min(rooms, 4) < 10:
        return "меньше 10 м² на комнату"
    return None


def load_listings(path: str | Path) -> tuple[pd.DataFrame, dict]:
    """Читает и очищает CSV. Возвращает (таблица для обучения, отчёт).

    Порядок очистки: проверка колонок → проверка значений по строкам → дубликаты →
    выбросы по цене за м² (вне 1–99-го перцентиля).
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Файл с данными не найден: {path}")
    raw = pd.read_csv(path, encoding="utf-8-sig", dtype=str, keep_default_na=False)
    raw.columns = [c.strip() for c in raw.columns]
    missing = [c for c in REQUIRED if c not in raw.columns]
    if missing:
        raise ValueError(f"В файле нет обязательных колонок: {', '.join(missing)}. "
                         f"Нужны: {', '.join(REQUIRED)}.")
    for c in ("district", "wall", "renov"):
        raw[c] = raw[c].str.strip()
    dropped: Counter = Counter()
    keep = []
    for _, r in raw.iterrows():
        why = _reason(r)
        if why:
            dropped[why] += 1
        else:
            keep.append(r)
    df = pd.DataFrame(keep, columns=raw.columns) if keep else pd.DataFrame(columns=raw.columns)
    df = df[REQUIRED].copy()
    for c in ("area", "price"):
        df[c] = df[c].astype(float)
    for c in ("rooms", "floor", "floors_total", "year"):
        df[c] = df[c].astype(float).astype(int)
    capped = int((df.rooms > 4).sum())
    df["rooms"] = df.rooms.clip(upper=4)  # в модели «4+» — одна категория

    n0 = len(df)
    df = df.drop_duplicates().reset_index(drop=True)
    if n0 - len(df):
        dropped["дубликаты"] += n0 - len(df)

    if len(df):
        ppm = df.price / df.area
        lo, hi = np.percentile(ppm, [1, 99])
        out = (ppm < lo) | (ppm > hi)
        if out.any():
            dropped["выброс: цена за м² вне 1–99-го перцентиля"] += int(out.sum())
        df = df[~out].reset_index(drop=True)
    df["age"] = CURRENT_YEAR - df.year
    report = dict(file=str(path), loaded=len(raw), kept=len(df), dropped=dict(dropped),
                  dropped_total=sum(dropped.values()), rooms_capped=capped)
    if len(df) < MIN_ROWS:
        raise ValueError(f"После очистки осталось {len(df)} строк — для обучения нужно не менее {MIN_ROWS}. "
                         f"Отброшено: {dict(dropped)}")
    return df, report


def print_report(rep: dict) -> None:
    print(f"Загрузка данных: {rep['file']}")
    print(f"  строк в файле:   {rep['loaded']}")
    print(f"  отброшено:       {rep['dropped_total']}")
    for why, n in sorted(rep["dropped"].items(), key=lambda z: -z[1]):
        print(f"    – {why}: {n}")
    if rep["rooms_capped"]:
        print(f"  комнат больше 4 → категория «4+»: {rep['rooms_capped']}")
    print(f"  осталось для обучения: {rep['kept']}")
