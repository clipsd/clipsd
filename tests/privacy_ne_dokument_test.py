# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""1.36.4 (разбор кода 30.11.2026, находки С1 и С3): слово «паспорт», «ID card», «Driving licence» в обычном тексте
не делает снимок документом. Документ узнаётся по устройству: поля с подписями и значениями (не слова предложения),
номера полей удостоверения со значениями (не справка о полях), нижние строки «<<<».

Обычные страницы (все данные вымышленные), где раньше закрывались заголовки, даты, номера заказов и пункты списка:
статья «Как получить загранпаспорт», сайт путешествий «Passport and visa requirements», инструкция «Driving licence:
how to renew» по пунктам, справка о полях удостоверения «1. Surname … 9. Categories», страница BG/RU/DE с подписями
форм и словом «паспорт», запись на вид на жительство с датами в строке «Ticket», страница вида «как получить паспорт»
из проверочного набора, экран с одной строкой «Passport» над 5000 слов текста.
Настоящие документы находятся как прежде: ID-карта с подписями на двух языках, паспорт с нижними строками,
удостоверение с номерами полей, вид на жительство, паспорт и ID-карта на одном снимке.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/privacy_ne_dokument_test.py
"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QRectF  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

qapp = QApplication.instance() or QApplication(sys.argv)
from clipshot import ocr, privacy  # noqa: E402

failures = []


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def words_of(lines, cw=9.0, lh=18.0, x0=100.0, y0=100.0):
    out = []
    for n, line in enumerate(lines):
        col = 0
        if isinstance(line, tuple):
            col, line = line
        for tok in line.split(" "):
            if tok:
                out.append(ocr.Word(tok, QRectF(x0 + col * cw, y0 + n * lh * 1.5, len(tok) * cw, lh), (0, n)))
            col += len(tok) + 1
    return ocr.layout(out)


def docs(found):
    """Данные документа (поля по его устройству). Находки правил подписей полей шага 3 (f.rule: «label», «id_…»;
    «Date of birth 01.01.1990» в форме закрывается и без документа, с пометкой «проверьте») сюда не входят."""
    return [f for f in found if f.kind == privacy.DOC and not f.rule]


def values(found):
    return sorted(f.value or f.label for f in docs(found))


# --- обычные страницы: данных документа нет -------------------------------------------------------------------------
PAGES = {
    "статья «Как получить загранпаспорт»": [
        "Как получить загранпаспорт",
        "Имя и фамилия пишутся латиницей. Номер заявления 1234567890.",
        "Срок 30.11.2026 и 15.12.2026, адрес МФЦ: Москва",
        "Телефон 8 800 123-45-67"],
    "сайт путешествий": [
        "Passport and visa requirements",
        "Passport No.",
        "Date of birth 01.01.1990 example",
        "Date of expiry 01.01.2030 example",
        "Booking ref ABCDEF1234567",
        "Flight FB1234 30.11.2026 08:15"],
    "инструкция по пунктам": [
        "Driving licence: how to renew", "1. Fill the form", "2. Pay the fee 25 EUR", "3. Visit the office on 12.12.2026",
        "4a. Bring photo", "4b. Bring old licence", "5. 123456789 is the hotline", "7. Sign here", "8. Wait for SMS",
        "9. Done"],
    "справка о полях удостоверения": [
        "European driving licence", "The front of the card shows the following fields:", "1. Surname", "2. First name",
        "3. Date and place of birth", "4a. Date of issue", "4b. Date of expiry", "4c. Issuing authority",
        "4d. Personal number", "5. Licence number", "7. Signature of the holder", "8. Address (optional)",
        "9. Categories"],
    "страница «как получить паспорт» (как в проверочном наборе)": [
        "How to apply for a passport", "1. Apply online or at a passport office.",
        "2. You will need your current passport number, date of birth,",
        "place of birth and address (no examples filled in here).", "3. The fee is 88.50 EUR online or 100 EUR by post.",
        "4. An adult passport is valid for 10 years (5 years for children).", "5. Collect it in person with photo ID.",
        "Form fields: Surname · Given names · Date of birth · Passport No. · Signature", "Book an appointment"],
    "та же страница по-русски": [
        "Как получить заграничный паспорт", "1. Подайте заявление через Госуслуги или в МФЦ.",
        "2. Возьмите внутренний паспорт; в заявлении указываются серия,",
        "номер, дата рождения, место рождения и адрес (здесь без примеров).",
        "3. Госпошлина 6 000 руб. для паспорта нового образца.", "4. Паспорт действует 10 лет (5 лет для детей до 14 лет).",
        "5. Получение: лично, при предъявлении паспорта.", "Поля анкеты: Фамилия · Имя · Отчество · Дата рождения · Подпись"],
}
for name, lines in PAGES.items():
    got = privacy.find(words_of(lines))
    check(not docs(got), f"{name}: данных документа нет ({values(got)})")
    check(privacy.document_hint(words_of(lines)) is None, f"{name}: подсказки документа для других проходов нет")

mixed = privacy.find(words_of([
    "Лична информация", "Име Фамилия Дата на раждане", "Номер на поръчка 2026113012345",
    "Регистрирайте се: име, фамилия, имейл", "Ваш паспорт должен быть действителен 6 месяцев",
    "Имя Фамилия Отчество Дата рождения", "Vorname Nachname Geburtsdatum Anschrift",
    "Bestellnummer 0812345678 vom 30.11.2026", "Kundennummer DE12345678 Rechnung 2026-11-30"]))
check(not [f for f in docs(mixed) if f.tag in ("PASSPORT", "№")] and "2026-11-30" not in values(mixed)
      and not any("поръчка" in v for v in values(mixed)),
      f"страница BG/RU/DE: номер заказа, дата счёта и номер клиента не данные документа ({values(mixed)})")

appointment = privacy.find(words_of(["Residence permit appointment", "Name Ivan Testov", "Date of birth 01.02.1990",
                                     "PASSWORD RESET", "LOGIN ADMIN USER", "Ticket 30.11.2026 01.12.2026"]))
vals = values(appointment)
check("30.11.2026" not in vals and "01.12.2026" not in vals,
      f"запись на вид на жительство: даты в строке «Ticket» открыты ({vals})")

VOC = ["def", "return", "self", "value", "None", "True", "import", "from", "class", "for", "in", "if", "else",
       "2026-11-30", "12:34:56", "1.36.4", "0x7ffd5c3a", "INFO", "DEBUG", "Account", "Name", "Number", "No",
       "Total", "EUR", "1 234,56", "4096", "8765", "user", "path", "=", "#", "->", "(x)", "[0]", "Date", "Address"]


def screen(extra=()):
    random.seed(7)
    lines = list(extra)
    for _n in range(125):
        lines.append(" ".join(random.choice(VOC) for _ in range(40)))
    return words_of(lines, cw=6.0, lh=12.0)


plain, with_word = privacy.find(screen()), privacy.find(screen(("Passport",)))
check(len(docs(with_word)) == len(docs(plain)),
      f"5000 слов текста: строка «Passport» над ним не добавляет закрытий ({len(docs(plain))} -> {len(docs(with_word))})")

# --- настоящие документы: как прежде --------------------------------------------------------------------------------
id_card = privacy.find(words_of(["ЛИЧНА КАРТА", (2, "Фамилия"), (2, "Surname"), (2, "ДИМИТРОВА"), (2, "Име/Name"),
                                 (2, "ГЕРГАНА"), (2, "Дата на раждане 01.02.1990")]))
check({"ДИМИТРОВА", "ГЕРГАНА", "01.02.1990"} <= set(values(id_card)), f"ID-карта: фамилия, имя, дата ({values(id_card)})")
licence = privacy.find(words_of([(12, "DRIVING LICENCE"), (12, "1. IVANOVA"), (12, "2. MARIA"),
                                 (12, "3. 01.02.1985 SOFIA"), (12, "4a. 10.06.2024"), (12, "4b. 10.06.2034"),
                                 (12, "4c. MVR VARNA"), (12, "5. 123456789"), (12, "9. AM B")]))
check({"IVANOVA", "MARIA", "10.06.2034", "MVR VARNA", "123456789"} <= set(values(licence)),
      f"удостоверение: поля 1, 2, 4b, 4c, 5 ({values(licence)})")
passport = privacy.find(words_of(["PASSPORT", "Surname", "ERIKSSON", "Given names", "ANNA MARIA",
                                  "Date of birth", "12.08.1974", "Date of expiry", "15.04.2032",
                                  "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<",
                                  "L898902C36UTO7408122F1204159ZE184226B<<<<<10"]))
check({"ERIKSSON", "ANNA MARIA", "12.08.1974", "15.04.2032"} <= set(values(passport))
      and len([f for f in docs(passport) if f.label == "privacy.doc_mrz"]) == 2,
      f"паспорт: имена, даты, нижние строки ({values(passport)})")
residence = privacy.find(words_of(["RESIDENCE PERMIT", "Surname", "PETROVA", "Given names", "ELENA",
                                   "Date of birth", "03.04.1988", "Card expiry", "03.04.2031", "Number", "AB1234567"]))
check({"PETROVA", "ELENA", "03.04.1988", "03.04.2031", "AB1234567"} <= set(values(residence)),
      f"вид на жительство: имя, даты, номер ({values(residence)})")
both = privacy.find(words_of([(0, "PASSPORT"), (0, "Surname"), (0, "ERIKSSON"), (0, "Date of birth"), (0, "12.08.1974"),
                              (0, "Date of expiry"), (0, "15.04.2032"), (0, "P<UTOERIKSSON<<ANNA<<<<<<<<<<<<<<<<<<<<<<<<"),
                              (0, "L898902C36UTO7408122F1204159ZE184226B<<<<<10"), "", "", "", "", "",
                              (0, "IDENTITY CARD"), (0, "Surname"), (0, "DIMITROVA"), (0, "Name"), (0, "GERGANA"),
                              (0, "Date of birth"), (0, "01.02.1990")]))
check({"ERIKSSON", "12.08.1974", "DIMITROVA", "GERGANA", "01.02.1990"} <= set(values(both)),
      f"паспорт и ID-карта на одном снимке ({values(both)})")
only_mrz = privacy.find(words_of(["I<BGR1234567897<<<<<<<<<<<<<<<", "9001014F3001012BGR<<<<<<<<<<<6",
                                  "DIMITROVA<<GERGANA<<<<<<<<<<<<"]))
check(len([f for f in only_mrz if f.label == "privacy.doc_mrz"]) == 3, "нижние строки «<<<» без названия: документ")

print("\nИТОГ:", "провалено %d" % len(failures) if failures else "всё хорошо")
sys.exit(1 if failures else 0)
