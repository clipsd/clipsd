# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""1.36.4 (план поиска личных данных, шаг 2; проверяющий ChatGPT, круг 2): находки нескольких проходов распознавания
«Скрыть личные данные» объединяются по местам, проходы останавливает только хорошее качество распознавания.

Проверяется: privacy.PassMerge: уникальные находки двух проходов остаются обе, одно место даёт одну строку, на одном
месте берётся более надёжный вариант (верная карта главнее неверного числа, IBAN с суммой главнее «Похоже»), рамки
другого прочтения того же места закрываются вместе с ним, когда значение закрыто целиком, находки
одного прохода между собой не сливаются; документ ищется ещё и по словам первого прохода вместе со словами чистого
прохода (контраст, модуль), но не чёрно-белого; privacy.near_misses: карта с одной испорченной цифрой и IBAN без одного знака
почти верные, обычные числа и даты нет; ocr.read_quality и ocr.good_read на нарисованном чётком снимке экрана (хорошо)
и на бледной банковской странице (плохо); редактор: чёткий снимок экрана без данных не получает дополнительного прохода,
снимок с найденным IBAN тоже (найденное само проходы не останавливает и не запускает), бледная страница получает. Все
данные вымышленные.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/privacy_merge_test.py
"""
import tmpclean  # noqa: F401
import os
import sys
import tempfile
import time

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
tmp = tempfile.mkdtemp(prefix="clipsd-merge-")
for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
    os.environ[name] = os.path.join(tmp, name)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("CLIPSD_LANG", None)
# цепочка без модуля «Распознавание для фото», даже если он стоит на машине: папки нет, модуля нет
os.environ["CLIPSD_MODULES_DIR"] = os.path.join(here, "output", "no-modules")

from PyQt6.QtCore import QPoint, QRectF, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

qapp = QApplication(sys.argv)
from clipshot import app as appmod, ocr, privacy  # noqa: E402
from clipshot.editor import EditorWindow  # noqa: E402

failures = []


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def line(tokens, y, x0=100.0, cw=10.0, h=20.0, key=0):
    out, x = [], x0
    for t in tokens.split():
        out.append(ocr.Word(t, QRectF(x, y, len(t) * cw, h), (key, y)))
        x += (len(t) + 1) * cw
    return out


def iban_of(cc, bban):
    num = "".join(str(int(c, 36)) for c in bban + cc + "00")
    raw = f"{cc}{98 - int(num) % 97:02d}{bban}"
    return " ".join(raw[i:i + 4] for i in range(0, len(raw), 4))


IBAN_DE = iban_of("DE", "500105170648489890")

# --- 1. объединение по местам ---------------------------------------------------------------------------------------
# проход A: почта и телефон, на месте карты число с ошибкой (не карта); проход B: та же почта, верная карта, ссылка с
# ключом. Итог: почта одна, телефон (только A), карта (только B, на месте ошибочного числа), ссылка (только B)
a_words = (line("Почта: ivan@example.org", 100) + line("Тел: +359 88 123 4567", 140)
           + line("9555 5555 5555 4444", 180))
b_words = (line("Почта: ivan@example.org", 101) + line("5555 5555 5555 4444", 181)
           + line("https://example.org/a?token=AbCdEf123456", 260))
fa, fb = privacy.find(a_words), privacy.find(b_words)
check(sorted(f.kind for f in fa) == ["email", "phone"], f"проход A: почта и телефон ({[f.kind for f in fa]})")
check(sorted(f.kind for f in fb) == ["card", "email", "link"], f"проход B: почта, карта, ссылка ({[f.kind for f in fb]})")
m = privacy.PassMerge()
m.add(a_words, fa)
m.add(b_words, fb)
kinds = sorted(f.kind for f in m.findings)
check(kinds == ["card", "email", "link", "phone"], f"итог: уникальные находки обоих проходов, почта одна ({kinds})")
for f in m.findings:   # номера слов пересчитаны на общий список: значение читается из своих слов
    text = "".join(m.words[wi].text[ci] for wi, ci in f.chars)
    check(text == f.value.replace(" ", "").replace("\n", ""), f"{f.kind}: символы находки указывают на свои слова")
email = next(f for f in m.findings if f.kind == "email")
check(email.chars[0][0] < len(a_words), "одно место: остаётся находка первого прохода (новый вариант не надёжнее)")

# одно место, разная надёжность: «Похоже на IBAN» (сумма не сошлась) и тот же IBAN с суммой во втором проходе
bad = IBAN_DE[:-1] + ("1" if IBAN_DE[-1] != "1" else "2")
p1 = line("IBAN: " + bad, 300)
p2 = line("IBAN: " + IBAN_DE, 301)
f1, f2 = privacy.find(p1), privacy.find(p2)
check([(f.kind, f.maybe) for f in f1] == [("iban", True)] and [(f.kind, f.maybe) for f in f2] == [("iban", False)],
      "первый проход: «Похоже на IBAN», второй: IBAN с суммой")
m = privacy.PassMerge()
m.add(p1, f1)
m.add(p2, f2)
check([(f.kind, f.maybe) for f in m.findings] == [("iban", False)], f"одно место: одна строка, надёжный вариант "
      f"({[(f.kind, f.maybe) for f in m.findings]})")
m = privacy.PassMerge()   # в обратном порядке: надёжное не заменяется ненадёжным
m.add(p2, f2)
m.add(p1, f1)
check([(f.kind, f.maybe) for f in m.findings] == [("iban", False)], "надёжное не заменяется «Похоже» позднего прохода")

# полнее: поздний проход прочитал поле документа длиннее (то же место, больше площадь)
short = privacy.Finding(privacy.DOC, "IVAN", [(0, c) for c in range(4)], tag="2.")
full_w = line("IVAN PETROV", 400)
full = privacy.Finding(privacy.DOC, "IVAN PETROV", [(0, c) for c in range(4)] + [(1, c) for c in range(6)], tag="2.")
m = privacy.PassMerge()
m.add(line("IVAN", 400), [short])
m.add(full_w, [full])
check([f.value for f in m.findings] == ["IVAN PETROV"], f"одно место: более полный вариант ({[f.value for f in m.findings]})")

# одно место прочитано со сдвигом: закрыто целиком по обоим прочтениям, в режиме «последние 4» только по своим цифрам
c1 = line("5555 5555 5555 4444", 500, x0=100)
c2 = line("5555 5555 5555 4444", 500, x0=106)
m = privacy.PassMerge()
m.add(c1, privacy.find(c1))
m.add(c2, privacy.find(c2))
card = m.findings[0]
closed = card.rects(m.words, "full")
left_edge = min(r.left() for r in closed)
check(len(m.findings) == 1 and left_edge <= 100 - privacy.PAD + 0.01 and card.extra,
      f"сдвиг на 6 точек: одна строка, закрыто и по прочтению второго прохода ({left_edge})")
from dataclasses import replace as _replace  # noqa: E402
plain = _replace(card, extra=[])
check(card.rects(m.words, "last4") == plain.rects(m.words, "last4") and not card.rects(m.words, "open"),
      "«последние 4» и «открыто»: прочтение другого прохода открытое не закрывает")

# внутри одного прохода находки не сливаются, даже если их рамки рядом (подпись и поле документа)
sig = privacy.Finding(privacy.DOC, "", [], label="privacy.doc_signature", area=QRectF(100, 400, 80, 20))
m = privacy.PassMerge()
m.add(full_w, [full, sig])
check(len(m.findings) == 2, "находки одного прохода не сливаются между собой")
m.add([], [])
check(len(m.findings) == 2 and len(m.words) == 2, "пустой проход ничего не меняет")

# документ: первый проход прочитал надпись и верхние поля, чистый проход (контраст, модуль) нижние поля без надписи.
# По своим словам чистый проход документа не видит (нет признака), вместе со словами первого прохода видит; чёрно-белый
# проход (сотни мусорных слов на фото) к словам первого не добавляется
DL = [("DRIVING LICENCE", 300, 60), ("1. TESTOVA", 300, 140), ("2. MARIA", 300, 172), ("3. 14.03.1979 VARNA", 300, 204)]
DL_LOW = [("4a. 02.09.2021 4b. 02.09.2031", 300, 236), ("4c. MVR VARNA", 300, 268), ("5. 312345678", 300, 300)]


def rows(items, key):
    out = []
    for t, x, y in items:
        out += line(t, y, x0=x, cw=13, h=24, key=key)
    return out


first, low = rows(DL, "a"), rows(DL_LOW, "b")
check(not [f for f in privacy.find(low) if f.kind == privacy.DOC], "нижние поля без надписи: документа не видно")


class Ctx0:
    def __init__(self):
        self.config = dict(appmod.DEFAULTS, tour_done=True, theme_chosen=True, ocr_langs="eng", privacy_second_pass=True)
        self.icon = appmod.make_icon()

    def save_config(self):
        pass

    def notify(self, text):
        pass


def two_passes(mode_clean):
    blank_img = QImage(900, 500, QImage.Format.Format_RGB32)
    blank_img.fill(QColor("#ffffff"))
    ed = EditorWindow(blank_img, Ctx0(), QPoint(0, 0))
    ed.present()
    ed._privacy_second_pass = lambda w, mode=True, rest=(): True   # проход «идёт», итог подаётся вручную ниже
    ed._privacy_read_good = lambda w, source=None: False
    ed._privacy_extra_passes = lambda: [True]
    ed._privacy_run(list(first))
    ed._privacy_run(list(first) + list(low), second=True, left=[], own=list(low), clean=mode_clean)
    s = ed.privacy_session
    tags = sorted(f.tag for f in s.findings if f.kind == privacy.DOC) if s else []
    ed.canvas.modified = False
    ed.exported = True
    ed.close()
    return tags


tags = two_passes(True)
check({"4a.", "4b.", "4c.", "5."} <= set(tags),
      f"чистый проход: нижние поля найдены вместе со словами первого прохода ({tags})")
tags = two_passes(False)
# 28.11.2026: слова чёрно-белого прохода к словам первого по-прежнему не добавляются, но документ, узнанный первым
# проходом, подсказывает область: поля по собственным словам чёрно-белого прохода находятся (privacy.document_hint)
check({"4a.", "4b.", "4c."} <= set(tags), f"документ узнан первым проходом: поля чёрно-белого прохода находятся ({tags})")

# --- 2. почти верные номера -------------------------------------------------------------------------------------------
check(privacy.near_misses(line("5555 5555 5555 4445", 100)) == ["card"], "карта с ошибкой в одной цифре: почти верная")
check(privacy.near_misses(line("5555 5S55 5555 4444", 100)) == ["card"], "карта с буквой S вместо 5: почти верная")
check(privacy.near_misses(line("5555 5555 5555 4444", 100)) == [], "верная карта: не почти верная")
check(privacy.near_misses(line("IBAN: " + IBAN_DE[:-1], 100)) == ["iban"], "IBAN без последнего знака: почти верный")
check(privacy.near_misses(line("IBAN: " + IBAN_DE, 100)) == [], "верный IBAN: не почти верный")
check(privacy.near_misses(line("Заказ 2026-11-25 12:41 сумма 1234.56 EUR, артикул 100200300", 100)) == [],
      "даты, суммы, номера заказов: не почти верные")

# --- 3. качество распознавания ----------------------------------------------------------------------------------------


def screen(lines=18, extra=()):
    img = QImage(1280, 720, QImage.Format.Format_RGB32)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    f = QFont("DejaVu Sans")
    f.setPixelSize(16)
    p.setFont(f)
    p.setPen(QColor("#1f1f1f"))
    for k in range(lines):
        p.drawText(40, 40 + k * 34, f"Обычная строка экранного текста номер {k + 1}, ничего личного здесь нет")
    for k, t in enumerate(extra):
        p.drawText(40, 40 + (lines + k) * 34, t)
    p.end()
    return img


def pale_bank():
    """Бледная банковская страница (как в privacy_small_grey_test): IBAN серым мелким шрифтом, размыт."""
    img = QImage(1280, 720, QImage.Format.Format_RGB32)
    img.fill(QColor("#ececec"))
    p = QPainter(img)
    p.fillRect(40, 40, 1200, 640, QColor("#ffffff"))
    f = QFont("DejaVu Sans")
    f.setPixelSize(13)
    p.setFont(f)
    y = 70
    for label, val in (("Account", "Current account"), ("IBAN", iban_of("BG", "TBCD123456ABC12345")), ("Currency", "BGN")):
        p.setPen(QColor("#6a6a6a"))
        p.drawText(QRectF(70, y, 200, 21), Qt.AlignmentFlag.AlignVCenter, label)
        p.setPen(QColor("#a0a0a0"))
        p.drawText(QRectF(300, y, 600, 21), Qt.AlignmentFlag.AlignVCenter, val)
        y += 39
    p.end()
    return img.scaled(640, 360, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation).scaled(
        1280, 720, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


blank = QImage(400, 300, QImage.Format.Format_RGB32)
blank.fill(QColor("#ffffff"))
check(ocr.text_cells(blank) == [], "пустая картинка: текстоподобных мест нет")
check(len(ocr.text_cells(screen())) > 50, "снимок с текстом: текстоподобные места есть")
q = ocr.read_quality(screen(), [ocr.Word("Hello", QRectF(0, 0, 50, 20), 0)])
check(not q.conf and not ocr.good_read(q), "уверенность не известна (Windows, слова тестов): проходы идут все")

if not ocr.find_tesseract():
    print("Tesseract не установлен: проверки распознавания пропущены")
    print("\nИТОГ:", "провалено %d" % len(failures) if failures else "всё хорошо")
    sys.exit(1 if failures else 0)

langs = ocr.resolve_langs("rus+eng" if "rus" in ocr.tesseract_langs(ocr.find_tesseract()) else "eng")
clean = screen()
w = ocr.recognize_words(clean, langs, "accurate")
q = ocr.read_quality(clean, w)
check(all(x.conf is not None for x in w), "у слов Tesseract есть уверенность")
check(ocr.good_read(q), f"чёткий снимок экрана: распознавание хорошее ({q})")
pale = pale_bank()
q = ocr.read_quality(pale, ocr.recognize_words(pale, "eng", "accurate"))
check(not ocr.good_read(q), f"бледная банковская страница: распознавание плохое, проходы нужны ({q})")


class Ctx:
    def __init__(self):
        self.config = dict(appmod.DEFAULTS, tour_done=True, theme_chosen=True, ocr_langs=langs, privacy_second_pass=True)
        self.icon = appmod.make_icon()

    def save_config(self):
        pass

    def notify(self, text):
        pass


def run(img):
    """«Скрыть личные данные» на картинке: (виды найденного, запущенные дополнительные проходы, секунд)."""
    ed = EditorWindow(img, Ctx(), QPoint(0, 0))
    ed.present()
    for _ in range(4):
        qapp.processEvents()
    passes = []
    real = ed._privacy_second_pass

    def spy(words, mode=True, rest=()):
        ok = real(words, mode, rest)
        if ok:
            passes.append(mode)
        return ok
    ed._privacy_second_pass = spy
    started = time.monotonic()
    ed.hide_personal()
    for _ in range(600):
        QTest.qWait(50)
        if getattr(ed, "_ocr_job", None) is None and getattr(ed, "_privacy_pass2", None) is None and ed.privacy_panel.isVisible():
            break
    took = time.monotonic() - started
    s = ed.privacy_session
    kinds = [f.kind for f in s.findings] if s else []
    ed.canvas.modified = False
    ed.exported = True
    ed.close()
    return kinds, passes, took


kinds, passes, took = run(clean)
print(f"чёткий снимок экрана: {took:.2f} с, проходов {len(passes)}")
check(passes == [] and kinds == [], f"чёткий снимок экрана без данных: без дополнительного прохода ({passes}, {kinds})")
kinds, passes, took = run(screen(16, ("IBAN: " + IBAN_DE,)))
check(passes == [] and kinds == ["iban"], f"чёткий снимок с IBAN: IBAN найден, проходов нет ({passes}, {kinds})")
kinds, passes, took = run(pale)
print(f"бледная страница: {took:.2f} с, проходов {len(passes)}")
check(passes == [True] and "iban" in kinds, f"бледная страница: проход с контрастом идёт и находит IBAN ({passes}, {kinds})")

print("\nИТОГ:", "провалено %d" % len(failures) if failures else "всё хорошо")
sys.exit(1 if failures else 0)
