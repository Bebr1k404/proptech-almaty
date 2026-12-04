"""База данных PropTech Platform (v3.0): SQLite + функции работы с данными.

Таблицы:
  users      — пользователи (покупатель, застройщик, администратор); пароль хранится только как хэш PBKDF2-SHA256 с солью;
  sessions   — сеансы входа: в базе лежит SHA-256 от токена, сам токен знает только браузер;
  history    — история оценок пользователя;
  listings   — объявления жилых комплексов от застройщиков (модерация: pending → approved / rejected);
  catalog    — объявления для подбора ЖК (Krisha.kz и другие источники, загружаются из data/catalog.json);
  newbuilds  — новостройки (строятся и недавно сданы) из data/newbuilds.json;
  feedback, contacts — сообщения об ошибке оценки и форма «Напишите нам».

Модуль не зависит от FastAPI, поэтому полностью покрыт тестами tests/test_db.py.
Администраторы: e-mail из переменной окружения PROPTECH_ADMIN_EMAIL (несколько — через запятую) получают роль admin при регистрации или входе,
либо команда  python db.py make-admin name@mail.kz
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from pathlib import Path

from pydantic import BaseModel, Field, field_validator, model_validator

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("PROPTECH_DB", BASE_DIR / "proptech.db"))
SESSION_DAYS = 30
PBKDF2_ROUNDS = 200_000
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ROLES = ("buyer", "developer", "admin")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('buyer','developer','admin')),
  pw_hash TEXT NOT NULL, salt TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created INTEGER NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS history(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  params TEXT NOT NULL, price INTEGER NOT NULL, created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS ix_history_user ON history(user_id, created);
CREATE TABLE IF NOT EXISTS listings(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL, developer TEXT NOT NULL, district TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('construction','done')), deadline TEXT, deadline_sort REAL,
  price_from INTEGER NOT NULL, ppm_from INTEGER, rooms TEXT, klass TEXT, url TEXT NOT NULL, description TEXT,
  moderation TEXT NOT NULL DEFAULT 'pending' CHECK(moderation IN ('pending','approved','rejected')),
  created INTEGER NOT NULL, moderated INTEGER);
CREATE TABLE IF NOT EXISTS catalog(
  id INTEGER PRIMARY KEY, source TEXT NOT NULL, complex TEXT NOT NULL, district TEXT NOT NULL,
  rooms INTEGER NOT NULL, area REAL NOT NULL, price INTEGER NOT NULL, year INTEGER, from_price INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_catalog ON catalog(district, rooms, price);
CREATE TABLE IF NOT EXISTS newbuilds(
  id INTEGER PRIMARY KEY, source TEXT NOT NULL, name TEXT NOT NULL, district TEXT NOT NULL, status TEXT NOT NULL,
  deadline TEXT, deadline_sort REAL, price_from INTEGER, ppm_from INTEGER, rooms TEXT, area TEXT,
  developer TEXT, klass TEXT, url TEXT, source_label TEXT);
CREATE TABLE IF NOT EXISTS feedback(id INTEGER PRIMARY KEY, data TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS contacts(id INTEGER PRIMARY KEY, data TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
"""


class DBError(Exception):
    """Ошибка с понятным пользователю сообщением и HTTP-кодом."""

    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


# ---------- модели запросов (используются сервером FastAPI) ----------
class RegisterRequest(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    email: str = Field(max_length=120)
    password: str = Field(min_length=8, max_length=128)
    role: str = "buyer"

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not EMAIL_RE.match(v):
            raise ValueError("E-mail указан некорректно (пример: name@mail.kz).")
        return v

    @field_validator("role")
    @classmethod
    def _role(cls, v: str) -> str:
        if v not in ("buyer", "developer"):          # роль admin через регистрацию получить нельзя
            raise ValueError("Роль: buyer или developer")
        return v

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Укажите имя (от 2 до 60 символов).")
        return v


class LoginRequest(BaseModel):
    email: str = Field(max_length=120)
    password: str = Field(max_length=128)


class HistoryItem(BaseModel):
    d: str
    a: float = Field(gt=0, le=1000)
    rooms: int = Field(ge=1, le=4)
    y: int = Field(ge=1900, le=2100)
    fl: int = Field(ge=1, le=100)
    ft: int = Field(ge=1, le=100)
    w: str
    r: str
    P: float = Field(gt=0, le=5e9)
    t: int | None = None
    lat: float | None = Field(default=None, ge=43.0, le=43.6)   # точка на карте (v3.0)
    lon: float | None = Field(default=None, ge=76.5, le=77.4)


class HistoryImport(BaseModel):
    items: list[HistoryItem] = Field(max_length=50)


class ListingRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    developer: str = Field(min_length=2, max_length=80)
    district: str
    status: str
    deadline: str | None = Field(None, max_length=20)
    price_from: float = Field(gt=0, le=5e9)
    ppm_from: float | None = Field(None, gt=50_000, le=1e7)
    rooms: str | None = Field(None, max_length=20)
    klass: str | None = Field(None, max_length=20)
    url: str = Field(min_length=5, max_length=200)
    description: str | None = Field(None, max_length=600)

    @model_validator(mode="after")
    def _check(self):
        from core import DISTRICTS
        if self.district not in DISTRICTS:
            raise ValueError("Недопустимое значение поля district")
        if self.status not in ("construction", "done"):
            raise ValueError("Статус: construction или done")
        if self.status == "construction" and not (self.deadline or "").strip():
            raise ValueError("Укажите срок сдачи, например IV кв. 2027.")
        return self


class ModerationRequest(BaseModel):
    status: str

    @field_validator("status")
    @classmethod
    def _st(cls, v: str) -> str:
        if v not in ("approved", "rejected"):
            raise ValueError("Статус модерации: approved или rejected")
        return v


# ---------- подключение и начальные данные ----------
class _Result:
    """Результат запроса, прочитанный целиком под блокировкой (курсор SQLite нельзя читать из разных потоков)."""

    def __init__(self, cur):
        self.rows, self.lastrowid, self.rowcount = cur.fetchall(), cur.lastrowid, cur.rowcount

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows

    def __iter__(self):
        return iter(self.rows)


class SafeConnection:
    """Одно подключение SQLite на весь сервер, к которому потоки обращаются по очереди.

    FastAPI выполняет обычные (не async) обработчики в нескольких потоках одновременно; без блокировки
    параллельные запросы (например, вход администратора, который сразу загружает модерацию, пользователей
    и сводку по базе) приводят к ошибке sqlite3 «bad parameter or other API misuse».
    """

    def __init__(self, con: sqlite3.Connection):
        self._con, self._lock = con, threading.RLock()

    def execute(self, sql, args=()):
        with self._lock:
            return _Result(self._con.execute(sql, args))

    def executemany(self, sql, seq):
        with self._lock:
            return _Result(self._con.executemany(sql, seq))

    def executescript(self, sql):
        with self._lock:
            self._con.executescript(sql)

    def __enter__(self):                      # транзакция: блокировка держится до её конца
        self._lock.acquire()
        self._con.__enter__()
        return self

    def __exit__(self, *exc):
        try:
            return self._con.__exit__(*exc)
        finally:
            self._lock.release()


def connect(path: Path | str | None = None) -> SafeConnection:
    con = sqlite3.connect(str(path or DB_PATH), check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    return SafeConnection(con)


def seed(con, catalog: dict, newbuilds: dict) -> dict:
    """Загружает каталог объявлений и новостройки из JSON-файлов, если версия данных изменилась."""
    version = hashlib.sha256(json.dumps([catalog.get("meta"), len(catalog.get("items", [])),
                                         newbuilds.get("meta"), len(newbuilds.get("items", []))],
                                        ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
    row = con.execute("SELECT value FROM meta WHERE key='data_version'").fetchone()
    if row and row["value"] == version:
        return {"seeded": False, "version": version}
    with con:
        con.execute("DELETE FROM catalog")
        con.executemany("INSERT INTO catalog(source,complex,district,rooms,area,price,year,from_price) VALUES(?,?,?,?,?,?,?,?)",
                        [(it.get("s", "krisha"), it["z"], it["d"], it["r"], it["a"], it["p"], it.get("y"), int(bool(it.get("ot"))))
                         for it in catalog.get("items", [])])
        con.execute("DELETE FROM newbuilds")
        con.executemany("""INSERT INTO newbuilds(source,name,district,status,deadline,deadline_sort,price_from,ppm_from,rooms,area,
                           developer,klass,url,source_label) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        [(x.get("source", ""), x["name"], x["district"], x["status"], x.get("deadline"), x.get("deadline_sort"),
                          x.get("price_from"), x.get("ppm_from"), x.get("rooms"), x.get("area"), x.get("developer"),
                          x.get("klass"), x.get("url"), x.get("source_label")) for x in newbuilds.get("items", [])])
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('data_version',?)", (version,))
    return {"seeded": True, "version": version}


MARKET_SCHEMA = """CREATE TABLE market(
  id TEXT PRIMARY KEY, source TEXT NOT NULL, district TEXT NOT NULL, rooms INTEGER NOT NULL, area REAL NOT NULL,
  floor INTEGER NOT NULL, floors_total INTEGER NOT NULL, year INTEGER NOT NULL, wall TEXT NOT NULL, renov TEXT NOT NULL,
  price INTEGER NOT NULL, lat REAL, lon REAL, complex TEXT, collected TEXT NOT NULL);
CREATE INDEX ix_market ON market(district, rooms);"""


def seed_market(con, path: Path, extra: Path | None = None) -> dict:
    """База рыночных объявлений (v3.0): kn.kz (с координатами домов, на них обучена модель)
    и Krisha.kz + OLX.kz (без точных координат, на них модель проверяется).

    Хранятся только параметры квартиры, цена и координаты дома; персональных данных продавцов нет.
    """
    import csv
    if not path.exists():
        return {"seeded": False, "rows": 0}
    extra = extra if extra and extra.exists() else None
    version = hashlib.sha256(path.read_bytes() + (extra.read_bytes() if extra else b"")).hexdigest()[:16]
    row = con.execute("SELECT value FROM meta WHERE key='market_version'").fetchone()
    has = con.execute("SELECT 1 FROM sqlite_master WHERE name='market'").fetchone()
    if row and row["value"] == version and has:
        return {"seeded": False, "rows": con.execute("SELECT COUNT(*) FROM market").fetchone()[0]}
    rows = [(r["id"], r["source"], r["district"], int(r["rooms"]), float(r["area"]), int(r["floor"]), int(r["floors_total"]),
             int(r["year"]), r["wall"], r["renov"], int(float(r["price"])), float(r["lat"]), float(r["lon"]), r.get("zk") or None,
             "2026-12-04") for r in csv.DictReader(path.open(encoding="utf-8"))]
    if extra:
        for i, r in enumerate(csv.DictReader(extra.open(encoding="utf-8"))):
            src = {"krisha": "krisha.kz", "olx": "olx.kz"}.get(r["source"], r["source"])
            rows.append((f"{src}-{i}", src, r["district"], min(int(float(r["rooms"])), 4), float(r["area"]), int(float(r["floor"])),
                         int(float(r["floors_total"])), int(float(r["year"])), r["wall"], r["renov"], int(float(r["price"])),
                         None, None, None, "2026-11-22" if src == "krisha.kz" else "2026-12-04"))
    with con:
        con.executescript("DROP TABLE IF EXISTS market;" + MARKET_SCHEMA)
        con.executemany("INSERT OR REPLACE INTO market VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('market_version',?)", (version,))
    return {"seeded": True, "rows": len(rows)}


def market_stats(con, district: str | None = None) -> dict:
    """Сводка по базе объявлений: число, средняя цена м², по районам и комнатности."""
    where, args = ("WHERE district=?", (district,)) if district else ("", ())
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='market'").fetchone():
        return {"listings": 0, "avg_ppm": 0, "by_district": [], "by_rooms": [], "by_source": []}
    tot = con.execute(f"SELECT COUNT(*), AVG(price*1.0/area) FROM market {where}", args).fetchone()
    by_d = [dict(district=r[0], listings=r[1], avg_ppm=round(r[2])) for r in con.execute(
        f"SELECT district, COUNT(*), AVG(price*1.0/area) FROM market {where} GROUP BY district ORDER BY 3 DESC", args)]
    by_r = [dict(rooms=r[0], listings=r[1], avg_price=round(r[2])) for r in con.execute(
        f"SELECT rooms, COUNT(*), AVG(price) FROM market {where} GROUP BY rooms ORDER BY rooms", args)]
    by_s = [dict(source=r[0], listings=r[1]) for r in con.execute(
        f"SELECT source, COUNT(*) FROM market {where} GROUP BY source ORDER BY 2 DESC", args)]
    return {"listings": tot[0], "avg_ppm": round(tot[1] or 0), "by_district": by_d, "by_rooms": by_r, "by_source": by_s,
            "source": ", ".join(x["source"] for x in by_s), "collected": "2026-12-04"}


def admin_users(con, admin: dict) -> dict:
    """Кто зарегистрирован: список пользователей с ролью, датой и числом оценок (только для администратора)."""
    if admin["role"] != "admin":
        raise DBError("Раздел доступен только администратору.", 403)
    rows = con.execute("""SELECT u.id, u.email, u.name, u.role, u.created,
                          (SELECT COUNT(*) FROM history h WHERE h.user_id=u.id) AS estimates,
                          (SELECT COUNT(*) FROM listings l WHERE l.user_id=u.id) AS listings
                          FROM users u ORDER BY u.created DESC, u.id DESC""").fetchall()
    items = [dict(id=r["id"], email=r["email"], name=r["name"], role=r["role"], created=r["created"],
                  estimates=r["estimates"], listings=r["listings"]) for r in rows]
    counts = {k: sum(1 for x in items if x["role"] == k) for k in ROLES}
    return {"items": items, "counts": counts, "total": len(items)}


# ---------- пользователи и сеансы ----------
def _hash_pw(password: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ROUNDS).hex()


def _user(row) -> dict:
    return {"id": row["id"], "email": row["email"], "name": row["name"], "role": row["role"]}


def _new_session(con, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with con:
        con.execute("INSERT INTO sessions(token_hash,user_id,created,expires) VALUES(?,?,?,?)",
                    (hashlib.sha256(token.encode()).hexdigest(), user_id, now, now + SESSION_DAYS * 86400))
    return token


def admin_emails() -> set[str]:
    """Почты администраторов из PROPTECH_ADMIN_EMAIL; несколько адресов — через запятую."""
    return {e.strip().lower() for e in os.environ.get("PROPTECH_ADMIN_EMAIL", "").split(",") if e.strip()}


def register(con, req: RegisterRequest) -> dict:
    if con.execute("SELECT 1 FROM users WHERE email=?", (req.email,)).fetchone():
        raise DBError("Пользователь с таким e-mail уже зарегистрирован.", 409)
    role = "admin" if req.email in admin_emails() else req.role
    salt = secrets.token_bytes(16)
    with con:
        cur = con.execute("INSERT INTO users(email,name,role,pw_hash,salt,created) VALUES(?,?,?,?,?,?)",
                          (req.email, req.name, role, _hash_pw(req.password, salt), salt.hex(), int(time.time())))
    user = _user(con.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone())
    return {"token": _new_session(con, user["id"]), "user": user}


def login(con, req: LoginRequest) -> dict:
    row = con.execute("SELECT * FROM users WHERE email=?", (req.email.strip().lower(),)).fetchone()
    # одинаковое сообщение для неизвестного e-mail и неверного пароля
    if not row or not hmac.compare_digest(row["pw_hash"], _hash_pw(req.password, bytes.fromhex(row["salt"]))):
        raise DBError("Неверный e-mail или пароль.", 401)
    if row["email"] in admin_emails() and row["role"] != "admin":   # почту добавили в список администраторов позже
        with con:
            con.execute("UPDATE users SET role='admin' WHERE id=?", (row["id"],))
        row = con.execute("SELECT * FROM users WHERE id=?", (row["id"],)).fetchone()
    return {"token": _new_session(con, row["id"]), "user": _user(row)}


def user_by_token(con, token: str | None) -> dict | None:
    if not token:
        return None
    row = con.execute("""SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id
                         WHERE s.token_hash=? AND s.expires>?""",
                      (hashlib.sha256(token.encode()).hexdigest(), int(time.time()))).fetchone()
    return _user(row) if row else None


def logout(con, token: str) -> None:
    with con:
        con.execute("DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256(token.encode()).hexdigest(),))


def make_admin(con, email: str) -> bool:
    with con:
        n = con.execute("UPDATE users SET role='admin' WHERE email=?", (email.strip().lower(),)).rowcount
    return n == 1


# ---------- история оценок ----------
def _hkey(p: dict) -> str:
    return "|".join(str(p.get(k)) for k in ("d", "a", "rooms", "y", "fl", "ft", "w", "r", "lat", "lon"))


def add_history(con, user_id: int, item: HistoryItem) -> None:
    p = item.model_dump()
    p["t"] = p.get("t") or int(time.time() * 1000)
    key = _hkey(p)
    with con:
        # одинаковые параметры не дублируются: старая запись заменяется новой
        for row in con.execute("SELECT id, params FROM history WHERE user_id=?", (user_id,)).fetchall():
            if _hkey(json.loads(row["params"])) == key:
                con.execute("DELETE FROM history WHERE id=?", (row["id"],))
        con.execute("INSERT INTO history(user_id,params,price,created) VALUES(?,?,?,?)",
                    (user_id, json.dumps(p, ensure_ascii=False), round(p["P"]), p["t"]))
        # храним последние 50 оценок
        con.execute("""DELETE FROM history WHERE user_id=? AND id NOT IN
                       (SELECT id FROM history WHERE user_id=? ORDER BY created DESC, id DESC LIMIT 50)""", (user_id, user_id))


def get_history(con, user_id: int) -> list[dict]:
    return [json.loads(r["params"]) for r in
            con.execute("SELECT params FROM history WHERE user_id=? ORDER BY created DESC, id DESC", (user_id,))]


def clear_history(con, user_id: int) -> int:
    with con:
        return con.execute("DELETE FROM history WHERE user_id=?", (user_id,)).rowcount


# ---------- объявления застройщиков и модерация ----------
def _deadline_sort(s: str | None) -> float | None:
    """«IV кв. 2027» → 2027.75, «2027» → 2027.0 (для сортировки по сроку сдачи)."""
    if not s:
        return None
    y = re.search(r"(20\d\d)", s)
    if not y:
        return None
    q = re.search(r"\b(IV|III|II|I|[1-4])\s*(кв|қ|q|тоқ)", s, re.I) or re.search(r"\bq([1-4])\b", s, re.I)
    qn = {"I": 1, "II": 2, "III": 3, "IV": 4}.get(q.group(1).upper(), None) if q else None
    if q and qn is None:
        qn = int(q.group(1))
    return int(y.group(1)) + (qn / 4 if qn else 0)


def add_listing(con, user: dict, req: ListingRequest) -> dict:
    if user["role"] not in ("developer", "admin"):
        raise DBError("Размещать объявления может только аккаунт застройщика.", 403)
    with con:
        cur = con.execute("""INSERT INTO listings(user_id,name,developer,district,status,deadline,deadline_sort,price_from,ppm_from,
                             rooms,klass,url,description,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                          (user["id"], req.name.strip(), req.developer.strip(), req.district, req.status, req.deadline,
                           _deadline_sort(req.deadline), round(req.price_from),
                           None if req.ppm_from is None else round(req.ppm_from), req.rooms, req.klass, req.url.strip(),
                           req.description, int(time.time())))
    return listing(con, cur.lastrowid)


def _listing(row) -> dict:
    d = dict(row)
    d["status_moderation"] = d.pop("moderation")
    return d


def listing(con, lid: int) -> dict:
    row = con.execute("SELECT l.*, u.email AS author_email FROM listings l JOIN users u ON u.id=l.user_id WHERE l.id=?",
                      (lid,)).fetchone()
    if not row:
        raise DBError("Объявление не найдено.", 404)
    return _listing(row)


def my_listings(con, user_id: int) -> list[dict]:
    return [_listing(r) | {"status": r["moderation"], "build_status": r["status"]}
            for r in con.execute("SELECT * FROM listings WHERE user_id=? ORDER BY created DESC", (user_id,))]


def admin_listings(con, user: dict, status: str = "pending") -> list[dict]:
    if user["role"] != "admin":
        raise DBError("Недостаточно прав.", 403)
    return [_listing(r) for r in con.execute(
        "SELECT l.*, u.email AS author_email FROM listings l JOIN users u ON u.id=l.user_id WHERE moderation=? ORDER BY created",
        (status,))]


def moderate(con, user: dict, lid: int, status: str) -> dict:
    if user["role"] != "admin":
        raise DBError("Недостаточно прав.", 403)
    listing(con, lid)
    with con:
        con.execute("UPDATE listings SET moderation=?, moderated=? WHERE id=?", (status, int(time.time()), lid))
    return listing(con, lid)


# ---------- новостройки и каталог ----------
def newbuilds(con) -> list[dict]:
    """Новостройки из собранных данных + одобренные модератором объявления застройщиков."""
    out = [dict(r) for r in con.execute("SELECT * FROM newbuilds")]
    for r in con.execute("SELECT * FROM listings WHERE moderation='approved' ORDER BY moderated DESC"):
        out.append({"source": "developer", "name": r["name"], "district": r["district"], "status": r["status"],
                    "deadline": r["deadline"], "deadline_sort": r["deadline_sort"], "price_from": r["price_from"],
                    "ppm_from": r["ppm_from"], "rooms": r["rooms"], "area": None, "developer": r["developer"],
                    "klass": r["klass"], "url": r["url"], "description": r["description"],
                    "source_label": "Застройщик (проверено модератором)"})
    return out


def catalog_items(con) -> list[dict]:
    """Объявления каталога в формате, который ожидает core.match_complexes()."""
    return [{"z": r["complex"], "d": r["district"], "r": r["rooms"], "a": r["area"], "p": r["price"],
             "y": r["year"], "ot": bool(r["from_price"]), "s": r["source"]}
            for r in con.execute("SELECT * FROM catalog ORDER BY id")]


def save_message(con, table: str, data: dict) -> None:
    assert table in ("feedback", "contacts")
    with con:
        con.execute(f"INSERT INTO {table}(data,created) VALUES(?,?)", (json.dumps(data, ensure_ascii=False), int(time.time())))


def stats(con) -> dict:
    q = lambda sql: con.execute(sql).fetchone()[0]
    return {"users": q("SELECT COUNT(*) FROM users"), "catalog": q("SELECT COUNT(*) FROM catalog"),
            "market": q("SELECT COUNT(*) FROM market") if con.execute("SELECT 1 FROM sqlite_master WHERE name='market'").fetchone() else 0,
            "newbuilds": q("SELECT COUNT(*) FROM newbuilds"), "listings_pending": q("SELECT COUNT(*) FROM listings WHERE moderation='pending'"),
            "listings_approved": q("SELECT COUNT(*) FROM listings WHERE moderation='approved'")}


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "make-admin":
        print("OK" if make_admin(connect(), sys.argv[2]) else "Пользователь не найден")
    else:
        print(__doc__)
