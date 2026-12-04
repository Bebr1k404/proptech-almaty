"""Модульные тесты улучшений версии 2.1: проверка цены объявления (I-01), средние по районам (I-02),
загрузчик реальных данных (I-03), подбор ЖК по бюджету (I-06), форма «Напишите нам» (I-08)."""
import json, sys
from pathlib import Path
import pytest
from pydantic import ValidationError
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import core
from data_loader import load_listings

BASE = dict(district="Медеуский", wall="монолит", renov="евроремонт",
            area=62, rooms=2, floor=5, floors_total=9, year=2016)


def est(**kw):
    return core.estimate(core.EstimateRequest(**(BASE | kw)), with_factors=False)


@pytest.fixture(scope="module")
def ctrl():
    r = est(); return r["price"], r["interval"]


# ---------- I-01: вердикт и отклонение ----------
@pytest.mark.parametrize("shift,code", [(-1, "below"), (0, "fair")])
def test_verdict_at_lower_bound(ctrl, shift, code):
    price, (lo, hi) = ctrl
    assert core.listing_verdict(price, [lo, hi], lo + shift)["verdict_code"] == code


@pytest.mark.parametrize("shift,code", [(0, "fair"), (1, "above")])
def test_verdict_at_upper_bound(ctrl, shift, code):
    price, (lo, hi) = ctrl
    assert core.listing_verdict(price, [lo, hi], hi + shift)["verdict_code"] == code


def test_verdict_texts(ctrl):
    price, iv = ctrl
    assert core.listing_verdict(price, iv, price * 0.5)["verdict"].startswith("Ниже рынка — стоит присмотреться")
    assert core.listing_verdict(price, iv, price)["verdict"] == "Соответствует рынку"
    assert core.listing_verdict(price, iv, price * 1.3)["verdict"] == "Цена завышена на 30 % — есть смысл торговаться"


@pytest.mark.parametrize("factor,expected", [(1.0, 0.0), (1.1, 10.0), (0.75, -25.0), (1.2346, 23.5)])
def test_deviation_pct(ctrl, factor, expected):
    price, iv = ctrl
    assert core.listing_verdict(price, iv, price * factor)["deviation_pct"] == expected


def test_bounds_come_from_model_interval(ctrl):
    # границы — это M.q (5-й и 95-й перцентили остатков), а не произвольные пороги
    import math
    price, (lo, hi) = ctrl
    assert abs(lo - price * math.exp(core.M["q"][0])) <= 1 and abs(hi - price * math.exp(core.M["q"][1])) <= 1


def test_estimate_with_listing_price():
    r = est(listing_price=100_000_000)
    assert r["verdict_code"] == "above" and r["deviation_pct"] > 0 and "торговаться" in r["verdict"]
    assert "verdict" not in est()  # без цены объявления поля вердикта нет


@pytest.mark.parametrize("bad", [0, -1, 5_000_000_001, float("nan"), float("inf")])
def test_listing_price_validation(bad):
    with pytest.raises(ValidationError) as e:
        core.EstimateRequest(**(BASE | dict(listing_price=bad)))
    assert "5 млрд" in str(e.value)


@pytest.mark.parametrize("ok", [1, 45_000_000, 5_000_000_000, None])
def test_listing_price_valid(ok):
    assert core.EstimateRequest(**(BASE | dict(listing_price=ok))).listing_price == ok


def test_control_object_unchanged():
    assert abs(est()["price"] - 60_091_983) <= 50


# ---------- I-02: средние по районам ----------
def test_district_ppm_all_positive_and_distinct():
    d = core.M["district_ppm"]
    assert sorted(d) == core.DISTRICTS and all(v > 0 for v in d.values()) and len(set(d.values())) == 8


def test_district_ppm_matches_current_model():
    assert core.district_ppm() == core.M["district_ppm"]  # хранится в model.json, пересчитывается той же функцией


def test_district_ppm_ordering_is_plausible():
    d = core.M["district_ppm"]
    assert d["Медеуский"] > d["Ауэзовский"] > d["Алатауский"]


def test_district_position():
    r = est(year=2023)["district_compare"]
    assert r["district"] == "Медеуский" and r["diff_pct"] > 0 and r["text"].endswith("дороже среднего по району")
    cheap = est(district="Алатауский", renov="требует ремонта", wall="панель", year=1970)["district_compare"]
    assert "дешевле" in cheap["text"]


# ---------- I-06: подбор ЖК ----------
@pytest.mark.parametrize("budget", [15e6, 30e6, 50e6, 83_628_924, 150e6])
def test_complexes_within_window(budget):
    r = core.match_complexes(budget)
    assert r["range"] == [round(budget - 4e6), round(budget)]
    for c in r["complexes"]:
        assert budget - 4e6 <= c["min_price"] <= c["max_price"] <= budget


def test_complexes_window_never_wider_than_4m():
    r = core.match_complexes(30e6, window=10e6)
    assert r["range"][0] == 26_000_000


def test_complexes_filters_and_next_above():
    r = core.match_complexes(30e6, rooms=2, district="Наурызбайский")
    assert all(c["rooms"] == [2] and c["district"] == "Наурызбайский" for c in r["complexes"])
    nxt = r["next_above"]
    assert nxt is None or nxt["price"] > 30e6 and nxt["extra"] == nxt["price"] - 30_000_000


def test_increasing_budget_changes_results():
    a = {c["name"] for c in core.match_complexes(30e6)["complexes"]}
    b = {c["name"] for c in core.match_complexes(35e6)["complexes"]}
    assert a and b and a != b


def test_catalog_is_real_snapshot():
    meta = core.CATALOG["meta"]
    # v3.0: каталог собран из нескольких источников (kn.kz, Krisha.kz, новостройки Krisha.kz, OLX.kz)
    assert meta["listings"] == len(core.CATALOG["items"]) >= 5000 and meta["sources"]["krisha"] >= 200 and meta["sources"]["kn"] >= 5000
    assert {it["s"] for it in core.CATALOG["items"]} == {"kn", "krisha", "krisha_nb", "olx"}
    assert len(meta["coords"]) >= 400   # координаты ЖК для карты «Где купить»
    assert {it["d"] for it in core.CATALOG["items"]} == set(core.DISTRICTS)


# ---------- I-08: форма «Напишите нам» ----------
def test_contact_validation():
    core.Contact(name="Аружан", contact="a@b.kz", message="Вопрос")
    core.Contact(name="Аружан", contact="+7 701 234 56 78", message="Вопрос")
    for bad in (dict(name="А"), dict(contact="abc"), dict(message="  "), dict(message="x" * 1001)):
        with pytest.raises(ValidationError):
            core.Contact(**(dict(name="Аружан", contact="a@b.kz", message="Вопрос") | bad))


# ---------- I-03: загрузчик CSV ----------
HEADER = "district,area,rooms,floor,floors_total,year,wall,renov,price"
DIST = core.DISTRICTS


def make_csv(tmp_path, rows, header=HEADER, name="d.csv"):
    p = tmp_path / name
    p.write_text(header + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return p


def good_rows(n=60):
    rows = []
    for i in range(n):
        area = 40 + i % 50
        rows.append(f"{DIST[i % 8]},{area},{1 + i % 3},{1 + i % 9},9,{1980 + i % 40},"
                    f"{['монолит', 'кирпич', 'панель'][i % 3]},{['евроремонт', 'средний', 'требует ремонта'][i % 3]},"
                    f"{area * (600_000 + 7_000 * (i % 40))}")
    return rows


def test_loader_correct_file(tmp_path):
    df, rep = load_listings(make_csv(tmp_path, good_rows()))
    assert rep["loaded"] == 60 and rep["kept"] == len(df) > 50 and "age" in df
    assert set(df.columns) >= {"district", "area", "rooms", "floor", "floors_total", "wall", "renov", "price"}


def test_loader_missing_column(tmp_path):
    p = make_csv(tmp_path, ["Медеуский,62,2,5,9,2016,монолит,евроремонт"],
                 header="district,area,rooms,floor,floors_total,year,wall,renov")
    with pytest.raises(ValueError, match="нет обязательных колонок: price"):
        load_listings(p)


def test_loader_wrong_column_name(tmp_path):
    p = make_csv(tmp_path, good_rows(), header=HEADER.replace("district", "raion"))
    with pytest.raises(ValueError, match="district"):
        load_listings(p)


def test_loader_invalid_district_dropped(tmp_path):
    rows = good_rows() + ["Есильский,62,2,5,9,2016,монолит,евроремонт,60000000",
                          "Медеуский,62,2,12,9,2016,монолит,евроремонт,60000000",
                          "Медеуский,62,2,5,9,2016,дерево,евроремонт,60000000"]
    _, rep = load_listings(make_csv(tmp_path, rows))
    assert rep["dropped"]["недопустимый район"] == 1
    assert rep["dropped"]["этаж вне диапазона 1…этажность"] == 1
    assert rep["dropped"]["недопустимый материал стен"] == 1


def test_loader_outliers_and_duplicates_dropped(tmp_path):
    rows = good_rows() + ["Медеуский,60,2,5,9,2016,монолит,евроремонт,6000000",       # 100 тыс. ₸/м² — выброс
                          "Медеуский,60,2,5,9,2016,монолит,евроремонт,900000000"]     # 15 млн ₸/м² — выброс
    rows += rows[:3]                                                                  # дубликаты
    df, rep = load_listings(make_csv(tmp_path, rows))
    assert rep["dropped"]["дубликаты"] == 3
    assert rep["dropped"]["выброс: цена за м² вне 1–99-го перцентиля"] >= 2
    ppm = df.price / df.area
    assert ppm.min() > 100_000 and ppm.max() < 15_000_000


def test_loader_template_examples_dropped(tmp_path):
    tpl = (Path(core.BASE_DIR) / "data" / "listings_template.csv").read_text(encoding="utf-8").splitlines()
    p = tmp_path / "t.csv"
    p.write_text("\n".join(tpl + [r + ",норм" for r in good_rows()]) + "\n", encoding="utf-8")
    _, rep = load_listings(p)
    assert rep["dropped"]["строка-пример из шаблона"] == 3


def test_loader_too_few_rows(tmp_path):
    with pytest.raises(ValueError, match="не менее 30"):
        load_listings(make_csv(tmp_path, good_rows(10)))


def test_loader_on_krisha_snapshot():
    df, rep = load_listings(Path(core.BASE_DIR) / "data" / "krisha_almaty_2026-11.csv")
    assert rep["kept"] >= 100 and set(df.district) == set(core.DISTRICTS)


def test_template_has_examples_only():
    lines = (Path(core.BASE_DIR) / "data" / "listings_template.csv").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 4 and all("пример, удалить" in l for l in lines[1:])
