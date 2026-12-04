"""Ядро PropTech Platform (версия 2.1, СРО4): валидация входных данных и инференс.

Модель хранится в model.json (деревья градиентного бустинга в текстовом виде), а не в
pickle/joblib. Это та же модель, что и в браузере, поэтому сервер и Web-интерфейс дают
одинаковый прогноз, а загрузка не зависит от версии scikit-learn (исправление бага B-01).

Версия 2.1: проверка цены объявления (I-01), средние цены по районам (I-02), подбор ЖК по
бюджету на снимке объявлений Krisha.kz (I-06), форма «Напишите нам» (I-08).
Все формулы продублированы в template.html на JavaScript; совпадение проверяет
tests/consistency_test.py.
"""
import json
import math
import re
from pathlib import Path

import numpy as np
from pydantic import BaseModel, Field, field_validator, model_validator

BASE_DIR = Path(__file__).resolve().parent
M = json.loads((BASE_DIR / "model.json").read_text(encoding="utf-8"))
# v3.0: объединённый каталог объявлений из нескольких источников (tools/build_catalog.py);
# если его нет — снимок Krisha.kz от 22.11.2026, как в версии 2.x.
CATALOG_FILE = BASE_DIR / "data" / "catalog.json"
if not CATALOG_FILE.exists():
    CATALOG_FILE = BASE_DIR / "data" / "krisha_almaty_2026-11.json"
CATALOG = (json.loads(CATALOG_FILE.read_text(encoding="utf-8")) if CATALOG_FILE.exists()
           else {"meta": {}, "items": []})
CATALOG["meta"].setdefault("sources_text", "Krisha.kz · 22.11.2026 · {}".format(len(CATALOG["items"])))

CURRENT_YEAR = 2026
DISTRICTS = sorted(M["D"])
WALLS = sorted(M["W"])
RENOVATIONS = sorted(M["R"])

# Жёсткие границы ввода (совпадают с Web-формой).
# Нижняя граница площади (самая маленькая однокомнатная), самый старый год постройки и наибольшая
# этажность взяты из базы реальных объявлений после очистки. Проверяется тестом test_limits_match_database.
LIMITS = M.get("limits") or {"area": [17, 250], "year": [1960, CURRENT_YEAR], "floors": [1, 21], "area_per_room": 10}
# v3.0: итоговая модель хранит границы в model.json (их считает train_geo.py по базе объявлений kn.kz)
AREA_MIN, AREA_MAX = LIMITS["area"]
YEAR_MIN, YEAR_MAX = LIMITS["year"]
FLOORS_MIN, FLOORS_MAX = LIMITS["floors"]
MIN_AREA_PER_ROOM = LIMITS["area_per_room"]

# Диапазоны обучающей выборки: вне их прогноз выдаётся с предупреждением (B-04)
TRAIN_RANGES = {k: tuple(v) for k, v in (M.get("ranges") or {"area": (20, 200), "floors_total": (5, 25)}).items()}

# ---------- расположение (v3.0): признаки по координатам дома ----------
# Центр — площадь Республики; станции метро — из OpenStreetMap (11 станций линии 1, декабрь 2026).
CENTER = (43.2380, 76.9454)
METRO = [("Райымбек батыра", 43.271107, 76.9446607), ("Жибек Жолы", 43.2605, 76.9460314),
         ("Алмалы", 43.2520366, 76.9470949), ("Абая", 43.2425511, 76.9484505),
         ("Байконур", 43.2412376, 76.9288188), ("Театр им. М. Ауэзова", 43.2402649, 76.9170196),
         ("Алатау", 43.2384534, 76.8975512), ("Сайран", 43.2366213, 76.8768788),
         ("Москва", 43.2304852, 76.8673044), ("Сарыарка", 43.223714, 76.8582159),
         ("Бауыржан Момышулы", 43.2163954, 76.8378443)]
GEO_BOX = (43.10, 43.45, 76.65, 77.20)   # Алматы с пригородами: широта и долгота


def km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Расстояние по поверхности Земли (формула гаверсинуса), км."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


def geo_features(lat: float, lon: float) -> list[float]:
    """Признаки расположения: широта (чем южнее, тем ближе к горам), долгота, км до центра, км до метро."""
    return [js_round(lat, 5), js_round(lon, 5), js_round(km(lat, lon, *CENTER), 3),
            js_round(min(km(lat, lon, a, b) for _, a, b in METRO), 3)]


def nearest_metro(lat: float, lon: float) -> tuple[str, float]:
    name, a, b = min(METRO, key=lambda m: km(lat, lon, m[1], m[2]))
    return name, km(lat, lon, a, b)


LISTING_MAX = 5_000_000_000   # верхняя граница цены объявления, ₸ (I-01)
BUDGET_WINDOW = 4_000_000     # подбор ЖК: не дороже бюджета и не дешевле него более чем на 4 млн ₸ (I-06)


def js_round(x: float, nd: int = 0) -> float:
    """Округление как Math.round в JavaScript (половина — вверх), чтобы сервер и браузер совпадали."""
    f = 10 ** nd
    return math.floor(x * f + 0.5) / f


class Flat(BaseModel):
    district: str
    wall: str
    renov: str
    area: float = Field(ge=AREA_MIN, le=AREA_MAX)
    rooms: int = Field(ge=1, le=4)
    floor: int = Field(ge=1)
    floors_total: int = Field(ge=FLOORS_MIN, le=FLOORS_MAX)
    year: int = Field(ge=YEAR_MIN, le=YEAR_MAX)
    lat: float | None = Field(default=None, ge=GEO_BOX[0], le=GEO_BOX[1])   # точка на карте (необязательно)
    lon: float | None = Field(default=None, ge=GEO_BOX[2], le=GEO_BOX[3])

    @model_validator(mode="after")
    def check_consistency(self):
        # Неизвестная категория раньше вызывала KeyError и ответ 500 (B-02)
        for name, value, allowed in (("district", self.district, DISTRICTS),
                                     ("wall", self.wall, WALLS),
                                     ("renov", self.renov, RENOVATIONS)):
            if value not in allowed:
                raise ValueError(f"Недопустимое значение поля {name}: «{value}». "
                                 f"Допустимые: {', '.join(allowed)}.")
        # Раньше сервер принимал этаж выше этажности дома (B-03)
        if self.floor > self.floors_total:
            raise ValueError("Этаж не может быть больше этажности дома.")
        if self.area / self.rooms < MIN_AREA_PER_ROOM:
            raise ValueError(f"Площадь слишком мала для {self.rooms} комн.: "
                             f"нужно не менее {MIN_AREA_PER_ROOM} м² на комнату.")
        if (self.lat is None) != (self.lon is None):
            raise ValueError("Укажите обе координаты точки на карте (широту и долготу) или ни одной.")
        return self


class EstimateRequest(Flat):
    """Запрос /api/v1/predict: параметры квартиры и (необязательно) цена из объявления."""
    listing_price: float | None = None

    @field_validator("listing_price")
    @classmethod
    def check_listing_price(cls, v):
        if v is not None and not (0 < v <= LISTING_MAX):   # NaN и бесконечность тоже не проходят
            raise ValueError("Цена объявления должна быть больше 0 и не выше 5 млрд ₸.")
        return v


class Contact(BaseModel):
    """Форма «Напишите нам» в подвале сайта (I-08)."""
    name: str
    contact: str
    message: str

    @field_validator("name")
    @classmethod
    def check_name(cls, v):
        v = v.strip()
        if not 2 <= len(v) <= 60:
            raise ValueError("Укажите имя (от 2 до 60 символов).")
        return v

    @field_validator("contact")
    @classmethod
    def check_contact(cls, v):
        v = v.strip()
        if not (re.fullmatch(r"\S+@\S+\.\S+", v) or re.fullmatch(r"\+?[0-9 ()-]{10,18}", v)) or len(v) > 200:
            raise ValueError("Укажите e-mail или телефон (пример: name@mail.kz или +7 700 000 00 00).")
        return v

    @field_validator("message")
    @classmethod
    def check_message(cls, v):
        v = v.strip()
        if not 1 <= len(v) <= 1000:
            raise ValueError("Напишите сообщение (до 1000 символов).")
        return v


class Feedback(BaseModel):
    expected_price: float = Field(gt=0, le=5e9)
    comment: str = Field(min_length=1, max_length=500)
    email: str = Field(pattern=r"^\S+@\S+\.\S+$", max_length=200)
    estimate: float | None = None


def floor_pos(floor: int, floors_total: int) -> int:
    """0 — первый этаж, 1 — средний, 2 — последний (признак добавлен в v2, B-09)."""
    return 0 if floor == 1 else 2 if floor == floors_total else 1


def location(f: Flat) -> tuple[float, float]:
    """Точка, выбранная на карте, или «типичная» точка района (медиана координат объявлений района)."""
    return (f.lat, f.lon) if f.lat is not None else tuple(M["dloc"][f.district])


def to_vector(f: Flat) -> list[float]:
    base = [M["D"][f.district], f.area, f.rooms, floor_pos(f.floor, f.floors_total), f.floors_total,
            CURRENT_YEAR - f.year, M["W"][f.wall], M["R"][f.renov]]
    return base + geo_features(*location(f)) if M.get("geo") else base


def _predict_batch(X: np.ndarray, model: dict | None = None) -> np.ndarray:
    """Логарифм цены для матрицы признаков (n×8): обход всех деревьев векторно."""
    model = model or M
    s = np.full(len(X), model["init"], dtype=float)
    rows = np.arange(len(X))
    for T in model["trees"]:
        f, t, l, r, v = (np.asarray(T[k]) for k in ("f", "t", "l", "r", "v"))
        node = np.zeros(len(X), dtype=int)
        for _ in range(16):  # глубина деревьев не больше 8, запас с избытком
            feat = f[node]
            inner = feat >= 0
            if not inner.any():
                break
            go_left = X[rows, np.where(inner, feat, 0)] <= t[node]
            node = np.where(inner, np.where(go_left, l[node], r[node]), node)
        s += v[node]
    return s


def predict_log(x: list[float]) -> float:
    return float(_predict_batch(np.asarray([x], dtype=float))[0])


def groups() -> list[list[int]]:
    """Игроки для значений Шепли: каждый признак отдельно, а четыре признака расположения — одним игроком."""
    return M.get("groups") or [[i] for i in range(8)]


def shap_values(x: list[float]):
    """Точные значения Шепли по группам признаков (тот же алгоритм, что и в браузере)."""
    G = groups()
    n, N, nf = len(G), 1 << len(G), len(x)
    bg = np.asarray(M["bg"], dtype=float)
    xv = np.asarray(x, dtype=float)
    pm = ((np.arange(N)[:, None] >> np.arange(n)) & 1).astype(bool)   # N×игроки
    fmask = np.zeros((N, nf), dtype=bool)
    for j, g in enumerate(G):
        fmask[:, g] = pm[:, [j]]
    masks = pm
    data = np.where(fmask[:, None, :], xv[None, None, :], bg[None, :, :])  # N×bg×признаки
    v = _predict_batch(data.reshape(-1, nf)).reshape(N, len(bg)).mean(axis=1)
    fact = [math.factorial(k) for k in range(n + 1)]
    sizes = masks.sum(axis=1)
    phi = np.zeros(n)
    for i in range(n):
        without = ~masks[:, i]
        m = np.nonzero(without)[0]
        w = np.array([fact[k] * fact[n - k - 1] / fact[n] for k in sizes[m]])
        phi[i] = np.sum(w * (v[m | (1 << i)] - v[m]))
    return phi, float(v[0]), float(v[N - 1])


def warnings_for(f: Flat) -> list[str]:
    out = []
    lo, hi = TRAIN_RANGES["area"]
    if not lo <= f.area <= hi:
        out.append(f"Площадь вне диапазона обучающих данных ({lo}–{hi} м²): точность прогноза ниже.")
    lo, hi = TRAIN_RANGES["floors_total"]
    if not lo <= f.floors_total <= hi:
        out.append(f"Этажность вне диапазона обучающих данных ({lo}–{hi} этажей): точность прогноза ниже.")
    return out


def listing_verdict(price: float, interval: list[float], listing_price: float) -> dict:
    """Проверка цены объявления (I-01). Границы — уже рассчитанный 90%-й диапазон M.q.

    Ниже нижней границы → «below», внутри (границы включительно) → «fair», выше верхней → «above».
    Отклонение считается от прогнозной цены, в процентах с одним знаком после запятой.
    """
    lo, hi = interval
    dev = js_round((listing_price - price) / price * 100, 1)
    if listing_price < lo:
        code, text = "below", "Ниже рынка — стоит присмотреться (проверьте документы и состояние)"
    elif listing_price > hi:
        code, text = "above", f"Цена завышена на {int(js_round(dev))} % — есть смысл торговаться"
    else:
        code, text = "fair", "Соответствует рынку"
    return {"deviation_pct": dev, "verdict": text, "verdict_code": code}


def district_ppm(model: dict | None = None) -> dict[str, int]:
    """Средняя прогнозная цена за м² по району для «типичной» квартиры (I-02).

    Берётся фоновая выборка model["bg"] (те же 24 объекта, что и для SHAP), в каждой строке район
    заменяется на нужный, цена считается моделью и усредняется цена за м². Используется в train.py
    при экспорте модели; build_html.py берёт готовые значения из model.json.
    """
    model = model or M
    bg = np.asarray(model["bg"], dtype=float)
    out = {}
    for d in sorted(model["D"]):
        X = bg.copy()
        X[:, 0] = model["D"][d]
        if model.get("geo"):                       # v3.0: и точку — типичную для района
            X[:, 8:12] = geo_features(*model["dloc"][d])
        out[d] = int(js_round(float(np.mean(np.exp(_predict_batch(X, model)) / X[:, 1]))))
    return out


def district_position(price_per_sqm: float, district: str) -> dict:
    """Насколько цена за м² объекта выше или ниже средней по району (I-02)."""
    avg = M["district_ppm"][district]
    diff = js_round((price_per_sqm / avg - 1) * 100, 1)
    n = int(js_round(abs(diff)))
    text = ("на уровне среднего по району" if n == 0 else
            f"на {n} % {'дороже' if diff > 0 else 'дешевле'} среднего по району")
    return {"district": district, "avg_ppm": avg, "diff_pct": diff, "text": text}


# v3.0: соседние районы Алматы. Составлено по описаниям границ районов на сайтах акиматов
# (gov.kz): пр. Райымбека, реки Большая и Малая Алматинка, Каргалинка, ул. Фурманова, пр. аль-Фараби.
NEIGHBORS = {
    "Алатауский": ["Ауэзовский", "Наурызбайский", "Жетысуский", "Алмалинский"],
    "Алмалинский": ["Ауэзовский", "Бостандыкский", "Медеуский", "Жетысуский", "Алатауский"],
    "Ауэзовский": ["Алатауский", "Наурызбайский", "Алмалинский", "Бостандыкский"],
    "Бостандыкский": ["Ауэзовский", "Наурызбайский", "Алмалинский", "Медеуский"],
    "Жетысуский": ["Алатауский", "Алмалинский", "Медеуский", "Турксибский"],
    "Медеуский": ["Алмалинский", "Бостандыкский", "Жетысуский", "Турксибский"],
    "Наурызбайский": ["Алатауский", "Ауэзовский", "Бостандыкский"],
    "Турксибский": ["Жетысуский", "Медеуский"],
}
# Веса метрики сходства (подбор ближайших соседей, kNN): площадь важнее всего, затем год и цена.
SIM_W_AREA, SIM_W_YEAR, SIM_W_PRICE, SIM_YEAR_MISSING = 1.0, 0.5, 0.5, 0.25


def listing_distance(it: dict, budget: float, area: float | None = None, year: int | None = None) -> float:
    """Расстояние объявления до запроса клиента: чем меньше, тем похожее (метод ближайших соседей).

    d = |S − S₀| / S₀ + 0,5 · |Г − Г₀| / 10 + 0,5 · (Б − Ц) / Б, где S — площадь, Г — год постройки,
    Б — бюджет, Ц — цена объявления (Ц ≤ Б). Если год у объявления не указан, за него берётся 0,25.
    """
    d = 0.0
    if area:
        d += SIM_W_AREA * abs(it["a"] - area) / area
    if year:
        d += SIM_W_YEAR * abs(it["y"] - year) / 10 if it["y"] else SIM_YEAR_MISSING
    d += SIM_W_PRICE * (budget - it["p"]) / budget
    return d


def similarity_pct(d: float) -> int:
    return int(math.floor(100 * math.exp(-1.5 * d) + 0.5))


def _group(items, budget, area, year):
    groups: dict[str, dict] = {}
    for it in items:
        d = listing_distance(it, budget, area, year)
        g = groups.setdefault(it["z"], dict(name=it["z"], district=it["d"], prices=[], rooms=set(),
                                            areas=[], years=set(), from_price=False, best=None, d=None))
        g["prices"].append(it["p"]); g["rooms"].add(it["r"]); g["areas"].append(it["a"])
        if it["y"]:
            g["years"].add(it["y"])
        g["from_price"] |= it["ot"]
        if g["d"] is None or d < g["d"]:
            g["d"], g["best"] = d, it
    out = [dict(name=g["name"], district=g["district"], min_price=min(g["prices"]), max_price=max(g["prices"]),
                count=len(g["prices"]), rooms=sorted(g["rooms"]), area=[min(g["areas"]), max(g["areas"])],
                year=max(g["years"]) if g["years"] else None, from_price=g["from_price"],
                best=dict(area=g["best"]["a"], price=g["best"]["p"], year=g["best"]["y"], rooms=g["best"]["r"]),
                distance=g["d"], similarity=similarity_pct(g["d"]))
           for g in groups.values()]
    out.sort(key=lambda c: (c["distance"], c["name"]))
    return out


def match_complexes(budget: float, rooms: int | None = None, district: str | None = None,
                    window: float = BUDGET_WINDOW, items: list | None = None,
                    area: float | None = None, year: int | None = None) -> dict:
    """Жилые комплексы под бюджет, отсортированные по сходству с запросом клиента (I-06, v3.0).

    Подходят объявления с ценой в диапазоне [budget − window; budget]. Объявления группируются по ЖК,
    у каждого ЖК берётся самое похожее объявление, и ЖК сортируются по расстоянию listing_distance()
    (метод ближайших соседей): сначала те, где площадь и год ближе всего к запросу. Если указан район,
    в complexes попадают только ЖК этого района, а в nearby — ЖК соседних районов (NEIGHBORS).
    Дополнительно возвращается ближайшее предложение дороже бюджета.
    """
    items = CATALOG["items"] if items is None else items
    window = min(window, BUDGET_WINDOW)
    lo = budget - window

    def fit(it):
        return (rooms is None or it["r"] == rooms) and lo <= it["p"] <= budget

    main = [it for it in items if fit(it) and (district is None or it["d"] == district)]
    near_d = NEIGHBORS.get(district, []) if district else []
    near = [it for it in items if fit(it) and it["d"] in near_d]
    above = [it for it in items if (rooms is None or it["r"] == rooms)
             and (district is None or it["d"] == district) and it["p"] > budget]
    nxt = min(above, key=lambda it: it["p"]) if above else None
    return {"budget": round(budget), "range": [round(max(lo, 0)), round(budget)],
            "complexes": _group(main, budget, area, year), "nearby": _group(near, budget, area, year),
            "nearby_districts": near_d,
            "next_above": None if nxt is None else dict(name=nxt["z"], price=nxt["p"], extra=nxt["p"] - round(budget))}


def estimate(f: Flat, with_factors: bool = True) -> dict:
    x = to_vector(f)
    log_p = predict_log(x)
    price = math.exp(log_p)
    res = {
        "price": round(price),
        "price_per_sqm": round(price / f.area),
        "interval": [round(price * math.exp(M["q"][0])), round(price * math.exp(M["q"][1]))],
        "warnings": warnings_for(f),
    }
    if M.get("geo"):
        lat, lon = location(f)
        name, dm = nearest_metro(lat, lon)
        res["location"] = {"lat": lat, "lon": lon, "from_map": f.lat is not None, "km_center": js_round(km(lat, lon, *CENTER), 1),
                           "metro": name, "km_metro": js_round(dm, 1)}
    if "district_ppm" in M:
        res["district_compare"] = district_position(price / f.area, f.district)
    listing = getattr(f, "listing_price", None)
    if listing is not None:
        res |= listing_verdict(res["price"], res["interval"], listing)
    if with_factors:
        phi, base, full = shap_values(x)
        p0 = math.exp(base)
        scale = 0 if abs(full - base) < 1e-9 else (price - p0) / (full - base)
        names = ["district", "area", "rooms", "floor", "floors_total", "age", "wall", "renov", "location"][:len(phi)]
        res["typical_price"] = round(p0)
        res["factors"] = {k: round(v * scale) for k, v in zip(names, phi)}
    return res
