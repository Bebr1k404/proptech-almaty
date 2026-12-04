"""Модульные тесты ядра PropTech Platform v2: валидация, прогноз, логика модели, SHAP."""
import math, random, sys, time
from pathlib import Path
import pytest
from pydantic import ValidationError
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import core

BASE = dict(district="Медеуский", wall="монолит", renov="евроремонт",
            area=62, rooms=2, floor=5, floors_total=9, year=2016)

def flat(**kw):
    return core.Flat(**(BASE | kw))

def price(**kw):
    return core.estimate(flat(**kw), with_factors=False)["price"]

# ---------- валидация (ТС-В) ----------
@pytest.mark.parametrize("kw", [
    dict(area=10), dict(area=300), dict(year=1940), dict(year=2030), dict(rooms=0), dict(rooms=5),
    dict(floor=0), dict(floors_total=34), dict(area=12), dict(floor=12, floors_total=9),
    dict(lat=43.0, lon=76.9), dict(lat=43.24),
    dict(district="Есильский"), dict(wall="дерево"), dict(renov="дизайнерский"),
    dict(area=20, rooms=4),
])
def test_invalid_input_rejected(kw):
    with pytest.raises(ValidationError):
        flat(**kw)

def test_valid_input_accepted():
    assert flat().area == 62

def test_error_message_is_human_readable():
    with pytest.raises(ValidationError) as e:
        flat(floor=12, floors_total=9)
    assert "этажности" in str(e.value)

# ---------- прогноз ----------
def test_control_object():
    # контрольный объект; итоговая модель v3.0 (реальные объявления kn.kz, расположение — типичное для района)
    assert abs(price() - 60_091_983) <= 50

def test_interval_contains_point_estimate():
    r = core.estimate(flat(), with_factors=False)
    assert r["interval"][0] < r["price"] < r["interval"][1]

@pytest.mark.parametrize("a,b,kw_a,kw_b", [
    ("area", "area", dict(area=50), dict(area=90)),
    ("district", "district", dict(district="Алатауский"), dict(district="Медеуский")),
    ("renov", "renov", dict(renov="требует ремонта"), dict(renov="евроремонт")),
    ("year", "year", dict(year=1965), dict(year=2024)),
    ("location", "location", dict(district="Бостандыкский", lat=43.20, lon=76.84), dict(district="Бостандыкский", lat=43.236, lon=76.935)),
    ("floor", "floor", dict(floor=1), dict(floor=5)),
])
def test_monotonic_dependencies(a, b, kw_a, kw_b):
    assert price(**kw_a) < price(**kw_b)

def test_last_floor_discount():
    assert price(floor=9, floors_total=9) < price(floor=5, floors_total=9)

def test_ood_warnings():
    lo, hi = core.TRAIN_RANGES["floors_total"]
    assert core.estimate(flat(floors_total=hi + 2, floor=2), with_factors=False)["warnings"]
    assert core.estimate(flat(area=230, rooms=4), with_factors=False)["warnings"]
    assert not core.estimate(flat(), with_factors=False)["warnings"]

def test_shap_efficiency():
    x = core.to_vector(flat())
    phi, base, full = core.shap_values(x)
    assert math.isclose(phi.sum(), full - base, abs_tol=1e-9)
    assert math.isclose(full, core.predict_log(x), abs_tol=1e-9)

def test_random_inputs_stable():
    rnd = random.Random(7)
    for _ in range(300):
        ft = rnd.randint(1, 21); rooms = rnd.randint(1, 4)
        f = core.Flat(district=rnd.choice(core.DISTRICTS), wall=rnd.choice(core.WALLS),
                      renov=rnd.choice(core.RENOVATIONS), area=round(rnd.uniform(max(17, rooms * 10), 250), 1),
                      rooms=rooms, floor=rnd.randint(1, ft), floors_total=ft, year=rnd.randint(1960, 2026))
        r = core.estimate(f, with_factors=False)
        assert 1e6 < r["price"] < 1e10 and r["interval"][0] < r["price"] < r["interval"][1]

def test_speed_under_2s():
    t = time.perf_counter(); core.estimate(flat()); assert time.perf_counter() - t < 2

def test_feedback_validation():
    core.Feedback(expected_price=80e6, comment="дорого", email="a@b.kz")
    for bad in (dict(expected_price=0), dict(comment=""), dict(email="abc"), dict(comment="x" * 501)):
        with pytest.raises(ValidationError):
            core.Feedback(**(dict(expected_price=80e6, comment="дорого", email="a@b.kz") | bad))


def test_location_changes_price_and_is_explained():
    """v3.0: точка на карте учитывается моделью, и её вклад виден в объяснении."""
    near = core.estimate(flat(district="Бостандыкский", lat=43.236, lon=76.935))
    far = core.estimate(flat(district="Бостандыкский", lat=43.20, lon=76.84))
    assert near["price"] > far["price"] and near["factors"]["location"] > far["factors"]["location"]
    assert near["location"]["from_map"] and near["location"]["km_metro"] < far["location"]["km_metro"]
    assert core.estimate(flat())["location"]["from_map"] is False
