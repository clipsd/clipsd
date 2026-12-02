# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""«Скрыть личные данные», шаг 3 плана поиска личных данных (1.36.4): правила с контрольными суммами и подписями полей.

Номера стран (ЕГН, ЛНЧ, ЕИК, ИНН, СНИЛС, NI, НДС-номера, PESEL, DNI, codice fiscale, TCKN, NIR, Steuer-ID, РНОКПП,
NIF, 身份证) с подписью рядом и без неё, замены распознавания O/0, I/1, S/5 только при сошедшейся сумме, склейка номера,
разбитого на слова; телефоны горячих линий (phonenumbers); подписи полей на 12 языках (имя, дата рождения, адрес,
номер документа), столбец имён таблицы, приветствие; отрицательные примеры (номера заказов, годы, суммы, код, списки,
артикулы, инструкции) не закрываются; без python-stdnum и phonenumbers всё работает. Мелочи пункта 3 задания: адрес
ссылки не название документа, «ORIVING LICENCE» с полями без номеров, запас блока имён не задевает подпись рядом,
высокая строка машиночитаемой зоны на фото, «<» прочитанные как «c». Все данные вымышленные: номера построены здесь
же по правилам контрольных сумм.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/privacy_rules_test.py
"""
import faulthandler; faulthandler.dump_traceback_later(120, exit=True)
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["CLIPSD_LANG"] = "ru"

from PyQt6.QtCore import QRectF  # noqa: E402

from clipshot import ocr, privacy, privacy_rules as rules  # noqa: E402

failures = []
checks = [0]


def check(cond, msg):
    checks[0] += 1
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def W(*lines, size=16, x0=20, y0=20, gap=10):
    """Строки текста в слова распознавания: каждая строка «| »-колонками не делится, слова через пробел."""
    words = []
    for li, line in enumerate(lines):
        x = x0
        for k, t in enumerate(line.split()):
            w = 0.6 * size * len(t)
            words.append(ocr.Word(t, QRectF(x, y0 + li * (size + gap), w, size), (li, 0)))
            x += w + 0.5 * size
    return words


def found(*lines, **kw):
    return privacy.find(W(*lines, **kw))


def hidden(fs):
    return [f for f in fs if f.hide_by_default]


def values(fs):
    return {f.value for f in hidden(fs)}


# --- вымышленные номера по правилам контрольных сумм ---------------------------------------------------------------

def egn(body9):
    c = sum(int(a) * b for a, b in zip(body9, (2, 4, 8, 5, 10, 9, 7, 3, 6))) % 11
    return body9 + str(0 if c == 10 else c)


def lnch(body9):
    return body9 + str(sum(int(a) * b for a, b in zip(body9, (21, 19, 17, 13, 11, 9, 7, 3, 1))) % 10)


def eik(body8):
    c = sum(int(a) * (i + 1) for i, a in enumerate(body8)) % 11
    if c == 10:
        c = sum(int(a) * (i + 3) for i, a in enumerate(body8)) % 11
        c = 0 if c == 10 else c
    return body8 + str(c)


def inn10(body9):
    return body9 + str(sum(int(a) * w for a, w in zip(body9, (2, 4, 10, 3, 5, 9, 4, 6, 8))) % 11 % 10)


def inn12(body10):
    b = body10 + str(sum(int(a) * w for a, w in zip(body10, (7, 2, 4, 10, 3, 5, 9, 4, 6, 8))) % 11 % 10)
    return b + str(sum(int(a) * w for a, w in zip(b, (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8))) % 11 % 10)


def snils(body9):
    c = sum(int(a) * (9 - i) for i, a in enumerate(body9)) % 101
    return body9 + f"{0 if c == 100 else c:02d}"


def gb_vat(body7):
    s = sum(int(a) * w for a, w in zip(body7, range(8, 1, -1)))
    return body7 + f"{(-s) % 97:02d}"


def luhn_fix(body):
    for d in "0123456789":
        if privacy.luhn_ok(body + d):
            return body + d


EGN = egn("850807112")          # 07.08.1985
EGN2 = egn("754316926")         # 16.03.2075 не бывает: месяц 43 = март 2000+; верная дата 16.03.2075 → другая
LNCH = lnch("100000004")
EIK = eik("17507475")
INN10 = inn10("770123456")
INN12 = inn12("5001007322")
SNILS = snils("112233445")
VAT_GB = gb_vat("9807806")
CARD = luhn_fix("411111111111111")

check(rules.egn_ok(EGN) and not rules.egn_ok(EGN[:-1] + str((int(EGN[-1]) + 1) % 10)), "ЕГН: проверка суммы")
check(not rules.egn_ok("8513071125"), "ЕГН: месяц 13 не бывает")
check(rules.lnch_ok(LNCH) and rules.eik_ok(EIK) and rules.inn_ok(INN10) and rules.inn_ok(INN12) and rules.snils_ok(SNILS),
      "ЛНЧ, ЕИК, ИНН 10 и 12, СНИЛС: встроенные проверки")
if rules.HAVE_STDNUM:
    from stdnum.bg import egn as std_egn, pnf as std_pnf, vat as std_bgvat
    from stdnum.ru import inn as std_inn
    check(std_egn.is_valid(EGN) and std_pnf.is_valid(LNCH) and std_bgvat.is_valid(EIK) and std_inn.is_valid(INN10)
          and std_inn.is_valid(INN12), "встроенные проверки совпадают с python-stdnum")

# --- номера с подписью рядом ------------------------------------------------------------------------------------------
# номер организации у подписи: «Скрыто, проверьте» (решение 30.11.2026: фирма не личные данные, но в договоре закрываем)
cases = [
    (f"Днес, между: Петя Примерова, ЕГН {EGN}, наричана", EGN, "ЕГН", "sure"),
    (f"ЕГН: {EGN}", EGN, "ЕГН", "sure"),
    (f"ЛНЧ {LNCH}", LNCH, "ЛНЧ", "sure"),
    (f"ЕИК: {EIK}", EIK, "ЕИК", "check"),
    (f"ДДС №: BG{EIK}", "BG" + EIK, "VAT", "check"),
    (f"ИНН {INN12}", INN12, "ИНН", "sure"),
    (f"ИНН {INN10} КПП 770101001", INN10, "ИНН", "check"),   # ИНН из 10 цифр: номер организации, «проверьте»
    (f"СНИЛС {SNILS[:3]}-{SNILS[3:6]}-{SNILS[6:9]} {SNILS[9:]}", f"{SNILS[:3]}-{SNILS[3:6]}-{SNILS[6:9]} {SNILS[9:]}", "СНИЛС", "sure"),
    ("National Insurance No. JT 12 34 56 A,", "JT 12 34 56 A", "NI", "sure"),
    (f"VAT No. GB {VAT_GB[:3]} {VAT_GB[3:7]} {VAT_GB[7:]}", f"GB {VAT_GB[:3]} {VAT_GB[3:7]} {VAT_GB[7:]}", "VAT", "check"),
]
for line, value, tag, conf in cases:
    fs = hidden(found(line))
    hit = [f for f in fs if f.kind == privacy.DOC and f.tag == tag]
    check(len(hit) == 1 and hit[0].value == value and privacy.level(hit[0]) == conf and hit[0].field,
          f"номер с подписью: «{line}» -> {tag} {value} ({[(f.tag, f.value, privacy.level(f)) for f in fs]})")

# номер, разбитый распознаванием на слова, склеивается; рядом стоящие колонки нет
split = f"ЕГН {EGN[:5]} {EGN[5:]}"
check(any(f.value == f"{EGN[:5]} {EGN[5:]}" for f in hidden(found(split))), "ЕГН, разбитый на два слова, найден целиком")
far = [ocr.Word("ЕГН", QRectF(20, 20, 30, 16), (0, 0)), ocr.Word(EGN[:5], QRectF(60, 20, 50, 16), (0, 0)),
       ocr.Word(EGN[5:], QRectF(400, 20, 50, 16), (0, 0))]
check(not any(f.field == "number_personal" for f in privacy.find(far)), "куски в разных колонках (далеко) не склеиваются")

# сильный номер без подписи: «проверьте»; слабый без подписи: нет
fs = hidden(found(f"Петя Примерова {EGN} Варна"))
check(any(f.tag == "ЕГН" and privacy.level(f) == "check" for f in fs), "ЕГН без подписи (верная дата и сумма): «проверьте»")
fs = hidden(found(f"Номер {INN10} и {EIK} в списке"))
check(not [f for f in fs if f.field], f"ИНН и ЕИК без подписи не закрываются (слабая сумма) ({[(f.tag, f.value) for f in fs]})")
for svc in ("Заказ №", "Order No.", "EAN", "Batch", "Invoice", "Артикул"):
    fs = hidden(found(f"{svc} {EGN}"))
    check(not [f for f in fs if f.field == "number_personal"], f"после «{svc}» число вида ЕГН не закрывается без подписи")

# замены распознавания внутри номера: только с подписью и только при сошедшейся сумме
bad = EGN.replace("5", "S", 1)
fs = hidden(found(f"ЕГН {bad}"))
check(any(f.tag == "ЕГН" and privacy.level(f) == "check" for f in fs), f"ЕГН с «S» вместо 5 после подписи: «проверьте» ({bad})")
wrong = (EGN[:-1] + str((int(EGN[-1]) + 3) % 10)).replace("1", "I", 1)
check(not [f for f in hidden(found(f"ЕГН {wrong}")) if f.field], "исправленный ЕГН с неверной суммой не закрывается")
check(not [f for f in hidden(found(bad)) if f.field], "исправленный ЕГН без подписи не закрывается")
card = f"{CARD[:4]} {CARD[4:8]} {CARD[8:12]} {CARD[12:]}"
ocr_card = card.replace("1", "I", 1).replace("1", "l", 1)
fs = hidden(found(f"Карта {ocr_card}"))
check(any(f.kind == privacy.CARD and privacy.level(f) == "check" for f in fs), f"карта с двумя путаницами 1/I/l: «проверьте» ({ocr_card})")
check(not any(f.kind == privacy.CARD for f in found("Код 4III IIII IIII IIII")), "много замен: не карта")

# номера других стран (python-stdnum)
if rules.HAVE_STDNUM:
    from stdnum.cn import ric
    from stdnum.es import dni
    from stdnum.fr import nir
    from stdnum.it import codicefiscale as cf
    from stdnum.pl import pesel
    from stdnum.pt import nif
    from stdnum.tr import tckimlik
    from stdnum.ua import rntrc
    p = "9001011234" + pesel.calc_check_digit("9001011234")
    d = "12345678" + dni.calc_check_digit("12345678")
    c = "RSSMRA85T10A562" + cf.calc_check_digit("RSSMRA85T10A562")
    t = "100000001" + tckimlik.calc_check_digits("100000001")
    r = next(b + ric.calc_check_digit(b) for b in (f"{loc}19900307{n:03d}" for loc in ("110101", "310104", "440106")
                                                  for n in range(1, 60)) if ric.is_valid(b + ric.calc_check_digit(b)))
    n = "1850578006084" + nir.calc_check_digits("1850578006084")
    u = "312345678" + rntrc.calc_check_digit("312345678")
    pt = "12345678" + nif.calc_check_digit("12345678")
    more = [(f"PESEL: {p}", p, "PESEL"), (f"DNI {d}", d, "DNI"), (f"Codice fiscale: {c}", c, "CF"),
            (f"T.C. Kimlik No: {t}", t, "TCKN"), (f"公民身份号码 {r}", r, "身份证"), (f"N° de sécurité sociale {n}", n, "NIR"),
            (f"РНОКПП {u}", u, "РНОКПП"), (f"NIF {pt}", pt, "NIF")]
    for line, value, tag in more:
        fs = hidden(found(line))
        check(any(f.tag == tag and f.value == value and privacy.level(f) == "sure" for f in fs),
              f"{tag} с подписью найден ({[(f.tag, f.value) for f in fs]})")
    # сильный номер чужой страны без подписи (интерфейс русский): не закрывается, своей (Болгария) закрывается
    check(not [f for f in hidden(found(f"job {p} done")) if f.field], "PESEL без подписи при русском интерфейсе не закрывается")
    check(not [f for f in hidden(found(f"Wpis 2026 {p[:-1] + str((int(p[-1]) + 1) % 10)}")) if f.field],
          "PESEL с неверной суммой не закрывается")

# --- отрицательные примеры: ничего нового не закрывается ---------------------------------------------------------
negatives = [
    "Поръчка № 4009852297976 от 24.11.2026",
    "Order No. 4009852297976 · Status: shipped",
    "Invoice ref. 2026/11/000457 · Batch 0099812233",
    "2018 48 385 1 234 567 12.5 % 2019 37 241",
    "Година Поръчки Оборот, лв. 2025 2026",
    "RATES = {2024: 0.05, 2025: 0.07, 2026: 0.1}",
    "BUILD = 20261125",
    "print(date(2026, 11, 25).isoformat(), 4096, 0x1F4A)",
    "1. Отворете менюто „Заявки“ и изберете „Нова“.",
    "Номерът на заявката е от вида 2026-000123.",
    "Тотал 1 250,00 лв. Сума 362,28 лв.",
    "Полета на формуляра: Фамилия · Име · ЕГН · Дата на раждане · Подпис",
    "Form fields: Surname · Given names · Date of birth · Passport No. · Signature",
    "2. You will need your current passport number, date of birth,",
    "place of birth and address (no examples filled in here).",
    "1. The Landlord lets the property to the Tenant for a term of 12 months from 1 December 2026.",
    "SKU 6814-1806-3385 EAN 3801234567890",
    "TID 12345678 AUTH 123456 RRN 612345678901",
    "Сериен номер SN 1234-A123-5678",
    "Ако не вдигам, търси на",
    "Привет! Пришлю данные для доставки.",
    "Hi! I'll send you the delivery details.",
    "File name: report.xlsx",
]
for line in negatives:
    fs = hidden(found(line))
    check(not fs, f"не закрыто: «{line}» ({[(f.kind, f.tag, f.value) for f in fs]})")

# горячие линии: не личные номера (с phonenumbers), личные закрываются как раньше
if rules.HAVE_PHONENUMBERS:
    for line in ("Горещата линия 0700 12 345", "Горячая линия 8 800 100-00-00", "Manufacturer hotline 0800 000 0000"):
        check(not any(f.kind == privacy.PHONE for f in found(line)), f"горячая линия не закрывается: «{line}»")
for line in ("Тел.: +359 88 123 4567", "Мой телефон +7 912 345-67-89", "Call 07700 900123", "555-123-4567"):
    check(any(f.kind == privacy.PHONE for f in hidden(found(line))), f"личный телефон закрыт: «{line}»")
if rules.HAVE_PHONENUMBERS:
    fs = hidden(found("Тел.: 52 612 345"))   # варненский номер без кода города: только по подписи и phonenumbers
    check(any(f.kind == privacy.PHONE and privacy.level(f) == "check" for f in fs), "городской номер без 0 после «Тел.:» найден")
    check(not any(f.kind == privacy.PHONE for f in found("Склад 52 612 345")), "те же цифры без подписи не телефон")

# --- подписи полей на 12 языках ----------------------------------------------------------------------------------
label_cases = [
    ("Име: Елена", "Елена", "name"), ("Имя: Иван", "Иван", "name"), ("First name: Jane", "Jane", "name"),
    ("Vorname: Anna", "Anna", "name"), ("Prénom: Marie", "Marie", "name"), ("Nombre: Lucía", "Lucía", "name"),
    ("Cognome: Rossi", "Rossi", "name"), ("Nazwisko: Kowalska", "Kowalska", "name"), ("Nome: Inês", "Inês", "name"),
    ("Soyadı: Yılmaz", "Yılmaz", "name"), ("Прізвище: Петренко", "Петренко", "name"), ("姓名: 王小明", "王小明", "name"),
    ("Титуляр: Тодор Шаблонов", "Тодор Шаблонов", "name"), ("Account holder: Jane Testington", "Jane Testington", "name"),
    ("Превод от Радка Измислева", "Радка Измислева", "name"),
    ("Дата на раждане: 07.08.1985", "07.08.1985", "date_birth"), ("Дата рождения 16.06.1992", "16.06.1992", "date_birth"),
    ("born 15.01.1975,", "15.01.1975", "date_birth"), ("Geburtsdatum: 01.02.1990", "01.02.1990", "date_birth"),
    ("Date de naissance : 01/02/1990", "01/02/1990", "date_birth"), ("Fecha de nacimiento 1990-02-01", "1990-02-01", "date_birth"),
    ("Data di nascita 01.02.1990", "01.02.1990", "date_birth"), ("Data urodzenia: 01.02.1990", "01.02.1990", "date_birth"),
    ("Data de nascimento 01/02/1990", "01/02/1990", "date_birth"), ("Doğum tarihi: 01.02.1990", "01.02.1990", "date_birth"),
    ("Дата народження 01.02.1990", "01.02.1990", "date_birth"), ("出生日期 1990-02-01", "1990-02-01", "date_birth"),
    ("Адрес: гр. Варна, ул. „Примерна“ № 12, ап. 3", "гр. Варна, ул. „Примерна“ № 12, ап. 3", "address"),
    ("Address: 84 Mock Lane, Fictown FT2 8XY", "84 Mock Lane, Fictown FT2 8XY", "address"),
    ("Anschrift: Musterweg 5, 12345 Beispielstadt", "Musterweg 5, 12345 Beispielstadt", "address"),
    ("л.к. № 762743286, с адрес", "762743286", "number"), ("паспорт 35 47 605998, ИНН", "35 47 605998", "number"),
    ("passport no. 370486835, of", "370486835", "number"),
]
for line, value, field in label_cases:
    fs = hidden(found(line))
    hit = [f for f in fs if f.field == field]
    check(len(hit) == 1 and hit[0].value == value and privacy.level(hit[0]) == "check",
          f"подпись поля: «{line}» -> {field} ({[(f.field, f.value) for f in fs]})")
fs = hidden(found("Landlord: Olivia Sampleworth, of 21 Sample Street, Sampleton SN1 2AB (the Landlord); and"))
check(any(f.field == "address" and f.value.startswith("21 Sample Street") for f in fs), "«…, of 21 Sample Street»: адрес")
check(not [f for f in hidden(found("for a term of 12 months from 1 December 2026")) if f.field == "address"],
      "«a term of 12 months» не адрес")
fs = hidden(found("зарегистрирована по адресу:", "г. Тверь, ул. Вымышленная, д. 78, кв. 71, именуемая в дальнейшем «Арендодатель», и"))
check(any(f.field == "address" and f.value == "г. Тверь, ул. Вымышленная, д. 78, кв. 71" for f in fs),
      f"адрес на следующей строке после «по адресу:», до «именуемая» ({[(f.field, f.value) for f in fs]})")

# анкета: подпись над полем
form = [ocr.Word("Име", QRectF(280, 100, 30, 13), (0, 0)), ocr.Word("Фамилия", QRectF(610, 100, 60, 13), (0, 1)),
        ocr.Word("Калин", QRectF(292, 131, 50, 15), (1, 0)), ocr.Word("Примеров", QRectF(622, 131, 80, 15), (1, 1)),
        ocr.Word("Дата", QRectF(280, 184, 30, 13), (2, 0)), ocr.Word("на", QRectF(314, 184, 16, 13), (2, 0)),
        ocr.Word("раждане", QRectF(334, 184, 60, 13), (2, 0)),
        ocr.Word("07.05.1965", QRectF(292, 215, 90, 15), (3, 0))]
fs = hidden(privacy.find(form))
check({"Калин", "Примеров", "07.05.1965"} <= values(fs), f"анкета: значения под подписями ({values(fs)})")

# столбец «Клиент» таблицы; заголовок с числами под ним не закрывается
table = [ocr.Word("Клиент", QRectF(80, 100, 60, 13), (0, 1)), ocr.Word("Телефон", QRectF(300, 100, 60, 13), (0, 2))]
for k, (a, b) in enumerate([("Елена", "Измислева"), ("Стоян", "Мнимов"), ("Яна", "Примерова")]):
    y = 140 + 40 * k
    table += [ocr.Word(a, QRectF(80, y, 50, 13), (k + 1, 1)), ocr.Word(b, QRectF(136, y, 80, 13), (k + 1, 1))]
fs = hidden(privacy.find(table))
check(sum(f.field == "name" for f in fs) == 3, f"столбец «Клиент»: три имени ({[f.value for f in fs]})")
stats = [ocr.Word("Клиенти", QRectF(80, 100, 60, 13), (0, 1))] + \
    [ocr.Word(str(300 + k), QRectF(80, 140 + 40 * k, 40, 13), (k + 1, 1)) for k in range(4)]
check(not hidden(privacy.find(stats)), "столбец «Клиенти» с числами не закрывается")

# приветствие
for line, value in (("Здравейте, Ивайло,", "Ивайло"), ("Hello Olivia,", "Olivia"), ("Здравствуйте, Павел!", "Павел")):
    check(value in values(found(line)), f"имя после приветствия: «{line}»")

# --- договоры (слова владельца 30.11.2026): преамбула сторон, паспортные данные, реквизиты, подписи --------------------

def bik_account(bik, head="40817810", corr=False):
    key = ("0" + bik[4:6]) if corr else bik[-3:]
    head = "30101810" if corr else head
    for d in "0123456789":
        acc = head + d + "12345678901"
        if sum(int(c) * (7, 1, 3)[i % 3] for i, c in enumerate(key + acc)) % 10 == 0:
            return acc


BIK = "044525999"
RS, KS = bik_account(BIK), bik_account(BIK, corr=True)
OGRN = "102770013219"
OGRN += str(int(OGRN) % 11 % 10)
contract = [
    ("Гражданин Условнов Олег Иванович, дата рождения 11.05.1973,",
     {"Условнов Олег Иванович"}),
    ("ООО «Пример Сервис», в лице генерального директора Шаблонова Павла Петровича, действующего на основании Устава,",
     {"Шаблонова Павла Петровича"}),
    ("Тестова Ирина Ивановна, именуемая в дальнейшем «Заказчик», и", {"Тестова Ирина Ивановна"}),
    ("2. Петя Петрова Мнимова, ЕГН " + EGN + ", л.к. № 594534344, издадена на 02.06.2021 г.",
     {"Петя Петрова Мнимова", EGN, "594534344", "02.06.2021"}),
    ("Долуподписаният Ивайло Иванов Мнимов,", {"Ивайло Иванов Мнимов"}),
    ("(1) Sample Works Ltd, represented by Mark Dummett (the Client); and", {"Mark Dummett"}),
    ("Я, Шаблонов Иван Петрович, 11.05.1973 года рождения,", {"Шаблонов Иван Петрович", "11.05.1973"}),
    ("паспорт серия 47 24 № 087689, выдан ОВД района Примерный г. Казани", {"47 24 № 087689", "ОВД района Примерный г. Казани"}),
    # серия и номер словами (проверка 1.36.4, круг 2, Б1)
    ("Паспорт серии 47 24 номер 087689", {"47 24 номер 087689"}),
    ("Паспорт: серия 47 24 номер 087689", {"47 24 номер 087689"}),
    ("Тестов Иван Петрович, паспорт серия 4724 номер 087689", {"4724 номер 087689"}),
    ("паспорт серии 4724 номер 087689, выдан ОВД района Примерный", {"4724 номер 087689", "ОВД района Примерный"}),
    ("Паспорт серии 47 24 № 087689", {"47 24 № 087689"}),
    # дата выдачи сразу после «выдан», орган за ней (проверка 1.36.4, Ж3)
    ("паспорт 4724 087689 выдан 12.03.2015 ОВД района Примерный", {"12.03.2015", "ОВД района Примерный"}),
    ("паспорт серия 47 24 № 087689, выдан 12.03.2015 г. ОВД района Примерный г. Казани",
     {"47 24 № 087689", "12.03.2015", "ОВД района Примерный г. Казани"}),
    ("код подразделения 160-005, ИНН " + INN12 + ",", {"160-005", INN12}),
    (f"р/с {RS} в АО «Пример Банк», БИК {BIK},", {RS, BIK}),
    (f"к/с {KS}", {KS}),
    (f"ИНН {INN10} КПП 165501001 ОГРН {OGRN}", {INN10, "165501001", OGRN}),
    ("IBAN: BG80 BNBG 9661 1020 3456 78, BIC: EXBGBGSF.", {"BG80 BNBG 9661 1020 3456 78", "EXBGBGSF"}),
]
for line, want in contract:
    got = values(found(line))
    check(want <= got, f"договор: «{line[:60]}» ({sorted(want - got)} не найдено; лишнее {sorted(got - want)})")
check(not ({"ООО", "Пример", "Сервис", "Sample Works Ltd"} & {w for v in values(found(contract[1][0])) for w in v.split()}),
      "название фирмы не имя")
fs = hidden(found("Тестова Ирина Ивановна, ЕГН " + EGN, "паспорт 12 34 567890"))
two = hidden(found(f"р/с {RS[:-1] + str((int(RS[-1]) + 1) % 10)} БИК {BIK}"))
check(any(f.field == "account" and privacy.level(f) == "check" for f in two), "счёт с неверной контрольной цифрой по БИК: «проверьте»")
check(any(f.field == "account" and privacy.level(f) == "sure" for f in hidden(found(f"р/с {RS} БИК {BIK}"))),
      "счёт, сошедшийся по БИК: «скрыто»")
# адрес с переносом на следующую строку и до следующей подписи
fs = hidden(found("Адрес: гр. Варна, ул. „Тестова“ № 5,", "вх. Б, ет. 3, ап. 12, тел. 0898 123 456"))
check(any(f.field == "address" and f.value.endswith("ап. 12,") or f.value.endswith("ап. 12") for f in fs)
      and any(f.kind == privacy.PHONE for f in fs), f"адрес с переносом до «тел.» ({[(f.field, f.value) for f in fs]})")
# место подписи и расшифровка
sig = [ocr.Word("Подпись", QRectF(20, 100, 70, 16), (0, 0)), ocr.Word("(Условнова", QRectF(260, 100, 90, 16), (0, 0)),
       ocr.Word("А.", QRectF(356, 100, 20, 16), (0, 0)), ocr.Word("И.)", QRectF(380, 100, 24, 16), (0, 0))]
fs = hidden(privacy.find(sig))
area = [f for f in fs if f.label == "privacy.doc_signature"]
check(area and area[0].area.left() > 90 and area[0].area.right() < 260, f"место подписи правее «Подпись» ({area})")
check({"(Условнова А. И.)"} <= {f.value for f in fs} or any("Условнова" in f.value for f in fs), "расшифровка подписи закрыта")
for line in ("Поля анкеты: Фамилия · Имя · Отчество · Дата рождения · Подпись",
             "Договор подписывается сторонами. Подпись ставится на каждой странице."):
    check(not hidden(found(line)), f"«Подпись» в тексте не место подписи: «{line}»")
# суммы, предмет, даты договора и номера пунктов не закрываются
for line in ("1.1. Исполнитель выполняет монтаж тёплого пола площадью 40 кв. м до 20.12.2026 г.",
             "2.1. Стоимость работ 95 000 руб., НДС не облагается. Оплата в течение 5 банковских дней.",
             "2. Цена: 1 850,00 лв. с ДДС, платима по банков път.",
             "This agreement is made on 12 November 2026 between:",
             "3. Clause 3.1 applies for 12 months from 1 December 2026.",
             "4.1. В договоре указываются ФИО, паспортные данные и адрес регистрации сторон.",
             "7. Адреса и реквизиты сторон 14",
             "свързани с договор № 3004567 за обект в гр. Варна, за срок от 6 месеца.",
             "получить заказное письмо № 44300012 в отделении связи и расписаться за меня."):
    fs = hidden(found(line))
    check(not fs, f"договор, не личное: «{line[:60]}» ({[(f.field, f.value) for f in fs]})")

# --- шаг 4: уровень (privacy.level) и название строки панели у находок шага 3 ---------------------------------------
import json  # noqa: E402
from clipshot import privacy_ui  # noqa: E402
sample = hidden(found(f"ЕГН {EGN}, ЕИК: {EIK}", f"р/с {RS} БИК {BIK}", "Име: Елена", "Дата на раждане: 07.08.1985",
                      "Адрес: гр. Варна, ул. „Примерна“ № 12", "серия 47 24 № 087689, выдан ОВД района Пример",
                      "код подразделения 160-005"))
titles = {f.field: privacy_ui.doc_title_key(f) for f in sample if f.kind == privacy.DOC}
check(titles and all(k != "privacy.kind_doc" for k in titles.values()),
      f"у находок шага 3 своё название строки, не «Данные документа» ({titles})")
check(all(privacy.level(f) in (privacy.SURE, privacy.CHECK) and f.rule for f in sample if f.kind == privacy.DOC),
      "у находок шага 3 правило уровня из LEVEL_RULES")
check({f.field: privacy.level(f) for f in sample}.get("number_personal") == privacy.SURE
      and {f.field: privacy.level(f) for f in sample}.get("company_id") == privacy.CHECK, "ЕГН у подписи «Скрыто», ЕИК «проверьте»")
langs = ("bg", "de", "en", "es", "fr", "it", "pl", "pt", "ru", "tr", "uk", "zh")
root = os.path.join(os.path.dirname(here), "clipshot", "i18n")
keys = set(privacy_ui.DOC_FIELD_KEYS.values())
missing = [(lg, k) for lg in langs for k in keys
           if k not in json.load(open(os.path.join(root, lg, "privacy.json"), encoding="utf-8"))]
check(not missing, f"названия строк есть на 12 языках ({missing[:5]})")

# --- без python-stdnum и phonenumbers: работает, как раньше, плюс встроенные проверки ---------------------------------
saved = (rules.HAVE_STDNUM, rules.HAVE_PHONENUMBERS, rules._RULES, rules._FIELD_INDEX)
rules.HAVE_STDNUM, rules.HAVE_PHONENUMBERS, rules._RULES, rules._FIELD_INDEX = False, False, None, None
rules._TABLE_CACHE.clear()
try:
    tags = {r.tag for r in rules.id_rules()}
    check({"ЕГН", "ЛНЧ", "ЕИК", "ИНН", "СНИЛС", "NI", "VAT"} <= tags and "PESEL" not in tags,
          f"без python-stdnum: встроенные проверки Болгарии, России, Великобритании ({sorted(tags)})")
    check(any(f.tag == "ЕГН" for f in found(f"ЕГН {EGN}")), "без python-stdnum ЕГН находится")
    check(any(f.tag == "VAT" for f in found(f"VAT No. GB {VAT_GB}")), "без python-stdnum НДС-номер GB находится")
    check(any(f.kind == privacy.PHONE for f in found("Горячая линия 8 800 100-00-00")),
          "без phonenumbers горячая линия закрывается, как раньше")
    check(not rules.phone_valid("52 612 345"), "без phonenumbers номер без признака не проверяется")
finally:
    rules.HAVE_STDNUM, rules.HAVE_PHONENUMBERS, rules._RULES, rules._FIELD_INDEX = saved
    rules._TABLE_CACHE.clear()

# --- мелочи пункта 3 -----------------------------------------------------------------------------------------------
for url in ("https://reports.example.com/sales", "https://gov.example.com/passport"):
    ws = [ocr.Word(url, QRectF(10, 10, 300, 16), (0, 0)), ocr.Word("Sales", QRectF(10, 40, 60, 16), (1, 0))]
    check(not privacy.document_areas(ws), f"адрес ссылки не название документа ({url})")
check(privacy.document_areas([ocr.Word("PASSPORT", QRectF(10, 10, 100, 16), (0, 0))]), "слово PASSPORT по-прежнему название")


def licence_unmarked():
    """Английское удостоверение: «D» названия прочитано как «O», номера полей не прочитаны (мелкие на градиенте)."""
    h = 18
    spec = [("ORIVING", 361, 83, 103), ("LICENCE", 474, 83, 100),
            ("TESTINGTON", 300, 150, 120), ("GRACE", 300, 180, 64), ("MARIE", 370, 180, 64),
            ("13.08.1959", 300, 210, 110), ("FICTOWN", 420, 210, 90),
            ("14.01.2023", 300, 240, 110), ("4b.", 420, 240, 30), ("14.01.2033", 456, 240, 110),
            ("DVLA", 300, 270, 50), ("UTOPIA", 356, 270, 70),
            ("TESTI908135GX9AB", 300, 300, 180),
            ("48", 300, 330, 24), ("EXAMPLE", 330, 330, 90), ("ROAD,", 426, 330, 60), ("FICTOWN", 492, 330, 90),
            ("FT2", 588, 330, 40), ("8XY", 634, 330, 40),
            ("AM", 300, 400, 30), ("B1", 336, 400, 24)]
    return ocr.layout([ocr.Word(t, QRectF(x, y, w, h), (y, 0)) for t, x, y, w in spec])


lw = licence_unmarked()
check(privacy.document_areas(lw) and privacy.document_areas(lw)[0][0] == "dl", "«ORIVING LICENCE» узнаётся как название")
vw = {lw[i].text for f in privacy.find(lw) if f.kind == privacy.DOC for i, _c in f.chars}
check({"TESTINGTON", "GRACE", "MARIE", "13.08.1959", "14.01.2023", "14.01.2033", "TESTI908135GX9AB", "EXAMPLE"} <= vw,
      f"удостоверение без номеров полей: имена, даты, номер, адрес закрыты ({sorted(vw)})")
check(not ({"ORIVING", "LICENCE", "AM", "B1", "4b."} & vw), "название, категории и номер поля открыты")
nolicence = [w for w in lw if w.text not in ("ORIVING", "LICENCE")]
check(not [f for f in privacy.find(nolicence) if f.kind == privacy.DOC and not f.field],
      "без названия те же строки правила документа не закрывают")

# запас блока имён на виде на жительство не задевает подпись справа и сверху
small, big = 12, 18
spec = [("РАЗРЕШЕНИЕ", 240, 570, 120, big), ("ЗА", 365, 570, 22, big), ("ПРЕБИВАВАНЕ", 392, 570, 130, big),
        ("ZX1234567", 100, 600, 100, 16),
        ("ИВАНОВА", 300, 636, 70, big), ("/SURNAMES", 395, 638, 52, small), ("Мария", 300, 656, 52, big),
        ("IVANOVA", 300, 676, 70, big), ("Maria", 300, 696, 48, big),
        ("ПОЛ/SEX", 300, 720, 40, small), ("ДАТА", 470, 720, 24, small), ("НА", 497, 720, 12, small),
        ("РАЖДАНЕ", 512, 720, 44, small), ("/DATE", 560, 720, 28, small), ("OF", 591, 720, 10, small),
        ("BIRTH", 604, 720, 28, small), ("Ж/F", 300, 736, 30, big),
        ("01", 500, 736, 20, big), ("02", 526, 736, 20, big), ("1990", 552, 736, 40, big),
        ("ВАЛИДНОСТ", 500, 760, 54, small), ("/CARD", 558, 760, 30, small), ("EXPIRY", 592, 760, 36, small),
        ("03", 500, 776, 20, big), ("04", 526, 776, 20, big), ("2030", 552, 776, 40, big),
        ("RESIDENCE", 300, 870, 80, big), ("PERMIT", 386, 870, 56, big)]
pw = ocr.layout([ocr.Word(t, QRectF(x, y, w, h), (0, n)) for n, (t, x, y, w, h) in enumerate(spec)])
names = [f for f in privacy.find(pw) if f.kind == privacy.DOC and f.tag == "name" and f.area is not None]
lab = next(w for w in pw if w.text == "/SURNAMES")
check(names and not names[0].area.intersects(lab.rect),
      f"блок имён не задевает подпись справа ({names[0].area if names else None}, {lab.rect})")

# машиночитаемая зона на наклонном фото: высокие слова строк не соринки; «<» прочитаны как «c»
mrz = [ocr.Word("ПАСПОРТ", QRectF(40, 40, 90, 10), (0, 0)), ocr.Word("Фамилия", QRectF(40, 80, 60, 10), (1, 0)),
       ocr.Word("ТЕСТОВ", QRectF(40, 100, 60, 10), (2, 0)), ocr.Word("Дата", QRectF(40, 130, 30, 10), (3, 0)),
       ocr.Word("10.10.1980", QRectF(40, 150, 80, 10), (4, 0)), ocr.Word("ВАРНА", QRectF(40, 180, 60, 10), (5, 0)),
       ocr.Word("-P<BGRTESTOVSKI<<IVANKO", QRectF(44, 568, 311, 45), (6, 0)),
       ocr.Word("<<<<<<<<<<<<<<<<<<<<<<<<", QRectF(358, 589, 304, 12), (6, 1)),
       ocr.Word("0000000000BGR8010101M30010180000000000<<<<54", QRectF(53, 618, 608, 37), (7, 0))]
labels = [f for f in privacy.find(mrz) if f.label == "privacy.doc_mrz"]
check(len(labels) == 2, f"обе строки зоны «<<<» на наклонном фото закрыты ({len(labels)})")
row = [ocr.Word("P<RUSTESTOV<<IVAN<<<<<<cceceeececccccccce", QRectF(10, 10, 400, 12), (0, 0))]
check(privacy._mrz_text(row, [0]).endswith("<" * 18), "«c» и «e» в хвосте строки зоны читаются как «<»")
check(privacy._mrz_text([ocr.Word("Access", QRectF(0, 0, 50, 10), (0, 0))], [0]) == "Access", "обычное слово не меняется")

# ключ, у которого распознавание потеряло «_»
check(any(f.kind == privacy.LINK for f in found("sk live pHRqDyEQERgBVwvB4RywPKdD")), "ключ «sk live …» без «_» найден")
check(not any(f.kind == privacy.LINK for f in found("Sk live concert tonight")), "обычный текст не ключ")

# проверка сборки (проверка 1.36.4, Ж2): строка самопроверки с «FAILED» сборку не проходит
import re as _re  # noqa: E402
import pathlib as _pl  # noqa: E402
_root = _pl.Path(__file__).resolve().parent.parent
_sh = (_root / "packaging/linux/build_linux.sh").read_text(encoding="utf-8")
_ps = (_root / "packaging/windows-exe/build.ps1").read_text(encoding="utf-8-sig")
_m = _re.search(r'grep -Eq "(\^privacy-rules:[^"]+)"', _sh)
check(bool(_m), "build_linux.sh проверяет строку privacy-rules")
if _m:
    gate = _re.compile(_m.group(1).replace(r"\(", "\\(").replace(r"\)", "\\)"))
    good = "privacy-rules: stdnum 2.2 (ok) phonenumbers 9.0.44 (ok)"
    check(bool(gate.search(good)), "хорошая строка самопроверки проходит")
    for bad in ("privacy-rules: stdnum FAILED (ImportError) phonenumbers FAILED (ImportError)",
                "privacy-rules: stdnum 2.2 (FAILED) phonenumbers 9.0.44 (ok)",
                "privacy-rules: stdnum 2.2 (ok) phonenumbers 9.0.44 (FAILED)", "privacy-rules: built-in only",
                "privacy-rules: stdnum 2.2 (ok)"):
        check(not gate.search(bad), f"плохая строка самопроверки сборку не проходит: {bad}")
    check(_m.group(1) in _ps, "build.ps1 проверяет ту же строку, что build_linux.sh")
check("--exclude-module pydoc" not in _sh and "--exclude-module pydoc" not in _ps,
      "pydoc остаётся в сборке: python-stdnum его импортирует, без него библиотека не загружается")
for _launcher in ("packaging/linux/clipsd_launcher.py", "packaging/windows-exe/clipsd_app_entry.py"):
    check("privacy_rules.selfcheck_line()" in (_root / _launcher).read_text(encoding="utf-8"),
          f"самопроверка собранной программы печатает строку privacy-rules ({_launcher}): её ждёт скрипт сборки")
if rules.HAVE_STDNUM and rules.HAVE_PHONENUMBERS and _m:
    check(bool(gate.search(rules.selfcheck_line())), f"настоящая строка проходит: {rules.selfcheck_line()}")

# проба владельца 30.11.2026, третий снимок: ИНН фирмы это номер организации; счёт рядом с БИК и без понятной
# подписи («р\\с» распознавание читает как попало); фамилия с инициалами в скобках
fs = hidden(found(f"ИНН {INN10}"))
check([f.field for f in fs] == ["company_id"], f"ИНН из 10 цифр: «Номер организации» ({[f.field for f in fs]})")
fs = hidden(found(f"ИНН {INN12}"))
check([f.field for f in fs] == ["number_personal"], f"ИНН из 12 цифр: «Личный номер» ({[f.field for f in fs]})")
for label in ("рус", "p|c", "plc"):
    fs = hidden(found(f"{label} {RS}", "в Филиале № 1234 АО Пример Банк", f"БИК {BIK}"))
    check(RS in {f.value for f in fs}, f"счёт после нечитаемой подписи «{label}» рядом с БИК закрыт")
check(RS not in values(found(f"Код {RS} записан в журнале")), "20 цифр без БИК на снимке и без подписи не счёт")
fs = values(found("Генеральный директор ООО «ПРИМЕР ПЛЮС»", "(Шаблонов Р.Э.)"))
check(any("Шаблонов" in v for v in fs), f"фамилия с инициалами в скобках закрыта ({sorted(fs)})")
check(not any("Шаблонов" in v for v in values(found("В статье Шаблонов Р.Э. пишет о новом методе"))),
      "фамилия с инициалами без скобок в тексте не трогается")
check(not any("Шаблонов" in v for v in values(found("как показано ранее (Шаблонов Р.Э.), метод работает"))),
      "фамилия с инициалами в скобках посреди предложения не трогается")
for line in ("Руководитель ____ (Шаблонов Р.Э.)", "Директор (Шаблонов Р.Э.)", "______ (Шаблонов Р.Э.)"):
    check(any("Шаблонов" in v for v in values(found(line))), f"расшифровка подписи после слова: «{line}» закрыта")
# предприниматель на снимке с реквизитами: название и есть имя человека (проверка 1.36.4, круг 10)
for line in ("ИП Тестов Иван Петрович", "ИП ТЕСТОВ ИВАН ПЕТРОВИЧ"):
    fs = values(found(line, f"ИНН {INN12}", f"БИК {BIK}", f"р/с {RS}", "Договор поставки, Заказчик"))
    check(any("Тестов" in v or "ТЕСТОВ" in v for v in fs), f"«{line}» рядом с реквизитами закрыто ({sorted(fs)})")
check(not any("Ромашка" in v for v in values(found("Вчера писал в ООО «Ромашка» насчёт доставки"))),
      "название фирмы в переписке без реквизитов не трогается")
fs = values(found("ЦЕНТР «ПРИМЕР ПЛЮС»", "(Шаблонова М. И.)"))
check(any("Шаблонова" in v for v in fs), f"инициалы через пробел: «(Шаблонова М. И.)» закрыта ({sorted(fs)})")

# роль в кавычках после «представитель» не имя (проба владельца 30.11.2026)
fs = values(found("«Резидент», с другой стороны, а также представитель Потребителя «Резидента» (член семьи)"))
check(not any("Резидента" in v for v in fs), f"«представитель Потребителя «Резидента»»: роль в кавычках не имя ({sorted(fs)})")

# суммы на деловой бумаге (слова владельца 30.11.2026: сумма договора должна закрываться)
PAPER = ("Договор оказания услуг, Заказчик и Исполнитель", f"ИНН {INN10} БИК {BIK}")
amounts = [
    ("5.1. Стоимость услуг составляет: 45000 (сорок пять тысяч) рублей 00 копеек за 30 (тридцать) календарных дней",
     "45000 (сорок пять тысяч) рублей 00 копеек"),
    ("Цена договора 1 250 000 рублей, оплата в течение 5 (пяти) дней", "1 250 000 рублей"),
    ("Сума за плащане: 1 250,00 лв. с ДДС", "1 250,00 лв"),
    ("Оплата EUR 1 200 до 15.12.2026", "EUR 1 200"),
    ("Аванс 500€ вносится сразу", "500€"),
    ("Итого: 64 861,34", "64 861,34"),
    ("Total: 1,250.00 USD", "1,250.00 USD"),
]
for line, want in amounts:
    fs = [f for f in hidden(found(*PAPER, line)) if f.field == "amount"]
    got = {" ".join(f.value.split()) for f in fs}
    check(want in got, f"сумма на деловой бумаге: «{line[:50]}» -> «{want}» ({sorted(got)})")
    check(all(privacy.level(f) == privacy.CHECK for f in fs), f"сумма с пометкой «проверьте»: «{want}»")
for lines, want in ((("Залог 250 000,00 ? вносится сразу",), "250 000,00"), (("Цена 1 250 000,00 за объект",), "1 250 000,00"),
                    (("Сумма аванса составляет 12 500,", "00 руб. и вносится до подписания"), "12 500, 00 руб"),
                    (("Сумма аванса по настоящему соглашению не более 12", "500,00 рублей и вносится сразу"), "12 500,00 рублей"),
                    (("Стоимость по настоящему соглашению составляет не более 45", "000 (сорок пять тысяч) рублей"),
                     "45 000 (сорок пять тысяч) рублей")):
    fs = [f for f in hidden(found(*PAPER, *lines)) if f.field == "amount"]
    got = {" ".join(f.value.split()) for f in fs}
    check(want in got and len(fs) == 1, f"сумма: «{lines[0][:40]}» -> «{want}» одной находкой ({sorted(got)})")
quiet = ("за 30 (тридцать) календарных дней из расчёта", "Оплата в размере 100% производится любым способом",
         "п. 4.2.3. За ранее согласованные 3 (трех) дня", "Приложение №4 к настоящему Договору от 30.11.2026",
         "Количество 12 шт. артикул 4607001234567", "в срок до 2026 г. включительно", "Всего в 2026 году выполнено",
         "Итого за 2025", "согласно пункту 3")
for line in quiet:
    fs = [f for f in hidden(found(*PAPER, line)) if f.field == "amount"]
    check(not fs, f"не сумма: «{line}» ({[f.value for f in fs]})")
# перенос не склеивает соседние ячейки таблицы и короткие строки (проверка 1.36.4, круг 14)
for lines, bad in ((("Терморегулятор 3 200,00", "750,00"), "3 200,00 750,00"), (("кол-во 12", "500,00 руб."), "12 500,00 руб"),
                   (("Страница 2", "150 000,00 руб."), "2 150 000,00 руб"), (("2. Пункт 12", "345,00 руб."), "12 345,00 руб")):
    got = {" ".join(f.value.split()) for f in hidden(found(*PAPER, *lines)) if f.field == "amount"}
    check(bad not in got, f"числа соседних строк не склеены: {lines} ({sorted(got)})")
for line in ("Кроссовки 4 990 рублей, доставка 300 рублей", "Скидка 500€ только сегодня"):
    fs = [f for f in hidden(found(line)) if f.field == "amount"]
    check(not fs, f"без слов реквизитов суммы не трогаются: «{line}»")
fs = [f for f in hidden(found("получил от Тестова 45000 (сорок пять тысяч) рублей 00 копеек наличными")) if f.field == "amount"]
check(bool(fs), "сумма с прописью в скобках берётся и без слов реквизитов (расписка)")
page5 = ("4.2.1. Требовать от Исполнителя предоставления услуг надлежащего качества.",
         "Ответственность ложится на Заказчика. Исполнитель оказывает содействие.",
         "5.1. Стоимость услуг: 45000 рублей за месяц, условия настоящего Договора")
check(privacy.paper_page(W(*page5)), "страница договора без реквизитов: слова сторон в падежах дают деловую бумагу")
check(any(f.field == "amount" for f in hidden(found(*page5))), "сумма на странице договора без реквизитов закрыта")
fs = [f for f in hidden(found(*PAPER, "Стоимость: 45000 рублей")) if f.field == "amount"]
from clipshot import privacy_ui as _ui  # noqa: E402
check(bool(fs) and _ui.DOC_FIELD_KEYS.get("amount") == "privacy.doc_amount", "строка панели «Сумма»")

print(f"\nИТОГ: проверок {checks[0]}, провалов {len(failures)}")
for f in failures:
    print("FAIL", f)
sys.exit(1 if failures else 0)
