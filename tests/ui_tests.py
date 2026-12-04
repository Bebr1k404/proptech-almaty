"""Сценарии тестирования Web-интерфейса (Playwright + Chromium). v3.0: добавлены TC-41…TC-49.

Запуск: python tests/ui_tests.py путь/к/static_index.html результат.json
Один и тот же набор прогоняется на версии СРО3 (v1) и на версии СРО4 (v2).
Сценарии TC-22…TC-33 добавлены в версии 2.1 (проверка цены объявления, сравнение с районом,
подбор ЖК по бюджету, история, копирование результата, подвал с контактами).
Сценарии TC-36…TC-40 добавлены в версии 2.2 — проверка доработок по замечаниям пользовательского
тестирования (О-1…О-4, О-6). В v2.2 разделы результата по умолчанию свёрнуты, поэтому перед действиями
внутри них тест раскрывает разделы (в v1 и v2.1 этот шаг ничего не делает).
"""
import json, random, statistics, sys, time
from playwright.sync_api import sync_playwright

HTML, OUT = sys.argv[1], sys.argv[2]
CHROME = "/usr/bin/google-chrome"
R = []


def rec(tc, name, ok, actual):
    R.append(dict(tc=tc, name=name, ok=bool(ok), actual=str(actual)))


def fill(pg, district="Медеуский", area="62", rooms="2", year="2016", floor="5", ft="9",
         wall="монолит", ren="евроремонт"):
    pg.select_option("#district", district); pg.select_option("#wall", wall); pg.select_option("#ren", ren)
    pg.click(f'#rooms button[data-v="{rooms}"]')
    for i, v in (("area", area), ("year", year), ("floor", floor), ("ft", ft)):
        pg.fill("#" + i, v)


def expand_all(pg):
    """v2.2: раскрыть свёрнутые разделы результата (в v1 и v2.1 их нет)."""
    for i in range(pg.locator(".sec.cl .sh").count()):
        pg.locator(".sec.cl .sh").first.click()


def calc(pg, exp=True, **kw):
    fill(pg, **kw); pg.click("#go")
    if exp and pg.is_visible("#res"):
        expand_all(pg)
    return pg.text_content("#err").strip(), pg.is_visible("#res")


def price(pg):
    return int("".join(ch for ch in pg.text_content("#rp") if ch.isdigit()))


with sync_playwright() as p:
    b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])
    pg = b.new_page()
    # режим автотеста: без ограничения бесплатных оценок, чтобы проверять расчёты и историю без сервера
    pg.add_init_script("window.PH_TEST = !sessionStorage.getItem('ph_real')")
    js_errors = []
    pg.on("pageerror", lambda e: js_errors.append(str(e)))
    pg.goto("file://" + HTML)

    # --- функциональные сценарии из СРО3 ---
    e, vis = calc(pg)
    rec("TC-01", "Расчёт при корректных данных (контрольный объект)", vis and not e,
        f"{pg.text_content('#rp')}; {pg.text_content('#rs')}")
    base_price = price(pg)
    e, _ = calc(pg, area=""); rec("TC-02", "Пустое поле площади", "Площадь" in e, e)
    e, _ = calc(pg, area="10"); rec("TC-03", "Площадь 10 м²", "Площадь" in e, e)
    e, _ = calc(pg, floor="12", ft="9"); rec("TC-04", "Этаж 12 при этажности 9", "Этаж" in e, e)
    e, _ = calc(pg, floor="2.5"); rec("TC-05", "Дробный номер этажа (2,5)", "Этаж" in e, e)
    e1, _ = calc(pg, year="2030"); e2, _ = calc(pg, year="1940")
    rec("TC-06", "Год постройки 2030 и 1940", "Год" in e1 and "Год" in e2, e1)

    # --- форма обратной связи ---
    calc(pg); pg.click("#rep")
    pg.click("#fs"); m_empty = pg.text_content("#fe").strip()
    rec("TC-07", "Отправка формы ошибки с пустыми полями", bool(m_empty), m_empty)
    pg.fill("#ep", "80000000"); pg.fill("#ec", "Не учтён вид из окна"); pg.fill("#em", "test@mail")
    pg.click("#fs"); m_bad = pg.text_content("#fe").strip()
    rec("TC-08", "Некорректный e-mail: сообщение указывает на e-mail",
        "e-mail" in m_bad.lower() and m_bad != m_empty, m_bad)
    pg.fill("#em", "")
    pg.click("#fs"); m_noemail = pg.text_content("#fe").strip()
    rec("TC-17", "Пустой только e-mail: сообщение называет поле",
        "e-mail" in m_noemail.lower() and "сумму" not in m_noemail, m_noemail)
    pg.fill("#em", "test@mail.kz"); pg.click("#fs"); m_ok = pg.text_content("#fe").strip()
    pg.wait_for_timeout(1800)
    saved = pg.evaluate("JSON.parse(localStorage.getItem('fb')||'[]').length")
    rec("TC-09", "Отправка с корректными данными", "Спасибо" in m_ok and saved >= 1 and not pg.is_visible("#ov"),
        f"{m_ok} (записей: {saved})")
    pg.click("#rep"); pg.fill("#ec", "x" * 600); ln = len(pg.input_value("#ec")); pg.click("#fc")
    rec("TC-10", "Кнопка «Закрыть»; ввод 600 символов", ln == 500 and not pg.is_visible("#ov"),
        f"принято {ln} символов, окно закрыто")

    # --- новые сценарии СРО4 ---
    e, vis = calc(pg, area="20", rooms="4")
    rec("TC-12", "4+ комнаты на 20 м² отклоняются", bool(e) and "комн" in e, e or "расчёт выполнен, ошибки нет")
    e, vis = calc(pg, area="30", rooms="1", floor="2", ft="25")
    warn = pg.is_visible("#rw") and pg.text_content("#rw") or ""
    rec("TC-13", "Этажность 25 (вне основного диапазона обучающих данных): предупреждение", vis and "Этажность" in warn,
        warn or "предупреждения нет")
    e, vis = calc(pg, area="230", rooms="4", floor="5", ft="9")
    warn = pg.is_visible("#rw") and pg.text_content("#rw") or ""
    rec("TC-14", "Площадь 230 м² (вне обучающих данных): предупреждение", vis and "Площадь" in warn,
        warn or "предупреждения нет")
    pg.click("#again"); pg.goto("file://" + HTML); fill(pg); pg.focus("#ft"); pg.keyboard.press("Enter")
    pg.wait_for_timeout(300)
    rec("TC-15", "Клавиша Enter запускает расчёт", pg.is_visible("#res"),
        "расчёт выполнен" if pg.is_visible("#res") else "ничего не происходит")
    pg.goto("file://" + HTML); fill(pg, floor="12"); pg.click("#go")
    hl = pg.evaluate("document.getElementById('floor').classList.contains('bad')")
    rec("TC-16", "Поле с ошибкой подсвечивается", hl, "поле «Этаж» выделено" if hl else "поле не выделено")
    e, vis = calc(pg, year="2015.5")
    rec("TC-18", "Дробный год постройки (2015,5)", "Год" in e, e or "расчёт выполнен, ошибки нет")
    e1, v1 = calc(pg, floor="5", ft="9"); p_mid = price(pg)
    e2, v2 = calc(pg, floor="9", ft="9"); p_last = price(pg)
    rec("TC-19", "Скидка за последний этаж (9 из 9 дешевле 5 из 9)", p_last < p_mid,
        f"5/9: {p_mid:,} ₸; 9/9: {p_last:,} ₸".replace(",", " "))

    # --- адаптивность ---
    pg.set_viewport_size({"width": 390, "height": 844}); calc(pg)
    sw = pg.evaluate("document.documentElement.scrollWidth"); pg.set_viewport_size({"width": 1280, "height": 900})
    rec("TC-11", "Ширина экрана 390 пикселей", sw <= 390, f"ширина содержимого {sw} пикселей")

    # --- устойчивость: 200 случайных корректных вводов ---
    rnd = random.Random(11); bad = 0
    dists = pg.eval_on_selector_all("#district option", "o=>o.map(x=>x.value)")
    for _ in range(200):
        ft = rnd.randint(1, 21); rooms = rnd.randint(1, 4)
        area = round(rnd.uniform(max(17, rooms * 10), 250), 1)
        e, vis = calc(pg, district=rnd.choice(dists), area=str(area), rooms=str(rooms),
                      year=str(rnd.randint(1960, 2026)), floor=str(rnd.randint(1, ft)), ft=str(ft),
                      wall=rnd.choice(["кирпич", "монолит", "панель"]),
                      ren=rnd.choice(["требует ремонта", "средний", "евроремонт"]))
        if e or not vis or not (1e6 < price(pg) < 1e10):
            bad += 1
    rec("TC-20", "200 случайных корректных вводов без сбоев", bad == 0 and not js_errors,
        f"сбоев: {bad}, ошибок JavaScript: {len(js_errors)}")

    # --- быстродействие ---
    fill(pg); ts = []
    for _ in range(30):
        # v2.1: страница длиннее, результат плавно прокручивается; ждём окончания прокрутки
        # от предыдущего запуска, чтобы замер был «нажатие → результат», а не анимация
        pg.wait_for_timeout(1000); pg.locator("#go").scroll_into_view_if_needed()
        t = time.perf_counter(); pg.click("#go"); pg.wait_for_selector("#res", state="visible"); ts.append((time.perf_counter() - t) * 1000)
    rec("TC-21", "Время расчёта с SHAP (30 запусков)", statistics.median(ts) < 2000,
        f"медиана {statistics.median(ts):.0f} мс, мин {min(ts):.0f}, макс {max(ts):.0f}")

    # ================= версия 2.1 =================
    def sp(n):
        return f"{n:,}".replace(",", " ")

    def num(s):
        return int("".join(ch for ch in s if ch.isdigit()) or 0)

    def check_listing(value):
        pg.fill("#lp", str(value)); pg.click("#lc")
        return (pg.text_content("#lvt").strip() if pg.is_visible("#lv") else "",
                pg.text_content("#le").strip())

    pg.goto("file://" + HTML); pg.evaluate("localStorage.clear()"); pg.goto("file://" + HTML)
    calc(pg)
    P = price(pg); lo, hi = (num(x) for x in pg.text_content("#ri").split("–"))

    v1, _ = check_listing(lo - 1); v2, _ = check_listing(round(P * 0.8))
    rec("TC-22", "Цена объявления ниже диапазона (нижняя граница − 1 ₸; −20 %)",
        "Ниже рынка" in v1 and "Ниже рынка" in v2 and pg.eval_on_selector("#lv", "e=>e.classList.contains('below')"),
        f"{sp(lo - 1)} ₸ → «{v1}»")
    res_in = [check_listing(v)[0] for v in (lo, P, hi)]
    dev_mid = pg.text_content("#ld").strip()
    rec("TC-23", "Цена внутри диапазона (обе границы включительно и прогноз)",
        all(r == "Соответствует рынку" for r in res_in) and pg.eval_on_selector("#lv", "e=>e.classList.contains('fair')"),
        f"нижняя граница, прогноз, верхняя граница → «{res_in[0]}»; отклонение на верхней границе {dev_mid}")
    v3, _ = check_listing(hi + 1); v4, _ = check_listing(round(P * 1.4)); dev = pg.text_content("#ld").strip()
    rec("TC-24", "Цена выше диапазона: «завышена на N %» и отклонение",
        "завышена" in v3 and "завышена на 40 %" in v4 and dev.startswith("+40") and
        pg.eval_on_selector("#lv", "e=>e.classList.contains('above')"),
        f"+40 % к прогнозу → «{v4}», отклонение {dev}")
    bad_msgs = []
    for val in ("", "0", "-5", "6000000000", "abc"):
        _, e = check_listing(val)
        ok = bool(e) and ("цен" in e.lower()) and pg.evaluate(
            "document.getElementById('lp').classList.contains('bad') && document.activeElement.id==='lp'") \
            and not pg.is_visible("#lv")
        bad_msgs.append((val or "пусто", ok, e))
    rec("TC-25", "Некорректная цена объявления: сообщение, подсветка, фокус",
        all(o for _, o, _ in bad_msgs), "; ".join(f"{v}: {e}" for v, _, e in bad_msgs[1:4:2]))

    calc(pg)
    bars = pg.eval_on_selector_all("#dbars .db", "a=>a.map(e=>[e.dataset.d,e.classList.contains('sel')])")
    sel = [d for d, s in bars if s]; pos = pg.text_content("#dct").strip(); cap = pg.text_content("#dcn")
    rec("TC-26", "Блок «Как это соотносится с районом»: 8 районов, отмечен выбранный",
        pg.is_visible("#dc") and len(bars) == 8 and sel == ["Медеуский"] and "среднего по району" in pos
        and "ориентировочный" in cap, f"{len(bars)} полос, выбран {sel}; «{pos}»")

    # история: две оценки → перезагрузка → «повторить оценку»
    pg.evaluate("localStorage.removeItem('ph_hist')")
    calc(pg, district="Алатауский", area="45", rooms="1", year="2010", floor="3", ft="9", wall="панель", ren="средний")
    p_a = price(pg); calc(pg); p_b = price(pg)
    pg.reload(); pg.click("#t4"); items = pg.locator("#hl .hi").count(); first = num(pg.text_content("#hl .hi b"))
    pg.click('#hl .hrep[data-i="1"]'); pg.wait_for_selector("#res", state="visible")
    rec("TC-27", "История оценок сохраняется после перезагрузки и восстанавливает расчёт",
        items == 2 and first == p_b and price(pg) == p_a and pg.input_value("#district") == "Алатауский"
        and pg.input_value("#area") == "45",
        f"записей: {items}; повтор: {sp(price(pg))} ₸ (было {sp(p_a)} ₸)")

    calc(pg); check_listing(62_000_000); pg.click("#cp"); pg.wait_for_timeout(300)
    copied = pg.evaluate("window.__copied||''"); toast = pg.text_content("#toast")
    rec("TC-28", "Кнопка «Скопировать результат»: параметры, цена, диапазон, вердикт",
        all(s in copied for s in ("Медеуский", "62 м²", pg.text_content("#rp"), "Вероятный диапазон", "Соответствует рынку"))
        and "скопирован" in toast, copied.splitlines()[2] + " … " + toast)

    # подбор ЖК под бюджет
    # v3.0: подбор идёт по выбранному району, поэтому сценарии подбора — для Алатауского района
    calc(pg, district="Алатауский", area="54", year="2024", floor="4"); pg.click('#zrooms button[data-v="0"]'); pg.fill("#zbi", "30 000 000"); pg.click("#zba")
    def zk_items():
        return pg.eval_on_selector_all("#zl .zi", "a=>a.map(e=>[+e.dataset.p,+e.dataset.q])")
    z = zk_items(); b0 = num(pg.text_content("#zb"))
    rec("TC-29", "ЖК под бюджет 30 млн: все цены от 26 до 30 млн ₸",
        b0 == 30_000_000 and z and all(26_000_000 <= a <= q <= 30_000_000 for a, q in z),
        f"показано ЖК: {len(z)}, цены {sp(min(a for a, _ in z))}–{sp(max(q for _, q in z))} ₸" if z else "ЖК нет")
    pg.click('#zsteps button[data-d="5000000"]'); z2 = zk_items(); b1 = num(pg.text_content("#zb"))
    rec("TC-30", "Кнопка «+5 млн»: бюджет 35 млн, варианты от 31 до 35 млн ₸",
        b1 == 35_000_000 and z2 and all(31_000_000 <= a <= q <= 35_000_000 for a, q in z2) and z2 != z,
        f"бюджет {sp(b1)} ₸, ЖК: {len(z2)}; диапазон: {pg.text_content('#zr')}")
    pg.click('#zrooms button[data-v="4"]'); pg.fill("#zbi", "20000000"); pg.click("#zba")
    empty = pg.is_visible("#ze") and pg.locator("#zl .zi").count() == 0
    pg.click("#zup"); b2 = num(pg.text_content("#zb")); z3 = zk_items()
    rec("TC-31", "Нет вариантов: подсказка и кнопка «Добавить … к бюджету»",
        empty and b2 > 20_000_000 and len(z3) >= 1, f"после подсказки бюджет {sp(b2)} ₸, ЖК: {len(z3)}")
    errs = []
    for val in ("", "0", "абв"):
        pg.fill("#zbi", val); pg.click("#zba"); errs.append(pg.text_content("#zbe").strip())
    rec("TC-32", "Некорректный бюджет отклоняется с сообщением", all(errs) and
        pg.evaluate("document.activeElement.id==='zbi'"), errs[1])

    # подвал
    ver = pg.text_content("#ver").strip(); foot = pg.text_content("footer")
    pg.click("#ws"); e_empty = pg.text_content("#we").strip()
    pg.fill("#wn", "Аружан"); pg.fill("#wc", "abc"); pg.fill("#wm", "Хочу консультацию"); pg.click("#ws"); e_bad = pg.text_content("#we").strip()
    pg.fill("#wc", "+7 701 234 56 78"); pg.click("#ws"); e_ok = pg.text_content("#we").strip()
    rec("TC-33", "Подвал: версия и «Все права защищены», контакты, соцсети, форма «Напишите нам»",
        ver == "© 2026 PropTech Platform · версия 3.0 · Все права защищены" and "Туран" not in foot and "СРО4" not in foot
        and pg.locator("#soc a").count() == 4 and "@" in foot and "имя" in e_empty and "e-mail или телефон" in e_bad
        and "Спасибо" in e_ok, f"«{ver}»; {e_ok}")

    # ================= версия 2.2: доработки по замечаниям пользователей =================
    pg.set_viewport_size({"width": 1280, "height": 900})
    pg.goto("file://" + HTML); pg.evaluate("localStorage.clear()"); pg.goto("file://" + HTML)
    scope = pg.text_content("#scope"); h_fl = pg.text_content("#floor_h"); h_ft = pg.text_content("#ft_h")
    lab_ft = pg.text_content('label[for="ft"]')
    rec("TC-36", "О-2: подсказки к полям «Этаж» и «Этажность», пометка «оцениваются квартиры»",
        pg.is_visible("#scope") and "квартиры" in scope and "дома" in scope and "не оцениваются" in scope
        and pg.is_visible("#floor_h") and pg.is_visible("#ft_h") and "всего этажей" in lab_ft
        and "первый и последний этаж" in h_ft,
        f"«{lab_ft}»: {h_ft}")

    # О-1: разделы свёрнуты, в заголовке — краткий итог; состояние запоминается
    calc(pg, exp=False)
    secs = pg.eval_on_selector_all(".sec", "a=>a.map(e=>[e.dataset.sec,e.classList.contains('cl'),"
                                   "e.querySelector('.sh').getAttribute('aria-expanded'),e.querySelector('.ss').textContent])")
    h_col = pg.evaluate("document.getElementById('res').getBoundingClientRect().height")
    pg.click("#sall"); h_exp = pg.evaluate("document.getElementById('res').getBoundingClientRect().height")
    all_open = pg.locator(".sec.cl").count() == 0 and pg.text_content("#sall") == "Свернуть все"
    pg.click("#sall"); pg.click('.sec[data-sec="dc"] .sh'); dc_open = pg.is_visible("#dbars")
    pg.reload(); calc(pg, exp=False); dc_kept = pg.is_visible("#dbars") and pg.locator(".sec.cl").count() == 3
    rec("TC-39", "О-1: разделы результата свёрнуты, в заголовке — итог, состояние запоминается",
        len(secs) == 4 and all(c and a == "false" and len(t) > 10 for _, c, a, t in secs) and all_open
        and dc_open and dc_kept and h_col < 0.6 * h_exp,
        f"высота результата: свёрнуто {h_col:.0f} px, развёрнуто {h_exp:.0f} px; итог «район»: «{secs[2][3]}»")

    # О-3: кнопки «Скопировать» и «История» видны сразу после расчёта, история открывается из шапки
    pg.evaluate("localStorage.removeItem('ph_hist')"); pg.goto("file://" + HTML)
    calc(pg, exp=False, district="Алатауский", area="45", rooms="1", year="2010", floor="3", ft="9", wall="панель", ren="средний")
    calc(pg, exp=False); pg.wait_for_timeout(1200)   # результат плавно прокручивается к экрану
    in_view = pg.evaluate("""['cp','hgo'].every(i=>{const r=document.getElementById(i).getBoundingClientRect();
        return r.top>=0 && r.bottom<=innerHeight && r.width>0})""")
    cnt_btn, cnt_nav = pg.text_content("#hcnt"), pg.text_content("#t4c")
    pg.evaluate("scrollTo(0,0)"); pg.click("#t4"); pg.wait_for_timeout(300)
    # v3.0: история — отдельная вкладка (как «Новостройки»), а не прокрутка главной страницы
    tab_on = pg.is_visible("#p7") and not pg.is_visible("#p1") and "on" in (pg.get_attribute("#t4", "class") or "")
    hist_seen = pg.is_visible("#hist") and pg.locator("#hl .hi").count() == 2
    pg.click("#t1"); pg.click("#hgo"); pg.wait_for_timeout(200); from_btn = pg.is_visible("#p7")
    rec("TC-37", "О-3: «Скопировать результат» и «История оценок» видны без прокрутки; история — отдельная вкладка",
        in_view and cnt_btn == cnt_nav == "2" and tab_on and hist_seen and from_btn,
        f"кнопки на первом экране: {'да' if in_view else 'нет'}; счётчик истории {cnt_btn}; вкладка «История» открывается из шапки и из результата")
    pg.click("#t1")

    # О-4: подсказка под списком ЖК честно показывает, сколько новых ЖК появится
    calc(pg, district="Алатауский", area="54", year="2024", floor="4")
    pg.click('#zrooms button[data-v="2"]'); pg.fill("#zbi", "30 000 000"); pg.click("#zba")
    before = set(pg.evaluate("last.zk.complexes.map(c=>c.name)"))
    btns = pg.eval_on_selector_all("#zadd button", "a=>a.map(e=>[+e.dataset.d,+e.dataset.n,e.textContent])")
    promised = dict((d, n) for d, n, _ in btns)[3_000_000]
    pg.click('#zadd button[data-d="3000000"]')
    after = set(pg.evaluate("last.zk.complexes.map(c=>c.name)")); b3 = num(pg.text_content("#zb"))
    rec("TC-38", "О-4: под списком ЖК — «Добавьте к бюджету» с числом новых ЖК; число совпадает",
        pg.is_visible("#zhelp") and len(btns) == 4 and b3 == 33_000_000 and len(after - before) == promised,
        f"кнопки: {'; '.join(t for _, _, t in btns)}; после «+3 млн» новых ЖК: {len(after - before)}")

    # О-6: быстродействие на слабом устройстве (процессор замедлен в 4 раза)
    cdp = pg.context.new_cdp_session(pg); cdp.send("Emulation.setCPUThrottlingRate", {"rate": 4})
    fill(pg); ts4 = []
    for _ in range(15):
        pg.wait_for_timeout(1200); pg.locator("#go").scroll_into_view_if_needed()
        t = time.perf_counter(); pg.click("#go"); pg.wait_for_selector("#res", state="visible")
        pg.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
        ts4.append((time.perf_counter() - t) * 1000)
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": 1})
    rec("TC-40", "О-6: время расчёта на слабом устройстве (процессор ×4 медленнее, 15 запусков)",
        statistics.median(ts4) < 2000, f"медиана {statistics.median(ts4):.0f} мс, макс {max(ts4):.0f} мс")


    # ================= версия 3.0 (СРО5) =================
    pg.set_viewport_size({"width": 1280, "height": 900})
    pg.goto("file://" + HTML); pg.evaluate("localStorage.clear()"); pg.goto("file://" + HTML)
    calc(pg, district="Алатауский", area="54", year="2024", floor="4", ft="9", wall="кирпич")
    names = pg.evaluate("last.zk.complexes.map(c=>c.name)"); sims = pg.evaluate("last.zk.complexes.map(c=>c.similarity)")
    dists = pg.evaluate("last.zk.complexes.map(c=>c.district)"); best = pg.evaluate("last.zk.complexes[0].best")
    rec("TC-41", "kNN: ЖК выбранного района отсортированы по сходству с запросом (54 м², 2024 г.)",
        names and set(dists) == {"Алатауский"} and sims == sorted(sims, reverse=True) and abs(best["area"] - 54) <= 6
        and ("Болашак" not in names or "Arena City. Sport" not in names or names.index("Arena City. Sport") < names.index("Болашак")),
        "; ".join(f"{n} {s}%" for n, s in zip(names[:4], sims[:4])))
    nb_before = pg.locator("#znz .zi").count(); pg.click("#znb"); pg.wait_for_timeout(200)
    near = pg.evaluate("last.zk.nearby.map(c=>c.district)"); shown = pg.locator("#znz .zi").count()
    rec("TC-42", "Соседние районы — отдельной кнопкой, только районы, граничащие с выбранным",
        nb_before == 0 and shown > 0 and set(near) <= {"Ауэзовский", "Наурызбайский", "Жетысуский", "Алмалинский"},
        f"до нажатия: {nb_before}; после: {shown} ЖК; районы: {', '.join(sorted(set(near)))}")
    rp_ru = pg.text_content("#rp"); pg.click('#lang button[data-l="kk"]'); pg.wait_for_timeout(200)
    kk = (pg.text_content("#go"), pg.text_content("#t5"), pg.input_value("#district"), pg.text_content("#rp"))
    pg.click('#lang button[data-l="en"]'); pg.wait_for_timeout(200)
    en = (pg.text_content("#go"), pg.text_content("#t5"), pg.text_content('#district option[value="Алатауский"]'), pg.text_content("#zk .tt"))
    pg.reload(); kept = pg.text_content("#go")
    pg.click('#lang button[data-l="ru"]'); ru = pg.text_content("#go")
    rec("TC-43", "Три языка: интерфейс, районы и результат переводятся, выбор запоминается",
        kk[0] == "Құнын есептеу" and kk[1] == "Жаңа үйлер" and kk[2] == "Алатауский" and kk[3] == rp_ru
        and en[0] == "Calculate price" and en[2] == "Alatau" and en[3] == "Where to buy for this amount"
        and kept == "Calculate price" and ru == "Рассчитать стоимость",
        f"KZ: «{kk[0]}», EN: «{en[0]}», район EN: «{en[2]}»; после перезагрузки: «{kept}»")
    pg.click("#t5"); pg.wait_for_timeout(200); n_all = pg.locator("#nbl .nbi").count()
    first_tags = pg.eval_on_selector_all("#nbl .nbi .tag", "a=>a.slice(0,3).map(e=>e.textContent)")
    pg.select_option("#nbs", "construction"); n_c = pg.locator("#nbl .nbi").count()
    pg.select_option("#nbd", "Бостандыкский"); n_cb = pg.locator("#nbl .nbi").count()
    rec("TC-44", "Вкладка «Новостройки»: строящиеся первыми, фильтры по статусу и району",
        n_all >= 90 and all(t == "строится" for t in first_tags) and 0 < n_c < n_all and 0 < n_cb < n_c,
        f"всего {n_all}, строится {n_c}, строится в Бостандыкском {n_cb}")
    pg.click("#accb"); off = pg.text_content("#aoff"); dis = pg.is_disabled("#ago")
    rec("TC-45", "Аккаунт без сервера: понятное сообщение, кнопка входа недоступна, сайт работает",
        dis and "сервер" in off and pg.text_content("#apist").strip().endswith("offline"), off[:90])
    pg.click("#t1")
    css = pg.evaluate("""(()=>{const g=e=>getComputedStyle(document.querySelector(e));
        return [g('.hero').backgroundImage,g('#form').boxShadow,g('#go').backgroundColor,g('body').backgroundColor,getComputedStyle(document.querySelector('#rp')).fontFamily]})()""")
    rec("TC-46", "Редизайн: без градиента и теней, графитовая кнопка, цифры моноширинным шрифтом",
        css[0] == "none" and css[1] == "none" and css[2] == "rgb(17, 19, 21)" and css[3] == "rgb(245, 245, 243)" and "Mono" in css[4],
        f"фон шапки: {css[0]}; тень: {css[1]}; кнопка: {css[2]}")
    # ---- доработки после просмотра командой (границы полей, выравнивание при смене языка, плашки) ----
    pg.goto("file://" + HTML)
    typed = {}
    for i, txt in (("floor", "-2"), ("ft", "-1"), ("year", "-2"), ("area", "-0,1")):
        pg.fill("#" + i, ""); pg.click("#" + i); pg.keyboard.type(txt); typed[i] = pg.input_value("#" + i)
    no_minus = all("-" not in v for v in typed.values())
    lim = pg.evaluate("LIM"); msgs = []
    for kw in (dict(area="12"), dict(ft="34", floor="5"), dict(year="1942"), dict(floor="0")):
        msgs.append(calc(pg, exp=False, **kw)[0])
    attrs = pg.evaluate("['area','year','ft','floor'].map(i=>[document.getElementById(i).min,document.getElementById(i).max])")
    rec("TC-47", "Границы полей из базы объявлений kn.kz: минус не вводится, площадь от 13 м², этажность до 33, год от 1943, этаж от 1",
        no_minus and lim["area"][0] == 13 and lim["floors"][1] == 33 and lim["year"][0] == 1943
        and "от 13 до 250" in msgs[0] and "от 1 до 33" in msgs[1] and "от 1943" in msgs[2] and "Этаж" in msgs[3]
        and attrs[0] == ["13", "250"] and attrs[2] == ["1", "33"],
        f"ввод «-2» → «{typed['floor']}»; 12 м²: «{msgs[0]}»; 34 этажа: «{msgs[1]}»; 1942 г.: «{msgs[2]}»")
    pos = {}
    for l in ("ru", "kk", "en"):
        pg.click(f'#lang button[data-l="{l}"]'); pg.wait_for_timeout(150)
        pos[l] = pg.evaluate("[document.querySelector('.hero h1').getBoundingClientRect().top+scrollY,document.querySelector('#form').getBoundingClientRect().top+scrollY]")
    pg.click('#lang button[data-l="ru"]')
    same = max(p[0] for p in pos.values()) - min(p[0] for p in pos.values()) <= 1
    rec("TC-48", "Смена языка не сдвигает заголовок: верх заголовка одинаков на RU/KZ/EN",
        same, "верх заголовка: " + ", ".join(f"{k.upper()} {v[0]:.0f} px" for k, v in pos.items()))
    # точка на карте: клик по карте ставит дом, район подставляется по карте, в объяснении есть «Расположение»
    pg.goto("file://" + HTML); fill(pg, district="Алатауский")
    pg.click("#mgo"); pg.wait_for_timeout(200); in_tab = pg.is_visible("#p8") and not pg.is_visible("#p1")
    pg.evaluate("mapCenter(43.2382,76.9455,14);FM.setMarkers([])"); box = pg.locator("#map").bounding_box()
    pg.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2); pg.wait_for_timeout(100)
    pin = pg.evaluate("pin"); pg.click("#muse"); pg.wait_for_timeout(200)
    mtxt = pg.text_content("#mtxt"); dsel = pg.input_value("#district"); back = pg.is_visible("#p1")
    pg.click("#go"); pg.wait_for_timeout(300); expand_all(pg)
    loc_row = pg.evaluate("factorRows().map(r=>r[0]).find(t=>t.startsWith('Расположение'))") or ""
    p_center = price(pg); pg.click("#mclr"); pg.click("#go"); pg.wait_for_timeout(300); p_typ = price(pg)
    rec("TC-55", "Вкладка «Карта»: из формы открывается карта, клик ставит точку, район определяется по карте, расположение входит в прогноз",
        in_tab and back and pin and abs(pin["lat"] - 43.2382) < 0.002 and abs(pin["lon"] - 76.9455) < 0.002 and dsel != "Алатауский"
        and "км" in mtxt and "метро" in loc_row and p_center != p_typ,
        f"точка {pin}; «{mtxt[:70]}»; район → {dsel}; «{loc_row[:70]}»; центр {sp(p_center)} ₸ / типичное {sp(p_typ)} ₸")
    # карты «Где купить» и «Новостройки»: метки с номерами как в списке, подсказка по клику
    calc(pg, district="Алатауский", area="54", year="2024", floor="4", ft="9", wall="кирпич")
    z_mk = pg.locator("#zmap .mk").count(); z_num = pg.locator("#zl .zi .num").count()
    pg.evaluate("document.querySelector('#zmap .mk').click()"); tip = pg.text_content("#zmap .mtip")
    pg.click("#t5"); pg.wait_for_timeout(200); nb_mk = pg.locator("#nbmap .mk").count(); nb_num = pg.locator("#nbl h3 .num").count()
    pg.click("#t1")
    rec("TC-57", "Карты: ЖК из подбора и новостройки отмечены на карте, номера совпадают со списком, по клику — подсказка",
        z_mk > 0 and z_mk == z_num and "ЖК" in tip and "сходство" in tip and nb_mk >= 50 and nb_mk == nb_num,
        f"«Где купить»: {z_mk} меток; новостройки: {nb_mk} меток; подсказка: «{tip[:60]}»")
    # обычный посетитель без входа (без режима автотеста): 3 бесплатные оценки, история закрыта — даже без сервера
    pg.evaluate("sessionStorage.setItem('ph_real','1');localStorage.clear()"); pg.goto("file://" + HTML)
    real = pg.evaluate("window.PH_TEST")
    for k in range(3):
        calc(pg, area=str(50 + k), exp=False)
    free3 = pg.text_content("#free"); calc(pg, area="60", exp=False); blocked = pg.is_visible("#ovf"); off = pg.is_visible("#ovfoff")
    pg.click("#ovfc"); pg.click("#t4"); pg.wait_for_timeout(150); hlock = pg.is_visible("#hlock") and not pg.is_visible("#hist")
    pg.evaluate("sessionStorage.removeItem('ph_real');localStorage.clear()"); pg.goto("file://" + HTML)
    rec("TC-60", "Без входа даже без сервера: 3 бесплатные оценки, 4-я просит войти, история закрыта",
        real is False and "закончились" in free3 and blocked and off and hlock, f"после 3-й: «{free3.strip()[:60]}»; 4-я — окно входа; история закрыта")
    pills = pg.text_content(".pills")
    rec("TC-49", "Плашка «Offline-ready» убрана, вместо неё — языки сайта",
        "Offline" not in pills and "RU · KZ · EN" in pills, pills.strip()[:120])
    rec("TC-34", "Нет ошибок JavaScript во всех сценариях", not js_errors, f"ошибок: {len(js_errors)}")
    pg.set_viewport_size({"width": 390, "height": 844}); calc(pg); check_listing(100_000_000)
    sw = pg.evaluate("document.documentElement.scrollWidth")
    rec("TC-35", "Ширина 390 пикселей с новыми блоками (вердикт, ЖК, район, подвал)", sw <= 390, f"ширина содержимого {sw} пикселей")

    b.close()

json.dump(dict(results=R, base_price=base_price), open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
for r in R:
    print(("PASS" if r["ok"] else "FAIL"), r["tc"], r["name"], "→", r["actual"])
