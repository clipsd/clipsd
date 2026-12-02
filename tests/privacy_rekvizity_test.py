# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""1.36.4 (проба владельца 30.11.2026): таблица «Реквизиты сторон» договора в три колонки.

Было: распознавание читает строку таблицы через все колонки (или отдаёт ячейки вперемешку), а слово «паспорт:»
делало таблицу «документом»: ФИО с отчеством на второй строке, адрес под подписью «Место регистрации:», орган под
«Кем выдан:» оставались открытыми, область подписи заходила на соседнюю колонку.
Стало: таблица раскладывается по колонкам (privacy.table_columns), деловая бумага не считается удостоверением
(privacy.paper_page), значение продолжается на следующих строках своей ячейки.
Все данные вымышленные.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/privacy_rekvizity_test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QRectF  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

qapp = QApplication.instance() or QApplication(sys.argv)
from clipshot import ocr, privacy  # noqa: E402

failures = []
checks = [0]


def check(cond, msg):
    checks[0] += 1
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


SIZE, PITCH = 14, 18
COLS = (90, 330, 540)


def person(name1, name2, birth, number="№ 456789", phone="89005550163"):
    return ["Заказчик:", "", "ФИО " + name1, name2, "дата рождения:", birth, "", "паспорт:", "серии: 0312", number, "",
            "Кем выдан:", "", "ГУ МВД России по", "Примерскому краю", "", "Когда выдан:", "14.03.2019", "",
            "Место регистрации:", "Примерск , ул. Мнимая", "д. 12, кв.7", "", "Место фактического", "проживания:", "",
            phone, "", "Подпись: ___________"]


# вымышленные номера по правилам контрольных сумм
_b = "500100732"
INN = _b + str(sum(int(x) * w for x, w in zip(_b, (2, 4, 10, 3, 5, 9, 4, 6, 8))) % 11 % 10)
_b = "102500000012"
OGRN = _b + str(int(_b) % 11 % 10)

RS = next("40702810" + d + "12345678901" for d in "0123456789"   # счёт с верной контрольной цифрой по БИК 044525999
          if sum(int(c) * (7, 1, 3)[i % 3] for i, c in enumerate("999" + "40702810" + d + "12345678901")) % 10 == 0)

FIRM = ["Исполнитель:", "ООО ПРОИЗВОДСТВЕННЫЙ", "ЦЕНТР «ПРИМЕР ПЛЮС»", "ИНН " + INN, "ОГРН " + OGRN,
        "юр. Адрес: 101000, г.", "Примерск, ул. Тестовая,", "д.10, к.1, помещ. 3", "в Филиале № 1234 АО",
        "Пример Банк", "БИК 044525999", "р\\с " + RS] + [""] * 9 + \
       ["Генеральный директор ООО", "ПРОИЗВОДСТВЕННЫЙ", "ЦЕНТР «ПРИМЕР ПЛЮС»", "(Шаблонов Р.Э.)", "", "", "", "Подпись: ___________"]
TABLE = (FIRM, person("Примерова Ирина", "Павловна", "07.03.1984г."), person("Примерова Ирина", "Олеговна", "21.10.2001", "№456789", "тел.89005550163"))   # знак «№» и «тел.» слитно с номером


def table_words(merged: bool):
    """Слова таблицы. merged: строка таблицы одной строкой распознавания через все колонки (слова подряд по строкам);
    иначе каждая ячейка своей строкой, ячейки вперемешку (как отдаёт распознавание по блокам)."""
    cells = []
    for ci, col in enumerate(TABLE):
        for ri, text in enumerate(col):
            if text:
                cells.append((ri, ci, text))
    cells.sort(key=(lambda c: (c[0], c[1])) if merged else (lambda c: (c[0] // 4, c[1], c[0])))
    out = [ocr.Word(t, QRectF(370 + 70 * k, 30, 60, SIZE), ("title", 0)) for k, t in enumerate(("12.", "Реквизиты", "сторон"))]
    for ri, ci, text in cells:
        x = COLS[ci]
        for t in text.split():
            w = 0.58 * SIZE * len(t)
            out.append(ocr.Word(t, QRectF(x, 70 + ri * PITCH, w, SIZE), ("row", ri) if merged else ("cell", ri, ci)))
            x += w + 0.4 * SIZE
    return out


for merged in (True, False):
    name = "строки через все колонки" if merged else "ячейки вперемешку"
    words = table_words(merged)
    found = [f for f in privacy.find(words, privacy.countries_hint("ru")) if f.hide_by_default]
    vals = [" ".join(f.value.split()) for f in found]
    for want in ("Примерова Ирина Павловна", "Примерова Ирина Олеговна"):
        check(want in vals, f"{name}: ФИО с отчеством на второй строке ячейки ({want})")
    check("07.03.1984г" in vals or "07.03.1984г." in vals, f"{name}: дата рождения под подписью")
    check("21.10.2001" in vals, f"{name}: дата рождения второй стороны")
    check(vals.count("0312") == 2 and sum(1 for v in vals if v.lstrip("№ ") == "456789") == 2,
          f"{name}: серия и номер паспорта у обеих сторон ({vals})")
    check(vals.count("ГУ МВД России по Примерскому краю") == 2, f"{name}: орган под «Кем выдан:» на двух строках")
    check(vals.count("14.03.2019") == 2, f"{name}: дата под «Когда выдан:»")
    check(sum(1 for v in vals if v.replace(" ,", ",").startswith("Примерск, ул. Мнимая") and v.endswith("кв.7")) == 2,
          f"{name}: адрес под «Место регистрации:» на двух строках")
    check(OGRN in vals and INN in vals, f"{name}: ИНН и ОГРН фирмы")
    check(vals.count("89005550163") == 2, f"{name}: телефоны, один слит с «тел.» ({vals})")
    check(RS in vals, f"{name}: расчётный счёт после «р\\с»")
    # третий и четвёртый снимки владельца: название фирмы (вверху и у директора), банк с отделением, фамилия директора
    check(vals.count("ООО ПРОИЗВОДСТВЕННЫЙ ЦЕНТР «ПРИМЕР ПЛЮС") + vals.count("ООО ПРОИЗВОДСТВЕННЫЙ ЦЕНТР «ПРИМЕР ПЛЮС»") == 2,
          f"{name}: название фирмы закрыто в обоих местах ({[v for v in vals if 'ПРИМЕР' in v]})")
    check(any(v.startswith("Филиале № 1234 АО Пример Банк") for v in vals), f"{name}: банк с отделением закрыт ({[v for v in vals if 'Банк' in v]})")
    check(any("Шаблонов" in v for v in vals), f"{name}: фамилия директора в скобках закрыта")
    check(not any(v in ("Исполнитель", "Заказчик", "Генеральный директор") for v in vals), f"{name}: подписи ролей не закрыты")
    check(not any(f.label == "privacy.doc_mrz" or (f.kind == privacy.DOC and not f.rule and not f.area) for f in found),
          f"{name}: таблица реквизитов не считается удостоверением (поля ищут правила подписей)")
    # находка лежит в своей колонке: слова значения не из разных колонок
    def col_of(i):
        return sum(1 for x in COLS[1:] if words[i].rect.left() >= x - 2)
    mixed = [f.value for f in found if len({col_of(wi) for wi, _c in f.chars}) > 1]
    check(not mixed, f"{name}: значения не склеены из разных колонок ({mixed})")
    areas = [f.area for f in found if f.area is not None]
    check(len(areas) == 3, f"{name}: три места подписи ({len(areas)})")
    for a in areas:
        c = sum(1 for x in COLS[1:] if a.left() >= x - 2)
        right = COLS[c + 1] if c + 1 < len(COLS) else 10 ** 6
        check(a.right() <= right, f"{name}: место подписи не заходит на соседнюю колонку ({a.left():.0f}-{a.right():.0f})")
        phone_bottom = 70 + 26 * PITCH + SIZE
        check(c == 0 or a.top() >= phone_bottom, f"{name}: место подписи не закрывает телефон выше ({a.top():.0f})")

# подпись «паспорт» без двоеточия, с двоеточием отдельным словом, с точкой, с заглавной (проверка 1.36.4, круг 6):
# таблица закрывается так же; и договор двух людей без реквизитов фирмы
base = TABLE
for label in ("паспорт", "паспорт :", "паспорт.", "Паспорт:", "паспорт;", "Паспортные данные:"):
    TABLE = tuple([label if t == "паспорт:" else t for t in col] for col in base)
    vals = [" ".join(f.value.split()) for f in privacy.find(table_words(True), privacy.countries_hint("ru")) if f.hide_by_default]
    check("Примерова Ирина Павловна" in vals and "Примерова Ирина Олеговна" in vals
          and vals.count("ГУ МВД России по Примерскому краю") == 2
          and sum(1 for v in vals if v.replace(" ,", ",").startswith("Примерск, ул. Мнимая")) == 2,
          f"подпись «{label}»: ФИО, орган и адрес закрыты ({len(vals)} находок)")
TABLE = (base[1], base[2])
COLS_SAVE, COLS = COLS, (90, 330)
vals = [" ".join(f.value.split()) for f in privacy.find(table_words(True), privacy.countries_hint("ru")) if f.hide_by_default]
check("Примерова Ирина Павловна" in vals and "Примерова Ирина Олеговна" in vals and vals.count("14.03.2019") == 2,
      f"договор двух людей без реквизитов фирмы: ФИО и даты закрыты ({vals})")
TABLE, COLS = base, COLS_SAVE

# название документа заглавными остаётся названием и с двоеточием (распознавание добавляет знаки)
doc = ["RESIDENCE PERMIT:", "Surname TESTOV", "Given names IVAN PETROV", "Date of birth 01.02.1980", "Date of expiry 01.08.2031",
       "Document number T22000129"]
ws = []
for li, text in enumerate(doc):
    x = 40
    for t in text.split():
        w = 0.58 * SIZE * len(t)
        ws.append(ocr.Word(t, QRectF(x, 40 + li * 26, w, SIZE), ("d", li)))
        x += w + 0.4 * SIZE
check(any(k == "id" for k, _a in privacy.document_areas(ws)), "«RESIDENCE PERMIT:» заглавными: документ узнан")

# название удостоверения строчными или с двоеточием, но без анкеты вокруг, остаётся названием (проверка 1.36.4, круг 7)
for title in ("Reisepass:", "identity card", "Identity Card;"):
    ws = []
    for li, text in enumerate([title] + doc[1:]):
        x = 40
        for t in text.split():
            w = 0.58 * SIZE * len(t)
            ws.append(ocr.Word(t, QRectF(x, 40 + li * 26, w, SIZE), ("d", li)))
            x += w + 0.4 * SIZE
    check(any(k == "id" for k, _a in privacy.document_areas(ws)), f"«{title}» над полями удостоверения: документ узнан")

# таблица «подпись | значение» по колонкам не раскладывается: подпись и значение остаются на одной строке
rows = [("Получатель", "Иван Тестов"), ("Телефон", "+359 88 123 4567"), ("Заказ", "12345"), ("Город", "Примерск"),
        ("Статус", "оплачен"), ("Сумма", "120,00"), ("Способ", "картой"), ("Дата", "30.11.2026")]
words = []
for ri, (label, value) in enumerate(rows):
    for ci, text in enumerate((label, value)):
        x = (40, 260)[ci]
        for t in text.split():
            w = 0.58 * SIZE * len(t)
            words.append(ocr.Word(t, QRectF(x, 40 + ri * PITCH, w, SIZE), ("r", ri)))
            x += w + 0.4 * SIZE
split = privacy.table_columns(words)
check(split is None or not privacy._own_labels(split[0]), "таблица «подпись | значение» остаётся построчной")
vals = [f.value for f in privacy.find(words, privacy.countries_hint("bg")) if f.hide_by_default]
check(any("123 4567" in v for v in vals), f"телефон в таблице «подпись | значение» найден ({vals})")

# деловая бумага: три разных слова реквизитов; обычный текст и удостоверение ею не считаются
check(privacy.paper_page(table_words(True)), "таблица реквизитов: деловая бумага")
plain = [ocr.Word(t, QRectF(20 + 60 * k, 20, 50, SIZE), (0, 0)) for k, t in
         enumerate("PASSPORT Surname TESTOV Given names IVAN Date of birth 01.02.1980".split())]
check(not privacy.paper_page(plain), "удостоверение не деловая бумага")

# сплошной текст по колонкам не раскладывается
prose = []
text = ("Настоящий договор вступает в силу с момента подписания и действует до полного исполнения сторонами "
        "своих обязательств а в части расчётов до полного их завершения стороны обязуются решать споры путём").split()
for li in range(14):
    x = 40
    for k in range(9):
        t = text[(li * 7 + k * 3) % len(text)]
        w = 0.58 * SIZE * len(t)
        prose.append(ocr.Word(t, QRectF(x, 40 + li * PITCH, w, SIZE), (li, 0)))
        x += w + 0.4 * SIZE
check(privacy.table_columns(prose) is None, "сплошной текст: колонок нет")

# удостоверение на одном снимке с письмом банка или договором закрывается как без них (проверка 1.36.4, круг 5):
# признак деловой бумаги действует только на подпись «паспорт:» рядом с реквизитами, не на весь снимок
def lines_words(lines, x0=40, y0=40, key="d"):
    out = []
    for li, text in enumerate(lines):
        x = x0
        for t in text.split():
            w = 0.58 * SIZE * len(t)
            out.append(ocr.Word(t, QRectF(x, y0 + li * 26, w, SIZE), (key, li)))
            x += w + 0.4 * SIZE
    return out


card = ["IDENTITY CARD", "Surname TESTOV", "Given names IVAN PETROV", "Date of birth 01.02.1980", "Date of expiry 01.08.2031",
        "Document number T22000129"]
papers = {"письмо банка": ["Dear customer, please verify your identity", "IBAN and BIC of your account are shown below",
                           "SWIFT transfers are available"],
          "договор": ["ДОГОВОР ПОСТАВКИ № 12/2026", "Покупатель обязуется оплатить товар", "Продавец передаёт товар Заказчик"]}


def hid(words):
    return {words[wi].text for f in privacy.find(words, privacy.countries_hint("en")) if f.hide_by_default
            for wi, _c in f.chars}


alone = hid(lines_words(card))
check({"TESTOV", "01.02.1980", "T22000129"} <= alone, f"удостоверение без бумаги: поля закрыты ({sorted(alone)})")
for pname, text in papers.items():
    # бумага вплотную справа на тех же строках и раньше мешала полям удостоверения (не эта правка): здесь не проверяется
    for where, (dx, dy) in (("ниже", (0, 260)), ("ниже и правее", (700, 260))):
        got = hid(lines_words(card) + lines_words(text, 40 + dx, 40 + dy, "p"))
        check(alone <= got, f"удостоверение и {pname} {where}: закрыто то же, что без бумаги (нет {sorted(alone - got)})")

# сплошной текст: проверка колонок почти ничего не стоит (проверка 1.36.4, круг 5: поиск стал в 7-15 раз медленнее)
import random  # noqa: E402
import time  # noqa: E402
rnd = random.Random(3)
base = "договор стороны обязуются исполнить настоящий порядок оплаты услуг согласно условиям приложения и сроки".split()
big, x, li = [], 40, 0
for k in range(10000):
    t = rnd.choice(base)
    w = 8 * len(t)
    if x + w > 1500:
        x, li = 40, li + 1
    big.append(ocr.Word(t, QRectF(x, 40 + li * 18, w, 14), (li, 0)))
    x += w + 6
t0 = time.perf_counter()
check(privacy.table_columns(big) is None, "10000 слов сплошного текста: колонок нет")
spent = time.perf_counter() - t0
check(spent < 1.0, f"проверка колонок на 10000 слов: {spent:.2f} с (меньше 1 с даже на загруженной машине)")

print("ИТОГ: " + ("все проверки пройдены" if not failures else f"провалов: {len(failures)}") + f" ({checks[0]} проверок)")
sys.exit(1 if failures else 0)
