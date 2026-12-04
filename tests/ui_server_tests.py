"""Сценарии интерфейса с работающим сервером (v3.0): бесплатные оценки, вкладка «История»,
регистрация покупателя и застройщика, объявления застройщика и модерация администратором.

Запуск: сервер на пустой базе с PROPTECH_ADMIN_EMAIL=admin@proptech.kz, затем
    python tests/ui_server_tests.py http://127.0.0.1:8765/ out.json
"""
import json
import sys
import time

from playwright.sync_api import sync_playwright

URL, OUT = sys.argv[1], sys.argv[2]
R = []


def rec(tc, name, ok, actual):
    R.append(dict(tc=tc, name=name, ok=bool(ok), actual=actual))


def fill(pg, area="54", year="2024", floor="4", ft="9"):
    pg.select_option("#district", "Алатауский")
    for i, v in (("area", area), ("year", year), ("floor", floor), ("ft", ft)):
        pg.fill("#" + i, v)


with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1280, "height": 900})
    errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(URL); pg.evaluate("localStorage.clear()"); pg.goto(URL)
    pg.wait_for_function("document.getElementById('apist').textContent.includes('online')", timeout=8000)
    free_txt = []
    for k in range(3):
        fill(pg, area=str(50 + k)); pg.click("#go"); pg.wait_for_timeout(250); free_txt.append(pg.text_content("#free").strip())
    shown3 = pg.is_visible("#res"); price3 = pg.text_content("#rp")
    fill(pg, area="60"); pg.click("#go"); pg.wait_for_timeout(250)
    blocked = pg.is_visible("#ovf") and pg.text_content("#rp") == price3
    rec("TC-50", "Без входа доступно 3 бесплатные оценки, четвёртая просит войти",
        shown3 and blocked and "2 из 3" in free_txt[0] and "0 из 3" not in free_txt[1] and "закончились" in free_txt[2],
        f"после 1-й: «{free_txt[0][:60]}»; после 3-й: «{free_txt[2][:50]}»; 4-я: окно входа")
    pg.click("#ovfc"); pg.click("#t4"); pg.wait_for_timeout(150)
    locked = pg.is_visible("#p7") and pg.is_visible("#hlock") and not pg.is_visible("#hist")
    rec("TC-51", "Вкладка «История» без входа предлагает войти", locked,
        pg.text_content("#hlock h2").strip() if locked else "история показана без входа")
    pg.click("#hlog"); pg.wait_for_timeout(150)
    pg.click('#atabs button[data-m="reg"]')
    pg.fill("#an", "Тест Покупатель"); pg.fill("#ae", f"buyer{int(time.time())}@proptech.kz"); pg.fill("#ap", "password123")
    pg.click("#ago"); pg.wait_for_timeout(800)
    logged = pg.is_visible("#prof"); pg.click("#t4"); pg.wait_for_timeout(300)
    n_hist = pg.locator("#hl .hi").count(); title = pg.text_content("#hh")
    pg.click("#t1"); fill(pg, area="61"); pg.click("#go"); pg.wait_for_timeout(400)
    unlimited = not pg.is_visible("#ovf") and pg.is_visible("#res") and not pg.is_visible("#free")
    rec("TC-52", "Регистрация по e-mail: оценки без ограничений, три оценки до входа перенесены в историю аккаунта",
        logged and n_hist == 3 and "аккаунте" in title and unlimited, f"записей в истории: {n_hist}; «{title}»; 4-я оценка выполнена")
    # покупатель не может размещать объявления: кнопка в «Новостройках» объясняет, что нужен аккаунт застройщика
    pg.click("#t5"); pg.wait_for_timeout(200); pg.click("#addb"); pg.wait_for_timeout(200)
    toast_b = pg.text_content("#toast"); modal_b = pg.is_visible("#ovl")
    pg.click("#accb"); pg.wait_for_timeout(200)
    buyer_prof = (pg.text_content("#pe"), pg.is_visible("#myl"), pg.is_visible("#adm"), pg.is_visible("#ausers"))
    rec("TC-53", "Покупатель: в профиле роль «покупатель», нет «Моих объявлений», модерации и списка пользователей; разместить ЖК нельзя",
        "покупатель" in buyer_prof[0] and not any(buyer_prof[1:]) and not modal_b and "застройщика" in toast_b,
        f"профиль: «{buyer_prof[0]}»; кнопка «Разместить объявление» → «{toast_b}»")
    pg.click("#aout"); pg.wait_for_timeout(300)
    pg.fill("#ae", "nobody@proptech.kz"); pg.fill("#ap", "password123"); pg.click("#ago"); pg.wait_for_timeout(400); bad_login = pg.text_content("#aerr")
    # застройщик: регистрация, оценки без ограничений, объявление уходит на проверку
    dev_mail = f"dev{int(time.time())}@proptech.kz"
    pg.click('#atabs button[data-m="reg"]'); pg.fill("#an", "ТОО Тест Строй"); pg.fill("#ae", dev_mail); pg.fill("#ap", "password123")
    pg.select_option("#ar", "developer"); pg.click("#ago"); pg.wait_for_timeout(800)
    dev_prof = (pg.text_content("#pe"), pg.is_visible("#myl"), pg.is_visible("#adm"))
    pg.click("#t1"); fill(pg, area="70"); pg.click("#go"); pg.wait_for_timeout(400); dev_est = pg.is_visible("#res") and not pg.is_visible("#ovf")
    pg.click("#accb"); pg.click("#addb2"); pg.wait_for_timeout(200)
    for k, v in dict(lz="Тест Парк", ldv="ТОО Тест Строй", ldl="II кв. 2028", lpr="32 000 000", lppm="610 000", lrm="1–3",
                     lurl="https://example.kz", lds="Комфорт-класс, вторая очередь").items():
        pg.fill("#" + k, v)
    pg.select_option("#ld", "Бостандыкский"); pg.click("#lsend"); pg.wait_for_timeout(700)
    mine = pg.text_content("#mylist")
    pg.click("#t5"); pg.wait_for_timeout(200); hidden_before = "Тест Парк" not in pg.text_content("#nbl")
    rec("TC-58", "Застройщик: роль «застройщик», оценки без ограничений, объявление ЖК уходит на проверку и не видно до одобрения",
        "застройщик" in dev_prof[0] and dev_prof[1] and not dev_prof[2] and dev_est and "Тест Парк" in mine and "на проверке" in mine
        and hidden_before and "Неверный" in bad_login,
        f"профиль: «{dev_prof[0]}»; «Мои объявления»: «{mine.strip()[:60]}»; вход с неизвестной почтой: «{bad_login}»")
    pg.click("#accb"); pg.click("#aout"); pg.wait_for_timeout(300)
    # администратор: видит пользователей по ролям, публикует объявление застройщика
    pg.click('#atabs button[data-m="reg"]'); pg.fill("#an", "Администратор"); pg.fill("#ae", "admin@proptech.kz"); pg.fill("#ap", "password123")
    pg.click("#ago"); pg.wait_for_timeout(1200)
    rows = pg.locator("#aulist tr").count(); cnt = pg.text_content("#aucnt"); mk = pg.text_content("#amk")
    roles = pg.eval_on_selector_all("#aulist tr td:nth-child(3)", "a=>a.map(e=>e.textContent)")
    rec("TC-56", "Администратор видит, кто зарегистрирован (покупатель, застройщик, администратор), и сводку по базе объявлений",
        pg.is_visible("#ausers") and rows >= 3 and {"покупатель", "застройщик", "администратор"} <= set(roles)
        and "покупателей: 1" in cnt and "застройщиков: 1" in cnt and "kn.kz" in mk, f"{cnt}; база: «{mk[:80]}»")
    pend = pg.text_content("#admlist"); pg.click('#admlist button[data-s="approved"]'); pg.wait_for_timeout(800)
    pg.click("#t5"); pg.wait_for_timeout(300); nbt = pg.text_content("#nbl")
    pg.click("#accb"); pg.click("#aout"); pg.wait_for_timeout(300)
    pg.fill("#ae", dev_mail); pg.fill("#ap", "password123"); pg.click("#ago"); pg.wait_for_timeout(800); mine2 = pg.text_content("#mylist")
    rec("TC-59", "Модерация: администратор публикует ЖК застройщика — он появляется в «Новостройках», у застройщика статус «опубликовано»",
        "Тест Парк" in pend and "Тест Парк" in nbt and "Размещено застройщиком" in nbt and "опубликовано" in mine2,
        f"у застройщика: «{mine2.strip()[:60]}»")
    rec("TC-54", "Нет ошибок JavaScript в сценариях с сервером", not errs, f"ошибок: {len(errs)}")
    b.close()

json.dump(dict(results=R), open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
for r in R:
    print(("PASS" if r["ok"] else "FAIL"), r["tc"], r["name"], "→", r["actual"])
