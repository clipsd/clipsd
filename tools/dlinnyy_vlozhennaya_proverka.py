# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Часть проверки tools/dlinnyy_vlozhennaya_proverka.sh внутри безэкранной сессии GNOME Shell: вся программа целиком,
ввод мышью и клавишами через сам Shell. Запускается только оттуда."""
import json
import os
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PyQt6.QtCore import QRect  # noqa: E402
from PyQt6.QtDBus import QDBusConnection, QDBusMessage  # noqa: E402
from PyQt6.QtGui import QImage  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

qapp = QApplication(sys.argv)
qapp.setQuitOnLastWindowClosed(False)
from clipshot import app as A  # noqa: E402
from clipshot import grab, themes, updater  # noqa: E402

updater.start = lambda app: None       # сети проверка не касается
A.Clipshot._start_rating = lambda self: None
OUT = Path(sys.argv[1]) / "out"
bus = QDBusConnection.sessionBus()
failures = []


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)
    return cond


def wait(cond, seconds=15):
    end = time.monotonic() + seconds
    while not cond() and time.monotonic() < end:
        QTest.qWait(10)
    return cond()


def helper(method, *args):
    msg = QDBusMessage.createMethodCall("org.gnome.Shell", "/local/DlinnyyTest", "local.DlinnyyTest", method)
    msg.setArguments(list(args))
    reply = bus.call(msg)
    return reply.arguments()[0] if reply.arguments() else reply.errorMessage()


def alt_w():
    for code, down in ((56, True), (17, True), (17, False), (56, False)):
        helper("Key", code, down)


def adj():
    try:
        return round(float((OUT / "adj.txt").read_text() or 0))
    except (OSError, ValueError):
        return 0


def shot_now(name):
    """Что сейчас на экране: снимок всей сессии (для глаз)."""
    got = {}
    g = grab.DesktopGrabber()
    g.ready.connect(lambda pm: got.update(pm=pm))
    g.failed.connect(lambda why: got.update(pm=None))
    g.start()
    wait(lambda: "pm" in got)
    if got.get("pm"):
        got["pm"].save(str(OUT / f"{name}.png"))


a = A.Clipshot(qapp)
a.config.update(auto_save=True, auto_save_dir=str(OUT), theme_chosen=True, tour_done=True, tour_selector_done=True,
                novoe_enabled=False)
themes.apply_app(qapp, a.config)
a.start(os.path.join(os.environ["XDG_RUNTIME_DIR"], "clipsd.sock"))   # канал установленной программы: его зовёт дополнение
x, y, w, h = json.loads(helper("Frame", "Страница"))
k = qapp.primaryScreen().devicePixelRatio()
print("окно", (x, y, w, h), "экраны", [(s.geometry().getRect(), s.devicePixelRatio()) for s in qapp.screens()], "фокус:", helper("Focus"))
QTest.qWait(2500)

# страница без движения: эталонные кадры при известной прокрутке снимет сам AreaGrabber ниже
print("--- выделение мышью, Ctrl+D")
rect = (x + 40, y + 100, w - 100, h - 180)
alt_w()
check(wait(lambda: a.selector is not None and a.selector.isVisible()), "Alt+W: окно выделения открыто")
QTest.qWait(400)
helper("Key", 29, True)       # Ctrl+D: рамки ещё нет, программа просит обвести
helper("Key", 32, True)
helper("Key", 32, False)
helper("Key", 29, False)
check(wait(lambda: a.selector is not None and a.selector.long_mode, 5), "Ctrl+D: режим длинного снимка")
helper("Move", float(rect[0]) + 5, float(rect[1]) + 5)    # первое движение виртуальной мыши приходит без высоты
QTest.qWait(50)
helper("Move", float(rect[0]), float(rect[1]))
QTest.qWait(50)
helper("Button", True)
QTest.qWait(50)
for i in range(1, 9):
    helper("Move", rect[0] + rect[2] * i / 8, rect[1] + rect[3] * i / 8)
    QTest.qWait(20)
QTest.qWait(50)
helper("Button", False)
if not check(wait(lambda: a._long is not None and a._long.frame is not None, 8), "отпустили мышь: съёмка началась"):
    print("   выбор:", a.selector, a._long)
    os._exit(1)
shot = a._long
area = QRect(shot.area)
print("область", area.getRect(), "панель", shot.panel.geometry().getRect())
check(wait(lambda: shot.stitcher.height > 0), "первый кадр есть")
focus = helper("Focus")
check(focus == "Страница", f"ввод остался у страницы, а не у панели ClipSD ({focus})")
start = adj()
helper("Move", float(area.center().x()), float(area.center().y()))
QTest.qWait(200)
shot_now("vo-vremya")
frames, grabs = [], []
t0, n0 = time.perf_counter(), shot.stitcher.frames
STEPS = 60
for i in range(STEPS):
    helper("Wheel", True)
    QTest.qWait(110)
    if i % 12 == 11:
        QTest.qWait(400)
        g, got = grab.AreaGrabber(area), {}
        g.ready.connect(lambda im: got.update(im=im))
        g.failed.connect(lambda why: got.update(im=None))
        before = adj()
        wait(lambda: g.grab(), 2)
        wait(lambda: "im" in got, 5)
        if got.get("im") is not None and adj() == before:
            frames.append((before - start, got["im"]))
        grabs.append(g.last_ms)
        g.stop()
QTest.qWait(700)
end = adj()
print(f"прокручено {end - start} точек за {STEPS} щелчков колеса, кадров {shot.stitcher.frames - n0}, "
      f"{(shot.stitcher.frames - n0) / (time.perf_counter() - t0):.1f} в секунду, эталонов {len(frames)}, кадр от дополнения {grabs} мс, состояние {shot.panel._state}")
check(end - start > 1000, "страница прокручивалась под рамкой колесом")
shot_now("konets")
alt_w()
check(wait(lambda: a._long is None and a.editors, 8), "Alt+W заканчивает съёмку, открыт редактор")
ed = a.editors[-1] if a.editors else None
if ed is not None:
    QTest.qWait(1500)
    check(a.selector is None, "новое окно выделения от того же нажатия не открылось")
    image = QImage(ed.autosave_path).convertToFormat(QImage.Format.Format_RGB32)
    want = round((end - start + area.height()) * k)
    check(abs(image.height() - want) <= 2 and image.width() == round(area.width() * k),
          f"размер {image.width()}x{image.height()}, прокручено вместе с окном {want}")
    for off, im in frames:
        im = im.convertToFormat(QImage.Format.Format_RGB32)
        part = image.copy(0, round(off * k), im.width(), im.height())
        part.setDevicePixelRatio(im.devicePixelRatio())
        # окно GTK прокручивается на дробные доли точки, и сглаживание букв в паре рядов бывает другим
        rows = sum(part.copy(0, r, im.width(), 1) != im.copy(0, r, im.width(), 1) for r in range(im.height()))
        if rows > im.height() * 0.03:
            part.save(str(OUT / f"nashe-{off}.png"))
            im.save(str(OUT / f"okno-{off}.png"))
        check(rows <= im.height() * 0.03, f"снимок на {off} точек ниже начала совпал с окном (другое сглаживание в {rows} рядах из {im.height()})")
    ed.grab().save(str(OUT / "redaktor.png"))
    ed.canvas.modified = False
    ed.close()

print("--- отмена кнопкой мыши")
helper("Move", float(x + 300), float(y + 300))
a.start_long_shot(area)
wait(lambda: a._long is not None and a._long.frame is not None, 8)
QTest.qWait(500)
if a._long is not None and a._long.panel is not None:
    button = a._long.panel.cancel_button
    at = button.mapToGlobal(button.rect().center())
    helper("Move", float(at.x()), float(at.y()))
    QTest.qWait(200)
    helper("Button", True)
    QTest.qWait(60)
    helper("Button", False)
check(wait(lambda: a._long is None, 5) and not a.editors, "«Отмена» мышью: съёмка закрыта, редактора нет")
print("ИТОГ:", "всё хорошо" if not failures else f"ошибок {len(failures)}")
sys.stdout.flush()
os._exit(1 if failures else 0)
