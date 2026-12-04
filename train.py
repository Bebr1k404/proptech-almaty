"""PropTech Platform: данные, обучение, оценка, экспорт модели.

Запуск:
  python train.py                       # синтетический датасет (как в СРО3–СРО4), обновляет model.json и static_index.html
  python train.py --data listings.csv   # обучение на реальных объявлениях (формат — data/README.md)
  python train.py --stats-only          # без переобучения: пересчитать средние по районам в model.json и пересобрать страницу
  --out DIR                             # куда сохранить model.json / model.joblib / static_index.html (по умолчанию — папка проекта)

ВАЖНО: без --data датасет синтетический (параметры заданы по ориентирам рынка Алматы).
"""
import argparse, json, sys
from pathlib import Path
import numpy as np, pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
ap = argparse.ArgumentParser(description="Обучение модели PropTech Platform")
ap.add_argument("--data", help="CSV с реальными объявлениями (district, area, rooms, floor, floors_total, year, wall, renov, price)")
ap.add_argument("--stats-only", action="store_true", help="не переобучать: только пересчитать district_ppm и собрать страницу")
ap.add_argument("--out", default=str(BASE), help="папка для результатов")
args, _ = ap.parse_known_args()  # parse_known_args: скрипт также исполняется из extras.py
OUT = Path(args.out); OUT.mkdir(parents=True, exist_ok=True)

import core  # noqa: E402  (district_ppm — та же функция, что использует сервер)
from build_html import render  # noqa: E402


def save(M):
    (OUT / "model.json").write_text(json.dumps(M, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")  # формат v2
    html = render(M)
    (OUT / "static_index.html").write_text(html, encoding="utf-8"); print("html KB:", len(html) // 1024)
    return html


if args.stats_only:
    M = json.loads((BASE / "model.json").read_text(encoding="utf-8"))
    M["district_ppm"] = core.district_ppm(M)
    M.setdefault("source", "synthetic")
    print("Средняя прогнозная цена за м² по районам:", M["district_ppm"])
    html = save(M)
    sys.exit(0)

import joblib  # noqa: E402
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor  # noqa: E402
from sklearn.linear_model import LinearRegression  # noqa: E402
from sklearn.model_selection import train_test_split  # noqa: E402
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score  # noqa: E402

rng = np.random.default_rng(42)
DIST = {"Медеуский": 1.25e6, "Бостандыкский": 1.15e6, "Алмалинский": 1.0e6, "Ауэзовский": 0.82e6,
        "Жетысуский": 0.78e6, "Наурызбайский": 0.68e6, "Турксибский": 0.70e6, "Алатауский": 0.62e6}
WALL = {"монолит": 1.06, "кирпич": 1.03, "панель": 0.94}
REN = {"требует ремонта": 0.88, "средний": 1.0, "евроремонт": 1.12}

def generate(n=8000):
    d = rng.choice(list(DIST), n); w = rng.choice(list(WALL), n, p=[.4, .25, .35]); r = rng.choice(list(REN), n, p=[.2, .45, .35])
    area = np.clip(rng.lognormal(np.log(55), .35, n), 20, 250)
    rooms = np.clip(np.round(area / 28 + rng.normal(0, .5, n)), 1, 4).astype(int)
    ft = rng.integers(5, 26, n); fl = (rng.random(n) * ft).astype(int) + 1
    age = np.clip(rng.gamma(2.5, 9, n).astype(int), 0, 66)
    ppm = (np.array([DIST[k] for k in d]) * np.array([WALL[k] for k in w]) * np.array([REN[k] for k in r])
           * (area / 60) ** -0.06 * np.exp(-0.007 * age) * np.where(age <= 5, 1.05, 1)
           * np.where((fl == 1) | (fl == ft), 0.95, 1) * np.exp(rng.normal(0, .08, n)))
    return pd.DataFrame(dict(district=d, area=area, rooms=rooms, floor=fl, floors_total=ft, age=age,
                             wall=w, renov=r, price=ppm * area))

if args.data:  # I-03: реальные объявления вместо generate()
    from data_loader import load_listings, print_report
    df, report = load_listings(args.data); print_report(report)
    source = f"{len(df)} реальных объявлений (файл {Path(args.data).name})"
    source_note = ("Данные — реальные объявления (цены предложения, а не сделок), поэтому метрики отражают "
                   "точность относительно цен в объявлениях.")
else:
    df = generate()
    source = f"{len(df)} объектов, данные синтетические"
    source_note = ("Датасет синтетический: параметры заданы по ориентирам рынка Алматы, поэтому метрики "
                   "демонстрируют работу конвейера, а не точность на реальном рынке.")
tr, te = train_test_split(df, test_size=.2, random_state=42)
enc = {c: np.log(tr.groupby(c).price.mean()).to_dict() for c in ["district", "wall", "renov"]}  # Target Encoding
# категория, которой нет в обучающей части (возможно на малых реальных выборках), получает среднее значение
for c, allowed in (("district", list(DIST)), ("wall", list(WALL)), ("renov", list(REN))):
    mean_log = float(np.log(tr.price.mean()))
    for k in allowed:
        enc[c].setdefault(k, mean_log)
cols = ["district", "area", "rooms", "floor", "floors_total", "age", "wall", "renov"]
def floor_pos(fl, ft):
    """Положение этажа: 0 — первый, 1 — средний, 2 — последний (СРО4, исправление B-09)."""
    fl, ft = np.asarray(fl), np.asarray(ft)
    return np.where(fl == 1, 0, np.where(fl == ft, 2, 1))
def X(d):
    return np.c_[d.district.map(enc["district"]), d.area, d.rooms, floor_pos(d.floor, d.floors_total), d.floors_total, d.age,
                 d.wall.map(enc["wall"]), d.renov.map(enc["renov"])]
Xtr, Xte, ytr, yte = X(tr), X(te), np.log(tr.price), te.price.values
models = {"Linear Regression": LinearRegression(),
          "Random Forest": RandomForestRegressor(100, max_depth=8, random_state=42, n_jobs=-1),
          "Gradient Boosting": GradientBoostingRegressor(n_estimators=70, max_depth=3, learning_rate=.15, subsample=.8, random_state=42)}
metrics = []
for name, m in models.items():
    m.fit(Xtr, ytr); p = np.exp(m.predict(Xte))
    metrics.append(dict(name=name, r2=r2_score(yte, p), mae=mean_absolute_error(yte, p),
                        rmse=float(np.sqrt(mean_squared_error(yte, p))), final=name == "Gradient Boosting"))
    print(f"{name:20s} R2={metrics[-1]['r2']:.3f} MAE={metrics[-1]['mae']:,.0f} RMSE={metrics[-1]['rmse']:,.0f}")
g = models["Gradient Boosting"]
q = np.quantile(np.log(yte) - g.predict(Xte), [.05, .95])
trees = []
for e in g.estimators_[:, 0]:
    t = e.tree_
    trees.append(dict(f=[int(max(i, -1)) for i in t.feature], t=[round(float(v), 3) for v in t.threshold],
                      l=t.children_left.tolist(), r=t.children_right.tolist(),
                      v=[round(float(v) * g.learning_rate, 4) for v in t.value[:, 0, 0]]))
bg = X(tr.sample(min(24, len(tr)), random_state=1)).round(3).tolist()
info = (f"Модель: градиентный бустинг над деревьями решений ({len(trees)} деревьев, глубина 3), целевая переменная — логарифм цены. "
        f"Категориальные признаки (район, стены, ремонт) закодированы Target Encoding. Выборка: {source}, "
        f"обучение 80% / тест 20%. {source_note} Диапазон цены — 5–95-й перцентили остатков на тесте. "
        f"Объяснения — точные значения Шепли (SHAP), вычисляются в браузере.")
M = dict(trees=trees, init=round(float(g.init_.constant_[0][0]), 4), bg=bg, q=[round(float(v), 4) for v in q],
         D={k: round(v, 4) for k, v in enc["district"].items()}, W={k: round(v, 4) for k, v in enc["wall"].items()},
         R={k: round(v, 4) for k, v in enc["renov"].items()}, metrics=metrics, info=info,
         source="real" if args.data else "synthetic")
M["district_ppm"] = core.district_ppm(M)  # I-02: средние по районам считаются той же моделью
# проверка: экспорт в JS-формате даёт тот же прогноз, что и sklearn
def js(x):
    s = M["init"]
    for T in trees:
        n = 0
        while T["f"][n] >= 0: n = T["l"][n] if x[T["f"][n]] <= T["t"][n] else T["r"][n]
        s += T["v"][n]
    return s
print("check export diff:", max(abs(js(r) - g.predict([r])[0]) for r in Xte[:200]))
print("Средняя прогнозная цена за м² по районам:", M["district_ppm"])
joblib.dump(dict(model=g, enc=enc), OUT / "model.joblib")
html = save(M)
