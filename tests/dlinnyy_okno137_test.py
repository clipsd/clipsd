# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later. Распространяется по лицензии GNU GPL v3 или более поздней,
# без каких-либо гарантий; полный текст: файл LICENSE или <https://www.gnu.org/licenses/gpl-3.0.html>.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""«Длинный снимок» (1.37), всё вокруг склейки: плитка и клавиша в окне выделения, рамка и панель, начало и конец съёмки
в программе, отказы, занятость. Кадры даёт подставной источник с тем же договором, что grab.AreaGrabber.
Запуск: python3 tests/dlinnyy_okno137_test.py"""

import tmpclean  # noqa: F401  (временные папки этого теста убираются при его выходе)
import os
import random
import sys
import tempfile
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="clipsd-dlok-")
os.environ["CLIPSD_LANG"] = "ru"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QImage, QKeyEvent, QMouseEvent, QPainter, QPixmap
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

qapp = QApplication.instance() or QApplication(sys.argv[:1])

from clipshot import app as A
from clipshot import dlinnyy_ui as U
from clipshot import grab, i18n, ipc
from clipshot.i18n import tr
from clipshot.selector import RegionSelector

bad = 0


def check(name, ok, info=""):
    global bad
    print(("ok   " if ok else "FAIL ") + name + (f"  [{info}]" if info != "" else ""), flush=True)
    bad += 0 if ok else 1


def until(cond, ms=4000):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        if cond():
            return True
        QTest.qWait(15)
    return bool(cond())


def page(w, h):
    im = QImage(w, h, QImage.Format.Format_RGB32)
    im.fill(QColor("white"))
    p = QPainter(im)
    f = QFont()
    f.setPixelSize(15)
    p.setFont(f)
    words = "лампа стол окно дорога река берег письмо чашка мост поле ветер книга полка утро".split()
    rnd = random.Random(5)
    for y in range(30, h, 24):
        p.drawText(20, y, " ".join(rnd.choice(words) for _ in range(rnd.randrange(3, 9))))
    p.end()
    return im


class Fake(QObject):
    """Источник кадров с договором AreaGrabber: prepared, ready, failed; prepare(), grab(), stop()."""

    prepared = pyqtSignal(str)
    ready = pyqtSignal(QImage)
    failed = pyqtSignal(str)
    refuse = ""        # причина отказа при подготовке
    broken = False     # кадры не приходят
    step = 50
    last = None

    def __init__(self, rect, parent=None):
        super().__init__(parent)
        self.rect, self.y, self.stopped = QRect(rect), 0, False
        self.page = page(rect.width(), 5000)
        self.windows = []
        Fake.last = self

    def prepare(self):
        QTimer.singleShot(0, lambda: self.prepared.emit(Fake.refuse))

    def grab(self):
        if self.stopped:
            return False
        if Fake.broken:
            QTimer.singleShot(1, lambda: self.failed.emit(grab.AREA_ERROR))
            return True
        self.windows.append(sum(w.isVisible() for w in qapp.topLevelWidgets() if isinstance(w, RegionSelector)))
        image = self.page.copy(0, self.y, self.rect.width(), self.rect.height())
        self.y = min(self.y + Fake.step, 5000 - self.rect.height())
        QTimer.singleShot(1, lambda: None if self.stopped else self.ready.emit(image))
        return True

    def stop(self):
        self.stopped = True


grab.AreaGrabber = Fake
supported = [True]
U.supported = lambda: supported[0]
U.STEP_MS = 10
screen = qapp.primaryScreen()
SW, SH = screen.size().width(), screen.size().height()
desk = QPixmap(SW, SH)
desk.fill(QColor("#8090a0"))
A.is_wayland = lambda: False      # снимок стола здесь подставной
A.grab_qt = lambda *args: desk
A.virtual_geometry = lambda: QRect(0, 0, SW, SH)
shots = tempfile.mkdtemp(prefix="clipsd-dlok-shots-")
a = A.Clipshot(qapp)
a.config.update(auto_save=True, auto_save_dir=shots, theme_chosen=True, tour_done=True, tour_selector_done=True,
                novoe_enabled=False, remember_region=True)
a._maybe_novoe = lambda editor: None
a.watch_rating_quiet = lambda: None
cards = []
answer = ["close"]
a._show_ext_card = lambda title, text, icon, secondary=None, primary=None: cards.append((title, text, icon, secondary, primary)) or answer[0]
notes = []
a.notify = lambda text, *rest, **kw: notes.append(text)


def selector(kept=None, ctx=a, full=False):
    s = RegionSelector(desk, QRect(0, 0, SW, SH), True, True, None, full_screen=full)
    s.tr_cfg, s.tr_save, s.lang_ctx = a.config, lambda: None, ctx
    s.resize(SW, SH)
    s.show()
    if kept is not None:
        s.kept = QRect(*kept)
    if ctx is a:
        a.selector = s
        s.finished.connect(a._region_done)
    return s


def key(w, k, mods=Qt.KeyboardModifier.NoModifier, repeat=False):
    w.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, k, mods, "", repeat))


def mouse(w, kind, x, y, button=Qt.MouseButton.LeftButton):
    held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
    e = QMouseEvent(kind, QPointF(x, y), QPointF(x, y), button, held, Qt.KeyboardModifier.NoModifier)
    {QEvent.Type.MouseButtonPress: w.mousePressEvent, QEvent.Type.MouseMove: w.mouseMoveEvent,
     QEvent.Type.MouseButtonRelease: w.mouseReleaseEvent}[kind](e)


def tiles(s):
    return [b[0] for b in s._bar_layout()[0]]


def close(s):
    a.selector = None
    s.blockSignals(True)
    s.close()


KEPT = (40, 40, min(500, SW - 80), min(300, SH - 260))
CTRL = Qt.KeyboardModifier.ControlModifier

print("--- 1. плитка в окне выделения")
s = selector(KEPT)
row = tiles(s)
check("плитка есть и стоит между «Сохранить» и «Другая область»",
      [k for k in row if k in ("save", "long", "manual")] == ["save", "long", "manual"], row)
rects = {b[0]: b[3] for b in s._bar_layout()[0]}
check("мелкий ряд на одной высоте и без наложений", rects["save"].top() == rects["long"].top() == rects["manual"].top()
      and rects["save"].right() < rects["long"].left() and rects["long"].right() < rects["manual"].left())
check("ряды кончаются в одном месте", rects["manual"].right() == rects["copy"].right() and rects["save"].left() == rects["edit"].left())
supported[0] = False
s._bar_forget()
check("рабочий стол не умеет: плитки нет, ряд из двух кнопок", "long" not in tiles(s) and {"save", "manual"} <= set(tiles(s)))
supported[0] = True
s._bar_forget()
s.full_mode = True
check("в режиме «весь экран» плитки нет", not s.long_enabled())
close(s)
s = selector(KEPT, ctx=None)
check("окно выделения без программы (обучение, проверки): плитки нет", "long" not in tiles(s))
close(s)

print("--- 2. съёмка от плитки до редактора")
s = selector(KEPT)
s._do("long")
check("окно выделения закрылось, съёмка началась", a.selector is None and a._long is not None and not s.isVisible())
check("программа занята: окна по таймеру и выход ждут", a.capture_pending() and a.quit_blocker() == "selector")
check("рамка и панель на экране", until(lambda: a._long.frame is not None and a._long.frame.isVisible() and a._long.panel.isVisible()))
shot = a._long
check("рамка пропускает мышь", bool(shot.frame.windowFlags() & Qt.WindowType.WindowTransparentForInput))
area, panel = shot.area, shot.panel.geometry().adjusted(U.SHADOW, U.SHADOW, -U.SHADOW, -U.SHADOW)
check("рамка и панель снаружи снимаемой области", not panel.intersects(area)
      and shot.frame.geometry().adjusted(U.FRAME_WIDTH, U.FRAME_WIDTH, -U.FRAME_WIDTH, -U.FRAME_WIDTH).contains(area))
check("кнопки панели ввод не забирают", all(b.focusPolicy() == Qt.FocusPolicy.NoFocus for b in (shot.panel.done_button, shot.panel.cancel_button)))
check("снимок растёт", until(lambda: shot.stitcher.height > area.height() + 400), shot.stitcher.height)
check("высота написана на панели", i18n.number(shot.stitcher.height).split()[0] in shot.panel.size_label.text(), shot.panel.size_label.text())
check("ни в одном кадре нет окна выделения", not any(Fake.last.windows))
before = len(a.editors)
a.last_trigger = 0
whole = shot.finish
shot.finish = lambda: (whole(), time.sleep(0.7))   # медленный компьютер: снимок собирался дольше полусекунды
a.capture_region()     # то же Alt+W
check("Alt+W заканчивает съёмку, а не начинает новое выделение", a._long is None and a.selector is None and len(a.editors) == before + 1)
a.capture_region()     # второе срабатывание того же нажатия (клавиша и сочетание системы)
QTest.qWait(80)
check("повтор того же нажатия новое выделение не открывает", a.selector is None and not a.capture_pending())
ed = a.editors[-1]
check("в редакторе длинный снимок", ed.canvas.lh() > area.height() + 400 and ed.canvas.lw() == area.width(), (ed.canvas.lw(), ed.canvas.lh()))
check("снимок без шва: совпадает со страницей", ed.canvas.base.toImage().convertToFormat(QImage.Format.Format_RGB32)
      == Fake.last.page.copy(0, 0, area.width(), ed.canvas.lh()) if hasattr(ed.canvas.base, "toImage")
      else ed.canvas.base.convertToFormat(QImage.Format.Format_RGB32) == Fake.last.page.copy(0, 0, area.width(), ed.canvas.lh()))
QTest.qWait(150)
check("открыт по ширине с верха, читаемо", ed.canvas.zoom >= 0.9 and ed.scroll.verticalScrollBar().value() == 0, ed.canvas.zoom)
check("сохранён в папку снимков", bool(ed.autosave_path) and os.path.getsize(ed.autosave_path) > 0)
check("область запомнена", a.config["last_region"] == [area.x(), area.y(), area.width(), area.height()])
check("источник остановлен, окна убраны", Fake.last.stopped and not any(w.isVisible() for w in qapp.topLevelWidgets()
                                                                        if w.objectName() in ("longFrame", "longPanel")))
ed.canvas.modified = False
ed.close()

print("--- 3. обычные картинки в редакторе по-прежнему целиком")
wide = a.open_editor(QImage(SW * 3, SH, QImage.Format.Format_RGB32), QPoint(0, 0))
QTest.qWait(80)
check("два монитора сразу: целиком", wide._zoom_fit_mode and wide.canvas.zoom < 0.5, wide.canvas.zoom)
wide.close()
phone = a.open_editor(QImage(1080, 2340, QImage.Format.Format_RGB32), QPoint(0, 0))
QTest.qWait(80)
check("снимок телефона: целиком", phone._zoom_fit_mode, phone.canvas.zoom)
phone.close()
tall = a.open_editor(QImage(400, 5000, QImage.Format.Format_RGB32), QPoint(0, 0))
QTest.qWait(80)
check("длинная картинка из файла: по ширине", not tall._zoom_fit_mode and tall.canvas.zoom == 1.0, tall.canvas.zoom)
tall.close()

print("--- 4. клавиша, меню значка, команда")
s = selector(KEPT)
key(s, Qt.Key.Key_D, CTRL, repeat=True)
check("удержание Ctrl+D ничего не делает", a._long is None)
close(s)
s = selector(KEPT)
key(s, Qt.Key.Key_D, CTRL)
check("Ctrl+D с рамкой: съёмка сразу", a._long is not None and a._long.area == QRect(*KEPT))
a._long.cancel()
check("«Отмена»: ничего не открыто и не сказано", a._long is None and not cards and not a.capture_pending())
s = selector()
key(s, Qt.Key.Key_D, CTRL)
check("Ctrl+D без рамки: просит обвести", s.long_mode and s.kept is None and a._long is None)
mouse(s, QEvent.Type.MouseButtonPress, 60, 60)
mouse(s, QEvent.Type.MouseMove, 400, 300)
mouse(s, QEvent.Type.MouseButtonRelease, 400, 300)
check("отпустили мышь: съёмка этой области", a._long is not None and a._long.area.topLeft() == QPoint(60, 60), a._long and a._long.area)
a._long.cancel()
check("clipsd --long", ipc.command_from_args(["--long"]) == "long")
a.last_trigger = 0
a.handle_command("long")
check("команда открывает выделение в режиме длинного снимка", until(lambda: a.selector is not None and a.selector.long_mode))
key(a.selector, Qt.Key.Key_Escape)
check("Esc закрывает", a.selector is None and a._long is None)
menu = a._build_tray_menu()
names = [x.text() for x in menu.actions()]
check("пункт в меню у часов", any(tr("dlinnyy.menu") in n for n in names))
supported[0] = False
menu = a._build_tray_menu()
check("не умеет: пункта нет", not any(tr("dlinnyy.menu") in x.text() for x in menu.actions()))
a.last_trigger = 0
a.handle_command("long")
check("не умеет: команда объясняет почему", len(cards) == 1 and cards[0][0] == tr("dlinnyy.wayland_title"), cards)
supported[0] = True

print("--- 5. отказы словами")


def refuse(reason, choice="close"):
    cards.clear()
    answer[0] = choice
    Fake.refuse = reason
    a.start_long_shot(QRect(*KEPT))
    until(lambda: a._long is None)
    Fake.refuse = ""


updated = []
a.update_gnome_extension = lambda: updated.append(1)
refuse(grab.AREA_OLD_EXT)
check("старое дополнение: карточка с кнопкой обновления", cards and cards[0][0] == tr("dlinnyy.need_title")
      and cards[0][4] == tr("dlinnyy.need_button") and not updated, cards)
refuse(grab.AREA_NO_EXT, "primary")
check("кнопка обновляет дополнение", updated == [1])
a.config["gnome_ext_relogin"] = True
refuse(grab.AREA_OLD_EXT)
check("дополнение уже обновлено: просит выйти и войти, а не обновлять снова", cards[0][0] == tr("app.ext_updated_title") and updated == [1], cards)
a.config.pop("gnome_ext_relogin")
refuse(grab.AREA_WAYLAND)
check("другой рабочий стол Wayland", cards[0][0] == tr("dlinnyy.wayland_title"))
Fake.broken = True
cards.clear()
a.start_long_shot(QRect(*KEPT))
check("кадры не приходят: ошибка словами, без зависания", until(lambda: a._long is None and cards) and cards[0][0] == tr("dlinnyy.error_title"), cards)
Fake.broken = False
cards.clear()
a.start_long_shot(QRect(10, 10, 40, 300))
check("узкая область: просьба выделить больше", until(lambda: a._long is None and cards) and cards[0][0] == tr("dlinnyy.small_title"), cards)

print("--- 6. поверх открытого редактора, выход из программы")
ed = a.open_editor(page(400, 300), QPoint(0, 0))
QTest.qWait(60)
ed.hide()
a.insert_target = ed
s = selector(KEPT)
s._do("long")
check("редактор ждёт спрятанным", a.insert_target is None and not ed.isVisible() and a._long is not None)
until(lambda: a._long.stitcher.height > 500)
n = len(a.editors)
a._long.finish()
check("длинный снимок открыт своим редактором, прежний снова на экране", ed.isVisible() and len(a.editors) == n + 1
      and not ed.canvas.modified and a.editors[-1].canvas.lh() > 500, a.editors[-1].canvas.lh())
a.editors[-1].canvas.modified = False
a.editors[-1].close()
ed.hide()
a.start_long_shot(QRect(*KEPT), ed)
a._long.cancel()
check("отмена возвращает редактор", ed.isVisible())
ed.canvas.modified = False
ed.close()
a.start_long_shot(QRect(*KEPT))
shot = a._long
until(lambda: shot.frame is not None)
a._long_drop()
QTest.qWait(60)
check("выход из программы: рамка и панель убраны, редактора нет", shot.closed and a._long is None and len(a.editors) == 0)

a.start_long_shot(QRect(*KEPT))
a.last_trigger = 0
a.capture_region()
QTest.qWait(a.LONG_DELAY_MS + 80)
check("Alt+W раньше первого кадра: съёмка просто отменена", a._long is None and a.selector is None and not a.editors
      and not any(w.isVisible() for w in qapp.topLevelWidgets() if w.objectName() in ("longFrame", "longPanel")))

a.start_long_shot(QRect(*KEPT))
shot = a._long
until(lambda: shot.frame is not None and shot.frame.isVisible())
hole = shot.frame.mask()
inside = QRect(shot.area.topLeft() - shot.frame.geometry().topLeft(), shot.area.size())
check("рамка вырезана изнутри: без композитора чёрный прямоугольник в снимок не попадёт",
      not hole.isEmpty() and not hole.intersects(inside) and hole.contains(QPoint(1, 1)), hole.boundingRect())
shot.cancel()

for name in ("frame", "panel"):       # «Выход» в меню значка закрывает все окна подряд
    ed = a.open_editor(page(400, 300), QPoint(0, 0))
    QTest.qWait(40)
    ed.hide()
    a.start_long_shot(QRect(*KEPT), ed)
    shot = a._long
    until(lambda: shot.frame is not None and shot.frame.isVisible())
    getattr(shot, name).close()
    QTest.qWait(40)
    check(f"закрыли снаружи ({name}): съёмка отменена, спрятанный редактор вернулся", a._long is None and shot.closed
          and shot.frame is None and shot.panel is None and Fake.last.stopped and ed.isVisible())
    ed.canvas.modified = False
    ed.close()
a.start_long_shot(QRect(*KEPT))
shot = a._long
until(lambda: shot.frame is not None and shot.frame.isVisible())
sip.delete(shot.frame)
sip.delete(shot.panel)
try:
    a._long_drop()
    fine = True
except RuntimeError as exc:
    fine = str(exc)
check("окна уже удалены Qt: выход без ошибки", fine is True and a._long is None and shot.closed, fine)

a.start_long_shot(QRect(*KEPT))
shot = a._long
until(lambda: shot.stitcher.height > 500)


def broken_add(_image):
    raise ValueError("проба")


shot.stitcher.add = broken_add
n = len(a.editors)
check("склейка споткнулась: снятое открыто в редакторе, а не потеряно", until(lambda: a._long is None) and len(a.editors) == n + 1
      and a.editors[-1].canvas.lh() > 500)
a.editors[-1].canvas.modified = False
a.editors[-1].close()

forgotten, U.FORGOTTEN_S = U.FORGOTTEN_S, 0.4
a.start_long_shot(QRect(*KEPT))
shot = a._long
Fake.step = 0          # страница стоит
n = len(a.editors)
check("забытая съёмка заканчивается сама, снимок в редакторе", until(lambda: a._long is None) and len(a.editors) == n + 1)
a.editors[-1].canvas.modified = False
a.editors[-1].close()
Fake.step = 50
U.FORGOTTEN_S = forgotten
check("и не раньше чем через несколько минут", forgotten >= 300, forgotten)

ed = a.open_editor(page(400, 300), QPoint(0, 0))
QTest.qWait(40)
ed.hide()
a.start_long_shot(QRect(*KEPT), ed)
shot = a._long
until(lambda: shot.stitcher.height > 500)
steps = a.release_for_restart()
check("обновление посреди съёмки: снятое сохранено, прежний редактор на экране", a._long is None and shot.closed and ed.isVisible()
      and a.editors[-1] is not ed and a.editors[-1].canvas.lh() > 500 and os.path.getsize(a.editors[-1].autosave_path) > 0, steps)
for e in list(a.editors):
    e.canvas.modified = False
    e.close()
QTest.qWait(40)

print("--- 7. слишком быстро, предел, место панели")
a.start_long_shot(QRect(*KEPT))
shot = a._long
until(lambda: shot.stitcher.height > 500)
Fake.last.y = min(Fake.last.y + 2000, 5000 - KEPT[3])
Fake.step = 0
check("проскочили: рамка и панель предупреждают", until(lambda: shot.frame.lost and shot.panel.text.text() == tr("dlinnyy.lost")))
Fake.last.y = shot.stitcher.height - KEPT[3]
check("вернулись назад: съёмка продолжается", until(lambda: not shot.frame.lost))
shot.cancel()
from clipshot import dlinnyy  # noqa: E402
a.start_long_shot(QRect(*KEPT))
shot = a._long
shot.stitcher = dlinnyy.Stitcher(max_height=KEPT[3] + 400)
Fake.step = 50
check("дорос до предела: сказано, снятое на месте", until(lambda: shot.panel is not None and shot.panel.text.text() == tr("dlinnyy.limit")) and not shot.closed)
forgotten, U.FORGOTTEN_S = U.FORGOTTEN_S, 0.4
shot._timer.stop()
shot._shot(Fake.last.page.copy(0, 0, KEPT[2], KEPT[3]))      # следующий кадр у предела ставит срок
n = len(a.editors)
check("у предела про съёмку забыли: заканчивается сама, снимок в редакторе", until(lambda: a._long is None) and len(a.editors) == n + 1)
U.FORGOTTEN_S = forgotten
a.editors[-1].canvas.modified = False
a.editors[-1].close()

a.start_long_shot(QRect(*KEPT))
shot = a._long
until(lambda: shot.panel is not None and shot.stitcher.frames > 0)
shot._timer.stop()
Fake.step = 0
shot.stitcher._again = True       # склейка началась не с того места, где начал человек
shot._shot(Fake.last.page.copy(0, Fake.last.y, KEPT[2], KEPT[3]))
check("начало не попало: панель просит прокрутить вверх, рамка спокойна", shot.panel.text.text() == tr("dlinnyy.start_missed")
      and not shot.frame.lost)
Fake.step = 50
cards.clear()
n = len(a.editors)
shot.stitcher.result = QImage
shot.finish()
check("снимок не поместился в память: сказано, а не молча отменено", a._long is None and len(a.editors) == n
      and [c[0] for c in cards] == [tr("dlinnyy.memory_title")], cards)
avail = QRect(0, 27, 1280, 693)
size = QSize(460, 160)
for name, rect, want in (("под областью", QRect(300, 100, 500, 300), "below"), ("над областью", QRect(300, 300, 500, 400), "above"),
                         ("справа", QRect(20, 40, 700, 660), "right"), ("слева", QRect(560, 40, 700, 660), "left"),
                         ("весь экран: область короче", QRect(0, 27, 1280, 693), "cut")):
    got, at = U.place(rect, size, avail)
    card = QRect(at, size).adjusted(U.SHADOW, U.SHADOW, -U.SHADOW, -U.SHADOW)
    side = ("cut" if got != rect else "below" if card.top() > rect.bottom() else "above" if card.bottom() < rect.top()
            else "right" if card.left() > rect.right() else "left")
    check("панель " + name, side == want and not card.intersects(got) and avail.contains(QRect(at, size)), (side, at, got))
check("очень низкий экран: места нет", U.place(QRect(0, 0, 800, 300), size, QRect(0, 0, 800, 300))[1] is None)

print("ВСЁ ХОРОШО" if not bad else f"ИТОГ: ошибок {bad}")
sys.stdout.flush()
tmpclean.cleanup()
os._exit(1 if bad else 0)
