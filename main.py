"""FastAPI-сервис PropTech Platform (версия 3.0, СРО5).

Запуск локально:  uvicorn main:app --reload   →   http://127.0.0.1:8000  (документация: /docs)
Запуск на Render: uvicorn main:app --host 0.0.0.0 --port $PORT   (см. render.yaml)

Переменные окружения:
  PROPTECH_DB           — путь к файлу базы SQLite (по умолчанию proptech.db рядом с кодом);
  PROPTECH_ADMIN_EMAIL  — e-mail администраторов через запятую: получают роль администратора при регистрации или входе;
  PROPTECH_CORS         — список разрешённых адресов сайта через запятую (по умолчанию GitHub Pages проекта);
  PROPTECH_FREE_ESTIMATES   — сколько оценок доступно без входа (по умолчанию 3).
"""
import json
import os
import time
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

import core
import db

VERSION = "3.0"
FREE_ESTIMATES = int(os.environ.get("PROPTECH_FREE_ESTIMATES", "3"))
app = FastAPI(title="PropTech Platform API", version=VERSION)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in os.environ.get(
    "PROPTECH_CORS", "https://bebr1k404.github.io,http://localhost:8000,http://127.0.0.1:8000").split(",") if o.strip()],
    allow_methods=["*"], allow_headers=["*"])
FEEDBACK_FILE = core.BASE_DIR / "feedback.jsonl"
CONTACT_FILE = core.BASE_DIR / "contacts.jsonl"
NEWBUILDS_FILE = core.BASE_DIR / "data" / "newbuilds.json"

CON = db.connect()
db.seed(CON, core.CATALOG, json.loads(NEWBUILDS_FILE.read_text(encoding="utf-8")) if NEWBUILDS_FILE.exists() else {})
db.seed_market(CON, core.BASE_DIR / "data" / "kn_almaty_2026-12-04.csv", core.BASE_DIR / "data" / "real_listings.csv")


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    # Понятное сообщение и код 422 вместо стандартного вывода/ошибки 500
    msgs = [str(e.get("msg", "")).removeprefix("Value error, ") for e in exc.errors()]
    return JSONResponse(status_code=422, content={"error": "Некорректные данные", "details": msgs, "detail": "; ".join(msgs)})


@app.exception_handler(db.DBError)
async def db_error(_: Request, exc: db.DBError):
    return JSONResponse(status_code=exc.code, content={"detail": str(exc)})


def current_user(authorization: str | None = Header(None)) -> dict:
    token = authorization.removeprefix("Bearer ").strip() if authorization else None
    user = db.user_by_token(CON, token)
    if not user:
        raise HTTPException(401, "Требуется вход в аккаунт.")
    return user | {"_token": token}


# ---------- оценка и подбор (как в версии 2.x) ----------
@app.get("/api/v1/health")
def health():
    return {"status": "ok", "version": VERSION, "trees": len(core.M["trees"]), "districts": core.DISTRICTS,
            "listings": len(core.CATALOG["items"]), "db": db.stats(CON)}


@app.get("/api/v1/options")
def options():
    return {"district": core.DISTRICTS, "wall": core.WALLS, "renov": core.RENOVATIONS}


@app.post("/api/v1/predict")
def predict(f: core.EstimateRequest, factors: bool = True):
    # listing_price (необязательно) → в ответе deviation_pct, verdict, verdict_code (I-01)
    return core.estimate(f, with_factors=factors)


@app.get("/api/v1/districts")
def districts():
    """Средняя прогнозная цена за м² по районам для типичной квартиры (I-02) и соседние районы (v3.0)."""
    return core.M["district_ppm"]


@app.get("/api/v1/complexes")
def complexes(budget: float = Query(gt=0, le=core.LISTING_MAX), rooms: int | None = Query(None, ge=1, le=4),
              district: str | None = None, area: float | None = Query(None, gt=0, le=1000),
              year: int | None = Query(None, ge=1900, le=2100)):
    """ЖК под бюджет, отсортированные по сходству с запросом (kNN). Объявления берутся из базы данных."""
    if district is not None and district not in core.DISTRICTS:
        raise HTTPException(422, "Недопустимое значение поля district")
    return core.match_complexes(budget, rooms=rooms, district=district, items=db.catalog_items(CON),
                                area=area, year=year) | {"source": core.CATALOG["meta"]}


@app.post("/api/v1/feedback")
def feedback(fb: core.Feedback):
    # Раньше отзывы хранились только в localStorage браузера и не доходили до команды (B-07)
    rec = fb.model_dump() | {"t": int(time.time())}
    with Path(FEEDBACK_FILE).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    db.save_message(CON, "feedback", rec)
    return {"status": "saved"}


@app.post("/api/v1/contact")
def contact(c: core.Contact):
    """Форма «Напишите нам» в подвале сайта (I-08)."""
    rec = c.model_dump() | {"t": int(time.time())}
    with Path(CONTACT_FILE).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    db.save_message(CON, "contacts", rec)
    return {"status": "saved"}


# ---------- v3.0: аккаунты ----------
@app.post("/api/v1/auth/register")
def register(req: db.RegisterRequest):
    return db.register(CON, req)


@app.get("/api/v1/market")
def market(district: str | None = None):
    """Сводка по базе реальных объявлений (на ней обучена модель)."""
    if district and district not in core.DISTRICTS:
        raise HTTPException(422, "Неизвестный район.")
    return db.market_stats(CON, district)


@app.get("/api/v1/admin/users")
def admin_users(u: dict = Depends(current_user)):
    return db.admin_users(CON, u)


@app.get("/api/v1/config")
def config():
    """Настройки для страницы: сколько оценок доступно без входа и границы полей формы."""
    return {"free_estimates": FREE_ESTIMATES, "limits": core.LIMITS}


@app.post("/api/v1/auth/login")
def login(req: db.LoginRequest):
    return db.login(CON, req)


@app.post("/api/v1/auth/logout")
def logout(u: dict = Depends(current_user)):
    db.logout(CON, u["_token"])
    return {"status": "ok"}


@app.get("/api/v1/auth/me")
def me(u: dict = Depends(current_user)):
    return {"user": {k: v for k, v in u.items() if k != "_token"}}


# ---------- v3.0: история оценок в аккаунте ----------
@app.get("/api/v1/history")
def history(u: dict = Depends(current_user)):
    return {"items": db.get_history(CON, u["id"])}


@app.post("/api/v1/history")
def history_add(item: db.HistoryItem, u: dict = Depends(current_user)):
    db.add_history(CON, u["id"], item)
    return {"status": "saved"}


@app.post("/api/v1/history/import")
def history_import(req: db.HistoryImport, u: dict = Depends(current_user)):
    """История, накопленная в браузере до входа, переносится в аккаунт."""
    for item in sorted(req.items, key=lambda i: i.t or 0):
        db.add_history(CON, u["id"], item)
    return {"status": "saved", "count": len(req.items)}


@app.delete("/api/v1/history")
def history_clear(u: dict = Depends(current_user)):
    return {"deleted": db.clear_history(CON, u["id"])}


# ---------- v3.0: объявления застройщиков, модерация, новостройки ----------
@app.post("/api/v1/listings")
def listing_add(req: db.ListingRequest, u: dict = Depends(current_user)):
    return db.add_listing(CON, u, req)


@app.get("/api/v1/listings/mine")
def listing_mine(u: dict = Depends(current_user)):
    return {"items": db.my_listings(CON, u["id"])}


@app.get("/api/v1/admin/listings")
def admin_listings(status: str = Query("pending", pattern="^(pending|approved|rejected)$"), u: dict = Depends(current_user)):
    return {"items": db.admin_listings(CON, u, status)}


@app.post("/api/v1/admin/listings/{lid}")
def admin_moderate(lid: int, req: db.ModerationRequest, u: dict = Depends(current_user)):
    return db.moderate(CON, u, lid, req.status)


@app.get("/api/v1/newbuilds")
def newbuilds():
    return {"items": db.newbuilds(CON)}


@app.get("/")
def index():
    return FileResponse(core.BASE_DIR / "static_index.html")


if __name__ == "__main__":
    # запуск: python main.py  →  http://127.0.0.1:8000
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8000")))
