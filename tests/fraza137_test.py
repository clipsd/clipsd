# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""1.37: «История снимков» показывает, что именно нашлось; снимок под мышью немного увеличивается, щелчок открывает его
в редакторе (просьбы Сергея 28.12.2026).

1. Слова снимка одной строкой такие же, как при поиске; найденное слово целиком важнее начала другого слова.
2. Под найденным снимком фраза: слова вокруг найденного, пропуски, две строки не шире плитки.
3. Под мышью снимок немного крупнее, соседние видны и доступны; щелчок открывает его один раз, второй щелчок по привычке
   не попадает ни в список, ни в редактор.
4. Крупный просмотр (пробел): стрелки, прокрутка, Esc, пробел, удаление, меню; найденное обведено на своём месте и видно сразу.
5. Снимок пропал или просмотр закрыли, пока он читался; пока читается следующий, прежний за него не выдаётся.
Окно (разделы 3-5) проверяется ещё раз при масштабе экрана 125 и 150 %.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/fraza137_test.py
"""
import tmpclean  # noqa: F401  (временные папки этого теста убираются при его выходе)
import datetime
import json
import os
import random
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
tmp = tempfile.mkdtemp(prefix="clipsd-fraza-")
os.environ["HOME"] = tmp
for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
    os.environ[name] = os.path.join(tmp, name)
os.environ.pop("CLIPSD_LANG", None)
SCALE = os.environ.get("QT_SCALE_FACTOR", "")
with open(os.path.join(tmp, "screen.json"), "w", encoding="utf-8") as f:
    json.dump({"screens": [{"name": "a", "x": 0, "y": 0, "width": 2400, "height": 1600, "logicalDpi": 96, "logicalBaseDpi": 96}]}, f)
os.chdir(os.path.dirname(f.name))
os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=" + os.path.basename(f.name)

from PyQt6.QtCore import QPoint, QPointF, QRectF, QSize, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QCursor, QFont, QFontMetrics, QImage, QPainter  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402

qapp = QApplication(sys.argv[:1])
qapp.setQuitOnLastWindowClosed(False)
from clipshot import app as appmod, i18n, istoriya, istoriya_prosmotr as P, ocr, slova  # noqa: E402
from clipshot.istoriya_ui import ENTRY_ROLE  # noqa: E402

i18n.set_language("ru")
failures = []
Key, Left, Right, No = Qt.Key, Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + (f"[{SCALE}] " if SCALE else "") + msg, flush=True)
    if not cond:
        failures.append(msg)


def wait(cond, ms=8000):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        if cond():
            return True
        QTest.qWait(10)
    return bool(cond())


# --- 1. где стоят слова --------------------------------------------------------------------------------------------------
random.seed(7)
signs = "абвe-\u00ad1 设温 İı\u2010’Ё"
bad = []
for _ in range(20000):
    text = "".join(random.choice(signs) for _ in range(random.randint(1, 16)))
    if slova.lay(text.split())[0] != slova.fold(text):
        bad.append(text)
check(not bad, f"слова по одному складываются в ту же строку, в которой идёт поиск: {bad[:3]}")
words = "Монтаж теплого пола, получить отопле- ние дома 设置 温 控 器 手册 1500Вт".split()


def seen(query, where=words):
    hits, pieces = slova.found(query, where)
    return [where[n] for n in sorted(hits)], [" ".join(where[a:b + 1]) for a, b in pieces]


check(seen("тёплый пол") == (["теплого", "пола,"], ["теплого пола,"]), "найдена фраза; «получить» по «пол» не выделено")
check(seen("получ") == (["получить"], ["получить"]) and seen("отопление")[0] == ["отопле-", "ние"]
      and seen("温控器")[0] == ["温", "控", "器"] and seen("вт")[0] == ["1500Вт"], "начало слова, перенос, иероглифы, единица при числе")
check(seen("зима") == ([], []) and seen("", words) == ([], []) and slova.found("пол", []) == (set(), []), "не нашлось, пустой запрос, пустой снимок")
far = ["пол"] + ["слово"] * 40 + ["кабель"] + ["слово"] * 40
check(seen("кабель пол", far)[1] == ["пол", "кабель"], "слова далеко друг от друга: два куска")
bill = "Варна 5 счёт 7 Варна 5 счёт".split()
check(slova.found("счёт варна", bill)[1] == [(2, 4)], "из одинаковых кусков первым тот, где порядок слов как в запросе")

# --- 2. строка под снимком --------------------------------------------------------------------------------------------------------
many = [f"с{n}" for n in range(30)]
many[10], many[12] = "пол", "|"
got = P.phrase(many, *slova.found("пол", many))
check(got[0] == (None, False) and got[1:5] == [("с7", False), ("с8", False), ("с9", False), ("пол", True)] and got[-1] == (None, False)
      and ("|", False) not in got, "пропуск, три слова до, найденное, слова после, без одиноких чёрточек")
check(P.Find([("设", False), ("温", True), ("控", True), ("A1", False), (None, False)]).text() == "设温控 A1 …", "иероглифы без пробелов между ними")
check(P.phrase(["пол", "тут"], *slova.found("пол", ["пол", "тут"])) == [("пол", True), ("тут", False)], "весь текст виден: без многоточий")
font, bold = QFont(qapp.font()), QFont(qapp.font())
font.setPixelSize(12)
bold.setPixelSize(12)
bold.setBold(True)
fm, bm = QFontMetrics(font), QFontMetrics(bold)
wrong = []
for n in range(3000):
    text = [("ш" * random.choice((1, 4, 9, 40)), random.random() < 0.3) if random.random() < 0.9 else (None, False) for _ in range(random.randint(0, 25))]
    width = random.choice((60, 190, 300))
    rows = P.lines(text, width, fm, bm)
    if len(rows) > 2 or any(x < 0 or x + w > width for row in rows for x, w, _t, _h in row) \
            or any(a[0] + a[1] > b[0] for row in rows for a, b in zip(row, row[1:])):
        wrong.append((width, rows))
check(not wrong, f"не больше двух строк, не шире плитки, слова не налезают: {wrong[:1]}")

# --- 3. окно ------------------------------------------------------------------------------------------------------------------------
shots = Path(tmp) / "shots"
shots.mkdir()
start = datetime.datetime.now().replace(hour=12, minute=0, second=0, microsecond=0) - datetime.timedelta(days=1)
SIZES = {"мелкий": (200, 100), "обычный": (1920, 1080), "высокий": (800, 6000), "широкий": (3000, 400)}
spots = {}
names = []
for n in range(24):
    kind = list(SIZES)[n % 4]
    image = QImage(*SIZES[kind], QImage.Format.Format_RGB32)
    image.fill(QColor("#ffffff"))
    box = QRectF(image.width() * 0.7, image.height() * 0.8, *((120, 60) if kind == "широкий" else (40, 12)))   # здесь «слово»
    p = QPainter(image)
    p.fillRect(box, QColor("#ff0000"))
    p.end()
    path = shots / f"Screenshot_{start + datetime.timedelta(minutes=n):%Y-%m-%d_%H-%M-%S}.png"
    image.save(str(path))
    names.append(str(path))
    spots[str(path)] = box


def read(self, path):
    box = spots[path]
    return "до терморегулятор после", P._istoriya_pack((1, 2, 3, 4), box, (5, 6, 7, 8))


P._istoriya_pack = lambda *boxes: istoriya._pack([v for b in boxes for v in (b if isinstance(b, tuple) else b.getRect())])
istoriya.TextReader._read = read
app = appmod.Clipshot(qapp)
app.config.update(auto_save_dir=str(shots), history_text=True, ocr_enabled=True, theme_chosen=True, tour_done=True, novoe_enabled=False)
opened = []
app.open_from_history = lambda path: opened.append(path) or editor
editor = QWidget()   # вместо редактора: windowHandle() у него ещё нет
win = app.open_history()
look, view, peek = win.look, win.view, win.peek
check(wait(lambda: app.reading.reader is None and len(win.index) == 24), "слова прочитаны")
plain_h = win.delegate.caption()
win.search.setText("терморегуляторы")
win.apply_filter()
check(len(win.shown) == 24 and win.delegate.caption() > plain_h, "при поиске под снимком есть место для найденного")
index = win.model.index(1, 0)
check(index.data(Qt.ItemDataRole.AccessibleTextRole).endswith("до терморегулятор после"), "диктор читает найденное")
app.config["history_text"] = False
win.index = {}
win.search.setText(Path(names[5]).name[11:30])
win.apply_filter()
check([e.path for e in win.shown] == [names[5]] and any(hit for _w, hit in win.finds.of(win.shown[0]).words), "нашлось имя файла: видно и это")
app.config["history_text"] = True
win._text_fresh()
win.search.setText("")
win.apply_filter()
check(win.delegate.caption() == plain_h, "поиска нет: подпись обычная")
handle = win.windowHandle()


def place(row):
    return view.viewport().mapTo(win, view.visualRect(win.model.index(row, 0)).center())


def click(pos, times=1, button=Left, mod=No):
    """Щелчки, как их шлёт система: окну, а не виджету. Кому достанется второй щелчок двойного, решает сам Qt."""
    (QTest.mouseClick if times == 1 else QTest.mouseDClick)(handle, button, mod, pos)
    qapp.processEvents()


def pause():
    QTest.qWait(qapp.doubleClickInterval() + 60)


def ready():
    return wait(lambda: look.canvas.image is not None)


def entry(row):
    return win.model.rows[row][1]


def over(pos):
    """Мышь пришла на место pos окна."""
    QTest.mouseMove(handle, pos + QPoint(2, 0))
    QTest.mouseMove(handle, pos)
    qapp.processEvents()


def peeked(row):
    return wait(lambda: peek.entry is not None and peek.entry == entry(row) and peek.picture is not None, 3000)


def away():
    over(win.search.mapTo(win, win.search.rect().center()))


away()
count = win.status.text()
over(place(3))
check(peek.isHidden(), "мышь только пришла: снимок не прыгает")
check(peeked(3) and not peek.isHidden() and opened == [] and win.selected() != [entry(3)], "постояли: снимок под мышью увеличен, выбор прежний")
tile = view.visualRect(win.model.index(3, 0))
small, room = win.delegate.stage(QRectF(tile)), QRectF(view.viewport().rect())
card = peek.card().translated(QPointF(peek.pos()))
check(1.45 < peek.stage.width() / small.width() < 1.55 and room.contains(card) and card.contains(QRectF(tile)), "крупнее в полтора раза, целиком в списке, свою плитку закрывает")
near = QRectF(view.visualRect(win.model.index(2, 0)))
check(card.intersected(near).width() < near.width() / 2, "от соседнего снимка видно больше половины")
check(entry(3).name[-12:] in win.status.text() and "Ctrl" in win.status.text(), f"внизу имя файла и подсказка {win.status.text()!r}")
edge = view.viewport().mapTo(win, view.visualRect(win.model.index(2, 0)).center()) + QPoint(round(near.width() / 2) - 6, 0)
check(card.contains(QPointF(view.viewport().mapFrom(win, edge))), "(край соседа под увеличенным снимком)")
over(edge)
check(peek.entry == entry(2) and entry(2).name[-12:] in win.status.text(), "и сразу, без паузы: щелчок достанется ему")
check(peeked(2), "мышь на соседнем снимке, хотя он закрыт краем увеличенного: теперь увеличен он")
QTest.mouseClick(handle, Left, No, edge)
qapp.processEvents()
check(opened == [entry(2).path] and win.selected() == [entry(2)] and peek.isHidden(), "щелчок достаётся ему же: открыт один раз, увеличенный снимок убран")
opened.clear()
away()
check(win.status.text() == count, "мышь ушла: внизу снова число снимков")
head = view.viewport().mapTo(win, view.visualRect(win.model.index(0, 0)).center())
over(place(3))
peeked(3)
over(head)
check(peek.isHidden(), "мышь на строке с датой: увеличивать нечего")
over(place(3))
away()
QTest.qWait(400)
check(peek.isHidden() and peek.picture is None, "мышь пролетела мимо: ничего не всплывает")
over(place(3))
peeked(3)
was = view.verticalScrollBar().value()
view.verticalScrollBar().setValue(was + 200)
check(peek.isHidden(), "прокрутили: увеличенный снимок не едет вместе со списком")
check(wait(lambda: peek.entry is not None, 2000) and peek.entry == view.indexAt(win._at).data(ENTRY_ROLE), "остановились: увеличен тот, что оказался под мышью")
view.verticalScrollBar().setValue(was)
QTest.qWait(400)
over(place(3) + QPoint(8, 0))
peeked(3)
rest = win._at
for n in range(12):
    QTest.keyClick(view, Key.Key_Down)
    if view.verticalScrollBar().value() and view.indexAt(rest).data(ENTRY_ROLE) is not None:
        break
moved = view.verticalScrollBar().value() > 0 and view.indexAt(rest).data(ENTRY_ROLE) is not None
QTest.qWait(500)
check(moved and peek.isHidden(), "выбирают клавишами, список прокрутился: увеличенный снимок не мешает")
QTest.keyClick(view, Key.Key_Home)
view.scrollToTop()
QTest.qWait(400)
QTest.mouseMove(handle, place(3) + QPoint(4, 4))
check(peeked(3), "мышь шевельнулась на том же снимке: он снова увеличен")
away()
over(place(3))
peeked(3)
win.apply_filter()
qapp.processEvents()
check(peek.entry == entry(3) and peek.picture is not None, "список обновился сам: увеличенный снимок не мигает")
view.verticalScrollBar().setValue(150)
seen_row = wait(lambda: peek.picture is not None) and win.model.row_of[peek.entry.path]
was, spot = peek.turn, peek.geometry()
win.reload()
QTest.qWait(400)
check(seen_row and peek.entry == entry(seen_row) and peek.turn == was and peek.geometry() == spot and view.verticalScrollBar().value() == 150,
      "и в прокрученном списке тоже")
view.verticalScrollBar().setValue(0)
QTest.qWait(400)
low = view.height()
away()
check(view.height() == low, "строка внизу то одна, то две: список не вздрагивает")
over(place(3))
peeked(3)
win.resize(win.width() - 30, win.height())
qapp.processEvents()
check(peek.isHidden(), "окно тянут за край: увеличенный снимок убран")
win.resize(win.width() + 30, win.height())
away()
over(place(3))
win.search.setText("терморегулятор")
win.apply_filter()
over(place(3))
check(peeked(3) and wait(lambda: len(peek.marks()) == 1), "при поиске на увеличенном снимке обведено найденное")
for kind, n in (("обычный", 21), ("высокий", 22), ("широкий", 23), ("мелкий", 20)):
    row = win.model.row_of[names[n]]
    view.scrollTo(win.model.index(row, 0))
    away()
    over(place(row))
    peeked(row)
    shot, ratio = peek.grab().toImage(), peek.devicePixelRatioF()
    mark = peek.marks()[0]
    middle = shot.pixelColor((mark.center() * ratio).toPoint())
    check(peek.stage.contains(mark) and middle.red() > 200 and middle.blue() < 110 and middle.green() < 150,
          f"{kind}: отметка на своём месте ({middle.name()}, часть снимка {peek.piece.getRect()})")
win.search.setText("")
win.apply_filter()
view.scrollToTop()
qapp.processEvents()
away()
over(place(3))
peeked(3)
win.search.setText("нет такого")
win.apply_filter()
qapp.processEvents()
check(peek.isHidden() and peek.entry is None, "снимок не подошёл под поиск: увеличенный убран")
win.search.setText("")
win.apply_filter()
away()

pause()
click(place(2), 2)
pause()
check(opened == [entry(2).path], f"двойной щелчок по привычке: снимок открыт один раз ({len(opened)})")
opened.clear()
click(place(4), mod=Qt.KeyboardModifier.ControlModifier)
check(opened == [] and win.selected() == [entry(4)], "щелчок с Ctrl выбирает, а не открывает; только что открытый не прибавлен")
QTest.mouseMove(handle, place(4))
QTest.qWait(400)
QTest.mouseMove(handle, place(4) + QPoint(3, 3))
check(peeked(4) and peek.chosen, "мышь шевельнулась на выбранном: он увеличен, рамка выбора видна")
pause()
click(place(2), mod=Qt.KeyboardModifier.ControlModifier)
check(win.selected() == [entry(2), entry(4)], "второй щелчок с Ctrl прибавляет")
pause()
win._select_first()
click(place(1), mod=Qt.KeyboardModifier.ControlModifier)
check(win.selected() == [entry(1)], "Ctrl и щелчок по снимку, который выделила программа: выбран, а не снят")
pause()
click(place(4), mod=Qt.KeyboardModifier.ControlModifier)
check(win.selected() == [entry(1), entry(4)], "и теперь он уже выбор человека")
pause()
click(place(5), 2, mod=Qt.KeyboardModifier.ControlModifier)
check(opened == [] and len(win.selected()) == 3, "и двойной с Ctrl тоже")
pause()
click(place(1), mod=Qt.KeyboardModifier.ShiftModifier)
check(opened == [], "щелчок с Shift тоже")
pause()
click(place(7), button=Right)
check(opened == [] and win.selected() == [entry(7)], "правая кнопка выбирает и не открывает")
if win.menu is not None:
    win.menu.close()
start_at, end_at = place(1), place(1) + QPoint(60, 10)
pause()
dragged = []
win.view.startDrag = lambda _a: dragged.append(1)
QTest.mousePress(handle, Left, No, start_at)
for n in range(1, 7):
    QTest.mouseMove(handle, start_at + (end_at - start_at) * n / 6)
QTest.mouseRelease(handle, Left, No, end_at)
qapp.processEvents()
check(dragged and opened == [] and peek.isHidden(), "снимок потащили в другую программу: он не открывается и не увеличивается")


# второй щелчок попадает уже в окно редактора, которое открылось под мышью
class Paper(QWidget):
    def __init__(self):
        super().__init__()
        self.got = []

    def mousePressEvent(self, event):
        self.got.append("нажали")

    def mouseReleaseEvent(self, event):
        self.got.append("отпустили")


editor = Paper()
editor.resize(600, 400)
editor.show()
sheet, at = editor.windowHandle(), QPoint(300, 200)
pause()
QCursor.setPos(editor.mapToGlobal(at))
click(place(2))
QTest.mouseClick(sheet, Left, No, at + QPoint(2, 1))
check(opened == [entry(2).path] and editor.got == [], f"второй щелчок в редакторе не рисует {editor.got}")
QTest.mouseClick(sheet, Left, No, at + QPoint(80, 0))
check(editor.got == ["нажали", "отпустили"], "а щелчок в другом месте сразу работает")
editor.got.clear()
pause()
QTest.mouseClick(sheet, Left, No, at)
check(editor.got == ["нажали", "отпустили"], "и в том же месте, когда время двойного щелчка прошло")
editor.got.clear()
pause()
click(place(2))
QTest.mousePress(sheet, Left, No, at)
pause()
QTest.mouseRelease(sheet, Left, No, at)
check(editor.got == [], "второй щелчок с долгим нажатием погашен целиком")
pause()
QTest.mouseClick(sheet, Left, No, at)
check(editor.got == ["нажали", "отпустили"] and sheet.findChildren(P.SecondClick) == [], "и ничего после себя не оставил")
editor.close()
opened.clear()
click(place(2))
editor.deleteLater()   # редактор закрыли раньше, чем прошло время двойного щелчка
qapp.sendPostedEvents(None, 0)
pause()
check(opened == [entry(2).path], "редактор сразу закрыли: программа жива")
opened.clear()
editor = QWidget()
win.activateWindow()
view.setFocus()

# --- 4. просмотр -----------------------------------------------------------------------------------------------------------------------
win.search.setText("терморегулятор")
win.apply_filter()
rows = {kind: win.model.row_of[names[20 + n]] for n, kind in enumerate(SIZES)}


def show(row):
    look.close_look()
    view.selectionModel().setCurrentIndex(win.model.index(row, 0), view.selectionModel().SelectionFlag.ClearAndSelect)
    win.look_on()
    return ready()


canvas = look.canvas
for kind, row in rows.items():
    show(row)
    shot = canvas.viewport().grab().toImage()
    mark = canvas.on_screen(canvas.marks[0])
    middle = shot.pixelColor((mark.center() * canvas.devicePixelRatioF()).toPoint())
    at = canvas.origin()
    ratio = canvas.devicePixelRatioF()
    check(abs(at.x() * ratio - round(at.x() * ratio)) < 0.01 and abs(at.y() * ratio - round(at.y() * ratio)) < 0.01,
          f"{kind}: снимок стоит на целом пикселе экрана")
    check(len(canvas.marks) == 1 and canvas.viewport().rect().contains(mark.toRect()) and middle.red() > 200 and middle.blue() < 60
          and middle.green() < 110, f"{kind}: найденное видно сразу и обведено на своём месте ({middle.name()}, во столько раз {canvas.zoom:.2f})")
check(look.label.text().endswith("3000 × 400"), "в полосе сверху время и размер снимка")
zoom_for, P.zoom_for = P.zoom_for, lambda im, room, bar, found: 0.5
show(rows["обычный"])
shot = canvas.viewport().grab().toImage()
mark = canvas.on_screen(canvas.marks[0])
middle = shot.pixelColor((mark.center() * canvas.devicePixelRatioF()).toPoint())
check(canvas.small is not None and middle.red() > 200 and middle.blue() < 60, f"уменьшенный снимок: отметка на своём месте ({middle.name()})")
P.zoom_for = zoom_for
win.search.setText("")
win.apply_filter()
for kind, row in rows.items():
    show(row)
    size = canvas.extent()
    fits = size.width() <= canvas.viewport().width() and size.height() <= canvas.viewport().height()
    check(canvas.marks == [] and (fits if kind != "высокий" else canvas.verticalScrollBar().maximum() > 0 and size.width() > 700),
          f"{kind} без поиска: {'целиком' if fits else 'по ширине с верхнего края'} ({size.width():.0f} × {size.height():.0f})")
check(show(rows["мелкий"]) and canvas.zoom == P.GROW, "мелкий снимок крупнее, но не больше двух раз")
show(rows["высокий"])
QTest.keyClick(view, Key.Key_Down)
QTest.keyClick(view, Key.Key_PageDown)
low = canvas.verticalScrollBar().value()
QTest.keyClick(view, Key.Key_End)
check(0 < low < canvas.verticalScrollBar().value() == canvas.verticalScrollBar().maximum() and look.entry == entry(rows["высокий"]),
      "высокий снимок прокручивается клавишами")
at = canvas.viewport().mapTo(win, canvas.viewport().rect().center())
was = canvas.verticalScrollBar().value()
QTest.mousePress(handle, Left, No, at)
for n in range(1, 9):
    QTest.mouseMove(handle, at + QPoint(0, 15 * n))
QTest.mouseRelease(handle, Left, No, at + QPoint(0, 120))
qapp.processEvents()
check(not look.isHidden() and abs(was - canvas.verticalScrollBar().value() - 120) <= 2, "мышью снимок тянут, просмотр при этом не закрывается")
row = rows["обычный"]
show(row)
QTest.keyClick(view, Key.Key_Right)
qapp.processEvents()
check(look.entry == entry(row + 1) and win.selected() == [entry(row + 1)], "стрелка вправо: следующий, и выбран он же")
QTest.keyClick(view, Key.Key_Left)
QTest.keyClick(view, Key.Key_Left)
qapp.processEvents()
check(wait(lambda: look.entry == entry(row - 1)), "стрелка влево: предыдущий")
last = len(win.model.rows) - 1
for edge_row, near_row, button in ((last, last - 1, look.next), (1, 2, look.prev)):
    show(near_row)
    pause()
    click(button.mapTo(win, button.rect().center()))
    check(look.entry == entry(edge_row) and not button.isEnabled(), "стрелка у края списка: крайний снимок, дальше некуда")
    click(button.mapTo(win, button.rect().center()), 2)
    check(look.entry == entry(edge_row) and opened == [] and not look.isHidden(),
          "щёлкают дальше по выключенной стрелке: редактор не открывается, просмотр не закрывается")
pause()
click(canvas.viewport().mapTo(win, canvas.viewport().rect().center()), 2)
check(opened == [look.entry.path] and not look.isHidden(), f"щелчок по крупному снимку открывает его, один раз ({len(opened)})")
opened.clear()
pause()
click(look.cross.mapTo(win, look.cross.rect().center()), 2)
pause()
check(look.isHidden() and opened == [], "два щелчка по крестику только закрывают: снимок под ним в списке не открылся")
show(last)
QTest.keyClick(view, Key.Key_Right)
qapp.processEvents()
check(look.entry == entry(last) and not look.next.isEnabled() and look.prev.isEnabled(), "последний: дальше листать некуда")
show(row)
gone = entry(row).path
appmod.istoriya_ui = __import__("clipshot.istoriya_ui", fromlist=["x"])
appmod.istoriya_ui.to_trash = lambda path: os.unlink(path) is None
QTest.keyClick(view, Key.Key_Delete)
check(wait(lambda: not look.isHidden() and look.entry is not None and look.entry.path != gone) and gone not in win.model.row_of
      and win.selected() == [look.entry], "Del при просмотре: удалён показанный снимок, показан соседний")
QTest.keyClick(view, Key.Key_Return)
check(opened == [look.entry.path], "Enter открывает показанный снимок")
opened.clear()
QTest.keyClick(view, Key.Key_Space)
hidden = look.isHidden()
QTest.keyClick(view, Key.Key_Space)
check(hidden and not look.isHidden(), "пробел закрывает и открывает просмотр")
win.search.setText("тер")
check(look.isHidden(), "начали искать: видно список")
win.apply_filter()
QTest.keyClick(view, Key.Key_Space)
win._escape()
check(look.isHidden() and win.search.text() == "тер", "Esc сначала закрывает просмотр, поиск остаётся")
win._escape()
check(win.search.text() == "" and win.isVisible(), "второй Esc убирает поиск")
win.apply_filter()
for shown, first in ((False, "Увеличить"), (True, "Назад к списку")):
    show(2) if shown else look.close_look()
    win._menu_at(win.mapToGlobal(QPoint(50, 50)))
    texts = [a.text().split("\t")[0] for a in win.menu.actions()]
    check(texts[1] == first, f"в меню правой кнопки «{first}»")
    win.menu.actions()[1].trigger()
    win.menu.close()
    check(look.isHidden() == shown, "и пункт работает")
show(win.model.row_of[names[17]])
was = canvas.extent()
win.resize(win.minimumSize())
check(wait(lambda: canvas.extent() != was, 2000) and canvas.extent().width() <= canvas.viewport().width(),
      "окно сузили: снимок снова помещается")
win.refresh_theme()
win.apply_filter()
qapp.processEvents()
check(not look.isHidden() and canvas.image is not None, "список обновился сам: просмотр остаётся")
win.resize(1100, 760)
win.search.setText("терморегулятор")
win.apply_filter()
show(win.model.row_of[names[22]])
canvas.verticalScrollBar().setValue(700)
QTest.qWait(200)
wait(lambda: not win._rescan.isActive() and not win._search_timer.isActive())   # папка после удалений перечитана
was, resets = (look.entry.path, canvas.verticalScrollBar().value(), canvas.image.cacheKey()), []
win.model.modelReset.connect(lambda: resets.append(1))
spots[look.entry.path] = QRectF(10, 20, 30, 40)
index = istoriya._index()
index[look.entry.path][4] = read(None, look.entry.path)[1]
win._text_stopped("")
qapp.processEvents()
now = (look.entry.path, canvas.verticalScrollBar().value(), canvas.image.cacheKey())
check(now == was and canvas.marks == [QRectF(10, 20, 30, 40)] and resets == [],
      "прочитаны ещё слова: тот же снимок на том же месте, отметки новые, список не перестроен "
      f"{[a == b for a, b in zip(now, was)]} {now[1]} {was[1]} {canvas.marks} {resets}")
look.close_look()
other = names[13]
index[other][2] = "до другое после"
win._text_fresh()
check(other not in win.model.row_of, "на снимке другое слово: в найденном его нет")
for timer in (win._rescan, win._search_timer):   # новый снимок в папке или набранное в поиске, тоже посреди щелчка
    resets.clear()
    pause()
    QTest.mousePress(handle, Left, No, place(2))
    timer.start()
    QTest.qWait(timer.interval() + 60)
    held = list(resets)
    QTest.mouseRelease(handle, Left, No, place(2))
    qapp.processEvents()
    check(held == [] and opened == [entry(2).path] and wait(lambda: resets != [], 2000), "список обновился, когда отпустили мышь: щелчок не пропал")
    opened.clear()
for step in (win._text_moved, lambda: win._text_stopped("")):
    index[other][2] = "до терморегулятор после"
    resets.clear()
    win._text_seen = 0.0
    pause()
    QTest.mousePress(handle, Left, No, place(2))   # слова прочитаны между нажатием и отпусканием
    step()
    qapp.processEvents()
    held = list(resets)
    QTest.mouseRelease(handle, Left, No, place(2))
    qapp.processEvents()
    check(held == [] and opened == [entry(2).path], "список подождал, пока отпустят мышь: щелчок не пропал")
    check(wait(lambda: other in win.model.row_of, 2000), "и найденное сразу после этого появилось")
    opened.clear()
    index[other][2] = "до другое после"
    win._text_fresh()
index[other][2] = "до терморегулятор после"
win.search.setText("")
win.apply_filter()
qapp.processEvents()
was = view.visualRect(win.model.index(1, 0)).height()
win.search.setText(f"{start.year}")   # набрали, поиск ещё не начался, а чтение продвинулось
win._text_fresh()
qapp.processEvents()
check(len(win.shown) == len(win.entries) and view.visualRect(win.model.index(1, 0)).height() > was, "подошли все снимки: место для найденного под ними есть")
win.search.setText("терморегулятор")
win.apply_filter()
pause()

# --- 5. снимка нет ----------------------------------------------------------------------------------------------------------------------
show(3)
gone = look.entry
os.unlink(gone.path)
win.reload()
qapp.processEvents()
check(look.isHidden() and gone.path not in win.model.row_of, "показанный снимок удалили в проводнике: просмотр закрыт, другой вместо него не подставлен")
lost = entry(2).path
view.selectionModel().setCurrentIndex(win.model.index(2, 0), view.selectionModel().SelectionFlag.ClearAndSelect)
os.unlink(lost)
win.look_on()
check(wait(lambda: look.isHidden() and lost not in win.model.row_of), "снимок удалили в проводнике: просмотр закрыт, список обновлён")
# следующий снимок читается долго
hold, real_run = threading.Event(), P._Job.run
hold.set()
P._Job.run = lambda job: (hold.wait(10), real_run(job))[1]
first, second = win.model.row_of[names[13]], win.model.row_of[names[17]]
show(first)
key = canvas.image.cacheKey()
hold.clear()
view.selectionModel().setCurrentIndex(win.model.index(second, 0), view.selectionModel().SelectionFlag.ClearAndSelect)
check(wait(lambda: look.entry == entry(second)) and canvas.marks == [], "следующий ещё читается: чужих отметок на прежнем нет")
win.apply_filter()
qapp.processEvents()
check(canvas.marks == [], "и после обновления списка тоже")
check(wait(lambda: canvas.image is None, 2000), "читается долго: прежний снимок за новый не выдаётся")
win.resize(win.width() - 40, win.height())
QTest.qWait(150)
hold.set()
check(ready() and canvas.image.cacheKey() != key and look.shown == istoriya.mark(entry(second)) and len(canvas.marks) == 1,
      "окно меняли, пока он читался: показан новый снимок со своими отметками")
hold.clear()
view.selectionModel().setCurrentIndex(win.model.index(first, 0), view.selectionModel().SelectionFlag.ClearAndSelect)
qapp.processEvents()
look._fit.timeout.emit()
hold.set()
check(wait(lambda: look._here() and look.shown == istoriya.mark(entry(first))), "и если прежний ещё не убран с экрана")
key = canvas.image.cacheKey()
hold.clear()
for row in (second, first):   # вперёд и сразу назад, следующий прочитаться не успел
    view.selectionModel().setCurrentIndex(win.model.index(row, 0), view.selectionModel().SelectionFlag.ClearAndSelect)
    qapp.processEvents()
back = len(canvas.marks)
QTest.qWait(250)
check(back == 1 and canvas.image is not None and canvas.image.cacheKey() == key and look._here(), "вперёд и назад: снимок и отметка на месте, ничего не мигает")
hold.set()
for n in range(30):
    show_row = 1 + n % 5
    view.selectionModel().setCurrentIndex(win.model.index(show_row, 0), view.selectionModel().SelectionFlag.ClearAndSelect)
    win.look_on()
    if n % 3:
        qapp.processEvents()
    look.close_look()
QTest.qWait(300)
check(look.isHidden() and look.canvas.image is None, "закрыли, пока снимок читался: он не всплывает")
win.look_on()
win.close()
qapp.processEvents()
QTest.qWait(200)
check(True, "окно закрыто посреди чтения снимка, программа жива")
big = QImage(6000, 9000, QImage.Format.Format_RGB32)
big.fill(QColor("#ffffff"))
room = QSize(1000, 600)
check(P.zoom_for(big, room, 12, False) < 0.2 and P.zoom_for(big, room, 12, True) == 1.0, "огромный снимок: целиком без поиска, при поиске как был на экране")

if not SCALE:
    for scale in ("1.25", "1.5"):
        env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_") and k not in ("HOME", "QT_QPA_PLATFORM")}
        res = subprocess.run([sys.executable, os.path.abspath(__file__)], env=dict(env, QT_SCALE_FACTOR=scale, HOME=tmp),
                             capture_output=True, text=True, timeout=600)
        check(res.returncode == 0, f"масштаб экрана {scale}: " + ("ок" if res.returncode == 0 else "\n".join(
            line for line in (res.stdout + res.stderr).splitlines() if "FAIL" in line or "Error" in line)))

print("ИТОГ:", "ВСЁ ХОРОШО" if not failures else f"ОШИБОК {len(failures)}", flush=True)
for f in failures:
    print("  -", f)
sys.stdout.flush()
app.reading.stop()
istoriya.flush()
tmpclean.cleanup()
os._exit(1 if failures else 0)
