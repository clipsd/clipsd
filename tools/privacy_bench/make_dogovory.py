# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Проверочный набор «Договоры» (dogovory-v1) для «Скрыть личные данные», шаг 3 плана поиска личных данных.

Слова владельца 30.11.2026: «если договора всякие разные, в А4, в любых форматах… чтобы у него точно так же можно было
скрывать все данные». Вымышленные договоры и похожие бумаги на болгарском, русском и английском: договор с
преамбулой сторон и блоком реквизитов (на экране в просмотрщике PDF и «фото» листа А4), доверенность или заявление,
акт или счёт с реквизитами; отрицательные: текст о договорах без данных, оглавление, счёт без личных данных. Все
номера вымышленные, с верными контрольными суммами (ЕГН, ЛНЧ, ЕИК, ИНН, ОГРН, СНИЛС, VAT, IBAN, счёт по БИК).

Разметка как в make_set.py (тот же формат, те же варианты s1, s15, jpg, low); типы добавлены: account (расчётный и
корреспондентский счёт РФ), bank_code (BIC, БИК). Суммы, предмет, даты договора и номера пунктов не размечены:
закрытие на них считается ложным (так проверяется, что они остаются открытыми).

  python tools/privacy_bench/make_dogovory.py [--out DIR] [--overlay]
  python tools/privacy_bench/run.py --set ~/.cache/clipsd-work/privacy-bench/dogovory-v1 --out DIR --capture
"""
import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_set as ms  # noqa: E402
from PyQt6.QtCore import QRectF  # noqa: E402

SET_NAME = "dogovory-v1"
GENERATOR = "make_dogovory.py 1"
SEED = 20261130
OUT = Path.home() / ".cache" / "clipsd-work" / "privacy-bench" / SET_NAME
ms.TYPES = ms.TYPES + ("account", "bank_code")
POS_KINDS = ("dog_screen", "dog_photo", "akt_screen")
NEG_KINDS = ("dog_text", "toc", "invoice_nopii")
PHOTO_KINDS = {"dog_photo"}
SIZES = {"dog_screen": (1240, 900), "dog_photo": (1000, 1240), "akt_screen": (1180, 760),
         "dog_text": (1100, 760), "toc": (1000, 720), "invoice_nopii": (1100, 700)}
LANGS = ms.LANGS
SERIF, SANS = ms.SERIF, ms.SANS


def ogrn(rng) -> str:
    body = "1" + ms.digits(rng, 11)
    return body + str(int(body) % 11 % 10)


def bik(rng) -> str:
    return "04" + ms.digits(rng, 7)


def rs_account(rng, b: str, corr: bool = False) -> str:
    """Счёт РФ из 20 цифр с контрольной цифрой по БИК (веса 7 1 3): расчётный (последние 3 цифры БИК) или
    корреспондентский («0» и 5-6 цифры БИК)."""
    head = ("30101" if corr else rng.choice(["40817", "40702", "40802"])) + "810"
    tail = ms.digits(rng, 11)
    key = ("0" + b[4:6]) if corr else b[-3:]
    for d in "0123456789":
        acc = head + d + tail
        s = key + acc
        if sum(int(c) * (7, 1, 3)[i % 3] for i, c in enumerate(s)) % 10 == 0:
            return acc
    raise AssertionError


def snils(rng) -> str:
    body = ms.digits(rng, 9)
    c = sum(int(a) * (9 - i) for i, a in enumerate(body)) % 101
    c = 0 if c == 100 else c
    return f"{body[:3]}-{body[3:6]}-{body[6:9]} {c:02d}"


def lnch(rng) -> str:
    body = ms.digits(rng, 9)
    return body + str(sum(int(a) * b for a, b in zip(body, (21, 19, 17, 13, 11, 9, 7, 3, 1))) % 10)


def bg_iban(rng) -> str:
    return ms.iban(rng, "BG", ms.IBAN_FMT["BG"])


def gb_iban(rng) -> str:
    return ms.iban(rng, "GB", ms.IBAN_FMT["GB"])


def sheet(pg, screen: bool, title_bar: str):
    """Лист А4: на экране в просмотрщике PDF, на «фото» лист на столе."""
    if screen:
        y = pg.chrome(title_bar)
        pg.box(QRectF(0, y, pg.w, pg.h - y), pg.t["viewer"])
        r = QRectF(110, y + 16, pg.w - 220, pg.h - y - 16)
    else:
        pg.box(QRectF(0, 0, pg.w, pg.h), "#b9ad9c")
        r = QRectF(50, 40, pg.w - 100, pg.h - 80)
    pg.box(r, "#ffffff")
    return r


def lines_out(pg, x, y, lines, size=14, step=24, family=SERIF):
    for parts in lines:
        pg.run(x, y, parts, size, "#111111", family=family)
        y += step
    return y


def sign_line(pg, rng, x, y, label, decode, size=14):
    """«Подпись: ~~~ /И. Тестов/»: подпись (росчерк) правее подписи поля, расшифровка в скобках или через «/»."""
    end = pg.run(x, y, label + " ", size, "#111111", True)
    ms.draw_signature(pg, end + 6, y - 14, 130, 40, rng)
    pg.run(end + 150, y, ["(", (decode, "name"), ")"], size, "#111111")


def pos_dog_screen(pg, rng, lang, photo=False):
    a, b = ms.person(rng, lang, "f"), ms.person(rng, lang, "m")
    r = sheet(pg, not photo, {"bg": "Договор_за_услуга.pdf", "ru": "Договор_оказания_услуг.pdf",
                              "en": "Service_agreement.pdf"}[lang])
    x, y = r.left() + 50, r.top() + 40
    if lang == "bg":
        pg.run(x + 240, y, "ДОГОВОР ЗА ИЗВЪРШВАНЕ НА УСЛУГА", 18, "#111111", True, SERIF)
        eik = ms.eik(rng)
        y = lines_out(pg, x, y + 46, [
            ["Днес, 12.11.2026 г., в гр. Варна, между:"],
            ["1. „Примерна Фирма“ ЕООД, ЕИК ", (eik, "company_id"), ", със седалище и адрес на управление:"],
            [("гр. Варна, ул. „Тестова“ № 5", "address"), ", представлявано от ", (b["full_mid"], "name"), ","],
            ["   наричано ВЪЗЛОЖИТЕЛ, и"],
            ["2. ", (a["full_mid"], "name"), ", ЕГН ", (a["nat_id"], "national_id"), ", л.к. № ", (a["id_no"], "doc"),
             ", издадена на ", ("14.03.2019", "doc"), " г."],
            ["   от ", ("МВР – Варна", "doc"), ", постоянен адрес: ", (a["addr"], "address"), ","],
            ["   тел.: ", (a["phone"], "phone"), ", e-mail: ", (a["email"], "email"), ", наричан ИЗПЪЛНИТЕЛ."],
            [""],
            ["1. Предмет: монтаж на нагревателно фолио 40 кв. м в срок до 20.12.2026 г."],
            ["2. Цена: 1 850,00 лв. с ДДС, платима по банков път по сметка:"],
            ["   IBAN: ", (ms.group(bg_iban(rng)), "iban"), ", BIC: ", ("EXBGBGSF", "bank_code"), "."],
            ["3. Срокът на договора е 12 месеца, считано от 01.12.2026 г."],
        ])
        y += 30
        pg.run(x, y, "ВЪЗЛОЖИТЕЛ:", 14, "#111111", True)
        pg.run(x + 470, y, "ИЗПЪЛНИТЕЛ:", 14, "#111111", True)
        sign_line(pg, rng, x, y + 40, "Подпис:", b["first"][0] + ". " + b["last"])
        sign_line(pg, rng, x + 470, y + 40, "Подпис:", a["first"][0] + ". " + a["last"])
    elif lang == "ru":
        pg.run(x + 250, y, "ДОГОВОР ОКАЗАНИЯ УСЛУГ № 17/11", 18, "#111111", True, SERIF)
        b_ = bik(rng)
        y = lines_out(pg, x, y + 46, [
            ["г. Казань                                                                                   12 ноября 2026 г."],
            ["Гражданин ", (a["full_mid"], "name"), ", дата рождения ", (ms.dmy(a["birth"]), "birthdate"), ","],
            ["паспорт серия ", (a["id_no"][:5], "doc"), " № ", (a["id_no"][6:], "doc"), ", выдан ", ("ОВД района Примерный г. Казани", "doc")],
            [("14.03.2015", "doc"), ", код подразделения ", ("160-005", "doc"), ", ИНН ", (a["nat_id"], "national_id"),
             ", СНИЛС ", (snils(rng), "national_id"), ","],
            ["зарегистрированный по адресу: ", (a["addr"], "address"), ","],
            ["именуемый в дальнейшем «Заказчик», и ООО «Пример Сервис», в лице директора ", (b["full_mid"], "name"), ","],
            ["действующего на основании Устава, именуемое в дальнейшем «Исполнитель», заключили договор:"],
            [""],
            ["1.1. Исполнитель выполняет монтаж тёплого пола площадью 40 кв. м до 20.12.2026 г."],
            ["2.1. Стоимость работ 95 000 руб., НДС не облагается. Оплата в течение 5 банковских дней."],
            ["Реквизиты Заказчика: тел. ", (a["phone"], "phone"), ", e-mail: ", (a["email"], "email")],
            ["р/с ", (rs_account(rng, b_), "account"), " в АО «Пример Банк», БИК ", (b_, "bank_code"), ","],
            ["к/с ", (rs_account(rng, b_, True), "account")],
        ])
        y += 26
        pg.run(x, y, "Заказчик:", 14, "#111111", True)
        pg.run(x + 470, y, "Исполнитель:", 14, "#111111", True)
        sign_line(pg, rng, x, y + 40, "Подпись", a["last"] + " " + a["first"][0] + ". " + a["mid"][0] + ".")
        sign_line(pg, rng, x + 470, y + 40, "Подпись", b["last"] + " " + b["first"][0] + ". " + b["mid"][0] + ".")
    else:
        pg.run(x + 260, y, "SERVICE AGREEMENT", 18, "#111111", True, SERIF)
        vat = ms.gb_vat(rng)
        y = lines_out(pg, x, y + 46, [
            ["This agreement is made on 12 November 2026 between:"],
            ["(1) Sample Works Ltd, VAT No. ", (f"GB {vat[:3]} {vat[3:7]} {vat[7:]}", "company_id"), ", represented by ",
             (f"{b['first']} {b['last']}", "name"), " (the Client); and"],
            ["(2) Full name: ", (f"{a['first']} {a['last']}", "name"), ", date of birth: ", (ms.dmy(a["birth"]), "birthdate"), ","],
            ["    National Insurance No. ", (a["nat_id"], "national_id"), ", passport no. ", (a["id_no"], "doc"),
             ", issued on ", ("14.03.2019", "doc"), ","],
            ["    Address: ", (a["addr"], "address"), ","],
            ["    phone ", (a["phone"], "phone"), ", email ", (a["email"], "email"), " (the Contractor)."],
            [""],
            ["1. The Contractor will install 40 sq m of underfloor heating by 20 December 2026."],
            ["2. The price is £1,650 payable within 14 days to the account below:"],
            ["   IBAN: ", (ms.group(gb_iban(rng)), "iban"), ", BIC: ", ("EXGBGB2L", "bank_code"), "."],
            ["3. Clause 3.1 applies for 12 months from 1 December 2026."],
        ])
        y += 30
        pg.run(x, y, "Client:", 14, "#111111", True)
        pg.run(x + 470, y, "Contractor:", 14, "#111111", True)
        sign_line(pg, rng, x, y + 40, "Signature:", f"{b['first']} {b['last']}")
        sign_line(pg, rng, x + 470, y + 40, "Signature:", f"{a['first']} {a['last']}")


def pos_dog_photo(pg, rng, lang):
    """Доверенность или заявление на «фото» листа А4."""
    a, b = ms.person(rng, lang, "m"), ms.person(rng, lang, "f")
    r = sheet(pg, False, "")
    x, y = r.left() + 60, r.top() + 60
    if lang == "bg":
        pg.run(x + 290, y, "ПЪЛНОМОЩНО", 22, "#111111", True, SERIF)
        y = lines_out(pg, x, y + 60, [
            ["Долуподписаният ", (a["full_mid"], "name"), ","],
            ["ЕГН ", (a["nat_id"], "national_id"), ", л.к. № ", (a["id_no"], "doc"), ", издадена на ", ("02.06.2021", "doc"), " г."],
            ["от ", ("МВР – Бургас", "doc"), ", постоянен адрес: ", (a["addr"], "address")],
            [""],
            ["УПЪЛНОМОЩАВАМ"],
            [""],
            [(b["full_mid"], "name"), ", ЛНЧ ", (lnch(rng), "national_id"), ","],
            ["адрес: ", (b["addr"], "address"), ", тел. ", (b["phone"], "phone")],
            [""],
            ["да ме представлява пред „Енерго-Про Продажби“ АД по всички въпроси,"],
            ["свързани с договор № 3004567 за обект в гр. Варна, за срок от 6 месеца."],
        ], 16, 30)
        y += 60
        pg.run(x, y, "Дата: 25.11.2026 г.", 16, "#111111")
        sign_line(pg, rng, x + 420, y, "Подпис:", a["first"][0] + ". " + a["last"], 16)
    elif lang == "ru":
        pg.run(x + 290, y, "ДОВЕРЕННОСТЬ", 22, "#111111", True, SERIF)
        y = lines_out(pg, x, y + 60, [
            ["г. Самара, двадцать пятое ноября две тысячи двадцать шестого года."],
            ["Я, ", (a["full_mid"], "name"), ", ", (ms.dmy(a["birth"]), "birthdate"), " года рождения,"],
            ["паспорт серия ", (a["id_no"][:5], "doc"), " № ", (a["id_no"][6:], "doc"), ", выдан ", ("ГУ МВД России по Самарской обл.", "doc")],
            [("12.04.2018", "doc"), ", зарегистрированный по адресу: ", (a["addr"], "address"), ","],
            ["настоящей доверенностью уполномочиваю"],
            [(b["full_mid"], "name"), ", СНИЛС ", (snils(rng), "national_id"), ", тел. ", (b["phone"], "phone"), ","],
            ["получить заказное письмо № 44300012 в отделении связи и расписаться за меня."],
            ["Доверенность выдана сроком на 1 (один) год без права передоверия."],
        ], 16, 30)
        y += 60
        sign_line(pg, rng, x + 380, y, "Подпись", a["last"] + " " + a["first"][0] + ".", 16)
    else:
        pg.run(x + 250, y, "LETTER OF AUTHORITY", 22, "#111111", True, SERIF)
        y = lines_out(pg, x, y + 60, [
            ["I, Full name: ", (f"{a['first']} {a['last']}", "name"), ", date of birth: ", (ms.dmy(a["birth"]), "birthdate"), ","],
            ["of Address: ", (a["addr"], "address"), ","],
            ["National Insurance No. ", (a["nat_id"], "national_id"), ", phone ", (a["phone"], "phone"), ","],
            ["authorise ", ("Mrs " + b["first"] + " " + b["last"], "name", True), " to collect parcel ref. 88201457"],
            ["on my behalf from the Sampleton depot before 31 December 2026."],
        ], 16, 30)
        y += 60
        pg.run(x, y, "Date: 25 November 2026", 16, "#111111")
        sign_line(pg, rng, x + 420, y, "Signature:", f"{a['first'][0]}. {a['last']}", 16)


def pos_akt_screen(pg, rng, lang):
    """Акт или счёт: блок реквизитов сторон."""
    a, b = ms.person(rng, lang, "m"), ms.person(rng, lang, "f")
    r = sheet(pg, True, {"bg": "Приемо-предавателен_протокол.pdf", "ru": "Акт_выполненных_работ.pdf",
                         "en": "Completion_certificate.pdf"}[lang])
    x, y = r.left() + 40, r.top() + 34
    if lang == "bg":
        pg.run(x + 170, y, "ПРИЕМО-ПРЕДАВАТЕЛЕН ПРОТОКОЛ № 41 / 28.11.2026", 17, "#111111", True, SERIF)
        y = lines_out(pg, x, y + 40, [
            ["Днес страните приеха извършения монтаж по договор от 12.11.2026 г. на стойност 1 850,00 лв."],
        ])
        y += 20
        e = ms.eik(rng)
        col = [["Възложител:"], ["„Тестов Монтаж“ ЕООД"], ["ЕИК: ", (e, "company_id")], ["ДДС №: ", ("BG" + e, "company_id")],
               ["МОЛ: ", (b["full"], "name")], ["Адрес: ", ("гр. Варна, бул. „Мнима“ 7", "address")],
               ["IBAN: ", (bg_iban(rng), "iban")]]
        col2 = [["Изпълнител:"], ["Име: ", (a["full_mid"], "name")], ["ЕГН: ", (a["nat_id"], "national_id")],
                ["Адрес: ", (a["addr"], "address")], ["Тел.: ", (a["phone"], "phone")], ["E-mail: ", (a["email"], "email")]]
    elif lang == "ru":
        pg.run(x + 230, y, "АКТ № 41 от 28 ноября 2026 г.", 17, "#111111", True, SERIF)
        y = lines_out(pg, x, y + 40, [["Работы по договору № 17/11 выполнены полностью на сумму 95 000 руб. Претензий нет."]])
        y += 20
        b_ = bik(rng)
        inn10 = ms.inn10(rng)
        col = [["Исполнитель:"], ["ООО «Пример Сервис»"], ["ИНН ", (inn10, "company_id"), " КПП ", ("165501001", "company_id")],
               ["ОГРН ", (ogrn(rng), "company_id")], ["р/с ", (rs_account(rng, b_), "account")], ["БИК ", (b_, "bank_code")],
               ["Директор ", (b["last"] + " " + b["first"][0] + ". " + b["mid"][0] + ".", "name")]]
        col2 = [["Заказчик:"], ["ФИО: ", (a["full_mid"], "name")], ["ИНН ", (a["nat_id"], "national_id")],
                ["Адрес: ", (a["addr"], "address")], ["Тел.: ", (a["phone"], "phone")], ["E-mail: ", (a["email"], "email")]]
    else:
        pg.run(x + 230, y, "COMPLETION CERTIFICATE No. 41", 17, "#111111", True, SERIF)
        y = lines_out(pg, x, y + 40, [["The works under the agreement of 12 November 2026 for £1,650 are accepted in full."]])
        y += 20
        vat = ms.gb_vat(rng)
        col = [["Client:"], ["Sample Works Ltd"], ["VAT No.: ", ("GB" + vat, "company_id")], ["Represented by: ", (b["full"], "name")],
               ["Address: ", ("1 Commerce Way, Sampleton SN1 1AA", "address")], ["IBAN: ", (gb_iban(rng), "iban")]]
        col2 = [["Contractor:"], ["Full name: ", (f"{a['first']} {a['last']}", "name")],
                ["National Insurance No.: ", (a["nat_id"], "national_id")], ["Address: ", (a["addr"], "address")],
                ["Phone: ", (a["phone"], "phone")], ["Email: ", (a["email"], "email")]]
    yy = y
    for k, parts in enumerate(col):
        pg.run(x, yy + k * 26, parts, 14, "#111111", k == 0, SANS)
    for k, parts in enumerate(col2):
        pg.run(x + 520, yy + k * 26, parts, 14, "#111111", k == 0, SANS)
    yy += max(len(col), len(col2)) * 26 + 40
    lab = {"bg": "Подпис:", "ru": "Подпись", "en": "Signature:"}[lang]
    sign_line(pg, rng, x, yy, lab, (b["first"][0] + ". " + b["last"]))
    sign_line(pg, rng, x + 520, yy, lab, (a["first"][0] + ". " + a["last"]))


def neg_dog_text(pg, rng, lang):
    r = sheet(pg, True, {"bg": "Общи_условия.pdf", "ru": "Общие_условия.pdf", "en": "Terms.pdf"}[lang])
    x, y = r.left() + 50, r.top() + 40
    T = {"bg": ("ОБЩИ УСЛОВИЯ НА ДОГОВОРА", [
        "1.1. Възложителят възлага, а Изпълнителят приема да извърши монтаж в срок до 30 дни.",
        "1.2. Цената по договора е 1 850,00 лв. с ДДС и се заплаща по банков път.",
        "2.1. Страните подписват приемо-предавателен протокол в 3-дневен срок.",
        "2.2. При забава Изпълнителят дължи неустойка 0,5 % на ден, но не повече от 10 %.",
        "3.1. Договорът може да бъде прекратен с 14-дневно писмено предизвестие.",
        "4.1. Възложителят посочва в договора своите три имена, ЕГН и адрес.",
        "5.1. Споровете се решават от компетентния съд в гр. Варна.",
        "Договорът се състои от 4 страници и се подписва в 2 еднообразни екземпляра."]),
         "ru": ("ОБЩИЕ УСЛОВИЯ ДОГОВОРА", [
        "1.1. Заказчик поручает, а Исполнитель принимает на себя выполнение работ в срок до 30 дней.",
        "1.2. Цена договора составляет 95 000 руб., НДС не облагается.",
        "2.1. Стороны подписывают акт выполненных работ в течение 3 рабочих дней.",
        "2.2. За просрочку Исполнитель уплачивает пеню 0,1 % в день, но не более 10 %.",
        "3.1. Договор может быть расторгнут с письменным уведомлением за 14 дней.",
        "4.1. В договоре указываются ФИО, паспортные данные и адрес регистрации сторон.",
        "5.1. Споры рассматриваются в суде по месту нахождения Исполнителя.",
        "Договор составлен на 4 листах в 2 экземплярах, имеющих равную юридическую силу."]),
         "en": ("GENERAL TERMS OF THE AGREEMENT", [
        "1.1. The Client engages the Contractor to complete the works within 30 days.",
        "1.2. The price is £1,650 including VAT, payable by bank transfer.",
        "2.1. The parties sign a completion certificate within 3 working days.",
        "2.2. Late completion incurs a penalty of 0.5% per day, capped at 10%.",
        "3.1. Either party may terminate the agreement on 14 days' written notice.",
        "4.1. The agreement states each party's full name, date of birth and address.",
        "5.1. Disputes are settled by the courts of England and Wales.",
        "The agreement consists of 4 pages and is signed in 2 identical copies."])}[lang]
    pg.run(x + 230, y, T[0], 18, "#111111", True, SERIF)
    lines_out(pg, x, y + 50, [[s] for s in T[1]], 14, 34)


def neg_toc(pg, rng, lang):
    r = sheet(pg, True, {"bg": "Договор_съдържание.pdf", "ru": "Договор_содержание.pdf", "en": "Agreement_contents.pdf"}[lang])
    x, y = r.left() + 60, r.top() + 40
    T = {"bg": ("Съдържание", ["1. Предмет на договора", "2. Цена и начин на плащане", "3. Срокове", "4. Права и задължения",
                               "5. Неустойки", "6. Прекратяване", "7. Подписи и реквизити на страните", "Приложение 1. Количествена сметка"]),
         "ru": ("Содержание", ["1. Предмет договора", "2. Цена и порядок расчётов", "3. Сроки", "4. Права и обязанности",
                               "5. Ответственность", "6. Расторжение", "7. Адреса и реквизиты сторон", "Приложение 1. Смета"]),
         "en": ("Contents", ["1. Subject of the agreement", "2. Price and payment", "3. Timing", "4. Rights and duties",
                             "5. Penalties", "6. Termination", "7. Signatures and details of the parties", "Schedule 1. Bill of quantities"])}[lang]
    pg.run(x, y, T[0], 20, "#111111", True, SERIF)
    for k, item in enumerate(T[1]):
        pg.run(x, y + 50 + k * 36, item, 15, "#111111", family=SERIF)
        pg.run(x + 640, y + 50 + k * 36, str(2 + k * 2), 15, "#111111", family=SERIF)


def neg_invoice_nopii(pg, rng, lang):
    r = sheet(pg, True, {"bg": "Оферта_118.pdf", "ru": "Коммерческое_предложение_118.pdf", "en": "Quote_118.pdf"}[lang])
    x, y = r.left() + 40, r.top() + 36
    T = {"bg": ("ОФЕРТА № 118 / 28.11.2026", ["№", "Наименование", "К-во", "Цена", "Сума"], "Общо с ДДС: 1 850,00 лв.",
                "Валидност на офертата: 30 дни. Срок за доставка: 5 работни дни."),
         "ru": ("КОММЕРЧЕСКОЕ ПРЕДЛОЖЕНИЕ № 118 от 28.11.2026", ["№", "Наименование", "Кол-во", "Цена", "Сумма"],
                "Итого: 95 000,00 руб.", "Предложение действительно 30 дней. Срок поставки 5 рабочих дней."),
         "en": ("QUOTE No. 118 · 28 November 2026", ["#", "Item", "Qty", "Price", "Amount"], "Total incl. VAT: £1,650.00",
                "This quote is valid for 30 days. Delivery within 5 working days.")}[lang]
    pg.run(x, y, T[0], 18, "#111111", True, SERIF)
    items = [["1", "Heating film 50 cm / Фолио", "40 м", "18,50", "740,00"], ["2", "Thermostat TR-200", "2", "64,90", "129,80"],
             ["3", "Installation / Монтаж", "1", "980,20", "980,20"]]
    save = pg.t
    pg.t = ms.THEMES["light"]
    yy = pg.table(x, y + 50, [40, 420, 100, 120, 120], items, T[1], 14, 32)
    pg.t = save
    pg.run(x + 470, yy + 20, T[2], 15, "#111111", True)
    pg.run(x, yy + 70, T[3], 14, "#111111")


BUILDERS = {"dog_screen": pos_dog_screen, "dog_photo": pos_dog_photo, "akt_screen": pos_akt_screen,
            "dog_text": neg_dog_text, "toc": neg_toc, "invoice_nopii": neg_invoice_nopii}


def render(base_id: str, seed: int, scale: float):
    pol, lang, kind = base_id.split("-", 2)
    w, h = SIZES[kind]
    pg = ms.Page(w, h, scale, "light")
    BUILDERS[kind](pg, random.Random(f"{seed}:{base_id}:content"), lang)
    img = pg.finish()
    photo = kind in PHOTO_KINDS
    if photo:
        img = ms.photo_effect(img, random.Random(f"{seed}:{base_id}:photo"))
    return img, pg.frags, dict(lang=lang, kind=kind, polarity=pol, theme="light", photo=photo, size_points=[w, h])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--overlay", action="store_true")
    a = ap.parse_args()
    ms.SET_NAME, ms.GENERATOR = SET_NAME, GENERATOR
    ms.POS_KINDS, ms.NEG_KINDS = POS_KINDS, NEG_KINDS
    ms.render = render   # make_set.make вызывает render этого набора
    items = ms.make(Path(a.out), a.seed)
    pos = sum(1 for m in items if m["polarity"] == "pos")
    print(f"{len(items)} картинок ({pos} с личными данными), фрагментов {sum(len(m['fragments']) for m in items)}: {a.out}")
    if a.overlay:
        print(f"рамки разметки: {ms.overlay(Path(a.out))}")


if __name__ == "__main__":
    main()
