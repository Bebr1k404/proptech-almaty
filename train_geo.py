"""Итоговая модель PropTech Platform (v3.0): обучение на реальных объявлениях kn.kz с координатами домов.

Запуск:  python train_geo.py            → model.json, model.joblib, static_index.html, data/train_report.json

Признаки (12): район, площадь, комнаты, положение этажа, этажность, возраст дома, материал стен, ремонт
и четыре признака расположения — широта, долгота, км до центра (площадь Республики), км до ближайшей
станции метро. Целевая переменная — логарифм цены. Сравниваются: линейная регрессия, случайный лес,
градиентный бустинг без расположения и градиентный бустинг с расположением (итоговая модель).
"""
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import KFold, train_test_split

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import core  # noqa: E402
from build_html import render  # noqa: E402

DATA = BASE / "data" / "kn_almaty_2026-12-04.csv"
CUR = core.CURRENT_YEAR


def load() -> tuple[pd.DataFrame, dict]:
    df = pd.read_csv(DATA)
    rep = {"всего": len(df)}
    df = df.drop_duplicates(subset=["district", "area", "rooms", "floor", "floors_total", "year", "price", "lat", "lon"])
    rep["после удаления дубликатов"] = len(df)
    lo_lat, hi_lat, lo_lon, hi_lon = core.GEO_BOX
    df = df[(df.lat.between(lo_lat, hi_lat)) & (df.lon.between(lo_lon, hi_lon)) & df.district.isin(core.M["D"].keys())]
    df = df[(df.area >= 12) & (df.area <= 250) & (df.floor >= 1) & (df.floor <= df.floors_total) & (df.floors_total <= 40)
            & (df.year >= 1940) & (df.year <= CUR) & (df.area / df.rooms >= 8)]
    rep["после проверки значений"] = len(df)
    ppm = df.price / df.area
    lo, hi = np.percentile(ppm, [1, 99])
    df = df[(ppm >= lo) & (ppm <= hi)].copy()
    rep["после удаления выбросов цены за м² (1–99-й перцентиль)"] = len(df)
    df["age"] = CUR - df.year
    geo = np.array([core.geo_features(a, b) for a, b in zip(df.lat, df.lon)])
    df["dist_center"], df["dist_metro"] = geo[:, 2], geo[:, 3]
    return df.reset_index(drop=True), rep


def floor_pos(fl, ft):
    fl, ft = np.asarray(fl), np.asarray(ft)
    return np.where(fl == 1, 0, np.where(fl == ft, 2, 1))


def main():
    df, rep = load()
    print("очистка:", rep)
    tr, te = train_test_split(df, test_size=0.2, random_state=42, stratify=df.district)
    mean_log = float(np.log(tr.price.mean()))
    enc = {c: np.log(tr.groupby(c).price.mean()).to_dict() for c in ["district", "wall", "renov"]}
    for c, allowed in (("district", core.M["D"]), ("wall", core.M["W"]), ("renov", core.M["R"])):
        for k in allowed:
            enc[c].setdefault(k, mean_log)

    def X(d, geo=True):
        base = np.c_[d.district.map(enc["district"]), d.area, d.rooms, floor_pos(d.floor, d.floors_total),
                     d.floors_total, d.age, d.wall.map(enc["wall"]), d.renov.map(enc["renov"])]
        return np.c_[base, d.lat, d.lon, d.dist_center, d.dist_metro] if geo else base

    ytr, yte = np.log(tr.price.values), te.price.values

    # подбор параметров бустинга кросс-валидацией на обучающей части (тестовая часть не используется)
    grid = [dict(n_estimators=300, max_depth=4, learning_rate=0.06), dict(n_estimators=400, max_depth=5, learning_rate=0.05),
            dict(n_estimators=500, max_depth=6, learning_rate=0.04)]
    Xtr_g = X(tr)
    cv = []
    for prm in grid:
        sc = []
        for a, b in KFold(4, shuffle=True, random_state=0).split(Xtr_g):
            m = GradientBoostingRegressor(subsample=0.8, min_samples_leaf=8, random_state=42, **prm).fit(Xtr_g[a], ytr[a])
            sc.append(r2_score(np.exp(ytr[b]), np.exp(m.predict(Xtr_g[b]))))
        cv.append((prm, float(np.mean(sc))))
        print("CV", prm, round(cv[-1][1], 4))
    # из почти равных по точности (разница R² меньше 0,002) берём самую компактную модель: она быстрее в браузере
    top = max(c for _, c in cv)
    best, best_score = next((p, c) for p, c in cv if c >= top - 0.002)

    models = {
        "Linear Regression": (LinearRegression(), True),
        "Random Forest": (RandomForestRegressor(300, max_depth=14, min_samples_leaf=2, random_state=42, n_jobs=-1), True),
        "Gradient Boosting (без расположения)": (GradientBoostingRegressor(subsample=0.8, min_samples_leaf=8, random_state=42, **best), False),
        "Gradient Boosting": (GradientBoostingRegressor(subsample=0.8, min_samples_leaf=8, random_state=42, **best), True),
    }
    metrics = []
    for name, (m, geo) in models.items():
        m.fit(X(tr, geo), ytr)
        p = np.exp(m.predict(X(te, geo)))
        metrics.append(dict(name=name, r2=float(r2_score(yte, p)), mae=float(mean_absolute_error(yte, p)),
                            rmse=float(np.sqrt(mean_squared_error(yte, p))), mape=float(np.mean(np.abs(p - yte) / yte) * 100),
                            final=name == "Gradient Boosting"))
        print(f"{name:40s} R2={metrics[-1]['r2']:.3f} MAE={metrics[-1]['mae']:,.0f} MAPE={metrics[-1]['mape']:.1f}%")
    g = models["Gradient Boosting"][0]
    Xte = X(te)
    res = np.log(yte) - g.predict(Xte)
    q = np.quantile(res, [0.05, 0.95])

    trees = []
    for e in g.estimators_[:, 0]:
        t = e.tree_
        trees.append(dict(f=[int(max(i, -1)) for i in t.feature], t=[round(float(v), 7) for v in t.threshold],
                          l=t.children_left.tolist(), r=t.children_right.tolist(),
                          v=[round(float(v) * g.learning_rate, 6) for v in t.value[:, 0, 0]]))
    bg = np.round(X(tr.sample(32, random_state=1)), 5).tolist()

    # «типичная» точка района (медиана координат) и сетка 0,01° для определения района по точке на карте
    dloc = {d: [round(float(s.lat.median()), 5), round(float(s.lon.median()), 5)] for d, s in df.groupby("district")}
    names = sorted(core.M["D"])
    cell = df.assign(i=((df.lat - 43.0) / 0.01).astype(int), j=((df.lon - 76.5) / 0.01).astype(int))
    dgrid = {f"{i},{j}": names.index(s.district.mode()[0]) for (i, j), s in cell.groupby(["i", "j"])}

    one = df[df.rooms == 1]
    limits = {"area": [float(one.area.min()), 250], "year": [int(df.year.min()), CUR],
              "floors": [1, int(df.floors_total.max())], "area_per_room": 8}
    gm = metrics[-1]
    info = (f"Модель: градиентный бустинг над деревьями решений ({len(trees)} деревьев, глубина {best['max_depth']}), "
            f"целевая переменная — логарифм цены. Обучена на {len(df)} реальных объявлениях kn.kz о продаже квартир в Алматы "
            f"(декабрь 2026, координаты домов со страниц объявлений), обучение 80% / тест 20%. Кроме параметров квартиры "
            f"модель учитывает расположение: широту и долготу, расстояние до центра (площадь Республики) и до ближайшей "
            f"станции метро. Категориальные признаки закодированы Target Encoding. Цены в объявлениях — цены предложения, "
            f"а не сделок. Диапазон цены — 5–95-й перцентили ошибок на тесте. Объяснения — точные значения Шепли.")
    M = dict(trees=trees, init=round(float(g.init_.constant_[0][0]), 5), bg=bg, q=[round(float(v), 4) for v in q],
             D={k: round(v, 5) for k, v in enc["district"].items()}, W={k: round(v, 5) for k, v in enc["wall"].items()},
             R={k: round(v, 5) for k, v in enc["renov"].items()}, metrics=[m for m in metrics], info=info,
             source="real", geo=True, groups=[[0], [1], [2], [3], [4], [5], [6], [7], [8, 9, 10, 11]],
             center=list(core.CENTER), metro=[[a, b] for _, a, b in core.METRO], dloc=dloc, dgrid=dgrid, limits=limits,
             data=dict(listings=len(df), raw=rep["всего"], source="kn.kz", date="04.12.2026"),
             ranges={"area": [round(float(np.percentile(df.area, 1))), round(float(np.percentile(df.area, 99)))],
                     "floors_total": [int(np.percentile(df.floors_total, 1)), int(np.percentile(df.floors_total, 99))]})
    # внешняя проверка: объявления Krisha.kz и OLX.kz, которых модель не видела (точных координат у них нет,
    # поэтому берётся типичная точка района — как на сайте, когда точка на карте не поставлена)
    import data_loader
    ext, _ = data_loader.load_listings(BASE / "data" / "real_listings.csv")
    ext = ext[ext.district.isin(core.M["D"].keys())].copy()
    ext["lat"] = ext.district.map(lambda d: dloc[d][0]); ext["lon"] = ext.district.map(lambda d: dloc[d][1])
    g2 = np.array([core.geo_features(a, b) for a, b in zip(ext.lat, ext.lon)])
    ext["dist_center"], ext["dist_metro"] = g2[:, 2], g2[:, 3]
    pe = np.exp(core._predict_batch(np.asarray(X(ext), dtype=float), M)); ye = ext.price.values
    external = dict(listings=int(len(ext)), sources="Krisha.kz и OLX.kz", r2=float(r2_score(ye, pe)),
                    mape=float(np.mean(np.abs(pe - ye) / ye) * 100), median_ape=float(np.median(np.abs(pe - ye) / ye) * 100),
                    mae=float(mean_absolute_error(ye, pe)))
    M["external"] = external
    print("внешняя проверка на Krisha.kz и OLX.kz:", external)
    # индекс рынка — по всем источникам вместе
    allp = pd.concat([df[["district", "price", "area"]], ext[["district", "price", "area"]]])
    ppm = allp.price / allp.area
    by = ppm.groupby(allp.district).mean().sort_values()
    M["market"] = {"listings": int(len(allp)), "raw": rep["всего"], "avg_ppm": round(float(ppm.mean())),
                   "max": [by.index[-1], round(float(by.iloc[-1]))], "min": [by.index[0], round(float(by.iloc[0]))],
                   "period": "декабрь 2026", "sources": "kn.kz, Krisha.kz и OLX.kz",
                   "by_source": {"kn.kz": int(len(df)), "Krisha.kz и OLX.kz": int(len(ext))}}
    core.M = M
    M["district_ppm"] = core.district_ppm(M)

    def js(x):
        s = M["init"]
        for T in trees:
            n = 0
            while T["f"][n] >= 0:
                n = T["l"][n] if x[T["f"][n]] <= T["t"][n] else T["r"][n]
            s += T["v"][n]
        return s
    print("расхождение экспорта (sklearn сравнивает во float32):", max(abs(js(r) - g.predict([r])[0]) for r in Xte[:300]))
    # метрики итоговой модели считаются по экспортированной модели — той, что работает на сайте
    pj = np.exp(core._predict_batch(np.asarray(Xte, dtype=float), M))
    metrics[-1].update(r2=float(r2_score(yte, pj)), mae=float(mean_absolute_error(yte, pj)),
                       rmse=float(np.sqrt(mean_squared_error(yte, pj))), mape=float(np.mean(np.abs(pj - yte) / yte) * 100))
    res = np.log(yte) - np.log(pj)
    q = np.quantile(res, [0.05, 0.95])
    M["q"] = [round(float(v), 4) for v in q]
    print("итоговая модель (экспорт):", {k: round(v, 4) for k, v in metrics[-1].items() if k not in ("name", "final")})

    by_d = []
    pte = pj
    for d in names:
        k = (te.district == d).values
        by_d.append(dict(district=d, n=int(k.sum()), mape=round(float(np.mean(np.abs(pte[k] - yte[k]) / yte[k]) * 100), 1)))
    imp = dict(zip(["район", "площадь", "комнаты", "этаж", "этажность", "возраст", "стены", "ремонт",
                    "широта", "долгота", "до центра", "до метро"], np.round(g.feature_importances_, 4).tolist()))
    report = dict(external=external, market=M["market"], cleaning=rep, params=best, cv_r2=best_score, cv=[dict(params=p, r2=c) for p, c in cv], metrics=metrics, by_district=by_d, importance=imp,
                  limits=limits, trees=len(trees), q=M["q"], district_ppm=M["district_ppm"],
                  interval_coverage=float(np.mean((res >= q[0]) & (res <= q[1]))))
    (BASE / "data" / "train_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    (BASE / "model.json").write_text(json.dumps(M, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    joblib.dump(dict(model=g, enc=enc), BASE / "model.joblib")
    html = render(M)
    (BASE / "static_index.html").write_text(html, encoding="utf-8")
    print("model.json KB:", (BASE / "model.json").stat().st_size // 1024, "· важность:", imp)


if __name__ == "__main__":
    main()
