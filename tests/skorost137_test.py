# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Быстрый снимок (1.37).

Часть 1, без Shell: PNG для файла и буфера сжимается один раз и чужая картинка из кэша не отдаётся; сообщения видны в
журнале сразу; удержанная Alt+W не открывает список окон; предложение обновить дополнение (версии 2 и 3, прежнее имя
clipsd@yugrost и нынешнее); AreaGrabber на X11 с разными масштабами мониторов; пересчёт области в точки стола Shell.
Часть 2, настоящий QtDBus против поддельного Shell (tests/skorost_fake_shell.py) на своей частной шине: дополнения
версий 2, 3, 4; недописанный кусок; отказ; выделенная область вне очереди; Esc; файлы убраны; AreaGrabber.
Часть 3, функция sendCommand дополнения в gjs: сокет слушают, сокета нет, сокет мёртвый.

Шина человека не используется. Нет dbus-run-session, PyGObject или gjs: эта часть пропускается (SKIP).
Запуск: QT_QPA_PLATFORM=offscreen python3 tests/skorost137_test.py
"""
import tmpclean  # noqa: F401  (временные папки этого теста убираются при его выходе)
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
SYS_PY = "/usr/bin/python3"
INNER = os.environ.get("SKOROST_INNER") == "1"
EXT_SRC = ROOT / "packaging/gnome-extension/clipsd@clipsd.github.io"
WORK = os.environ.get("SKOROST_WORK") or tempfile.mkdtemp(prefix="sk-")

if INNER:   # монитор 100 % слева и монитор повыше справа: места мимо мониторов внизу слева
    SCREENS = [(0, 0, 400, 300), (400, 0, 400, 450)]
    _cfg = os.path.join(WORK, "screens.json")
    with open(_cfg, "w", encoding="utf-8") as _f:
        json.dump({"screens": [{"name": f"m{i}", "x": x, "y": y, "width": w, "height": h, "logicalDpi": 96,
                                "logicalBaseDpi": 96} for i, (x, y, w, h) in enumerate(SCREENS)]}, _f)
    os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=" + _cfg
else:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    for _name in ("WAYLAND_DISPLAY", "XDG_SESSION_TYPE", "DBUS_SESSION_BUS_ADDRESS"):
        os.environ.pop(_name, None)   # часть 1: как на X11 и без шины человека
os.environ.setdefault("CLIPSD_LANG", "ru")

from PyQt6.QtCore import QEvent, QRect, QSize, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QKeyEvent, QPainter, QPixmap  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)
from clipshot import app as appmod, forma, gnome_ext, grab, hidpi, ipc, selector, windows  # noqa: E402
from clipshot.i18n import tr  # noqa: E402
from clipshot.selector import RegionSelector  # noqa: E402

failures, checks = [], [0]


def check(cond, msg):
    checks[0] += 1
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def wait(cond, seconds=5):
    end = time.monotonic() + seconds
    while not cond() and time.monotonic() < end:
        app.processEvents()
        QTest.qWait(5)
    return cond()


def picture(w, h, ratio=1.0, seed=1):
    """Картинка, где каждая клетка своего цвета: сдвиг или перестановка кусков сразу видны."""
    img = QImage(w, h, QImage.Format.Format_RGB32)
    p = QPainter(img)
    for y in range(0, h, 7):
        for x in range(0, w, 9):
            p.fillRect(x, y, 9, 7, QColor((x * 5 + seed * 40) % 256, (y * 3 + seed) % 256, (x + y * 2) % 256))
    p.end()
    img.setDevicePixelRatio(ratio)
    return img


def same(a, b):
    return a.size() == b.size() and a.convertToFormat(QImage.Format.Format_RGB32) == b.convertToFormat(QImage.Format.Format_RGB32)


# =========================================================================== часть 1

def test_png_once():
    made, real = [], hidpi.png_bytes

    def counting(image):
        made.append(image.cacheKey())
        return real(image)
    hidpi.png_bytes = counting
    try:
        cfg = {"clip_html": False}
        path = os.path.join(WORK, "a.png")

        def png_of(mime):
            return bytes(mime.data(hidpi.WINDOWS_PNG if sys.platform == "win32" else "image/png"))
        a, b = picture(300, 200, seed=1), picture(300, 200, seed=2)
        hidpi.save_image(a, path, cfg)
        mime = hidpi.clipboard_mime(a, cfg)
        check(len(made) == 1 and png_of(mime) == Path(path).read_bytes(), "файл и буфер: PNG сжат один раз, байты те же")
        check(hidpi._last_png is None, "после использования байты PNG не держатся")
        made.clear()
        hidpi.clipboard_mime(a, cfg)
        hidpi.save_image(a, path, cfg)
        check(len(made) == 1, "порядок редактора (сначала буфер, потом файл): тоже один раз")
        made.clear()
        hidpi.save_image(a, path, cfg)
        mime = hidpi.clipboard_mime(b, cfg)
        check(len(made) == 2 and same(QImage.fromData(png_of(mime)), b), "другая картинка того же размера: своя, не из кэша")
        made.clear()
        hidpi.save_image(a, path, cfg)
        p = QPainter(a)
        p.fillRect(10, 10, 50, 50, QColor("red"))
        p.end()
        mime = hidpi.clipboard_mime(a, cfg)
        check(len(made) == 2 and QImage.fromData(png_of(mime)).pixelColor(20, 20) == QColor("red"),
              "картинку изменили после сохранения: в буфере правка есть")
        made.clear()
        big = picture(300, 200, ratio=2.0)
        hidpi.save_image(big, path, dict(cfg, snapshot_size="screen"))
        mime = hidpi.clipboard_mime(big, dict(cfg, snapshot_size="full"))
        check(len(made) == 2 and QImage.fromData(png_of(mime)).size() == QSize(300, 200)
              and QImage(path).size() == QSize(150, 100), "другая настройка размера: своя картинка")
        made.clear()
        big.setDevicePixelRatio(1.5)
        mime = hidpi.clipboard_mime(big, cfg)
        check(hidpi.read_phys(png_of(mime))[0] == hidpi.dots_per_meter(1.5), "другой масштаб: своя плотность в PNG")
        made.clear()
        jpg = os.path.join(WORK, "a.jpg")
        hidpi.save_image(b, jpg, cfg)
        mime = hidpi.clipboard_mime(b, cfg)
        check(QImage(jpg).size() == b.size() and Path(jpg).read_bytes()[:2] == b"\xff\xd8" and same(QImage.fromData(png_of(mime)), b),
              "JPG в файле, PNG в буфере: каждый свой")
        shaped = forma.apply(picture(200, 120), forma.Form(forma.OVAL))
        made.clear()
        hidpi.save_image(shaped, path, cfg)
        mime = hidpi.clipboard_mime(shaped, cfg)
        check(len(made) == 1 and QImage(path).pixelColor(0, 0).alpha() == 0
              and QImage.fromData(png_of(mime)).pixelColor(0, 0).alpha() == 0, "форма с прозрачностью: один PNG, углы прозрачные")
        hidpi.PNG_KEEP_MS, keep = 50, hidpi.PNG_KEEP_MS
        hidpi.save_image(a, path, cfg)
        kept = hidpi._last_png is not None
        QTest.qWait(200)
        hidpi.PNG_KEEP_MS = keep
        check(kept and hidpi._last_png is None, "никто не попросил второй раз: байты забыты по времени")
        hidpi.png_bytes = lambda image: b""
        check(hidpi.save_image(a, path, cfg) is False and hidpi._last_png is None, "сжатие не удалось: пустое не запоминается")
    finally:
        hidpi.png_bytes = real


def test_region_done_once():
    """Настоящее «Копировать» из окна выделения: одна картинка на файл и буфер, с формой тоже."""
    c = SimpleNamespace(config=dict(appmod.DEFAULTS), selector=None, insert_target=None, editors=[], images=[],
                        _note_activity=lambda: None, save_config=lambda: None, watch_rating_quiet=lambda: None,
                        notify=lambda text: None)
    c.autosave = lambda image, *a: c.images.append(image) or "/x.png"
    c.copy_image = lambda image, *a: c.images.append(image)
    for form in (None, forma.Form(forma.OVAL)):
        c.images.clear()
        c.selector = SimpleNamespace(action="copy", full_mode=False, form=form)
        appmod.Clipshot._region_done(c, QPixmap.fromImage(picture(120, 80)), QRect(0, 0, 120, 80))
        check(len(c.images) == 2 and c.images[0].cacheKey() == c.images[1].cacheKey(),
              f"«Копировать» {'с формой' if form else 'без формы'}: автосохранение и буфер получают одну картинку")


def test_log_at_once():
    code = ("import sys, time; sys.argv = ['clipsd']; from clipshot import app\n"
            "def stop(*a, **k):\n    print('строка журнала'); time.sleep(60)\n"
            "app.argparse.ArgumentParser = stop; app.main()")
    proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            env=dict(os.environ, PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8"))
    try:
        import threading
        got = []
        reader = threading.Thread(target=lambda: got.append(proc.stdout.readline()), daemon=True)
        reader.start()
        reader.join(30)
        check(got and got[0].decode().strip() == "строка журнала" and proc.poll() is None,
              "вывод не в терминал: строка видна сразу, пока программа работает")
    finally:
        proc.kill()
        proc.wait()
    from clipshot import errorlog
    out, err = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = None   # сборка Windows без консоли
    try:
        errorlog.print_by_lines()
        fine = True
    except Exception:   # noqa: BLE001
        fine = False
    finally:
        sys.stdout, sys.stderr = out, err
    check(fine, "вывода нет совсем: запуск не ломается")


class Key(QKeyEvent):
    at = 0

    def timestamp(self):
        return self.at


def key(sel, kind, code, repeat=False, at=0):
    ev = Key(kind, Qt.Key.Key_W, Qt.KeyboardModifier.NoModifier, code, 0, 0, "w", repeat)
    ev.at = at
    (sel.keyPressEvent if kind == QEvent.Type.KeyPress else sel.keyReleaseEvent)(ev)


def make_selector():
    sel = RegionSelector(QPixmap.fromImage(picture(800, 600)), QRect(0, 0, 800, 600))
    sel.windows_state = "ready"
    return sel


def test_held_hotkey():
    press, release = QEvent.Type.KeyPress, QEvent.Type.KeyRelease
    sel, opened = make_selector(), []
    sel.open_window_list = lambda keyboard=False: opened.append(1)
    # как во вложенной сессии GNOME 28.12.2026: повторы удержанной W, часть приходит без отметки «повтор»
    t = 1000
    for i in range(12):
        key(sel, release, 25, repeat=i % 3 != 0, at=t)
        key(sel, press, 25, repeat=i % 3 != 0, at=t + 10)
        t += 40
    key(sel, release, 25, at=t)
    check(not opened, "Alt+W ещё удержана, Alt отпущена: повторы W список окон не открывают")
    key(sel, press, 25, at=t + 600)
    key(sel, release, 25, at=t + 650)
    check(len(opened) == 1, "отпустил и нажал W: список окон открывается")
    key(sel, press, 25, at=t + 700)
    check(len(opened) == 2, "своя W, нажатая ещё раз сразу: тоже команда")
    sel.close()
    sel = make_selector()
    sel.open_window_list = lambda keyboard=False: opened.append(1)
    opened.clear()
    key(sel, press, 25, at=5000)
    check(opened == [1], "обычное первое нажатие W работает")
    sel.close()


def menu_of(state=windows.EXT_OK, version=0, relogin=False, disk=None):
    base = Path(tempfile.mkdtemp(prefix="sk-ext-", dir=WORK))
    if disk is not None:
        folder = base / "gnome-shell/extensions" / gnome_ext.EXT_UUID
        folder.mkdir(parents=True)
        (folder / "metadata.json").write_text(json.dumps({"version": disk}), encoding="utf-8")
    old = os.environ.get("XDG_DATA_HOME")
    os.environ["XDG_DATA_HOME"] = str(base)
    sel = make_selector()
    try:
        sel.window_ext_relogin = relogin
        win = windows.WinInfo("a", "Документ", "Редактор", rect=QRect(10, 10, 300, 200), source="gnome-ext")
        sel.set_windows(windows.WindowList([win], "gnome-ext", True, state, ext_version=version))
        menu = sel._window_menu()
        rows = [(a.text(), a.objectName()) for a in menu.actions() if not a.isSeparator()]
        menu.deleteLater()
        return rows
    finally:
        sel.close()
        if old is None:
            os.environ.pop("XDG_DATA_HOME")
        else:
            os.environ["XDG_DATA_HOME"] = old


def test_offer_update():
    update = (tr("selector.win_do_update"), "clipsdUpdateExtension")
    rows = menu_of(version=3, disk=3)
    check(rows[-2:] == [(tr("selector.win_fast_update"), ""), update] and rows[0][0].startswith("Документ"),
          "работает дополнение версии 3: под списком окон «Обновить»")
    rows = menu_of(version=3)   # включено прежнее clipsd@yugrost: папки нынешнего имени нет
    check(rows[-1] == update, "версия 3 под прежним именем: тоже «Обновить»")
    rows = menu_of(version=3, disk=4)
    check(rows[-1] == (tr("selector.win_fast_relogin"), "") and update not in rows,
          "файлы уже версии 4, Shell работает со старыми: только «выйдите из системы и войдите снова»")
    rows = menu_of(version=3, relogin=True)
    check(rows[-1][0] == tr("selector.win_fast_relogin"), "обновлено кнопкой: то же пояснение")
    check(len(menu_of(version=4)) == 1 and len(menu_of(version=0)) == 1, "версия 4 или неизвестна: лишних строк нет")
    rows = menu_of(state=windows.EXT_OLD)
    check(rows[:2] == [(tr("selector.win_need_update"), ""), update], "версия 2 (нет списка окон): «Обновить» сверху, как раньше")
    # напоминание о входе не снимается, пока отвечает прежняя версия
    for version, left in ((3, True), (4, False)):
        made = []

        class Lister(windows.WindowLister):
            def start(self):
                made.append(self)
        c = SimpleNamespace(config={"gnome_ext_relogin": True}, save_config=lambda: None, _ext_relogin_pending=lambda: True)
        real, windows.WindowLister = windows.WindowLister, lambda parent=None: Lister()
        supported, windows.supported = windows.supported, lambda: True
        try:
            sel = make_selector()
            c.selector = sel
            appmod.Clipshot._attach_windows(c, sel)
            made[0].ready.emit(windows.WindowList([], "gnome-ext", True, windows.EXT_OK, ext_version=version))
            sel.close()
        finally:
            windows.WindowLister, windows.supported = real, supported
        check(("gnome_ext_relogin" in c.config) is left, f"ответила версия {version}: напоминание {'остаётся' if left else 'снято'}")


def test_replace_old_extension():
    """Настоящие файлы дополнения версии 4 поверх версий 2 и 3 под обоими именами."""
    bundled = json.loads((EXT_SRC / "metadata.json").read_text(encoding="utf-8"))
    script = (EXT_SRC / "extension.js").read_text(encoding="utf-8")
    check(bundled["version"] == windows.EXT_FAST == 4 and "const VERSION = 4;" in script
          and bundled["shell-version"] == ["45", "46", "47", "48", "49", "50"],
          "версия 4 одинакова в metadata.json, extension.js и программе; GNOME 45-50")
    old_name = "clipsd@yugrost"
    for uuid in (old_name, gnome_ext.EXT_UUID):
        for version in (2, 3):
            for marked in (False, True):
                base = Path(tempfile.mkdtemp(prefix="sk-rep-", dir=WORK))
                folder = base / uuid
                folder.mkdir()
                (folder / "metadata.json").write_text(json.dumps({"uuid": uuid, "version": version,
                                                                  "settings-schema": gnome_ext.EXT_SCHEMA}), encoding="utf-8")
                if marked:
                    (folder / gnome_ext.PKG_MARK).write_text("installed by ClipSD\n", encoding="utf-8")
                enabled = [[uuid]]

                def run(cmd, **_kw):
                    text = "GNOME Shell 50.1" if cmd[0] == "gnome-shell" else ""
                    if cmd[:2] == ["gsettings", "get"]:
                        text = str(enabled[0]) if cmd[3] == "enabled-extensions" else "false"
                    if cmd[:2] == ["gsettings", "set"]:
                        enabled[0] = json.loads(cmd[4].replace("'", '"'))
                    return SimpleNamespace(returncode=0, stdout=text, stderr="")
                res, asked = gnome_ext.update(base=base, run=run, version="1.37")[0], False
                if res == gnome_ext.FOREIGN:
                    asked = True
                    before = gnome_ext.version_on_disk(base), list(enabled[0])
                    res = gnome_ext.update(base=base, run=run, version="1.37", replace=True, fallback=lambda: None)[0]
                    check(before == ((version if uuid == gnome_ext.EXT_UUID else 0), [uuid]),
                          f"{uuid} версии {version} поставлено вручную: до «Заменить» ничего не тронуто")
                check(asked is not marked and res == (gnome_ext.UPDATED if marked else gnome_ext.REPLACED)
                      and gnome_ext.version_on_disk(base) == 4 and enabled[0] == [gnome_ext.EXT_UUID]
                      and (base / gnome_ext.EXT_UUID / gnome_ext.PKG_MARK).is_file(),
                      f"{uuid} версии {version}, {'из пакета' if marked else 'вручную'}: "
                      f"{'обновлено' if marked else 'после «Заменить» заменено'} на версию 4 и включено")
    cards = []
    c = SimpleNamespace(config={}, save_config=lambda: None,
                        _show_ext_card=lambda title, text, *a, **k: cards.append(text) or "close")
    for state in (gnome_ext.UPDATED, gnome_ext.REPLACED, gnome_ext.INSTALLED):
        appmod.Clipshot._report_ext_state(c, state, "")
    check(len(cards) == 3 and all("ыйдите из системы и войдите снова" in t for t in cards) and c.config.get("gnome_ext_relogin"),
          "после обновления, замены и установки программа говорит выйти из системы и войти снова")


def test_same_protocol():
    script = (EXT_SRC / "extension.js").read_text(encoding="utf-8")
    check(f"const SOCKET = '{ipc.SOCKET_NAME}';" in script, "имя сокета в дополнении то же, что в ipc.py")
    for flag in ("--region", "--full"):
        check(f"'{ipc.command_from_args([flag])}', '{flag}'" in script, f"команда для {flag} та же, что шлёт программа")


class Screen:
    """Экран Qt для проверки чистого пересчёта: геометрия и свой снимок."""

    def __init__(self, x, y, w, h, ratio=1.0, desk=None):
        self.geo, self.ratio, self.desk = QRect(x, y, w, h), ratio, desk

    def geometry(self):
        return QRect(self.geo)

    def devicePixelRatio(self):
        return self.ratio

    def grabWindow(self, _wid, x, y, w, h):
        k = self.ratio
        pm = QPixmap.fromImage(self.desk.copy(round(x * k), round(y * k), round(w * k), round(h * k)))
        pm.setDevicePixelRatio(k)
        return pm


def test_area_x11():
    left, right = picture(1000, 600, seed=3), picture(1800, 1350, seed=4)
    screens = [Screen(0, 0, 1000, 600, 1.0, left), Screen(1000, 0, 1200, 900, 1.5, right)]
    real = grab.QGuiApplication
    grab.QGuiApplication = SimpleNamespace(screens=lambda: screens)
    try:
        im = grab.grab_area_qt(QRect(1100, 100, 200, 100))
        check(im.devicePixelRatio() == 1.5 and same(im, right.copy(150, 150, 300, 150)), "монитор 150 %: родные пиксели и масштаб")
        im = grab.grab_area_qt(QRect(100, 50, 200, 100))
        check(im.devicePixelRatio() == 1.0 and same(im, left.copy(100, 50, 200, 100)), "монитор 100 %: родные пиксели")
        im = grab.grab_area_qt(QRect(900, 500, 200, 200))
        check(im.size() == QSize(300, 300) and im.devicePixelRatio() == 1.5
              and same(im.copy(150, 0, 150, 300), right.copy(0, 750, 150, 300)) and im.pixelColor(20, 200) == QColor("black"),
              "область на двух мониторах: общий кадр в большем масштабе, мимо мониторов чёрное")
        check(grab.grab_area_qt(QRect(-500, -500, 10, 10)) is None, "область не на экране: кадра нет")
        got = []
        g = grab.AreaGrabber(QRect(1100, 100, 200, 100))
        g.prepared.connect(lambda why: got.append(why))
        g.ready.connect(got.append)
        g.failed.connect(got.append)
        g.prepare()
        first, second = g.grab(), g.grab()
        check(first and not second and g.busy and not got, "grab() не ждёт; второй вызов, пока кадр в работе, отвечает False")
        wait(lambda: len(got) == 2)
        check(got[0] == "" and same(got[1], right.copy(150, 150, 300, 150)) and not g.busy, "ответ пришёл сигналом, один")
        g.set_rect(QRect(-500, -500, 10, 10))
        g.grab()
        wait(lambda: len(got) == 3)
        check(got[2] == grab.AREA_OUTSIDE and g.unavailable == "", "область не на экране: причина outside, снимать дальше можно")
        g.grab()
        g.stop()
        QTest.qWait(50)
        check(len(got) == 3 and not g.grab(), "после stop() сигналов нет")
    finally:
        grab.QGuiApplication = real
    env = dict(os.environ)
    os.environ.update(XDG_SESSION_TYPE="wayland", XDG_CURRENT_DESKTOP="KDE")
    check(grab.area_unavailable() == grab.AREA_WAYLAND, "Wayland без GNOME: понятный признак")
    os.environ.update(XDG_CURRENT_DESKTOP="ubuntu:GNOME")
    check(grab.area_unavailable() == "", "GNOME: решит версия дополнения")
    os.environ.clear()
    os.environ.update(env)


def test_area_to_stage():
    # как во вложенной сессии 28.12.2026: масштабы 2, 1 и 1,25; Qt под XWayland видит другие точки, чем Shell
    screens = [Screen(0, 0, 2560, 1440), Screen(2560, 0, 3440, 2880), Screen(6000, 0, 2752, 2304)]
    monitors = [{"x": 1280, "y": 0, "w": 1720, "h": 1440}, {"x": 0, "y": 0, "w": 1280, "h": 720},
                {"x": 3000, "y": 0, "w": 1376, "h": 1152}]
    check(grab.area_to_stage(QRect(100, 200, 640, 360), monitors, screens) == QRect(50, 100, 320, 180), "масштаб 2: вдвое меньше точек")
    check(grab.area_to_stage(QRect(2760, 400, 200, 100), monitors, screens) == QRect(1380, 200, 100, 50), "соседний монитор: от его угла")
    check(grab.area_to_stage(QRect(2460, 0, 200, 100), monitors, screens) == QRect(1230, 0, 100, 50), "область на двух мониторах")
    check(grab.area_to_stage(screens[2].geometry(), monitors, screens) == QRect(3000, 0, 1376, 1152), "весь монитор: ровно его края")
    check(grab.area_to_stage(QRect(0, 1500, 10, 10), monitors, screens).isEmpty()
          and grab.area_to_stage(QRect(0, 0, 10, 10), monitors[:2], screens).isEmpty(), "мимо мониторов или мониторы разошлись: пусто")
    for i, s in enumerate(screens):   # туда и обратно: windows.map_monitor_rect
        m = sorted(monitors, key=lambda m: m["x"])[i]
        r = QRect(s.geo.x() + 400, 200, 400, 200)
        st = grab.area_to_stage(r, monitors, screens)
        k = s.geo.width() / m["w"]
        back = QRect(round(s.geo.x() + (st.x() - m["x"]) * k), round(st.y() * k), round(st.width() * k), round(st.height() * k))
        check(back == r, f"монитор {i + 1}: пересчёт туда и обратно даёт ту же область")


def test_tiles():
    tiles = grab.frame_tiles(6000, 1440, 700)
    cover = sorted((t.top(), t.height()) for t in tiles)
    check(all(t.width() == 6000 and t.width() * t.height() <= grab.TILE_PIXELS for t in tiles) and cover[0][0] == 0
          and all(a + h == b for (a, h), (b, _h) in zip(cover, cover[1:])) and sum(cover[-1]) == 1440, "полосы без дыр и наложений")
    check(tiles[0].top() <= 700 <= tiles[0].bottom(), "полоса под мышью первая")
    check(grab.frame_tiles(50, 20) == [QRect(0, 0, 50, 20)], "маленький кадр: один кусок")


# =========================================================================== часть 2, внутри частной шины

RUN = Path(os.environ.get("XDG_RUNTIME_DIR") or WORK)
PLAN, LOG = Path(WORK) / "plan.json", Path(WORK) / "fake.log"
MONITORS = [{"index": 0, "x": 0, "y": 0, "w": 400, "h": 300, "scale": 1}, {"index": 1, "x": 400, "y": 0, "w": 400, "h": 450, "scale": 2}]


class Fake:
    """Поддельный Shell; стол 1600x900: точек кадра вдвое больше, чем точек Qt (на втором мониторе масштаб 2)."""

    def __init__(self, version, **plan):
        self.desk = picture(1600, 900, seed=5)
        self.desk.save(os.path.join(WORK, "desk.png"))
        self.plan(**plan)
        LOG.write_text("", encoding="utf-8")
        self.proc = subprocess.Popen([SYS_PY, "-I", "-W", "ignore", str(HERE / "skorost_fake_shell.py")], stdout=subprocess.PIPE, text=True,
                                     env=dict(os.environ, FAKE_VERSION=str(version), FAKE_DESK=os.path.join(WORK, "desk.png"),
                                              FAKE_MONITORS=json.dumps(MONITORS), FAKE_LOG=str(LOG), FAKE_PLAN=str(PLAN)))
        if "READY" not in self.proc.stdout.readline():
            raise RuntimeError("поддельный Shell не поднялся")

    def plan(self, **plan):
        PLAN.write_text(json.dumps(plan), encoding="utf-8")

    def calls(self, name=""):
        return [ln for ln in LOG.read_text(encoding="utf-8").splitlines() if ln.startswith(name)]

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        from PyQt6.QtDBus import QDBusConnection
        self.proc.terminate()
        self.proc.wait(5)
        bus = QDBusConnection.sessionBus().interface()
        wait(lambda: not bus.isServiceRegistered("org.gnome.Shell").value(), 3)


def left_files():
    return [p.name for p in RUN.iterdir() if p.name.startswith("clipshot-")]


class Shot:
    """Один снимок стола: что и когда пришло."""

    def __init__(self, start=True):
        self.events, self.pm, self.ms = [], None, -1
        self.g = grab.DesktopGrabber()
        self.t0 = time.monotonic()
        self.g.ready.connect(self._ready)
        self.g.failed.connect(lambda text: self.events.append("failed"))
        self.g.frozen.connect(lambda: self.events.append("frozen"))
        if start:
            self.g.start()

    def _ready(self, pm):
        self.events.append("ready")
        self.pm, self.ms = pm, (time.monotonic() - self.t0) * 1000

    def done(self, seconds=15):
        wait(lambda: "ready" in self.events or "failed" in self.events, seconds)
        QTest.qWait(60)
        return self.pm


def test_old_versions():
    for version in (2, 3):
        with Fake(version) as shell:
            shot = Shot()
            pm = shot.done()
            check(shot.events == ["ready"] and pm is not None and same(pm.toImage(), shell.desk) and pm.devicePixelRatio() == 2.0,
                  f"дополнение версии {version}: снимок прежним методом, один ответ, масштаб верный")
            check(len(shell.calls("Grab [")) == 1 and not left_files(), f"версия {version}: Grab вызван один раз, файл убран")
            got = []
            g = grab.AreaGrabber(QRect(10, 10, 100, 50))
            g.failed.connect(got.append)
            g.prepared.connect(lambda why: got.append("prepared " + why))
            g.prepare()
            g.grab()
            wait(lambda: len(got) == 2)
            check(got == ["prepared old-extension", "old-extension"] and g.unavailable == grab.AREA_OLD_EXT,
                  f"AreaGrabber с версией {version}: признак «дополнение старое»")
            g.stop()
            if version == 3:
                lists = []
                lister = windows.WindowLister()
                lister.ready.connect(lists.append)
                lister.start()
                wait(lambda: bool(lists))
                check(lists and lists[0].ext_version == 3 and windows.ext_outdated(lists[0]), "версия 3 узнаётся по ответу ListWindows")
    with Fake(0):
        got = []
        g = grab.AreaGrabber(QRect(10, 10, 100, 50))
        g.failed.connect(got.append)
        g.grab()
        wait(lambda: bool(got))
        check(got == [grab.AREA_NO_EXT], "дополнения нет: признак «нет дополнения»")
        g.stop()


def test_new_frame():
    with Fake(4) as shell:
        shot = Shot()
        pm = shot.done()
        check(shot.events == ["frozen", "ready"], f"версия 4: сначала «кадр взят», потом один снимок ({shot.events})")
        check(pm is not None and same(pm.toImage(), shell.desk) and pm.devicePixelRatio() == 2.0,
              "кадр собран из кусков точь-в-точь, масштаб 2 (мониторы 1 и 2)")
        check(len(shell.calls("GrabFrozen")) >= 3 and not shell.calls("Grab [") and shell.calls("Release") and not left_files(),
              "Grab не понадобился, кадр отпущен, файлов не осталось")
        lists = []
        lister = windows.WindowLister()
        lister.ready.connect(lists.append)
        lister.start()
        wait(lambda: bool(lists))
        check(lists and lists[0].ext_version == 4 and not windows.ext_outdated(lists[0]), "версия 4 не считается старой")


def test_broken_tiles():
    for plan, what in (({"cut": 2}, "два куска записаны наполовину"), ({"refuse": 2}, "на два куска отказ")):
        with Fake(4, **plan) as shell:
            shot = Shot()
            pm = shot.done()
            check(shot.events == ["frozen", "ready"] and same(pm.toImage(), shell.desk) and not left_files(),
                  f"{what}: попрошены снова, кадр верный, файлы убраны")
    with Fake(4, cut=1000) as shell:
        shot = Shot()
        shot.done()
        check(shot.events == ["frozen", "failed"] and not shell.calls("Grab [") and not left_files(),
              "куски не читаются совсем: одна ошибка; снимок целиком не просится (в нём было бы окно выделения)")


def test_wanted_first():
    rect = QRect(500, 350, 120, 60)   # внизу второго монитора: в очереди последняя
    with Fake(4, tile_ms=250) as shell:
        shot = Shot()
        wait(lambda: "frozen" in shot.events)
        shot.g.want(rect)
        pm = shot.done()
        area = QRect(1000, 700, 240, 120)
        check(pm.width() == 1600 and pm.devicePixelRatio() == 2.0 and same(pm.copy(area).toImage(), shell.desk.copy(area)),
              "выделенная область: те же точки, что в полном снимке, размер и масштаб кадра прежние")
        ready = shell.calls("готов")
        check(sum("1600," in ln for ln in ready) == 1 and any("1600," not in ln for ln in ready),
              f"она пришла вне очереди: из полос стола готова одна, остальные не ждали ({len(ready)} кусков, {shot.ms:.0f} мс)")
        check(not left_files(), "куски, до которых не дошло, файлов не оставили")
    with Fake(4) as shell:   # область названа до старта
        shot = Shot(start=False)
        shot.g.want(rect)
        shot.g.start()
        pm = shot.done()
        check(shot.events == ["frozen", "ready"] and same(pm.copy(area).toImage(), shell.desk.copy(area)), "want до старта: тоже")


def test_cancel():
    with Fake(4, tile_ms=150) as shell:
        shot = Shot()
        wait(lambda: "frozen" in shot.events)
        QTest.qWait(50)
        shot.g.cancel()
        QTest.qWait(500)
        check(shot.events == ["frozen"] and len(shell.calls("Release")) == 1 and not left_files(),
              "Esc посреди кусков: сигналов нет, кадр отпущен, файлов нет")
    with Fake(4, freeze_ms=300) as shell:
        shot = Shot()
        QTest.qWait(50)
        shot.g.cancel()
        QTest.qWait(600)
        check(shot.events == [] and len(shell.calls("Release")) == 1 and not shell.calls("GrabFrozen") and not left_files(),
              "Esc раньше ответа Freeze: кадр отпущен, куски не просятся")


def test_app_flow():
    appmod.CONFIG_PATH = Path(tempfile.mkdtemp(prefix="sk-cfg-", dir=WORK)) / "config.json"
    c = appmod.Clipshot(app)
    c.config.update(auto_save=False, theme_chosen=True, tour_done=True, tour_selector_done=True, remember_region=False)
    copied = []
    c.copy_image, c.notify = copied.append, lambda text: None
    selector._fullscreen_all_monitors = lambda w: w.setGeometry(grab.virtual_geometry())   # там Xlib, здесь дисплея нет
    appmod.OVERLAY_DELAY_MS, delay = 5000, appmod.OVERLAY_DELAY_MS   # окно должно открыться по «кадр взят», а не по таймеру
    try:
        with Fake(4, tile_ms=200) as shell:
            c.capture_region()
            check(wait(lambda: c.selector is not None and c.selector.isVisible(), 3) and c.selector.desktop is None,
                  "Alt+W: окно выделения открыто сразу, как взят кадр, снимок ещё готовится")
            sel = c.selector
            sel.kept = QRect(500, 350, 120, 60)
            QTest.keyClick(sel, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
            check(wait(lambda: bool(copied), 4) and same(copied[0], shell.desk.copy(1000, 700, 240, 120)) and c.selector is None,
                  "выделил и скопировал, не дожидаясь стола: в буфере ровно выделенная область")
        with Fake(4, tile_ms=200) as shell:
            c.last_trigger = 0.0
            c.capture_region()
            wait(lambda: c.selector is not None and c.selector.isVisible(), 3)
            QTest.keyClick(c.selector, Qt.Key.Key_Escape)
            wait(lambda: c.selector is None, 2)
            QTest.qWait(500)
            check(len(shell.calls("Release")) == 1 and not c.findChildren(grab.DesktopGrabber) and not left_files(),
                  "Esc: Shell отпустил кадр, объект снимка удалён, файлов нет")
    finally:
        appmod.OVERLAY_DELAY_MS = delay
    with Fake(2):
        c.last_trigger = 0.0
        c.capture_region()
        check(wait(lambda: c.selector is not None and c.selector.isVisible() and c.selector.desktop is not None, 4),
              "старое дополнение: окно открывается по таймеру, снимок приходит, как раньше")
        QTest.keyClick(c.selector, Qt.Key.Key_Escape)
        wait(lambda: c.selector is None, 2)


def test_overlay_not_in_shot():
    """Окно выделения не показывается, пока Shell не ответил, взят ли кадр: снимок целиком снял бы и его."""
    c = appmod.Clipshot(app)
    c.config.update(auto_save=False, theme_chosen=True, tour_done=True, tour_selector_done=True, remember_region=False)
    c.notify = lambda text: None
    selector._fullscreen_all_monitors = lambda w: w.setGeometry(grab.virtual_geometry())
    with Fake(4, freeze_ms=400, freeze_bad=1) as shell:
        seen = []
        start = RegionSelector.start_selection

        def spy(self):
            seen.append(len(shell.calls("Grab [")))
            start(self)

        RegionSelector.start_selection = spy
        try:
            c.capture_region()
            t0 = time.monotonic()
            wait(lambda: c.selector is not None and c.selector.isVisible(), 4)
        finally:
            RegionSelector.start_selection = start
        ms = (time.monotonic() - t0) * 1000
        check(seen == [1] and ms > 400, f"Shell думал 0,4 с и кадра не дал: окно выделения после просьбы о снимке целиком ({seen}, {ms:.0f} мс)")
        check(wait(lambda: c.selector is not None and c.selector.desktop is not None, 4), "и снимок целиком пришёл")
        QTest.keyClick(c.selector, Qt.Key.Key_Escape)
        wait(lambda: c.selector is None, 2)
    late, appmod.OVERLAY_LATE_MS = appmod.OVERLAY_LATE_MS, 300
    try:
        with Fake(4, freeze_ms=1500):
            c.last_trigger = 0.0
            t0 = time.monotonic()
            c.capture_region()
            check(wait(lambda: c.selector is not None and c.selector.isVisible(), 4) and 0.25 < time.monotonic() - t0 < 1.4,
                  "Shell молчит дольше предела: окно выделения всё же открывается")
            QTest.keyClick(c.selector, Qt.Key.Key_Escape)
            wait(lambda: c.selector is None, 2)
    finally:
        appmod.OVERLAY_LATE_MS = late


def test_shell_hangs():
    """Shell молчит дольше срока, а окно выделения уже на экране: ошибка, а не снимок с этим окном."""
    was, grab.EXT_WAIT_MS = grab.EXT_WAIT_MS, 300
    try:
        with Fake(4, freeze_ms=1500) as shell:
            shot = Shot()
            shot.done()
            check(shot.events == ["failed"] and not shell.calls("Grab ["), f"Shell завис: одна ошибка, снимок целиком не просится ({shot.events})")
            QTest.qWait(1600)
            check(not left_files(), "и файлов не осталось")
    finally:
        grab.EXT_WAIT_MS = was
    check(grab.TILE_WAIT_MS > grab.EXT_WAIT_MS, "куски ждут в очереди дольше одного вызова")


def test_late_refusal():
    """Дополнение ответило отказом, но так поздно, что окно выделения уже на экране: ошибка, а не снимок с этим окном."""
    for covered in (False, True):
        with Fake(3) as shell:
            shot = Shot()
            shot.g.covered = covered
            shot.done()
            check((shot.events == ["failed"] and not shell.calls("Grab [")) if covered else (shot.events[-1] == "ready" and shell.calls("Grab [")),
                  f"кадра нет, окно на экране: {covered} ({shot.events}, {shell.calls('Grab [')})")


def test_grab_refused_late():
    """Прежний метод Grab ответил отказом, когда окно выделения уже на экране: запасные пути сняли бы и его."""
    for covered in (False, True):
        asked = []
        g = grab.DesktopGrabber()
        g.failed.connect(lambda text: asked.append("failed"))
        g._shell = g._portal = lambda: asked.append("ещё путь")
        g.covered = covered
        g._ext_done(type("Job", (), {"error": "отказ"})(), None)
        check(asked == (["failed"] if covered else ["ещё путь"]), f"Grab отказал, окно на экране: {covered} ({asked})")


def test_second_area():
    """Кусок, вырезанный для прежней области, новую не закрывает."""
    first, second = QRect(410, 200, 60, 40), QRect(600, 200, 120, 100)   # одна полоса стола, разные места
    with Fake(4, tile_ms=150) as shell:
        shot = Shot()
        wait(lambda: "frozen" in shot.events)
        shot.g.want(first)
        QTest.qWait(20)
        shot.g.want(second)
        pm = shot.done()
        k = pm.devicePixelRatio()
        area = QRect(round(second.x() * k), round(second.y() * k), round(second.width() * k), round(second.height() * k))
        check(same(pm.copy(area).toImage(), shell.desk.copy(area)), "область сменили на ходу: новая заполнена целиком")


def test_area_dbus():
    with Fake(4) as shell:
        got = []
        g = grab.AreaGrabber(QRect(420, 40, 100, 50))
        g.ready.connect(got.append)
        g.failed.connect(got.append)
        for i in range(3):
            check(g.grab() is True and g.grab() is False, f"кадр {i + 1}: просьба принята, вторая, пока он в работе, нет")
            wait(lambda: len(got) == i + 1)
        # поддельный Shell вырезает в точках стола из картинки вдвое крупнее: важно, что попросили и что пришло
        check(all(isinstance(im, QImage) and same(im, shell.desk.copy(420, 40, 100, 50)) and im.devicePixelRatio() == 1.0 for im in got),
              "три кадра подряд одинаковые, масштаб по размеру кадра")
        check(shell.calls("GrabArea") == ["GrabArea [420, 40, 100, 50]"] * 3 and len(shell.calls("ListMonitors")) == 1,
              "мониторы спрошены один раз на все кадры")
        shell.plan(cut=1)
        g.grab()
        wait(lambda: len(got) == 4)
        check(got[3] == grab.AREA_ERROR and g.unavailable == "", "недописанный кадр: разовая ошибка")
        g.grab()
        wait(lambda: len(got) == 5)
        check(isinstance(got[4], QImage), "следующий кадр снова получается")
        shell.plan(tile_ms=200, cut=1)
        g.grab()
        QTest.qWait(50)
        g.stop()
        QTest.qWait(400)
        check(len(got) == 5 and not left_files(), "stop() посреди кадра: сигнала нет, файл убран")


# =========================================================================== часть 3, gjs

def test_send_command():
    gjs = shutil.which("gjs")
    if not gjs:
        print("SKIP: нет gjs, передача команды из дополнения в сокет не проверена")
        return
    script = (EXT_SRC / "extension.js").read_text(encoding="utf-8")
    start = script.index("function sendCommand(")
    func = script[start:script.index("\n}\n", start) + 3]
    folder = tempfile.mkdtemp(prefix="s-", dir=WORK if len(WORK) < 60 else None)
    module = os.path.join(folder, "t.js")
    Path(module).write_text("import Gio from 'gi://Gio';\nimport GLib from 'gi://GLib';\n" + func + """
const loop = new GLib.MainLoop(null, false);
let calls = 0;
sendCommand(ARGV[0], 'region', ok => { calls++; print(`ответ ${ok}`); });
print('вызов вернулся');
GLib.timeout_add(GLib.PRIORITY_DEFAULT, 600, () => { print(`ответов ${calls}`); loop.quit(); return false; });
loop.run();
""", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("DBUS_SESSION_BUS_ADDRESS", "DISPLAY", "WAYLAND_DISPLAY")}

    def run(path):
        out = subprocess.run([gjs, "-m", module, path], capture_output=True, text=True, timeout=60, env=env)
        return out.stdout.split("\n")[:3]
    path = os.path.join(folder, "clipsd.sock")
    check(run(path) == ["вызов вернулся", "ответ false", "ответов 1"], "сокета нет: один отказ, вызов не ждал")
    server = socket.socket(socket.AF_UNIX)
    server.bind(path)
    server.listen()
    ok = run(path)
    server.settimeout(2)
    conn, _addr = server.accept()
    data = b""
    while chunk := conn.recv(100):
        data += chunk
    server.settimeout(0.2)
    try:
        server.accept()
        second = True
    except socket.timeout:
        second = False
    check(ok == ["вызов вернулся", "ответ true", "ответов 1"] and data == b"region" and not second,
          f"программа слушает: ровно байты region в одном соединении ({data})")
    server.close()
    check(run(path) == ["вызов вернулся", "ответ false", "ответов 1"], "сокет остался от закрытой программы: один отказ")


def run_inner():
    if not shutil.which("dbus-run-session") or not os.path.exists(SYS_PY) or subprocess.run(
            [SYS_PY, "-I", "-c", "import gi; gi.require_version('GdkPixbuf', '2.0'); from gi.repository import GdkPixbuf, Gio"],
            capture_output=True).returncode != 0:
        print("SKIP: нет dbus-run-session или системного python3 с PyGObject и GdkPixbuf")
        return
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    work = tempfile.mkdtemp(prefix="skd-", dir=base if len(base) < 60 else tempfile.gettempdir())
    conf = os.path.join(work, "bus.conf")
    with open(conf, "w", encoding="utf-8") as f:
        f.write(f"""<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>session</type><listen>unix:tmpdir={work}</listen><auth>EXTERNAL</auth>
<policy context="default"><allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/></policy>
</busconfig>
""")
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS")}
    env.update(SKOROST_INNER="1", SKOROST_WORK=work, XDG_CURRENT_DESKTOP="ubuntu:GNOME", XDG_SESSION_TYPE="wayland")
    for name, sub in (("HOME", "home"), ("XDG_DATA_HOME", "data"), ("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"),
                      ("XDG_RUNTIME_DIR", "run")):
        os.makedirs(os.path.join(work, sub), exist_ok=True)
        env[name] = os.path.join(work, sub)
    os.chmod(env["XDG_RUNTIME_DIR"], 0o700)
    rc = subprocess.run(["dbus-run-session", f"--config-file={conf}", "--", sys.executable, os.path.abspath(__file__)],
                        env=env, timeout=400).returncode
    check(rc == 0, "часть 2, частная шина с поддельным Shell")


if INNER:
    tests = [test_old_versions, test_new_frame, test_broken_tiles, test_wanted_first, test_cancel, test_app_flow, test_overlay_not_in_shot, test_shell_hangs, test_late_refusal, test_grab_refused_late,
             test_second_area, test_area_dbus]
else:
    tests = [test_png_once, test_region_done_once, test_log_at_once, test_held_hotkey, test_offer_update,
             test_replace_old_extension, test_same_protocol, test_area_x11, test_area_to_stage, test_tiles, test_send_command, run_inner]
for test in tests:
    test()
print(f"ИТОГ{' (частная шина)' if INNER else ''}: проверок {checks[0]}, не прошло {len(failures)}")
for f in failures:
    print("  FAIL:", f)
from clipshot.exitutil import quick_exit  # noqa: E402

quick_exit(1 if failures else 0)
