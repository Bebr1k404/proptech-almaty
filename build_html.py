"""Собирает static_index.html из template.html без переобучения модели (v3.0).

В страницу встраиваются: модель (__MODEL__), каталог объявлений для подбора ЖК (__LISTINGS__),
соседние районы (__NEIGHBORS__), новостройки (__NEWBUILDS__), словарь переводов kk/en (__I18N__)
адрес сервера для версии на GitHub Pages (__API_URL__, переменная окружения PROPTECH_API_URL)
границы полей формы из базы объявлений (__LIMITS__) и индекс рынка по реальным объявлениям (__MARKET__).
Страница работает и без сервера: вход, история в аккаунте и объявления застройщиков включаются,
когда сервер доступен.
"""
import json
import os
from pathlib import Path

base = Path(__file__).resolve().parent
CATALOG = base / "data" / "catalog.json"
LISTINGS = base / "data" / "krisha_almaty_2026-11.json"
NEWBUILDS = base / "data" / "newbuilds.json"
I18N = base / "ui" / "i18n.json"


def _dump(obj) -> str:
    # </ внутри JSON не должен закрыть тег <script>
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def _load(p: Path, default):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def market_stats() -> dict:
    """Индекс рынка для первого экрана: цены по реальным объявлениям (а не прогнозы модели).

    Берутся объявления Krisha.kz и OLX.kz из data/real_listings.csv после той же очистки, что и
    для обучения (data_loader: дубликаты, пропуски, выбросы цены за м²).
    """
    import data_loader
    path = base / "data" / "real_listings.csv"
    if not path.exists():
        return {}
    raw = sum(1 for _ in path.open(encoding="utf-8")) - 1
    df, _ = data_loader.load_listings(path)
    ppm = df.price / df.area
    by = ppm.groupby(df.district).mean().sort_values()
    return {"listings": int(len(df)), "raw": raw, "avg_ppm": round(float(ppm.mean())),
            "max": [by.index[-1], round(float(by.iloc[-1]))], "min": [by.index[0], round(float(by.iloc[0]))],
            "period": "декабрь 2026", "sources": "Krisha.kz и OLX.kz"}


def render(M: dict, template: Path = base / "template.html", api_url: str | None = None) -> str:
    import core
    # каталог в странице хранится компактно (таблица названий ЖК + строки-массивы), браузер разворачивает его
    cat = core.CATALOG
    zn = sorted({it["z"] for it in cat["items"]})
    zi = {z: i for i, z in enumerate(zn)}
    dn = sorted({it["d"] for it in cat["items"]})
    sn = sorted({it.get("s", "") for it in cat["items"]})
    listings = {"meta": cat["meta"], "zk": zn, "dn": dn, "sn": sn,
                "rows": [[zi[it["z"]], dn.index(it["d"]), it["r"], it["a"], it["p"], it.get("y") or 0, int(bool(it.get("ot"))),
                          sn.index(it.get("s", ""))] for it in cat["items"]]}
    nb = _load(NEWBUILDS, {"meta": {}, "items": []})
    i18n = _load(I18N, {"kk": {}, "en": {}})
    api_url = os.environ.get("PROPTECH_API_URL", "") if api_url is None else api_url
    return (template.read_text(encoding="utf-8")
            .replace("__MODEL__", _dump(M)).replace("__LISTINGS__", _dump(listings))
            .replace("__NEIGHBORS__", _dump(core.NEIGHBORS)).replace("__NEWBUILDS__", _dump(nb))
            .replace("__I18N__", _dump(i18n)).replace("__API_URL__", _dump(api_url or ""))
            .replace("__LIMITS__", _dump(M.get("limits") or core.LIMITS))
            .replace("__MARKET__", _dump(M.get("market") or market_stats())))


if __name__ == "__main__":
    M = json.loads((base / "model.json").read_text(encoding="utf-8"))
    html = render(M)
    (base / "static_index.html").write_text(html, encoding="utf-8")
    print("static_index.html:", len(html) // 1024, "KB")
