# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Перевод и «Копировать текст» не отдают закрытое (1.36.4, находка В1 разбора кода 30.11.2026).

Что было: закраска «Скрыть личные данные» и закрашенная вручную фигура живут отдельными фигурами поверх снимка,
а перевод распознавал исходный снимок без них. «Перевести весь снимок» отправлял номер карты и телефон в сервис
перевода, «Копировать текст» клал их в буфер.

Проверяется (данные вымышленные, сеть подменена):
1. картинка, которую получает распознавание перевода, закрыта там, где закрыт снимок: сплошная закраска «Скрыть
   личные данные», обычное размытие, залитый прямоугольник; без закрасок картинка не меняется;
2. «Перевести весь снимок» (поверх текста и карточкой), перевод выделенного куска и повторный перевод в окошке на
   другой язык: в сервис не уходит ни номер карты, ни телефон, открытый текст переводится (нужен Tesseract);
3. «Копировать текст»: «Выделить всё» и выделение маркером не кладут в буфер закрытые слова, открытые слова на месте;
   слово, лишь краем задетое закраской соседнего слова, остаётся.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/skryt_perevod_test.py
"""
import tmpclean  # noqa: F401  (временные папки этого теста убираются при его выходе)
import os
import sys
import time

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
from clipshot import app as appmod, ocr, themes, translate, translate_ui  # noqa: E402
from clipshot.editor import EditorWindow, TRANSLATE  # noqa: E402
from clipshot.shapes import BLUR, ELLIPSE, RECT, SOLID_COVER, Shape  # noqa: E402

failures, checks = [], [0]


def check(cond, msg):
    checks[0] += 1
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def settle(n=6):
    for _ in range(n):
        app.processEvents()
        QTest.qWait(15)


def wait(cond, seconds=60):
    end = time.time() + seconds
    while not cond() and time.time() < end:
        app.processEvents()
        QTest.qWait(30)
    return cond()


# --- снимок: вымышленные данные ------------------------------------------------------------------------------------
W, H = 1000, 360
X0 = 40
LINES = [(70, "Card", "4111 1111 1111 1111"), (150, "Phone", "+359 88 123 4567"),
         (230, "Order", "shipped tomorrow morning")]
FONT = QFont("DejaVu Sans")
FONT.setPixelSize(30)
FM = QFontMetrics(FONT)
SECRETS = ["4111", "359", "4567"]


def page():
    img = QImage(W, H, QImage.Format.Format_RGB32)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    p.setFont(FONT)
    p.setPen(QColor("#101010"))
    for y, label, value in LINES:
        p.drawText(X0, y, f"{label} {value}")
    p.end()
    return img


def value_rect(i) -> QRectF:
    """Рамка значения строки i (без подписи) в точках снимка, с запасом 3 точки."""
    y, label, value = LINES[i]
    x = X0 + FM.horizontalAdvance(label + " ")
    return QRectF(x - 3, y - FM.ascent() - 3, FM.horizontalAdvance(value) + 6, FM.height() + 6)


def cover(kind, rect: QRectF, solid=False, filled=False, color="#d60808"):
    s = Shape(kind, QColor(color), 3, rect.topLeft(), filled)
    s.points = [QPointF(rect.topLeft()), QPointF(rect.bottomRight())]
    s.solid = solid
    return s


class Engine:
    name = "MyMemory"
    seen = []

    def translate(self, text, target, source=None):
        Engine.seen.append(" ".join(text.split()))
        return "RU: " + text, "en"


translate.engines_from_config = lambda c: [Engine()]
inputs = []
_real_start = translate.start


def spy_start(image, cfg, on_done, confirm=None, full=False):
    inputs.append(QImage(image))
    return _real_start(image, cfg, on_done, confirm=confirm, full=full)


translate.start = spy_start
copied = []
ocr.copy_text = lambda text, *_a, **_k: copied.append(text)


class Ctx:
    def __init__(self, view="overlay"):
        self.config = dict(appmod.DEFAULTS, tour_done=True, theme_chosen=True, translate_view=view)
        self.icon = appmod.make_icon()

    def copy_image(self, image):
        pass

    def notify(self, text):
        pass

    def save_config(self):
        pass


def mk(view="overlay", shapes=None):
    ctx = Ctx(view)
    themes.apply_app(app, ctx.config)
    ed = EditorWindow(page(), ctx, QPoint(40, 30))
    ed.present()
    settle()
    if shapes is None:
        shapes = [cover(BLUR, value_rect(0), solid=True),              # «Скрыть личные данные»: номер карты
                  cover(RECT, value_rect(1), filled=True)]             # залито вручную: телефон
    ed.canvas.shapes.extend(shapes)
    ed.canvas.update()
    return ed


def done(ed):
    try:
        ed.canvas.modified, ed.exported = False, True
        ed.close()
    except RuntimeError:
        pass
    settle()


def solid_share(img: QImage, rect: QRectF, ratio=1.0) -> float:
    """Доля точек рамки (в точках снимка), которые на картинке одного цвета закраски (не белые и не текст)."""
    r = QRectF(rect.x() * ratio, rect.y() * ratio, rect.width() * ratio, rect.height() * ratio).toAlignedRect()
    r = r.intersected(img.rect())
    n = hit = 0
    for y in range(r.top() + 4, r.bottom() - 3, 3):
        for x in range(r.left() + 4, r.right() - 3, 3):
            n += 1
            c = img.pixelColor(x, y)
            hit += c.lightness() < 245 and abs(c.red() - img.pixelColor(r.left() + 5, r.top() + 5).red()) < 8
    return hit / n if n else 0.0


def leaked(seen):
    joined = " ".join(seen)
    return [s for s in SECRETS if s in joined]


# --- 1. картинка для распознавания перевода --------------------------------------------------------------------------
ed = mk()
layer = None
ed.select_tool(TRANSLATE)
settle()
layer = ed.tr_layer
crop = layer._tr_crop_image(QRect(0, 0, layer.width(), layer.height()))
check(solid_share(crop, value_rect(0)) > 0.95, f"номер карты под закраской закрыт и на картинке перевода "
      f"({solid_share(crop, value_rect(0)):.2f})")
check(solid_share(crop, value_rect(1)) > 0.95, f"телефон под залитым прямоугольником закрыт и на картинке перевода "
      f"({solid_share(crop, value_rect(1)):.2f})")
win = layer._tr_new_float(QRect(0, 0, 900, 200))
check(solid_share(win.crop, value_rect(0)) > 0.95, "окошко «Карточкой» получает картинку с закраской")
win.close()
done(ed)

ed = mk(shapes=[cover(BLUR, value_rect(0))])   # обычное размытие (пикселизация) человека
ed.select_tool(TRANSLATE)
settle()
crop = ed.tr_layer._tr_crop_image(QRect(0, 0, 900, 300))
check(solid_share(crop, value_rect(0)) > 0.95, "обычное размытие человека тоже закрыто на картинке перевода")
done(ed)

ed = mk(shapes=[cover(RECT, value_rect(0), filled=False), cover(ELLIPSE, value_rect(1), filled=False)])
ed.select_tool(TRANSLATE)
settle()
crop = ed.tr_layer._tr_crop_image(QRect(0, 0, 600, 250))
ref = page().copy(ed.tr_layer._tr_phys(QRectF(0, 0, 600, 250)))
check(crop.convertToFormat(QImage.Format.Format_RGB32) == ref.convertToFormat(QImage.Format.Format_RGB32),
      "рамка и овал без заливки текст не закрывают: картинка перевода как исходный снимок")
done(ed)

# --- 3. «Копировать текст» ---------------------------------------------------------------------------------------------


def fake_words():
    """Слова как от распознавания: рамки по строкам снимка (в пикселях снимка)."""
    out = []
    for li, (y, label, value) in enumerate(LINES):
        x = X0
        for word in [label] + value.split():
            w = FM.horizontalAdvance(word)
            out.append(ocr.Word(word, QRectF(x, y - FM.ascent(), w, FM.height()), li))
            x += w + FM.horizontalAdvance(" ")
    return out


ed = mk()
ed.canvas.set_words(fake_words(), ed.canvas.base.devicePixelRatio())
del copied[:]
ed.canvas.select_all_text()
settle()
text = copied[-1] if copied else ""
check(bool(text) and not leaked([text]), f"«Выделить всё»: закрытое не попало в буфер: {text!r}")
check("Card" in text and "Phone" in text and "shipped tomorrow morning" in text,
      f"открытые слова на месте: {text!r}")
check(not leaked([ed.canvas.selected_text()]), "выделенный текст для окна копирования без закрытого")
# только закрытые слова: копировать нечего
ed.canvas.text_sel = {i for i, w in enumerate(ed.canvas.words) if w.text in ("4111", "1111")}
check(ed.canvas.selected_text() == "", f"выделены только закрытые слова: текста нет ({ed.canvas.selected_text()!r})")
done(ed)

# закраска лишь краем задевает соседнее слово «Card» (2 точки): слово остаётся
r = value_rect(0)
ed = mk(shapes=[cover(BLUR, QRectF(r.x() - FM.horizontalAdvance(" ") - 2, r.y(), r.width(), r.height()), solid=True)])
ed.canvas.set_words(fake_words(), 1.0)
ed.canvas.select_all_text()
check("Card" in ed.canvas.selected_text(), f"слово, задетое краем закраски, остаётся: {ed.canvas.selected_text()!r}")
done(ed)

# --- 2. перевод с настоящим распознаванием ------------------------------------------------------------------------------
if ocr.engine_name() != "tesseract":
    print("распознавания Tesseract нет: проверки перевода по снимку пропущены")
else:
    def drag(layer, a, b):
        a, b = QPoint(*a), QPoint(*b)
        QTest.mousePress(layer, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
        for i in range(1, 9):
            QTest.mouseMove(layer, a + (b - a) * i / 8)
        QTest.mouseRelease(layer, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, b)

    # поверх текста: весь снимок
    ed = mk()
    ed.select_tool(TRANSLATE)
    settle()
    Engine.seen = []
    ed.tr_layer.tr_translate_all()
    ok = wait(lambda: ed.tr_layer.tr_cards and ed.tr_layer.tr_cards[-1].state in ("done", "error"), 120)
    check(ok, "«Перевести весь снимок» (поверх текста): готово")
    check(not leaked(Engine.seen), f"весь снимок: в сервис не ушло закрытое {leaked(Engine.seen)}: {Engine.seen}")
    check(any("shipped" in t for t in Engine.seen), f"открытый текст переведён: {Engine.seen}")
    # выделенный кусок: строка карты целиком
    Engine.seen = []
    layer = ed.tr_layer
    n = len(layer.tr_cards)
    layer.clear()
    drag(layer, (20, 30), (900, 175))
    ok = wait(lambda: len(layer.tr_cards) >= 1 and layer.tr_cards[-1].state in ("done", "error"), 120)
    check(ok, "перевод выделенного: готово")
    check(not leaked(Engine.seen), f"выделенное: в сервис не ушло закрытое {leaked(Engine.seen)}: {Engine.seen}")
    done(ed)

    # карточкой: весь снимок, потом повтор на другой язык в окошке
    ed = mk("card")
    ed.select_tool(TRANSLATE)
    settle()
    Engine.seen = []
    del inputs[:]
    ed.tr_layer.tr_translate_all()
    ok = wait(lambda: any(w.tr_cards and w.tr_cards[0].state in ("done", "error") for w in ed.tr_layer.floats), 120)
    check(ok, "«Перевести весь снимок» (карточкой): окошко с переводом")
    check(not leaked(Engine.seen), f"карточкой: в сервис не ушло закрытое {leaked(Engine.seen)}: {Engine.seen}")
    wins = [w for w in ed.tr_layer.floats if w.tr_cards]
    if wins:
        w = wins[0]
        check(solid_share(w.crop, value_rect(0)) > 0.95, "картинка окошка всего снимка закрыта (повтор перевода берёт её)")
        Engine.seen = []
        w._tr_choose_lang("de", w.tr_cards[0])
        wait(lambda: w.tr_cards and w.tr_cards[0].state in ("done", "error") and Engine.seen, 60)
        check(not leaked(Engine.seen), f"повтор на другой язык: закрытое не ушло {leaked(Engine.seen)}: {Engine.seen}")
    done(ed)

# --- 4. находки шага 3 (номера с контрольной суммой, значения у подписей полей) тоже не уходят в перевод ---------------
def egn(body9):
    c = sum(int(a) * b for a, b in zip(body9, (2, 4, 8, 5, 10, 9, 7, 3, 6))) % 11
    return body9 + str(0 if c == 10 else c)


EGN = egn("850807112")   # вымышленный: 07.08.1985
CONTRACT = [(60, f"EGN {EGN}"), (120, "Name: Olivia Sampleworth"), (180, "Address: 21 Sample Street, Sampleton"),
            (240, "Order shipped tomorrow morning")]


def contract_page():
    img = QImage(W, H, QImage.Format.Format_RGB32)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    p.setFont(FONT)
    p.setPen(QColor("#101010"))
    for y, text in CONTRACT:
        p.drawText(X0, y, text)
    p.end()
    return img


ctx = Ctx("overlay")
ctx.config["ocr_langs"] = "eng"
ed = EditorWindow(contract_page(), ctx, QPoint(40, 30))
ed.present()
settle()
ed.hide_personal()
wait(lambda: getattr(ed, "_ocr_job", None) is None and getattr(ed, "_privacy_pass2", None) is None
     and ed.privacy_panel.isVisible(), 90)
from clipshot import privacy  # noqa: E402
s = ed.privacy_session
fs = s.findings if s else []
check(any(f.field == "number_personal" for f in fs) and any(f.field == "name" for f in fs)
      and any(f.field == "address" for f in fs), f"шаг 3: ЕГН, имя и адрес найдены ({[(f.field, privacy.level(f)) for f in fs]})")
ed.privacy_panel.hide()
ed.select_tool(TRANSLATE)
settle()
Engine.seen = []
SECRETS[:] = [EGN, "Olivia", "Sampleworth", "Sample Street"]
ed.tr_layer.tr_translate_all()
ok = wait(lambda: ed.tr_layer.tr_cards and ed.tr_layer.tr_cards[-1].state in ("done", "error"), 120)
check(ok, "шаг 3: «Перевести весь снимок» готово")
check(not leaked(Engine.seen), f"шаг 3: номер, имя и адрес не ушли в перевод {leaked(Engine.seen)}: {Engine.seen}")
check(any("shipped" in t for t in Engine.seen), f"шаг 3: открытый текст переведён: {Engine.seen}")
done(ed)

# --- вставленная картинка и наклейка поверх данных (проверка 1.36.4, Ж1) ------------------------------------------------
from clipshot import hidden_text, stickers  # noqa: E402
from clipshot.shapes import IMAGE, STICKER  # noqa: E402

r = value_rect(0)
patch = QImage(int(r.width()), int(r.height()), QImage.Format.Format_RGB32)
patch.fill(QColor("#2060c0"))
pic = Shape(IMAGE, QColor("#000000"), 3, r.topLeft())
pic.image = patch
pic.points = [QPointF(r.topLeft()), QPointF(r.bottomRight())]
plate_id = next(iter(stickers.PLATES))
r1 = value_rect(1)
plate = Shape(STICKER, stickers.default_color(plate_id, QColor("#d60808")), 3, r1.topLeft())
plate.sticker, plate.text = plate_id, stickers.plate_text(plate_id)
plate.points = [QPointF(r1.x() - 4, r1.y() - 12), QPointF(r1.right() + 4, r1.bottom() + 12)]
ed = mk(shapes=[pic, plate])
ed.canvas.set_words(fake_words(), 1.0)
ed.canvas.select_all_text()
settle()
text = ed.canvas.selected_text()
check(not any(x in text for x in ("4111", "1111", "359", "4567")),
      f"под вставленной картинкой и плашкой текст не копируется: {text!r}")
check("Card" in text and "Phone" in text and "shipped tomorrow morning" in text, f"открытые слова на месте: {text!r}")
crop = hidden_text.masked_crop(ed.canvas, QRect(0, 0, W, H))
check(solid_share(crop, r) > 0.9, "картинка для перевода: вставленная картинка лежит поверх номера")
flat = ed.canvas.render() if hasattr(ed.canvas, "render") else None
if flat is not None:
    probe = QPoint(int(r1.center().x()), int(r1.top() + 2))
    check(crop.pixelColor(probe) == flat.pixelColor(probe), "картинка для перевода: плашка как на сохранённом снимке")
done(ed)

# наклейка у края слова (задевает меньше половины) слово не закрывает; прозрачная картинка тоже
y, label, _v = LINES[2]
lw = FM.horizontalAdvance(label)
emo = Shape(STICKER, QColor("#000000"), 3, QPointF(X0 - 30, y - 30))
emo.sticker = stickers.EMOJI[0]
emo.points = [QPointF(X0 - 30, y - FM.ascent() - 4), QPointF(X0 + lw * 0.25, y + 6)]
clear = QImage(200, 60, QImage.Format.Format_ARGB32)
clear.fill(QColor(0, 0, 0, 0))
ghost = Shape(IMAGE, QColor("#000000"), 3, value_rect(2).topLeft())
ghost.image = clear
ghost.points = [QPointF(value_rect(2).topLeft()), QPointF(value_rect(2).bottomRight())]
ed = mk(shapes=[emo, ghost])
ed.canvas.set_words(fake_words(), 1.0)
ed.canvas.select_all_text()
settle()
text = ed.canvas.selected_text()
check("Order" in text and "shipped tomorrow morning" in text,
      f"наклейка у края слова и прозрачная картинка текст не закрывают: {text!r}")
done(ed)

print("ИТОГ: " + ("все проверки пройдены" if not failures else f"провалов: {len(failures)}") + f" ({checks[0]} проверок)")
sys.exit(1 if failures else 0)
