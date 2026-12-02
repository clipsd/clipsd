# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""1.36.4: «Скрыть личные данные» на удостоверениях личности (слова владельца 25.11.2026: «очень хорошо получается
распознавание… Единственное, на водительском удостоверении не срабатывает»).

Проверяется на словах-заглушках и на нарисованных здесь документах (все данные вымышленные): европейское удостоверение
(поля 1, 2, 3, 4a-4d, 5, 8 закрыты, номер поля открыт, 9 открыто, несколько полей в строке, ошибки распознавания номеров
«4а», «4.a», «46.», номер приклеен к значению, имя кириллицей и под ним латиницей, место подписи справа от «7.»);
паспорт (нижние строки «<<<», фамилия и имя по подписям справа и под подписью, даты, номер); без признака документа
ничего не ищется (списки «1. 2. 3.» с датами, страница о паспортах с номером заказа); маска в панели без значений;
закрыто сразу; распознавание Tesseract нарисованного удостоверения и паспорта; редактор закрывает документ целиком.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/privacy_doc_test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("CLIPSD_LANG", None)
# цепочка без модуля «Распознавание для фото», даже если он стоит на машине: папки нет, модуля нет
os.environ["CLIPSD_MODULES_DIR"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output", "no-modules")
from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

qapp = QApplication.instance() or QApplication(sys.argv)
from clipshot import app as appmod  # noqa: E402
from clipshot import ocr, privacy  # noqa: E402
from clipshot.editor import EditorWindow  # noqa: E402
from clipshot.i18n import tr  # noqa: E402

failures = []


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def words_of(lines, cw=9.0, lh=18.0, x0=100.0, y0=100.0):
    """Слова-заглушки: строки текста, у строки можно задать отступ в знаках ((отступ, "текст"))."""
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
    return [f for f in found if f.kind == privacy.DOC]


def by_tag(found):
    return {f.tag: f.value for f in docs(found) if not f.label}


def value_words(found):
    return {w for f in docs(found) for w in f.value.split()}


# --- европейское удостоверение на словах-заглушках -------------------------------------------------------------------
LICENCE = ["REPUBLIKA BALGARIA", (12, "СВИДЕТЕЛСТВО ЗА УПРАВЛЕНИЕ"), (12, "DRIVING LICENCE"),
           (12, "1. ПЕТКОВА"), (15, "PETKOVA"), (12, "2. ЕЛЕНА ИВАНОВА"), (15, "ELENA IVANOVA"),
           (12, "3. 14.03.1979 ВАРНА"), (12, "4a. 02.09.2021 4b. 02.09.2031"), (12, "4c. МВР ВАРНА"),
           (12, "4d. 7903146321"), (12, "5. 312345678"), (12, "7. ~~~"), (12, "8. УЛ. ТЕСТОВА 7"), (15, "ВАРНА 9000"),
           (12, "9. AM B1 B")]
w = words_of(LICENCE)
got = privacy.find(w)
tags = by_tag(got)
check(set(tags) == {"1.", "2.", "3.", "4a.", "4b.", "4c.", "4d.", "5.", "8."}, f"удостоверение: поля 1-5 и 8 найдены ({sorted(tags)})")
check(tags.get("1.") == "ПЕТКОВА PETKOVA" and tags.get("2.") == "ЕЛЕНА ИВАНОВА ELENA IVANOVA",
      "имя кириллицей и под ним латиницей: одно поле")
check(tags.get("4a.") == "02.09.2021" and tags.get("4b.") == "02.09.2031", "два поля в одной строке: «4a. … 4b. …»")
check(tags.get("8.") == "УЛ. ТЕСТОВА 7 ВАРНА 9000", "адрес на двух строках")
vw = value_words(got)
check(not ({"1.", "2.", "4a.", "4b.", "5.", "7.", "9."} & vw), "номера полей открыты")
check(not ({"AM", "B1", "B"} & vw), "поле 9 (категории) открыто")
check(all(f.kind == privacy.DOC for f in got), f"номер удостоверения и личный номер не телефоны и не карты ({[f.kind for f in got]})")
sig = [f for f in docs(got) if f.label == "privacy.doc_signature"]
check(len(sig) == 1 and sig[0].area is not None, "место подписи (поле 7) найдено")
if sig:
    a = sig[0].area
    seven = next(x for x in w if x.text == "7.")
    nine = next(x for x in w if x.text == "9.")
    eight = next(x for x in w if x.text == "8.")
    check(a.left() >= seven.rect.right() and a.top() <= seven.rect.top() and a.bottom() < eight.rect.top()
          and a.bottom() < nine.rect.top(), f"подпись: справа от «7.», не заходит на строки 8 и 9 ({a})")
    check(sig[0].rects(w, "full") == [a] and sig[0].rects(w, "open") == [], "подпись: закрыто целиком или открыто")
for f in docs(got):
    check(f.hide_by_default and f.modes() == ("full", "open"), f"«{f.masked()}»: закрыто сразу, режимы «скрыть» и «открыть»")
    if not f.label:
        check(f.masked() == f.tag + " ***" and not any(part in f.masked() for part in f.value.split()),
              f"маска без значения: «{f.masked()}»")
rects = [r for f in docs(got) if not f.label for r in f.rects(w, "full")]
check(len(rects) >= 9 and all(r.width() > 0 for r in rects), "у каждого поля есть рамки закрытия")

# ошибки распознавания номеров полей
variants = [(12, "DRIVING LICENSE"), (12, "1.IVANOVA"), (12, "2, MARIA"), (12, "3. 01.02.1985 SOFIA"),
            (12, "4а. 10.06.2024 46. 10.06.2034"), (12, "4.a 10.06.2024"), (12, "4 c. MVR"), (12, "4c MVR SOFIA"),
            (12, "5: 123456789"), (12, "I. IVANOVA"), (12, "l. IVANOVA"), (12, "4e. 10.06.2024"), (12, "4e. MVR SOFIA"),
            (12, "5.123456789")]
for line in variants[1:]:
    got = privacy.find(words_of([variants[0], line, (12, "4b. 10.06.2034"), (12, "8. ULICA TESTOVA")]))
    tags = by_tag(got)
    check(len(tags) >= 2 and not (value_words(got) & {"1.", "4а.", "46.", "4.a", "4c", "5:", "2,", "I.", "l.", "4e."}),
          f"номер поля с ошибкой распознавания: «{line[1]}» ({sorted(tags)})")
# 1.36.4, проверка на фото удостоверения владельца: «1.» читается как «I.», «4a» как «4e», номер приклеен к «5.»
check(by_tag(privacy.find(words_of([variants[0], (12, "I. IVANOVA"), (12, "2. MARIA"), (12, "4b. 10.06.2034")]))).get("1.")
      == "IVANOVA", "«I.» в начале строки: поле 1")
check(by_tag(privacy.find(words_of([variants[0], (12, "4e. 10.06.2024"), (12, "4e. MVR"), (12, "2. MARIA")]))).keys()
      >= {"4a.", "4c."}, "«4e.»: с датой поле 4a, с текстом 4c")
glued = next((f for f in docs(privacy.find(words_of([variants[0], (12, "5.123456789"), (12, "2. MARIA"), (12, "4b. 10.06.2034")])))
              if f.tag == "5."), None)
check(glued is not None and glued.value == "123456789", "«5.123456789»: закрыт номер, номер поля открыт")
no_one = privacy.find(words_of([(12, "DRIVING LICENCE"), (15, "ПЕТКОВА"), (15, "PETKOVA"), (12, "2. ЕЛЕНА"),
                                 (12, "3. 14.03.1979 ВАРНА"), (12, "4a. 02.09.2021 4b. 02.09.2031")]))
check({"ПЕТКОВА", "PETKOVA"} <= value_words(no_one) and "DRIVING" not in value_words(no_one),
      "«1.» не прочитано: фамилия в строках над полями, в колонке значений; надпись документа открыта")
no_names = privacy.find(words_of([(12, "DRIVING LICENCE"), (15, "ПЕТКОВА"), (15, "PETKOVA"), (15, "ЕЛЕНА"),
                                   (15, "ELENA"), (12, "3. 14.03.1979 ВАРНА"), (12, "4a. 02.09.2021 4b. 02.09.2031"),
                                   (12, "4c. МВР ВАРНА"), (2, "ФОТО"), (12, "9. AM B1 B")]))
check({"ПЕТКОВА", "PETKOVA", "ЕЛЕНА", "ELENA"} <= value_words(no_names) and not ({"DRIVING", "AM", "ФОТО"} & value_words(no_names)),
      "ни «1.», ни «2.» не прочитаны: четыре строки имён над полем 3 закрыты, надпись, категории и левая колонка открыты")
four = privacy.find(words_of([variants[0], (12, "4h. МВР ВАРНА"), (12, "4. 10.06.2024"), (12, "2. MARIA"), (12, "3. TEST")]))
check({"МВР", "ВАРНА", "10.06.2024"} <= value_words(four) and not ({"4h.", "4."} & value_words(four)),
      "«4h.», «4.»: буква поля не прочитана, значение всё равно закрыто")
check(not docs(privacy.find(words_of(["DRIVING LICENCE", "Text I. said", "l. ok", "2. MARIA"]))),
      "«I.» не в начале строки и без устройства документа: ничего")
got = privacy.find(words_of([variants[0], (12, "1.IVANOVA"), (12, "2. MARIA"), (12, "3. 01.02.1985 SOFIA")]))
one = next((f for f in docs(got) if f.tag == "1."), None)
check(one is not None and one.value == "IVANOVA" and len(one.chars) == len("IVANOVA"),
      "номер приклеен к значению («1.IVANOVA»): закрыто только значение")
latin = privacy.find(words_of([(10, "FÜHRERSCHEIN"), (10, "1. MUSTERMANN"), (10, "2. ERIKA"), (10, "4a. 01.01.2020"),
                               (10, "4b. 01.01.2035"), (10, "5. B072RRE2I55")]))
check({"1.", "2.", "4a.", "4b.", "5."} <= set(by_tag(latin)), f"немецкое удостоверение ({sorted(by_tag(latin))})")
check(by_tag(privacy.find(words_of([(10, "PRAWO JAZDY"), (10, "1. KOWALSKA"), (10, "2. ANNA"), (10, "3. 01.01.1990")])))
      .get("1.") == "KOWALSKA", "польское удостоверение: без «4a» хватает надписи и трёх полей")

# --- паспорт ---------------------------------------------------------------------------------------------------------
PASS = ["PASSPORT ПАСПОРТ", (20, "Surname / Фамилия"), (20, "ERIKSSON"), (20, "Given names / Имена"), (20, "ANNA MARIA"),
        (20, "Date of birth 12.08.1974"), (20, "Date of expiry"), (20, "15.04.2032"), (20, "Personal No. 1234567890"),
        "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<", "L898902C36UTO7408122F1204159ZE184226B<<<<<10"]
got = privacy.find(words_of(PASS))
d = docs(got)
mrz = [f for f in d if f.label == "privacy.doc_mrz"]
check(len(mrz) == 2, f"паспорт: обе нижние строки «<<<» закрыты целиком ({len(mrz)})")
vals = {f.value for f in d}
check({"ERIKSSON", "ANNA MARIA", "12.08.1974", "15.04.2032", "1234567890"} <= vals,
      f"паспорт: фамилия, имена, даты, личный номер ({sorted(vals)})")
check(not (value_words(got) & {"Surname", "Фамилия", "Given", "names", "Имена", "Date", "birth", "PASSPORT"}),
      "подписи полей и название документа открыты")
id_card = privacy.find(words_of(["ЛИЧНА КАРТА", (2, "Фамилия"), (2, "Surname"), (2, "ДИМИТРОВА"), (2, "Име/Name"),
                                 (2, "ГЕРГАНА"), (2, "Дата на раждане 01.02.1990")]))
check({"ДИМИТРОВА", "ГЕРГАНА", "01.02.1990"} <= {f.value for f in docs(id_card)},
      f"ID-карта: подписи на двух языках одна под другой, значение ниже ({sorted(f.value for f in docs(id_card))})")
only_mrz = privacy.find(words_of(["I<BGR1234567897<<<<<<<<<<<<<<<", "9001014F3001012BGR<<<<<<<<<<<6",
                                  "DIMITROVA<<GERGANA<<<<<<<<<<<<"]))
check(len([f for f in only_mrz if f.label == "privacy.doc_mrz"]) == 3, "ID-карта: три строки «<<<» без названия документа")

# --- без признака документа ничего не ищется -------------------------------------------------------------------------
plain = ["Как отправить заявку", "1. Откройте меню", "2. Выберите пункт от 10.06.2024", "3. Нажмите «Готово»",
         "4a. Подождите ответа до 12.06.2024", "5. Номер заявки 123456789", "7. Готово", "9. Вопросы"]
check(not docs(privacy.find(words_of(plain))), "список «1. 2. 3.» с датами и номерами без документа: ничего не закрыто")
page = ["How to renew your passport", "1. Fill the form online", "2. Pay the fee of 75 EUR", "3. Book a visit",
        "Order 123456789 confirmed", "Surname field is required"]
check(not docs(privacy.find(words_of(page))), "страница о паспортах: одно слово «passport» не документ")
mixed = privacy.find(words_of(["Звоните +359 88 123 4567", "Почта test@example.com"]))
check([f.kind for f in mixed] == [privacy.PHONE, privacy.EMAIL], "телефон и почта на обычном снимке как раньше")
check(privacy.document_areas(words_of(plain)) == [], "признака документа нет")

# --- нарисованные документы и Tesseract ------------------------------------------------------------------------------


def licence(cyr=True):
    """Вымышленное удостоверение: фон, фото-заглушка, надпись, поля с номерами, росчерк подписи, категории."""
    img = QImage(900, 580, QImage.Format.Format_RGB32)
    img.fill(QColor("#f3f3f1"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    card = QRectF(30, 30, 840, 520)
    g = QLinearGradient(card.topLeft(), card.bottomRight())
    g.setColorAt(0, QColor("#f6e3ea"))
    g.setColorAt(1, QColor("#dfe9f3"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawRoundedRect(card, 26, 26)
    p.setBrush(QColor("#9aa3ad"))
    p.drawRect(QRectF(60, 140, 220, 280))
    p.setBrush(QColor("#e8c9b0"))
    p.drawEllipse(QRectF(115, 180, 110, 140))
    f = QFont("DejaVu Sans")
    f.setBold(True)
    f.setPixelSize(26)
    p.setFont(f)
    p.setPen(QColor("#1d2a5c"))
    p.drawText(QRectF(300, 50, 560, 34), Qt.AlignmentFlag.AlignVCenter, "СВИДЕТЕЛСТВО ЗА УПРАВЛЕНИЕ" if cyr else "PERMIS DE CONDUIRE")
    p.drawText(QRectF(300, 86, 560, 34), Qt.AlignmentFlag.AlignVCenter, "DRIVING LICENCE")
    f.setBold(False)
    f.setPixelSize(21)
    p.setFont(f)
    p.setPen(QColor("#111111"))
    rows = [("1.", "ПЕТКОВА" if cyr else "DUBOIS"), ("", "PETKOVA" if cyr else ""),
            ("2.", "ЕЛЕНА ИВАНОВА" if cyr else "CLAIRE MARIE"), ("", "ELENA IVANOVA" if cyr else ""),
            ("3.", "14.03.1979 ВАРНА" if cyr else "14.03.1979 LYON"), ("4a.", "02.09.2021   4b. 02.09.2031"),
            ("4c.", "МВР ВАРНА" if cyr else "PREFECTURE"), ("4d.", "7903146321"), ("5.", "312345678")]
    y = 140
    for mark, val in rows:
        if not mark and not val:
            continue
        if mark:
            p.drawText(QRectF(300, y, 60, 30), Qt.AlignmentFlag.AlignVCenter, mark)
        p.drawText(QRectF(360, y, 480, 30), Qt.AlignmentFlag.AlignVCenter, val)
        y += 32
    p.drawText(QRectF(300, y + 6, 60, 30), Qt.AlignmentFlag.AlignVCenter, "7.")
    path = QPainterPath(QPointF(370, y + 30))
    path.cubicTo(QPointF(410, y - 5), QPointF(440, y + 50), QPointF(480, y + 15))
    path.cubicTo(QPointF(510, y), QPointF(540, y + 40), QPointF(600, y + 20))
    p.setPen(QPen(QColor("#1a1a6e"), 3))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    p.setPen(QColor("#111111"))
    p.drawText(QRectF(300, y + 56, 60, 30), Qt.AlignmentFlag.AlignVCenter, "9.")
    p.drawText(QRectF(360, y + 56, 400, 30), Qt.AlignmentFlag.AlignVCenter, "AM B1 B")
    p.end()
    return img


def passport():
    """Вымышленный разворот паспорта: название, подписи полей над значениями, две нижние строки «<<<»."""
    img = QImage(1000, 640, QImage.Format.Format_RGB32)
    img.fill(QColor("#eef0ea"))
    p = QPainter(img)
    f = QFont("DejaVu Sans")
    f.setBold(True)
    f.setPixelSize(26)
    p.setFont(f)
    p.setPen(QColor("#203050"))
    p.drawText(QRectF(300, 30, 600, 34), Qt.AlignmentFlag.AlignVCenter, "PASSPORT")
    p.setBrush(QColor("#a8adb3"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRect(QRectF(40, 90, 220, 280))
    fields = [("Surname", "TESTOVA"), ("Given names", "MARIA ELENA"), ("Date of birth", "12.08.1974"),
              ("Date of expiry", "15.04.2032")]
    y = 90
    for label, value in fields:
        f.setBold(False)
        f.setPixelSize(15)
        p.setFont(f)
        p.setPen(QColor("#555555"))
        p.drawText(QRectF(300, y, 400, 22), Qt.AlignmentFlag.AlignVCenter, label)
        f.setPixelSize(22)
        p.setFont(f)
        p.setPen(QColor("#111111"))
        p.drawText(QRectF(300, y + 22, 600, 30), Qt.AlignmentFlag.AlignVCenter, value)
        y += 66
    mono = QFont("DejaVu Sans Mono")
    mono.setPixelSize(22)
    p.setFont(mono)
    p.drawText(QRectF(30, 520, 950, 32), Qt.AlignmentFlag.AlignVCenter, "P<UTOTESTOVA<<MARIA<ELENA<<<<<<<<<<<<<<<<<<<")
    p.drawText(QRectF(30, 560, 950, 32), Qt.AlignmentFlag.AlignVCenter, "X123456784UTO7408122F3204159<<<<<<<<<<<<<<08")
    p.end()
    return img


# --- вид на жительство ЕС (фото владельца 27.11.2026): название внизу, подпись имён не прочитана, даты левее подписей,
# крупный номер вразрядку; рамки слов как у модуля распознавания на том фото, данные вымышленные
def permit_words(mixed=False):
    spec = [("BGR", 53, 397, 84, 36)] + [(t, 266 + 44 * k, 385, 22, 35) for k, t in enumerate("ZX12345")] \
        + [("67", 574, 385, 44, 35), ("ZX1234567", 60, 428, 106, 24),
           ("Мария", 268, 475, 61, 20), ("TESTOVA", 269, 489, 68, 18), ("Maria", 269, 502, 60, 21),
           ("DATE", 547, 513, 26, 19), ("OF", 580, 513, 13, 19), ("BIRTH", 599, 513, 33, 19),
           ("M/M", 269, 534, 37, 18), ("UTO", 356, 530, 102, 23),
           ("01", 505, 526, 22, 24), ("02", 539, 526, 23, 24), ("1990", 573, 526, 46, 24),
           ("TYPE", 355, 551, 22, 17), ("OF", 383, 551, 10, 17), ("PERMIT", 399, 551, 33, 17),
           ("EXPIRY", 566, 546, 69, 20),
           ("03", 507, 557 if mixed else 561, 22, 23), ("04", 541, 557 if mixed else 561, 23, 23),
           ("2030", 575, 557 if mixed else 561, 46, 23),
           ("PROLONGED", 269, 599, 84, 19), ("RESIDENCE", 362, 599, 85, 19),
           ("654321", 530, 684, 117, 32),
           ("RESIDENCE", 268, 721, 87, 22), ("PERMIT", 365, 721, 59, 22)]
    return ocr.layout([ocr.Word(t, QRectF(x, y, w, h), (0, n)) for n, (t, x, y, w, h) in enumerate(spec)])


pw = permit_words()
got = privacy.find(pw)
vw = value_words(got)
print("вид на жительство: найдено", sorted({f.tag or f.label for f in docs(got)}))
check({"01", "02", "1990"} <= vw, "вид на жительство: дата рождения закрыта целиком, и день левее подписи")
check({"03", "04", "2030"} <= vw, "вид на жительство: срок действия закрыт целиком")
check("ZX1234567" in vw, "вид на жительство: номер из двух букв и семи цифр закрыт")
check({"Z", "X", "67"} <= vw, "вид на жительство: крупный номер вразрядку закрыт")
check("654321" in vw, "вид на жительство: номер доступа к чипу (6 цифр в углу) закрыт")
names = [f for f in docs(got) if f.tag == "name"]
check(len(names) == 1 and {"Мария", "TESTOVA", "Maria"} <= set(names[0].value.split()),
      "вид на жительство: блок имён одной находкой")
if names:
    a = names[0].area
    check(a is not None and a.top() <= 462 and a.bottom() <= 526, f"блок имён с запасом в строку сверху, не задевает даты ({a})")
check(not ({"RESIDENCE", "PERMIT", "PROLONGED", "M/M", "TYPE"} & vw), "название, тип разрешения и пол открыты")
sig = [f for f in docs(got) if f.label == "privacy.doc_signature"]
check(len(sig) == 1 and sig[0].area.top() >= 618 and sig[0].area.bottom() <= 721 and sig[0].area.right() <= 530,
      f"вид на жительство: место подписи над названием закрыто, не задевает текст и номер ({sig[0].area if sig else None})")
lone = ocr.layout([ocr.Word(t, QRectF(100 + 60 * k, 100 + 30 * (k // 3), 50, 18), (0, k)) for k, t in
                   enumerate(["Ivan", "Petrov", "Maria", "EXPIRY", "01", "02", "2030", "list"])])
check(not docs(privacy.find(lone)), "без названия документа имена и даты не закрываются")
mw = permit_words(mixed=True)
check({"03", "04", "2030"} <= value_words(privacy.find(mw)),
      "вид на жительство: дата под подписью в одной строке с ней вперемешку закрыта")


# третий снимок вида на жительство (27.11.2026): подписи имени прочитаны строкой на двух языках, имя и фамилия ниже
def permit_words_labels():
    small, big = 12, 18
    spec = [("РАЗРЕШЕНИЕ", 240, 570, 120, big), ("ЗА", 365, 570, 22, big), ("ПРЕБИВАВАНЕ", 392, 570, 130, big),
            ("ZX1234567", 100, 600, 100, 16),
            ("ФАМИЛНО/И", 300, 620, 60, small), ("ИМЕ/НА", 364, 620, 38, small), ("Собствени", 406, 620, 50, small),
            ("имена", 460, 620, 30, small), ("/SURNAMES", 494, 620, 52, small), ("Forenames", 550, 620, 50, small),
            ("ИВАНОВА", 300, 636, 70, big), ("Мария", 300, 656, 52, big), ("IVANOVA", 300, 676, 70, big),
            ("Maria", 300, 696, 48, big),
            ("ПОЛ/SEX", 300, 720, 40, small), ("ГРАЖДАНСТВО", 350, 720, 66, small), ("ДАТА", 470, 720, 24, small),
            ("НА", 497, 720, 12, small), ("РАЖДАНЕ", 512, 720, 44, small), ("/DATE", 560, 720, 28, small),
            ("OF", 591, 720, 10, small), ("BIRTH", 604, 720, 28, small),
            ("Ж/F", 300, 736, 30, big), ("UTO", 350, 736, 40, big),
            ("01", 500, 736, 20, big), ("02", 526, 736, 20, big), ("1990", 552, 736, 40, big),
            ("ВАЛИДНОСТ", 500, 760, 54, small), ("/CARD", 558, 760, 30, small), ("EXPIRY", 592, 760, 36, small),
            ("03", 500, 776, 20, big), ("04", 526, 776, 20, big), ("2030", 552, 776, 40, big),
            ("654321", 540, 840, 100, 26), ("RESIDENCE", 300, 870, 80, big), ("PERMIT", 386, 870, 56, big)]
    return ocr.layout([ocr.Word(t, QRectF(x, y, w, h), (0, n)) for n, (t, x, y, w, h) in enumerate(spec)])


lw = permit_words_labels()
got = privacy.find(lw)
d = docs(got)
print("вид на жительство с подписями: найдено", sorted({f.tag or f.label for f in d}))
covered = [r for f in d for r in f.rects(lw, "full")]
def hidden(text):
    w = next(x for x in lw if x.text == text)
    return any(r.contains(w.rect.center()) for r in covered)
check(all(hidden(t) for t in ("ИВАНОВА", "Мария", "IVANOVA", "Maria")),
      "подписи имени строкой: все четыре строки имени закрыты")
check(not any(hidden(t) for t in ("Собствени", "Forenames", "/SURNAMES")), "слова подписи имени не считаются именем")
check(all(hidden(t) for t in ("01", "02", "1990", "03", "04", "2030", "ZX1234567", "654321")),
      "подписи имени строкой: даты и номера закрыты")


# паспорт РФ (28.11.2026): подписи полей мелкие и не распознаются, значения заглавными; данные вымышленные
def passport_words(title=True):
    s, b = 13, 19
    spec = [("РОССИЙСКАЯ", 190, 600, 110, b), ("ФЕДЕРАЦИЯ/RUSSIAN", 305, 600, 190, b), ("FEDERATION", 500, 600, 110, b)]
    if title:
        spec.append(("ПАСПОРТ/PASSPORT", 134, 630, 106, s))
    spec += [("Тип/Type", 283, 630, 52, s),
             ("P", 302, 650, 14, b), ("RUS", 402, 650, 36, b), ("12", 505, 650, 22, b), ("3456789", 535, 650, 80, b),
             ("Фамилия/Surname", 282, 676, 90, s),
             ("ТЕСТОВА", 282, 694, 80, b), ("TESTOVA", 282, 718, 80, b),
             ("Имя/Given", 282, 744, 52, s), ("names", 339, 744, 32, s),
             ("МАРИЯ", 280, 762, 60, b), ("ИВАНОВНА", 346, 762, 96, b),
             ("Дата", 280, 790, 24, s), ("рождения/Date", 308, 790, 70, s), ("of", 382, 790, 10, s), ("birth", 396, 790, 26, s),
             ("01.02.1990", 279, 808, 84, b),
             ("Ж/F", 278, 836, 40, b), ("ГОРОД", 410, 836, 62, b), ("ОБРАЗЕЦ", 478, 836, 84, b),
             ("Дата", 280, 864, 24, s), ("выдачи/Date", 308, 864, 60, s), ("of", 372, 864, 10, s), ("issue", 386, 864, 28, s),
             ("Орган/Authority", 522, 864, 90, s),
             ("20.09.2014", 279, 882, 84, b), ("ФМС", 522, 882, 36, b), ("12345", 562, 882, 50, b),
             ("Дата", 280, 910, 24, s), ("окончания/Date", 308, 910, 76, s), ("of", 388, 910, 10, s),
             ("expiry", 402, 910, 32, s), ("Подпись", 521, 910, 40, s), ("владельца/Holder's", 565, 910, 96, s),
             ("signature", 665, 910, 50, s),
             ("03.04.2030", 279, 928, 84, b)]
    return ocr.layout([ocr.Word(t, QRectF(x, y, w, h), (0, n)) for n, (t, x, y, w, h) in enumerate(spec)])


def covered_texts(words, found):
    rects = [r for f in docs(found) for r in f.rects(words, "full")]
    return {w.text for w in words if any(r.contains(w.rect.center()) for r in rects)}


pw2 = passport_words()
got = privacy.find(pw2)
cov = covered_texts(pw2, got)
values = {"ТЕСТОВА", "TESTOVA", "МАРИЯ", "ИВАНОВНА", "01.02.1990", "ГОРОД", "ОБРАЗЕЦ", "20.09.2014", "12345",
          "03.04.2030", "12", "3456789"}
check(values <= cov, f"паспорт РФ: все значения закрыты (открыто: {sorted(values - cov)})")
check(not ({"Фамилия/Surname", "Имя/Given", "Тип/Type", "РОССИЙСКАЯ", "FEDERATION"} & cov),
      "паспорт РФ: подписи полей и шапка страницы открыты")
check(any(f.label == "privacy.doc_signature" for f in docs(got)), "паспорт РФ: место подписи владельца закрыто")
bare = passport_words(title=False)
# без названия правила документа молчат; с шага 3 плана (1.36.4) значения под подписями полей («Фамилия/Surname»)
# находит правило подписей полей, уровнем «проверьте» (поле field), а не как документ
bare_docs = docs(privacy.find(bare))
check(not [f for f in bare_docs if not f.rule], "без названия «Паспорт» правила документа значения не закрывают")
check(all(f.rule and privacy.level(f) == "check" for f in bare_docs),
      f"без названия только значения под подписями полей, уровень «проверьте» ({[(f.tag, f.field) for f in bare_docs]})")
hint = privacy.document_hint(pw2)
check(hint is not None and hint["passport_top"] is not None, "подсказка: паспорт узнан, верх названия известен")
cov2 = covered_texts(bare, privacy.find(bare, doc_hint=hint))
check({"ТЕСТОВА", "ГОРОД", "ОБРАЗЕЦ", "01.02.1990"} <= cov2,
      "подсказка другого прохода: значения закрываются и по словам прохода, где названия не прочитано")
page = words_of(["Как получить ПАСПОРТ", "Срок ДОКУМЕНТОВ 01.02.2025", "Справка 03.04.2025 ВАЖНО"])
check(not docs(privacy.find(page)), "страница о паспортах: заглавные слова и даты не закрываются")


# общий снимок (28.11.2026): вид на жительство и паспорт рядом; данные вымышленные
def side_by_side():
    left = permit_words()
    right = [ocr.Word(w.text, QRectF(w.rect.translated(900, 40)), (1, n)) for n, w in enumerate(passport_words())]
    return ocr.layout([ocr.Word(w.text, QRectF(w.rect), (0, n)) for n, w in enumerate(left)] + right)


both = side_by_side()
got = privacy.find(both)
cov = covered_texts(both, got)
check({"Мария", "TESTOVA", "Maria"} <= cov, f"общий снимок: имя на виде на жительство закрыто ({sorted({'Мария', 'TESTOVA', 'Maria'} - cov)})")
check({"ТЕСТОВА", "МАРИЯ", "ГОРОД", "01.02.1990"} <= cov, "общий снимок: значения паспорта закрыты")
check(not ({"PROLONGED", "TYPE"} & cov), "общий снимок: правило паспорта не закрывает надписи вида на жительство")


# дата на карте без прочитанной подписи (30.11.2026: дата рождения на виде на жительство осталась открытой)
nolabel = ocr.layout([ocr.Word(w.text, QRectF(w.rect), (0, n)) for n, w in enumerate(permit_words())
                      if w.text not in ("DATE", "BIRTH") and not (w.text == "OF" and w.rect.top() == 513)])
cov = covered_texts(nolabel, privacy.find(nolabel))
check({"01", "02", "1990", "03", "04", "2030"} <= cov, f"подпись даты рождения не прочитана: обе даты на карте закрыты ({sorted(cov)[:14]})")
check("ZX1234567" in cov, "одно поле с подписью и две даты на карте: документ узнан, номер закрыт")
check(not ({"M/M", "UTO", "TYPE"} & cov), f"подпись даты не прочитана: пол, гражданство и тип остаются открытыми ({sorted({'M/M', 'UTO', 'TYPE'} & cov)})")
stamp = ocr.layout([ocr.Word(w.text, QRectF(w.rect), (0, n)) for n, w in enumerate(permit_words())]
                   + [ocr.Word("28.11.2026", QRectF(40, 1350, 120, 30), (5, 0)), ocr.Word("00:39", QRectF(170, 1350, 60, 30), (5, 1))])
check("28.11.2026" not in covered_texts(stamp, privacy.find(stamp)), "дата съёмки в углу фото вне карты остаётся открытой")
web = words_of(["Residence permit renewal", "Apply before 01.02.2026 or after 03.04.2026", "Office hours 9 to 5"])
check(not docs(privacy.find(web)), "страница о виде на жительство с датами без полей: не документ")


if not ocr.find_tesseract():
    print("Tesseract не установлен: проверки распознавания пропущены")
    print("\nИТОГ:", "провалено %d" % len(failures) if failures else "всё хорошо")
    sys.exit(1 if failures else 0)

have = ocr.tesseract_langs(ocr.find_tesseract())
langs = "rus+eng" if "rus" in have else "eng"
img = licence(cyr="rus" in have)
words = ocr.recognize_words(img, langs, "accurate")
got = privacy.find(words)
tags = set(by_tag(got))
print("удостоверение, распознавание", langs, "поля:", sorted(tags))
check(len(tags) >= 6 and {"1.", "2.", "4a.", "4b."} <= tags, f"нарисованное удостоверение: поля найдены ({sorted(tags)})")
vw = value_words(got)
check("PETKOVA" in vw or "DUBOIS" in vw, "фамилия латиницей закрыта")
check("312345678" in vw and "7903146321" in vw, "номер удостоверения и личный номер закрыты")
check(not ({"AM", "B1", "B", "AMB1B", "9."} & vw), "категории (9) открыты")
check(any(f.label == "privacy.doc_signature" for f in docs(got)), "место подписи закрыто")
nine = next((x for x in words if x.text.startswith("9")), None)
if nine is not None:
    covered = [r for f in docs(got) for r in f.rects(words, "full")]
    check(not any(r.intersects(nine.rect) for r in covered), "закрытие не задевает строку 9")
check("DRIVING" not in vw and "LICENCE" not in vw, "название документа открыто")

pw = ocr.recognize_words(passport(), "eng", "accurate")
got = privacy.find(pw)
d = docs(got)
print("паспорт: видов", sorted({f.label or f.tag for f in d}))
check(len([f for f in d if f.label == "privacy.doc_mrz"]) == 2, "нарисованный паспорт: обе строки «<<<» закрыты")
vw = value_words(got)
check({"TESTOVA", "12.08.1974", "15.04.2032"} <= vw, f"нарисованный паспорт: фамилия и даты закрыты ({sorted(vw)[:12]})")


class Ctx:
    def __init__(self):
        self.config = dict(appmod.DEFAULTS, tour_done=True, theme_chosen=True, ocr_langs=langs, privacy_second_pass=True)
        self.icon = appmod.make_icon()

    def save_config(self):
        pass

    def notify(self, text):
        pass


ed = EditorWindow(img, Ctx(), QPoint(0, 0))
ed.present()
for _ in range(4):
    qapp.processEvents()
ed.hide_personal()
for _ in range(600):   # до 60 с: распознавание в потоке и дополнительные проходы
    QTest.qWait(100)
    if getattr(ed, "_ocr_job", None) is None and getattr(ed, "_privacy_pass2", None) is None and ed.privacy_panel.isVisible():
        break
s = ed.privacy_session
kinds = [f.kind for f in s.findings] if s else []
check(s is not None and kinds.count(privacy.DOC) >= 6, f"редактор: данные документа найдены ({kinds.count(privacy.DOC)})")
if s is not None:
    check(all(s.modes[i] == "full" and s.shapes.get(i) for i, f in enumerate(s.findings) if f.kind == privacy.DOC),
          "редактор: всё найденное на документе закрыто сразу")
    rows = ed.privacy_panel.rows
    texts = [r.label.toolTip() for r in rows if r.finding.kind == privacy.DOC]
    check(any(t == tr("privacy.doc_signature") for t in texts), "панель: строка «Подпись»")
    secret = {v for f in s.findings if f.kind == privacy.DOC for v in f.value.split() if len(v) > 2}
    check(texts and not any(v in t for v in secret for t in texts) and not any("***" in t for t in texts),
          f"панель: значения не показаны, строки названы словами ({texts[:4]})")
    heads = [ed.privacy_panel.body_layout.itemAt(k).widget() for k in range(ed.privacy_panel.body_layout.count())]
    check(any(h is not None and getattr(h, "text", lambda: "")().startswith(tr("privacy.kind_doc")) for h in heads),
          "панель: заголовок «Данные документа»")
ed.canvas.modified = False
ed.exported = True
ed.close()

# 1.36.4 (владелец 25.11.2026: «ни одно поле не было опознано»; план поиска личных данных, шаг 2): документ найден на
# раннем проходе, поздний проход с мусорными словами его уже не узнаёт. Находки проходов объединяются по местам, документ
# раннего прохода остаётся; найденный документ сам дополнительные проходы не останавливает (на снимке могут быть другие
# данные), они идут
ed = EditorWindow(img, Ctx(), QPoint(0, 0))
ed.present()
for _ in range(4):
    qapp.processEvents()
early = ocr.recognize_words(img, langs, "accurate")
early_doc = sum(1 for f in privacy.find(early) if f.kind == privacy.DOC)
calls = []
ed._privacy_second_pass = lambda words, mode=True, rest=(): calls.append(mode) or True
ed._privacy_extra_passes = lambda: [True, ocr.PHOTO]
ed._privacy_read_good = lambda words, source=None: False
ed._privacy_run(list(early))
check(calls == [True], f"документ найден: дополнительные проходы снимка всё равно идут ({calls})")
junk = [ocr.Word("xx", QRectF(5 + k * 9, 5, 8, 8), ("j", k)) for k in range(200)]
junk.append(ocr.Word("ivan@example.org", QRectF(20, 800, 160, 16), ("j", "mail")))
ed._privacy_run(list(early) + junk, second=True, left=[], own=junk)
s = ed.privacy_session
got_doc = sum(1 for f in s.findings if f.kind == privacy.DOC) if s else 0
check(s is not None and got_doc == early_doc, f"поздний проход хуже: документ раннего прохода остаётся ({got_doc} из {early_doc})")
check(s is not None and [f.kind for f in s.findings].count(privacy.EMAIL) == 1,
      "уникальная находка позднего прохода (почта) добавлена")
ed.canvas.modified = False
ed.exported = True
ed.close()

print("\nИТОГ:", "провалено %d" % len(failures) if failures else "всё хорошо")
sys.exit(1 if failures else 0)
