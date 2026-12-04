"""Тесты базы данных v3.0 (db.py): аккаунты, сеансы, история, объявления застройщиков, модерация, каталог."""
import json, sys
from pathlib import Path
import pytest
from pydantic import ValidationError
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import core, db

NB = json.loads((core.BASE_DIR / "data" / "newbuilds.json").read_text(encoding="utf-8"))


@pytest.fixture()
def con(tmp_path, monkeypatch):
    monkeypatch.setenv("PROPTECH_ADMIN_EMAIL", "admin@proptech.kz")
    c = db.connect(tmp_path / "t.db"); db.seed(c, core.CATALOG, NB); return c


def reg(con, email="buyer@mail.kz", role="buyer", pw="password123"):
    return db.register(con, db.RegisterRequest(name="Тест", email=email, password=pw, role=role))


LST = dict(name="Тестовый ЖК", developer="ТОО Строй", district="Алатауский", status="construction",
           deadline="IV кв. 2027", price_from=25e6, url="https://example.kz")


def test_seed_loads_catalog_and_newbuilds(con):
    s = db.stats(con)
    assert s["catalog"] == len(core.CATALOG["items"]) and s["newbuilds"] == len(NB["items"]) > 0
    assert db.seed(con, core.CATALOG, NB)["seeded"] is False      # повторно не загружается


def test_catalog_from_db_gives_same_matching(con):
    a = core.match_complexes(38e6, rooms=2, district="Алатауский", area=54, year=2024)
    b = core.match_complexes(38e6, rooms=2, district="Алатауский", area=54, year=2024, items=db.catalog_items(con))
    assert [c["name"] for c in a["complexes"]] == [c["name"] for c in b["complexes"]]


def test_register_login_and_token(con):
    r = reg(con)
    assert r["user"]["role"] == "buyer" and db.user_by_token(con, r["token"])["email"] == "buyer@mail.kz"
    r2 = db.login(con, db.LoginRequest(email="BUYER@mail.kz", password="password123"))
    assert db.user_by_token(con, r2["token"])["id"] == r["user"]["id"]


def test_password_is_not_stored_in_plain_text(con):
    reg(con, pw="secret-pass-1")
    row = con.execute("SELECT pw_hash, salt FROM users").fetchone()
    assert "secret-pass-1" not in row["pw_hash"] and len(row["pw_hash"]) == 64 and len(row["salt"]) == 32
    assert con.execute("SELECT COUNT(*) FROM sessions WHERE length(token_hash)=64").fetchone()[0] == 1


def test_wrong_password_and_duplicate_email(con):
    reg(con)
    with pytest.raises(db.DBError) as e:
        db.login(con, db.LoginRequest(email="buyer@mail.kz", password="wrong-pass"))
    assert e.value.code == 401
    with pytest.raises(db.DBError) as e:
        reg(con)
    assert e.value.code == 409


@pytest.mark.parametrize("bad", [dict(email="not-an-email"), dict(password="short"), dict(name="A"), dict(role="admin")])
def test_register_validation(bad):
    with pytest.raises(ValidationError):
        db.RegisterRequest(**(dict(name="Тест", email="a@b.kz", password="password123", role="buyer") | bad))


def test_logout_invalidates_token(con):
    r = reg(con); db.logout(con, r["token"]); assert db.user_by_token(con, r["token"]) is None


def test_history_saved_deduplicated_and_cleared(con):
    u = reg(con)["user"]
    it = dict(d="Алатауский", a=54, rooms=2, y=2024, fl=4, ft=9, w="кирпич", r="евроремонт", P=37_765_253)
    db.add_history(con, u["id"], db.HistoryItem(**it, t=1))
    db.add_history(con, u["id"], db.HistoryItem(**(it | dict(a=60, P=4e7)), t=2))
    db.add_history(con, u["id"], db.HistoryItem(**it, t=3))            # те же параметры — запись поднимается наверх
    h = db.get_history(con, u["id"])
    assert len(h) == 2 and h[0]["a"] == 54 and h[1]["a"] == 60
    other = reg(con, "other@mail.kz")["user"]
    assert db.get_history(con, other["id"]) == []                     # история видна только владельцу
    assert db.clear_history(con, u["id"]) == 2 and db.get_history(con, u["id"]) == []


def test_history_keeps_last_50(con):
    u = reg(con)["user"]
    for i in range(55):
        db.add_history(con, u["id"], db.HistoryItem(d="Медеуский", a=40 + i, rooms=2, y=2016, fl=5, ft=9,
                                                    w="монолит", r="евроремонт", P=5e7, t=i))
    assert len(db.get_history(con, u["id"])) == 50


def test_buyer_cannot_post_listing(con):
    buyer = reg(con)["user"]
    with pytest.raises(db.DBError) as e:
        db.add_listing(con, buyer, db.ListingRequest(**LST))
    assert e.value.code == 403


def test_listing_moderation_flow(con):
    dev = reg(con, "dev@mail.kz", "developer")["user"]
    admin = reg(con, "admin@proptech.kz")["user"]
    assert admin["role"] == "admin"
    lst = db.add_listing(con, dev, db.ListingRequest(**LST))
    assert lst["status_moderation"] == "pending" and lst["deadline_sort"] == 2028.0
    assert all(x["name"] != "Тестовый ЖК" for x in db.newbuilds(con))    # до проверки не показывается
    with pytest.raises(db.DBError):
        db.moderate(con, dev, lst["id"], "approved")                    # застройщик сам себя не одобрит
    assert [x["id"] for x in db.admin_listings(con, admin)] == [lst["id"]]
    db.moderate(con, admin, lst["id"], "approved")
    nb = [x for x in db.newbuilds(con) if x["name"] == "Тестовый ЖК"]
    assert len(nb) == 1 and nb[0]["source"] == "developer"
    assert db.my_listings(con, dev["id"])[0]["status"] == "approved"


@pytest.mark.parametrize("bad", [dict(district="Есильский"), dict(status="plan"), dict(deadline=None),
                                 dict(price_from=0), dict(ppm_from=10), dict(url="x")])
def test_listing_validation(bad):
    with pytest.raises(ValidationError):
        db.ListingRequest(**(LST | bad))


@pytest.mark.parametrize("s,v", [("IV кв. 2027", 2028.0), ("2 кв. 2028", 2028.5), ("2026", 2026.0), ("Q1 2029", 2029.25), (None, None)])
def test_deadline_sort(s, v):
    assert db._deadline_sort(s) == v


def test_neighbors_symmetric():
    for d, ns in core.NEIGHBORS.items():
        assert d in core.DISTRICTS and all(d in core.NEIGHBORS[n] for n in ns)


def test_knn_prefers_similar_area_and_district():
    r = core.match_complexes(38e6, rooms=2, district="Алатауский", area=54, year=2024)
    assert all(c["district"] == "Алатауский" for c in r["complexes"])
    assert all(c["district"] in core.NEIGHBORS["Алатауский"] for c in r["nearby"])
    d = [c["distance"] for c in r["complexes"]]
    assert d == sorted(d) and abs(r["complexes"][0]["best"]["area"] - 54) <= 5
    names = [c["name"] for c in r["complexes"]]
    assert names.index("Arena City. Sport") < names.index("Болашак")   # 51 м² выше, чем 73 м²


def test_newbuilds_data_from_krisha():
    items = NB["items"]
    assert len(items) >= 90 and {x["status"] for x in items} == {"construction", "done"}
    assert all(x["district"] in core.DISTRICTS for x in items)
    built = [x for x in items if x["status"] == "construction"]
    assert sum(1 for x in built if x["deadline"] and x["developer"]) >= 0.9 * len(built)


def test_real_listings_file_for_training():
    from data_loader import load_listings
    df, rep = load_listings(core.BASE_DIR / "data" / "real_listings.csv")
    assert len(df) >= 300                        # порог, названный в отчёте СРО4


def test_limits_match_database():
    """Границы формы взяты из базы реальных объявлений kn.kz после очистки (v3.0)."""
    import train_geo
    df, _ = train_geo.load()
    assert core.AREA_MIN == df[df.rooms == 1].area.min()
    assert core.YEAR_MIN == df.year.min() and core.FLOORS_MAX == df.floors_total.max()


def test_market_base_and_admin_users(tmp_path):
    con = db.connect(str(tmp_path / "m.db"))
    r = db.seed_market(con, core.BASE_DIR / "data" / "kn_almaty_2026-12-04.csv", core.BASE_DIR / "data" / "real_listings.csv")
    assert r["seeded"] and r["rows"] > 11000
    st = db.market_stats(con)
    assert st["listings"] == r["rows"] and len(st["by_district"]) == 8 and st["avg_ppm"] > 300_000
    assert db.market_stats(con, "Медеуский")["listings"] < st["listings"]
    assert {x["source"] for x in st["by_source"]} == {"kn.kz", "krisha.kz", "olx.kz"}
    u = db.register(con, db.RegisterRequest(name="Застройщик", email="d@mail.kz", password="password123", role="developer"))["user"]
    with pytest.raises(db.DBError):
        db.admin_users(con, u)
    db.register(con, db.RegisterRequest(name="Покупатель", email="b@mail.kz", password="password123", role="buyer"))
    a = u | {"role": "admin"}
    res = db.admin_users(con, a)
    assert res["counts"] == {"buyer": 1, "developer": 1, "admin": 0} and res["total"] == 2


def test_parallel_requests_share_one_connection(tmp_path):
    """Параллельные запросы (как в FastAPI) к одному подключению не ломают SQLite."""
    import threading
    con = db.connect(str(tmp_path / "t.db"))
    r = db.register(con, db.RegisterRequest(name="Тест", email="t@mail.kz", password="password123", role="buyer"))
    errors = []

    def work(k):
        try:
            for i in range(40):
                assert db.user_by_token(con, r["token"])["email"] == "t@mail.kz"
                db.add_history(con, r["user"]["id"], db.HistoryItem(d="Алатауский", a=40 + k + i / 100, rooms=2, y=2020, fl=2, ft=9,
                                                                   w="кирпич", r="средний", P=30_000_000))
                db.stats(con)
        except Exception as e:  # noqa: BLE001
            errors.append(repr(e))
    ts = [threading.Thread(target=work, args=(k,)) for k in range(8)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert not errors and len(db.get_history(con, r["user"]["id"])) == 50
