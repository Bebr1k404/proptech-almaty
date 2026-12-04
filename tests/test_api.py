"""Тесты REST API (нужны fastapi и httpx: pip install -r requirements.txt)."""
import sys
from pathlib import Path
import pytest
pytest.importorskip("fastapi"); pytest.importorskip("httpx")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
import core
import main

c = TestClient(main.app)
BASE = dict(district="Медеуский", wall="монолит", renov="евроремонт", area=62, rooms=2, floor=5, floors_total=9, year=2016)

def test_health():
    assert c.get("/api/v1/health").json()["status"] == "ok"

def test_predict_ok():
    r = c.post("/api/v1/predict", json=BASE); assert r.status_code == 200 and r.json()["price"] > 0

@pytest.mark.parametrize("bad", [dict(floor=12), dict(district="Есильский"), dict(area=20, rooms=4)])
def test_predict_bad_is_422_not_500(bad):
    r = c.post("/api/v1/predict", json=BASE | bad); assert r.status_code == 422 and r.json()["details"]

def test_feedback_saved(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "FEEDBACK_FILE", tmp_path / "fb.jsonl")
    r = c.post("/api/v1/feedback", json=dict(expected_price=8e7, comment="дорого", email="a@b.kz"))
    assert r.status_code == 200 and (tmp_path / "fb.jsonl").read_text(encoding="utf-8").count("\n") == 1


# ---------- версия 2.1 ----------
def test_predict_with_listing_price():
    r = c.post("/api/v1/predict?factors=false", json=BASE | dict(listing_price=100_000_000)).json()
    assert r["verdict_code"] == "above" and r["deviation_pct"] > 0 and "торговаться" in r["verdict"]
    assert r["district_compare"]["district"] == "Медеуский"


@pytest.mark.parametrize("bad", [0, -5, 6_000_000_000])
def test_predict_bad_listing_price_is_422(bad):
    r = c.post("/api/v1/predict", json=BASE | dict(listing_price=bad))
    assert r.status_code == 422 and any("5 млрд" in m for m in r.json()["details"])


def test_districts_and_complexes():
    assert len(c.get("/api/v1/districts").json()) == 8
    r = c.get("/api/v1/complexes", params=dict(budget=30_000_000)).json()
    assert r["range"] == [26_000_000, 30_000_000] and r["complexes"] and "nearby" in r


def test_contact_saved(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "CONTACT_FILE", tmp_path / "c.jsonl")
    assert c.post("/api/v1/contact", json=dict(name="Аружан", contact="a@b.kz", message="Вопрос")).status_code == 200
    assert c.post("/api/v1/contact", json=dict(name="А", contact="x", message="")).status_code == 422


# ---------- версия 3.0: аккаунты, история, объявления застройщиков, kNN ----------
import db as _db


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("PROPTECH_ADMIN_EMAIL", "admin@proptech.kz")
    con = _db.connect(tmp_path / "api.db"); _db.seed(con, main.core.CATALOG, {"items": []})
    monkeypatch.setattr(main, "CON", con); return con


def _reg(email, role="buyer"):
    r = c.post("/api/v1/auth/register", json=dict(name="Тест", email=email, password="password123", role=role))
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_auth_flow(fresh_db):
    h = _reg("u@mail.kz")
    assert c.get("/api/v1/auth/me", headers=h).json()["user"]["email"] == "u@mail.kz"
    assert c.post("/api/v1/auth/login", json=dict(email="u@mail.kz", password="wrong-pass")).status_code == 401
    assert c.post("/api/v1/auth/register", json=dict(name="Тест", email="u@mail.kz", password="password123")).status_code == 409
    assert c.get("/api/v1/auth/me").status_code == 401
    c.post("/api/v1/auth/logout", headers=h); assert c.get("/api/v1/auth/me", headers=h).status_code == 401


def test_config(fresh_db):
    j = c.get("/api/v1/config").json()
    assert j["free_estimates"] == 3 and j["limits"] == core.LIMITS
    assert c.post("/api/v1/auth/google", json={"credential": "x"}).status_code == 404   # вход через Google убран


def test_history_in_account(fresh_db):
    h = _reg("h@mail.kz")
    it = dict(d="Алатауский", a=54, rooms=2, y=2024, fl=4, ft=9, w="кирпич", r="евроремонт", P=37_765_253)
    assert c.post("/api/v1/history", json=it, headers=h).status_code == 200
    assert c.post("/api/v1/history/import", json={"items": [it | dict(a=60, t=1)]}, headers=h).status_code == 200
    assert len(c.get("/api/v1/history", headers=h).json()["items"]) == 2
    assert c.delete("/api/v1/history", headers=h).json()["deleted"] == 2


def test_listing_moderation_api(fresh_db):
    dev, adm, buyer = _reg("d@mail.kz", "developer"), _reg("admin@proptech.kz"), _reg("b@mail.kz")
    body = dict(name="API Park", developer="ТОО Тест", district="Медеуский", status="construction",
                deadline="IV кв. 2027", price_from=40e6, url="https://example.kz")
    assert c.post("/api/v1/listings", json=body, headers=buyer).status_code == 403
    lid = c.post("/api/v1/listings", json=body, headers=dev).json()["id"]
    assert c.get("/api/v1/admin/listings", headers=dev).status_code == 403
    assert c.post(f"/api/v1/admin/listings/{lid}", json={"status": "approved"}, headers=adm).status_code == 200
    assert any(x["name"] == "API Park" for x in c.get("/api/v1/newbuilds").json()["items"])


def test_complexes_knn_api(fresh_db):
    r = c.get("/api/v1/complexes", params=dict(budget=38e6, rooms=2, district="Алатауский", area=54, year=2024)).json()
    d = [x["distance"] for x in r["complexes"]]
    assert d == sorted(d) and r["nearby_districts"] and all(x["district"] == "Алатауский" for x in r["complexes"])
    assert c.get("/api/v1/complexes", params=dict(budget=38e6, district="Есильский")).status_code == 422
