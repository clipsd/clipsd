# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later. Распространяется по лицензии GNU GPL v3 или более поздней,
# без каких-либо гарантий; полный текст: файл LICENSE или <https://www.gnu.org/licenses/gpl-3.0.html>.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Захват всего рабочего стола.

X11: напрямую через Qt (мгновенно).
Windows: через Qt (GDI); мониторы с HDR или расширенным цветом через DXGI с переводом цвета в sRGB (win_hdr.py).
Wayland: асинхронно — GNOME Shell (как gnome-screenshot) → xdg-desktop-portal → внешние утилиты.
Под Wayland снимок кодируется в PNG на стороне GNOME и занимает 0,5–3 с, поэтому захват
асинхронный: оверлей выделения показывается сразу, а замороженный кадр подставляется, когда готов.
С дополнением ClipSD версии 4 (1.37) кадр замораживается за миллисекунды, а потом забирается кусками; если человек уже
выделил область, она забирается вне очереди, не дожидаясь всего стола (DesktopGrabber.want).

AreaGrabber: одна и та же область много раз подряд (для длинного снимка), на всех системах.
"""

import atexit
import itertools
import json
import math
import os
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from urllib.parse import unquote, urlparse

from .sysenv import child_env

from PyQt6.QtCore import QCoreApplication, QObject, QPoint, QRect, QSize, Qt, QTimer, pyqtSignal, pyqtSlot
try:  # QtDBus есть только в Linux-сборках PyQt6; в Windows снимок делается через Qt напрямую
    from PyQt6.QtDBus import QDBusConnection, QDBusError, QDBusMessage
except ImportError:
    QDBusConnection = QDBusError = QDBusMessage = None
from PyQt6.QtGui import QCursor, QGuiApplication, QImage, QPainter, QPixmap

from .i18n import tr


class CaptureError(RuntimeError):
    pass


# Имя из белого списка GNOME Shell: владельцу этого имени Shell разрешает org.gnome.Shell.Screenshot.
# Этим же механизмом пользуется штатный gnome-screenshot.
SHELL_ALLOWED_NAME = "org.gnome.Screenshot"
_counter = itertools.count(1)
_shell_name_owned = False


def is_wayland() -> bool:
    return os.environ.get("XDG_SESSION_TYPE") == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY"))


def virtual_geometry() -> QRect:
    """Логическая геометрия всех мониторов вместе."""
    union = QRect()
    for screen in QGuiApplication.screens():
        union = union.united(screen.geometry())
    return union


def claim_shell_name() -> bool:
    """Занять имя из белого списка GNOME Shell (один раз, в фоновой копии)."""
    global _shell_name_owned
    if QDBusConnection is None:
        return False
    if not _shell_name_owned and "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
        bus = QDBusConnection.sessionBus()
        _shell_name_owned = bus.isConnected() and bus.registerService(SHELL_ALLOWED_NAME)
    return _shell_name_owned


_private_dir = None


def _is_private(path: str) -> bool:
    """Папка своя: настоящая папка (не ссылка), владелец этот пользователь, другим недоступна (0700)."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    owner_ok = not hasattr(os, "getuid") or st.st_uid == os.getuid()
    return stat.S_ISDIR(st.st_mode) and owner_ok and not st.st_mode & 0o077


def private_dir() -> str:
    """Личная временная папка ClipSD для снимков стола и окон: XDG_RUNTIME_DIR, если она своя и закрыта от других
    (обычно /run/user/<uid>, 0700); иначе своя папка 0700 во временной папке системы, убирается при выходе.
    Раньше без XDG_RUNTIME_DIR снимок шёл в общий /tmp с предсказуемым именем (проверка 1.33)."""
    global _private_dir
    if _private_dir is not None and _is_private(_private_dir):
        return _private_dir
    run = os.environ.get("XDG_RUNTIME_DIR")
    if run and _is_private(run):
        _private_dir = run
    else:
        _private_dir = tempfile.mkdtemp(prefix="clipsd-")   # 0700
        atexit.register(shutil.rmtree, _private_dir, True)
    return _private_dir


def remove_private_dir() -> None:
    """Выход программы (Clipshot.shutdown): своя временная папка снимков убирается. Программа выходит через os._exit,
    и atexit не срабатывал (1.36.4, В6). XDG_RUNTIME_DIR не наша, её не трогаем."""
    global _private_dir
    path, _private_dir = _private_dir, None
    if path and path != os.environ.get("XDG_RUNTIME_DIR") and os.path.basename(path).startswith("clipsd-"):
        shutil.rmtree(path, ignore_errors=True)


def _temp_png() -> str:
    """Новое имя файла в личной папке: номер процесса, счётчик и случайная часть (имя не угадать заранее; дополнение
    GNOME пишет файл только новым, существующий и ссылку не трогает)."""
    return os.path.join(private_dir(), f"clipshot-{os.getpid()}-{next(_counter)}-{secrets.token_hex(4)}.png")


def _load(path: str):
    """Прочитать снимок и удалить временный файл."""
    pixmap = QPixmap(path)
    try:
        os.unlink(path)
    except OSError:
        pass
    return None if pixmap.isNull() else _scaled(pixmap)


def _scaled(pixmap: QPixmap) -> QPixmap:
    """Снимок всего стола с масштабом: точек снимка на точку стола Qt."""
    width = virtual_geometry().width()
    if width > 0:
        pixmap.setDevicePixelRatio(pixmap.width() / width)
    return pixmap


# Мониторы с разным масштабом (100 % и 150 %): весь стол собирается в большем масштабе, монитор 100 % в нём растянут.
# Родные снимки таких мониторов храним до следующего снимка: область на одном мониторе вырезается из его родного.
_native_shots = []   # [(логическая геометрия монитора, его снимок в родном масштабе)]


def grab_qt() -> QPixmap:
    if os.name == "nt":
        try:
            from . import win_hdr
            import logging
            logging.getLogger("clipsd.hdr").warning("full-desktop grab: %s", win_hdr.states_line())   # только журнал
        except Exception:   # noqa: BLE001
            pass
    screens = QGuiApplication.screens()
    union = virtual_geometry()
    ratios = [screen.devicePixelRatio() for screen in screens]
    ratio = max(ratios)
    mixed = max(ratios) - min(ratios) > 0.01
    _native_shots.clear()
    result = QPixmap(union.size() * ratio)
    result.setDevicePixelRatio(ratio)
    result.fill(Qt.GlobalColor.black)
    painter = QPainter(result)
    hdr = _hdr_shots(screens)
    for i, screen in enumerate(screens):
        geo = screen.geometry()
        shot = hdr.get(i)
        if shot is None:
            shot = screen.grabWindow(0)
        if mixed and shot.devicePixelRatio() < ratio - 0.01:
            _native_shots.append((QRect(geo), shot))
        painter.drawPixmap(QRect(geo.topLeft() - union.topLeft(), geo.size()), shot)
    painter.end()
    return result


def _hdr_shots(screens) -> dict:
    """Windows: мониторы с HDR или расширенным цветом снимаются через DXGI с переводом цвета в sRGB
    (clipshot/win_hdr.py), иначе снимок через GDI выходит блёклым. {номер экрана: снимок в родных пикселях};
    остальные экраны, и при любом сбое, через GDI (screen.grabWindow) как раньше."""
    if sys.platform != "win32":
        return {}
    try:
        from . import win_hdr
        return win_hdr.capture_screens(screens)
    except Exception as exc:   # noqa: BLE001 — снимок всегда есть: через GDI
        print(f"HDR: снимок через GDI ({type(exc).__name__})", flush=True)
        return {}


def prewarm_hdr():
    """Windows: заранее, в фоне, подготовить видеокарту и шейдер для мониторов с HDR (первый снимок не ждёт)."""
    if sys.platform != "win32":
        return
    import threading

    def run():
        try:
            from . import win_hdr
            win_hdr.prewarm()
        except Exception:   # noqa: BLE001
            pass

    threading.Thread(target=run, name="clipsd-hdr-prewarm", daemon=True).start()


def native_region(pixmap: QPixmap, rect: QRect) -> QPixmap:
    """Снимок области в масштабе её монитора (rect: глобальные точки, pixmap: вырезан из всего стола).

    Один масштаб на всех мониторах: снимок без изменений. Разный, а область целиком на мониторе с меньшим масштабом:
    берём его родные пиксели (X11, Windows), иначе возвращаем растянутые пиксели к родному масштабу. Тогда плотность
    в PNG (96 dpi × масштаб) и размер в точках совпадают с тем, что было на этом мониторе."""
    screens = QGuiApplication.screens()
    if pixmap.isNull() or len(screens) < 2:
        return pixmap
    ratios = [screen.devicePixelRatio() for screen in screens]
    ratio = pixmap.devicePixelRatio()
    if max(ratios) - min(ratios) <= 0.01 or abs(ratio - max(ratios)) > 0.01:
        return pixmap   # масштаб один или стол снят не Qt-шным масштабом (GNOME под Wayland): не трогаем
    for geo, shot in _native_shots:
        if geo.contains(rect):
            native = shot.devicePixelRatio()
            local = rect.translated(-geo.topLeft())
            out = shot.copy(QRect(round(local.x() * native), round(local.y() * native),
                                  max(1, round(local.width() * native)), max(1, round(local.height() * native))))
            out.setDevicePixelRatio(native)
            return out
    screen = QGuiApplication.screenAt(rect.center())
    if screen is None or not screen.geometry().contains(rect):
        return pixmap   # область на нескольких мониторах: полный масштаб
    native = screen.devicePixelRatio()
    if native >= ratio - 0.01:
        return pixmap
    out = pixmap.scaled(QSize(max(1, round(rect.width() * native)), max(1, round(rect.height() * native))),
                        Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    out.setDevicePixelRatio(native)
    return out


_EXTERNAL_TOOLS = (
    ("grim", lambda path: ["grim", path]),
    ("spectacle", lambda path: ["spectacle", "--background", "--nonotify", "--fullscreen", "--output", path]),
    ("gnome-screenshot", lambda path: ["gnome-screenshot", "--file", path]),
)


def grab_external():
    for name, command in _EXTERNAL_TOOLS:
        if not shutil.which(name):
            continue
        path = _temp_png()
        try:
            subprocess.run(command(path), timeout=15, check=True, env=child_env(),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (subprocess.SubprocessError, OSError):
            continue
        pixmap = _load(path)
        if pixmap is not None:
            return pixmap
    return None


def _slot(*types):
    """pyqtSlot с типами QtDBus; без QtDBus (Windows) — обычный метод."""
    if QDBusConnection is None:
        return lambda fn: fn
    return pyqtSlot(*[{"QDBusMessage": QDBusMessage, "QDBusError": QDBusError}[t] for t in types])


EXT_SERVICE = "org.gnome.Shell"
EXT_PATH = "/org/gnome/Shell/Extensions/ClipSD"
EXT_IFACE = "org.gnome.Shell.Extensions.ClipSD"
UNKNOWN_METHOD = "org.freedesktop.DBus.Error.UnknownMethod"
NO_REPLY = ("org.freedesktop.DBus.Error.NoReply", "org.freedesktop.DBus.Error.Timeout",
            "org.freedesktop.DBus.Error.TimedOut")
EXT_WAIT_MS = 20000
TILE_WAIT_MS = 35000       # куски просятся все сразу и стоят в очереди; кадр в дополнении живёт 30 с, дольше ждать нечего
TILE_PIXELS = 512 * 1024   # полоса кадра: PNG такой полосы Shell пишет около 0,1 с, срочный кусок дольше не ждёт
TILE_TRIES = 3             # кусок не пришёл или пришёл битым: столько попыток


def _ext_message(method: str, *args):
    msg = QDBusMessage.createMethodCall(EXT_SERVICE, EXT_PATH, EXT_IFACE, method)
    msg.setArguments(list(args))
    return msg


def _unlink_quiet(path: str) -> None:
    try:
        if path:
            os.unlink(path)
    except OSError:
        pass


class _ExtFile(QObject):
    """Один вызов дополнения GNOME, которое пишет PNG в новый файл личной папки: done(этот вызов, QImage или None).

    Живёт у приложения, а не у заказчика (как windows.WindowGrab): заказчика уже нет или он отказался (drop), а файл
    с кусочком экрана всё равно убирается. Ответа не дождались: файл, который Shell всё же допишет, убирается ещё
    несколько раз в течение минуты. None: отказ, ошибка, файл недописан или не того размера."""

    done = pyqtSignal(object, object)
    LATE_SWEEP_MS = (2000, 10000, 60000)

    def __init__(self, method: str, args, size: QSize = None, wait_ms: int = EXT_WAIT_MS):
        super().__init__(QCoreApplication.instance())
        self.method, self.args, self.size, self.wait_ms = method, list(args), size, wait_ms
        self.path = ""
        self.error = ""        # имя ошибки D-Bus, если ответом была она
        self.dropped = False

    def start(self, bus) -> None:
        self.path = _temp_png()
        if not bus.callWithCallback(_ext_message(self.method, *self.args, self.path), self._ok, self._err, self.wait_ms):
            QTimer.singleShot(0, lambda: self._finish(None))

    def drop(self) -> None:
        """Результат больше не нужен: ответ не читается, файл убирается."""
        self.dropped = True

    def _finish(self, image) -> None:
        self.done.emit(self, image)
        self.deleteLater()

    @_slot("QDBusMessage")
    def _ok(self, reply):
        args, image = reply.arguments(), None
        if args and args[0] and not self.dropped:
            image = QImage(self.path)
            if image.isNull() or (self.size is not None and image.size() != self.size):
                image = None   # недописанный файл (кончилось место) или чужой размер
        _unlink_quiet(self.path)
        self._finish(image)

    @_slot("QDBusError", "QDBusMessage")
    def _err(self, error, _msg):
        self.error = error.name()
        path = self.path
        _unlink_quiet(path)
        for ms in self.LATE_SWEEP_MS:
            QTimer.singleShot(ms, lambda p=path: _unlink_quiet(p))
        self._finish(None)


def frame_tiles(width: int, height: int, focus_y: int = None) -> list:
    """Полосы кадра [QRect] во всю его ширину, не больше TILE_PIXELS каждая, ближние к мыши (focus_y) первыми.

    Полосы, а не мониторы по одному: на соседних мониторах часто одни и те же обои, и строка через все мониторы
    сжимается быстрее (замер 28.12.2026: полосы 1,9 с, три монитора по отдельности 2,9 с, стол целиком 2,1 с)."""
    rows = max(1, math.ceil(width * height / TILE_PIXELS))
    edges = [height * i // rows for i in range(rows + 1)]
    tiles = [QRect(0, a, width, b - a) for a, b in zip(edges, edges[1:]) if b > a]
    if focus_y is not None:
        tiles.sort(key=lambda r: max(r.top() - focus_y, 0, focus_y - r.bottom()))
    return tiles


class _Frame:
    """Замороженный кадр дополнения (ответ Freeze) и то, что из него уже забрано."""

    def __init__(self, data: dict):
        self.id = str(data["id"])
        self.width, self.height = int(data["width"]), int(data["height"])
        self.parallel = max(1, int(data.get("parallel", 2)))   # столько кусков дополнение сжимает сразу
        if self.width < 1 or self.height < 1:
            raise ValueError("размер кадра")
        self.image = QImage(self.width, self.height, QImage.Format.Format_RGB32)
        if self.image.isNull():
            raise ValueError("нет памяти на кадр")
        self.image.fill(Qt.GlobalColor.black)
        self.tiles = []      # полосы кадра
        self.waiting = set()   # номера полос, которых ещё нет
        self.cut = set()     # номера полос, из которых уже есть вся нужная область (want)
        self.jobs = {}       # {вызов _ExtFile: (часть полосы, номер полосы, номер попытки, номер want)}, в порядке просьб


class DesktopGrabber(QObject):
    """Асинхронный снимок всего стола: ready(QPixmap) или failed(str). Объект одноразовый.

    frozen(): кадр уже взят (дополнение GNOME версии 4), окно ClipSD можно показывать, в снимок оно не попадёт. На
    остальных путях сигнала нет: окно показывается через OVERLAY_DELAY_MS (app.py), как раньше.
    want(rect): человек уже выделил область, ждать весь стол незачем. Она забирается вне очереди, и ready приходит с
    кадром полного размера и масштаба, в котором заполнена эта область (остальное может быть чёрным). На путях без
    замороженного кадра ничего не меняет: ready придёт с полным столом.
    cancel(): снимок больше не нужен (Esc): сигналов не будет, файлы и кадр в Shell убираются, объект удаляется сам."""

    ready = pyqtSignal(QPixmap)
    failed = pyqtSignal(str)
    frozen = pyqtSignal()
    whole = pyqtSignal()     # кадра Freeze не будет, просится снимок целиком: окно ClipSD в эту минуту показывать рано

    def __init__(self, parent=None):
        super().__init__(parent)
        self.bus = QDBusConnection.sessionBus() if QDBusConnection is not None else None
        self.path = ""
        self.request_path = ""
        self._grab = None        # вызов Grab (_ExtFile), пока ждётся ответ
        self._frame = None
        self.freezing = False    # Freeze запрошен, ответа ещё нет
        self.covered = False     # окно выделения уже на экране (ставит app.py): снимок целиком снял бы и его
        self._wanted = QRect()   # глобальные точки Qt
        self._want_no = 0        # какая по счёту область: кусок, вырезанный для прежней, новую не закрывает
        self._closed = False     # ready или failed уже отправлены, или cancel()

    def start(self):
        if not is_wayland():
            QTimer.singleShot(0, lambda: self._ready(grab_qt()))
        elif self.bus is not None and "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
            self._freeze()
        elif claim_shell_name():
            self._shell()
        else:
            self._portal()

    def cancel(self):
        if self._closed:
            return
        self._closed = True
        if self._frame is not None or self._grab is not None:
            self._drop_frame()
            if self._grab is not None:
                self._grab.drop()
            self.deleteLater()
        # иначе ответ ещё в пути (Freeze, портал): объект удалится, когда он придёт (_is_closed), и уберёт за собой

    def _is_closed(self) -> bool:
        if self._closed:
            self.deleteLater()
        return self._closed

    def want(self, rect: QRect):
        self._wanted = QRect(rect)
        self._want_no += 1
        if self._frame is None or self._closed:
            return
        self._frame.cut.clear()
        self._ask_wanted()
        if not self._needed():   # всё нужное уже пришло
            QTimer.singleShot(0, self._finish_wanted)

    def _finish_wanted(self):
        if self._frame is not None and not self._closed and not self._needed():
            self._deliver()

    def _ready(self, pixmap):
        if not self._is_closed():
            self._closed = True
            self.ready.emit(pixmap)

    def _failed(self, text):
        if not self._is_closed():
            self._closed = True
            self.failed.emit(text)

    # --- дополнение ClipSD версии 4: замороженный кадр кусками (1.37) -----------

    def _freeze(self):
        """Кадр копируется внутри Shell за миллисекунды, дальше Shell сжимает его в PNG кусками, а программа читает
        куски по мере готовности: окно выделения не замирает на чтении одного большого PNG. Дополнение старое (нет
        метода) или кадр не вышел: прежний путь, метод Grab."""
        self.freezing = True
        if not self.bus.callWithCallback(_ext_message("Freeze"), self._freeze_ok, self._freeze_err, EXT_WAIT_MS):
            self._ext()

    @_slot("QDBusMessage")
    def _freeze_ok(self, reply):
        args = reply.arguments()
        try:
            frame = _Frame(json.loads(args[0]))
        except (IndexError, KeyError, TypeError, ValueError, OverflowError) as exc:
            self._no_frame(type(exc).__name__)
            return
        self._frame, self.freezing = frame, False
        if self._is_closed():   # человек успел закрыть выделение
            self._drop_frame()
            return
        frame.tiles = frame_tiles(frame.width, frame.height, self._to_frame(QRect(QCursor.pos(), QSize(1, 1))).center().y())
        frame.waiting = set(range(len(frame.tiles)))
        for i, tile in enumerate(frame.tiles):
            self._ask(tile, i)
        self.frozen.emit()
        if self._frame is frame and not self._wanted.isEmpty():   # область выделена раньше, чем пришёл кадр
            self._ask_wanted()

    @_slot("QDBusError", "QDBusMessage")
    def _freeze_err(self, error, _msg):
        self._no_frame(error.name(), silent=error.name() in NO_REPLY)

    def _no_frame(self, why: str, silent: bool = False):
        """silent: Shell завис на 20 с, другие пути ведут к нему же. Снимок целиком просится, только пока на экране нет
        окна выделения: иначе оно попало бы в снимок."""
        if silent or self.covered:
            print(f"Дополнение ClipSD не дало кадр стола ({why}), снимка нет", flush=True)
            self.freezing = False
            self._failed(tr("grab.wayland_failed"))
        else:
            if why != "org.freedesktop.DBus.Error.UnknownMethod":   # старое дополнение: это не сбой
                print(f"Дополнение ClipSD не дало кадр стола ({why}), прошу снимок целиком", flush=True)
            self._ext()

    def _to_frame(self, rect: QRect) -> QRect:
        """Прямоугольник Qt (глобальные точки) в точках кадра, с запасом в 2 точки на округление."""
        virtual, frame = virtual_geometry(), self._frame
        k = frame.width / max(1, virtual.width())   # тот же масштаб, что получит готовый снимок (_scaled)
        x0, y0 = math.floor((rect.x() - virtual.x()) * k) - 2, math.floor((rect.y() - virtual.y()) * k) - 2
        x1 = math.ceil((rect.x() + rect.width() - virtual.x()) * k) + 2
        y1 = math.ceil((rect.y() + rect.height() - virtual.y()) * k) + 2
        return QRect(x0, y0, x1 - x0, y1 - y0)

    def _ask(self, part: QRect, index: int, attempt: int = 1, urgent: bool = False, want_no: int = None):
        """want_no: для какой по счёту области вырезан кусок (повтор просьбы остаётся за прежней)."""
        job = _ExtFile("GrabFrozen", [self._frame.id, part.x(), part.y(), part.width(), part.height(), urgent],
                       part.size(), TILE_WAIT_MS)
        self._frame.jobs[job] = (part, index, attempt, self._want_no if want_no is None else want_no)
        job.done.connect(self._tile_done)
        job.start(self.bus)

    def _ask_wanted(self):
        """Вне очереди попросить ровно нужную область из полос, которых ещё нет. Первые parallel просьб дополнение уже
        сжимает: они придут раньше срочных, второй раз не просятся."""
        frame, area = self._frame, self._to_frame(self._wanted)
        now = {index for _part, index, _n, _w in list(frame.jobs.values())[:frame.parallel]}
        for i in sorted(frame.waiting - now):
            part = frame.tiles[i].intersected(area)
            if not part.isEmpty():
                self._ask(part, i, urgent=True)

    def _needed(self) -> set:
        """Номера полос, без которых снимок отдавать рано."""
        frame = self._frame
        if self._wanted.isEmpty():
            return frame.waiting
        area = self._to_frame(self._wanted)
        return {i for i in frame.waiting - frame.cut if frame.tiles[i].intersects(area)}

    def _tile_done(self, job, image):
        frame = self._frame
        if frame is None or job not in frame.jobs:
            return   # снимок уже отдан или отменён
        part, index, attempt, want_no = frame.jobs.pop(job)
        if image is not None:
            painter = QPainter(frame.image)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.drawImage(part.topLeft(), image)
            painter.end()
            if part == frame.tiles[index]:
                frame.waiting.discard(index)
            elif want_no == self._want_no:   # вырезано для этой области, а не для прежней
                frame.cut.add(index)
        elif index in self._needed():
            if attempt >= TILE_TRIES or job.error:
                # Снимок целиком здесь уже не просится: на экране окно выделения ClipSD, оно попало бы в кадр
                print(f"Кусок кадра от дополнения ClipSD не получен {job.error}".rstrip(), flush=True)
                self._drop_frame()
                self._failed(tr("grab.wayland_failed"))
                return
            self._ask(part, index, attempt + 1, True, want_no)
        if not self._needed():
            self._deliver()

    def _deliver(self):
        pixmap = _scaled(QPixmap.fromImage(self._frame.image))
        self._drop_frame()
        self._ready(pixmap)

    def _drop_frame(self):
        frame, self._frame = self._frame, None
        if frame is None:
            return
        for job in frame.jobs:
            job.drop()
        self.bus.send(_ext_message("Release", frame.id))   # видеопамять кадра в Shell свободна

    # --- дополнение ClipSD внутри GNOME Shell (GNOME 50+): снимок целиком ------

    def _ext(self):
        """GNOME 50 закрыл org.gnome.Shell.Screenshot для org.gnome.Screenshot, портал без фокуса не спрашивает
        доступ. Снимок делает расширение ClipSD (clipsd@clipsd.github.io или прежнее, метод Grab); его нет или старое: прежний путь."""
        if self._is_closed():
            return
        self._whole()
        self._grab = _ExtFile("Grab", [])
        self._grab.done.connect(self._ext_done)
        self._grab.start(self.bus)

    def _ext_done(self, job, image):
        self._grab = None
        if job.error:
            print(f"Расширение ClipSD не дало снимок ({job.error}), пробую GNOME Shell", flush=True)
        if image is None:
            self._fallback()
        else:
            self._ready(_scaled(QPixmap.fromImage(image)))

    def _whole(self):
        if self.freezing:
            self.freezing = False
            self.whole.emit()

    def _fallback(self):
        if self._is_closed():
            return
        if self.covered:   # Grab ответил отказом нескоро: окно выделения уже на экране и попало бы в снимок
            self._failed(tr("grab.wayland_failed"))
            return
        self._whole()
        if claim_shell_name():
            self._shell()
        else:
            self._portal()

    # --- GNOME Shell ---------------------------------------------------------

    def _shell(self):
        self.path = _temp_png()
        msg = QDBusMessage.createMethodCall("org.gnome.Shell.Screenshot", "/org/gnome/Shell/Screenshot",
                                            "org.gnome.Shell.Screenshot", "Screenshot")
        msg.setArguments([False, False, self.path])  # без курсора, без вспышки
        if not self.bus.callWithCallback(msg, self._shell_ok, self._shell_err, 20000):
            self._portal()

    @_slot("QDBusMessage")
    def _shell_ok(self, reply):
        args = reply.arguments()
        pixmap = _load(self.path) if args and args[0] else None
        if pixmap is None:
            self._portal()
        else:
            self._ready(pixmap)

    @_slot("QDBusError", "QDBusMessage")
    def _shell_err(self, error, _msg):
        print(f"GNOME Shell не дал снимок ({error.name()}), пробую портал")
        self._portal()

    # --- xdg-desktop-portal --------------------------------------------------

    def _portal(self):
        if self._is_closed():
            return
        if not self.bus.isConnected():
            self._external()
            return
        sender = self.bus.baseService().lstrip(":").replace(".", "_")
        token = f"clipshot{os.getpid()}_{next(_counter)}"
        self.request_path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
        self.bus.connect("org.freedesktop.portal.Desktop", self.request_path, "org.freedesktop.portal.Request",
                         "Response", self._portal_response)
        msg = QDBusMessage.createMethodCall("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
                                            "org.freedesktop.portal.Screenshot", "Screenshot")
        msg.setArguments(["", {"handle_token": token, "interactive": False}])
        if not self.bus.callWithCallback(msg, self._portal_sent, self._portal_err, 20000):
            self._external()

    @_slot("QDBusMessage")
    def _portal_sent(self, _reply):
        pass  # сам снимок придёт сигналом Response

    @_slot("QDBusError", "QDBusMessage")
    def _portal_err(self, error, _msg):
        print(f"Портал скриншотов недоступен ({error.name()})")
        self._external()

    @_slot("QDBusMessage")
    def _portal_response(self, msg):
        self.bus.disconnect("org.freedesktop.portal.Desktop", self.request_path, "org.freedesktop.portal.Request",
                            "Response", self._portal_response)
        code, results = (list(msg.arguments()) + [1, {}])[:2]
        uri = results.get("uri", "") if isinstance(results, dict) else ""
        # Портал кладёт файл в ~/Изображения — _load его удаляет.
        pixmap = _load(unquote(urlparse(uri).path)) if code == 0 and uri else None
        if pixmap is None:
            print(f"Портал скриншотов отказал (код {code})")
            self._external()
        else:
            self._ready(pixmap)

    # --- внешние утилиты -----------------------------------------------------

    def _external(self):
        if self._is_closed():
            return
        pixmap = grab_external()
        if pixmap is None:
            self._failed(tr("grab.wayland_failed"))
        else:
            self._ready(pixmap)


# --- область экрана раз за разом ------------------------------------------------

AREA_OLD_EXT = "old-extension"   # GNOME Wayland: дополнение ClipSD старее версии 4, поможет «Обновить»
AREA_NO_EXT = "no-extension"     # GNOME Wayland: дополнения нет или оно выключено, поможет «Установить»
AREA_WAYLAND = "wayland"         # Wayland без GNOME: снимать область раз за разом нечем
AREA_OUTSIDE = "outside"         # область не на экране
AREA_ERROR = "error"             # кадр не получился, следующий может получиться
AREA_WAIT_MS = 5000


def grab_area_qt(rect: QRect, hdr=None):
    """Область rect (глобальные точки Qt) через Qt: X11 и Windows. QImage с масштабом или None (не на экране).

    Область на одном мониторе: его родные пиксели. На нескольких: общий кадр в большем из их масштабов, места мимо
    экранов чёрные. hdr: {номер экрана: снимок монитора} для мониторов Windows с HDR (_hdr_shots)."""
    parts = []
    for i, screen in enumerate(QGuiApplication.screens()):
        geo = screen.geometry()
        part = rect.intersected(geo)
        if part.isEmpty():
            continue
        local = part.translated(-geo.topLeft())
        shot = (hdr or {}).get(i)
        if shot is not None:
            k = shot.devicePixelRatio()
            shot = shot.copy(QRect(round(local.x() * k), round(local.y() * k),
                                   max(1, round(local.width() * k)), max(1, round(local.height() * k))))
            shot.setDevicePixelRatio(k)
        else:
            shot = screen.grabWindow(0, local.x(), local.y(), local.width(), local.height())
        if shot.isNull():
            return None
        parts.append((part, shot))
    if not parts:
        return None
    if len(parts) == 1 and parts[0][0] == rect:
        image = parts[0][1].toImage()
        image.setDevicePixelRatio(image.width() / rect.width())
        return image
    ratio = max(shot.devicePixelRatio() for _part, shot in parts)
    image = QImage(QSize(max(1, round(rect.width() * ratio)), max(1, round(rect.height() * ratio))),
                   QImage.Format.Format_RGB32)
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.black)
    painter = QPainter(image)
    for part, shot in parts:
        painter.drawPixmap(QRect(part.topLeft() - rect.topLeft(), part.size()), shot)
    painter.end()
    return image


def area_to_stage(rect: QRect, monitors, screens) -> QRect:
    """Область Qt (глобальные точки) -> точки стола GNOME Shell. Обратное к windows.map_monitor_rect: под XWayland
    сетки Shell и Qt расходятся (дробный и разный масштаб), пересчёт идёт внутри своего монитора, мониторы
    сопоставляются слева направо, сверху вниз. Область на нескольких мониторах: каждый угол по своему монитору."""
    screens = sorted(screens, key=lambda s: (s.geometry().x(), s.geometry().y()))
    monitors = sorted(monitors, key=lambda m: (m["x"], m["y"]))
    if not screens or len(screens) != len(monitors):
        return QRect()

    def corner(x: int, y: int, back: int):
        """back=1: правый нижний угол, точка сразу за последней: монитор ищется по самой последней точке."""
        for screen, m in zip(screens, monitors):
            g = screen.geometry()
            if g.contains(QPoint(x - back, y - back)):
                return (m["x"] + (x - g.x()) * m["w"] / g.width(), m["y"] + (y - g.y()) * m["h"] / g.height())
        return None
    first = corner(rect.x(), rect.y(), 0)
    last = corner(rect.x() + rect.width(), rect.y() + rect.height(), 1)
    if first is None or last is None:
        return QRect()
    x0, y0, x1, y1 = round(first[0]), round(first[1]), round(last[0]), round(last[1])
    return QRect(x0, y0, max(1, x1 - x0), max(1, y1 - y0))


class AreaGrabber(QObject):
    """Снимок одной области экрана много раз подряд, для длинного снимка (1.37). Вспышки, звука и окон нет.

    Как пользоваться:

        g = AreaGrabber(rect, parent)        # rect: глобальные точки Qt, как у QScreen.geometry()
        g.prepared.connect(on_prepared)      # str: "" можно снимать, иначе причина AREA_...
        g.ready.connect(on_shot)             # QImage: кадр области
        g.failed.connect(on_failed)          # str: причина AREA_..., кадра на этот вызов grab() не будет
        g.prepare()                          # необязательно: узнать заранее, умеет ли система
        g.grab()                             # просить кадр; звать снова из on_shot или по таймеру раз в 100-200 мс
        g.stop()                             # конец: сигналов больше нет, объект удаляется сам

    Правила:
    - grab() не ждёт: ответ всегда приходит позже сигналом ready или failed, ровно один на каждый grab(), который
      вернул True. False: прошлый кадр ещё в работе (busy) или был stop(); кадры не копятся.
    - Кадр взят в самом начале вызова. Время от grab() до ready в last_ms, по нему видно, как часто получается снимать.
      X11 и Windows: единицы миллисекунд. GNOME Wayland: Shell сжимает PNG, время зависит от площади и содержимого
      (замер GNOME 50: 800x600 с текстом 30-60 мс, с фотографией 200-300 мс; столбец 64x900 меньше 10 мс, им можно
      часто проверять, сдвинулась ли страница, а целый кадр брать только после сдвига).
    - Кадр: QImage с devicePixelRatio (точек кадра на точку rect), поэтому логический размер равен rect. Размер кадра
      при той же области не меняется, пока не меняются мониторы. На мониторе GNOME с масштабом края округляются до
      целой точки стола Shell: сдвиг от rect до 1 пикселя, у всех кадров одинаковый. Окна ClipSD над областью в кадр
      попадают: рамку и кнопки рисовать снаружи rect.
    - Причины: AREA_OLD_EXT и AREA_NO_EXT (GNOME Wayland: нужно дополнение ClipSD версии 4, предложить
      app.update_gnome_extension()), AREA_WAYLAND (другой рабочий стол на Wayland, не умеет совсем), AREA_OUTSIDE
      (область не на экране), AREA_ERROR (разовый сбой, можно звать grab() снова). После первых трёх повторять незачем:
      они же остаются в unavailable.
    - area_unavailable(): то же без объекта и без ожидания, но грубо: "" ещё не значит, что дополнение не старое.
    - set_rect(rect): другая область со следующего grab()."""

    prepared = pyqtSignal(str)
    ready = pyqtSignal(QImage)
    failed = pyqtSignal(str)

    def __init__(self, rect: QRect, parent=None):
        super().__init__(parent)
        self.rect = QRect(rect)
        self.unavailable = area_unavailable()
        self.busy = False
        self.last_ms = 0
        self._bus = QDBusConnection.sessionBus() if QDBusConnection is not None else None
        self._monitors = None     # мониторы Shell для area_to_stage
        self._screens = None      # расположение экранов Qt, для которого они спрошены
        self._after = []          # что сделать, когда ответ ListMonitors придёт
        self._hdr = None          # Windows: есть ли мониторы с HDR (спрашивается один раз)
        self._job = None
        self._stopped = False
        self._t0 = 0.0

    def set_rect(self, rect: QRect) -> None:
        self.rect, self._hdr = QRect(rect), None

    def prepare(self) -> None:
        self._with_monitors(lambda: self.prepared.emit(self.unavailable))

    def grab(self) -> bool:
        if self.busy or self._stopped:
            return False
        self.busy, self._t0 = True, time.monotonic()
        self._with_monitors(self._shoot)
        return True

    def stop(self) -> None:
        self._stopped = True
        self._after = []
        if self._job is not None:
            self._job.drop()   # файл кадра уберёт сам вызов
        self.deleteLater()

    # --- внутреннее ---

    def _layout(self) -> tuple:
        return tuple((s.geometry().getRect(), s.devicePixelRatio()) for s in QGuiApplication.screens())

    def _with_monitors(self, then) -> None:
        """then() не сразу, а из цикла событий: на GNOME Wayland после ответа дополнения о мониторах."""
        if self.unavailable or not is_wayland() or (self._monitors is not None and self._screens == self._layout()):
            QTimer.singleShot(0, lambda: None if self._stopped else then())
            return
        self._after.append(then)
        if len(self._after) == 1 and not self._bus.callWithCallback(_ext_message("ListMonitors"), self._mon_ok,
                                                                    self._mon_err, AREA_WAIT_MS):
            QTimer.singleShot(0, lambda: self._mon_done(AREA_NO_EXT))

    def _mon_done(self, reason: str = "") -> None:
        self.unavailable = reason
        after, self._after = self._after, []
        for then in after:
            if not self._stopped:
                then()

    @_slot("QDBusMessage")
    def _mon_ok(self, reply):
        try:
            data = json.loads(reply.arguments()[0])
            self._monitors = [{k: int(m[k]) for k in ("x", "y", "w", "h")} for m in data["monitors"]]
            self._screens = self._layout()
        except (IndexError, KeyError, TypeError, ValueError):
            self._monitors = None
        self._mon_done()

    @_slot("QDBusError", "QDBusMessage")
    def _mon_err(self, error, _msg):
        self._monitors = None
        if error.name() in NO_REPLY:
            self._mon_done()   # Shell занят: этот кадр не получится (_shoot), следующий может получиться
            return
        # UnknownMethod приходит и от старого дополнения, и когда дополнения нет: различает описание объекта
        msg = QDBusMessage.createMethodCall(EXT_SERVICE, EXT_PATH, "org.freedesktop.DBus.Introspectable", "Introspect")
        if error.name() != UNKNOWN_METHOD or not self._bus.callWithCallback(msg, self._about_ok, self._about_err, 1000):
            self._mon_done(AREA_NO_EXT)

    @_slot("QDBusMessage")
    def _about_ok(self, reply):
        from .windows import EXT_OLD, ext_state_from_introspect, ext_state_on_disk
        args = reply.arguments()
        state = ext_state_on_disk(ext_state_from_introspect(args[0] if args else ""))
        self._mon_done(AREA_OLD_EXT if state == EXT_OLD else AREA_NO_EXT)

    @_slot("QDBusError", "QDBusMessage")
    def _about_err(self, _error, _msg):
        self._mon_done(AREA_NO_EXT)

    def _shoot(self) -> None:
        if self.unavailable:
            self._result(None, self.unavailable)
        elif not is_wayland():
            image = grab_area_qt(self.rect, self._hdr_parts())
            self._result(image, AREA_ERROR if self.rect.intersects(virtual_geometry()) else AREA_OUTSIDE)
        elif self._monitors is None:
            self._result(None, AREA_ERROR)
        else:
            area = area_to_stage(self.rect, self._monitors, QGuiApplication.screens())
            if area.isEmpty():
                self._monitors = None   # мониторы Shell и Qt разошлись (как раз подключают экран): спросить заново
                self._result(None, AREA_OUTSIDE)
                return
            self._job = _ExtFile("GrabArea", [area.x(), area.y(), area.width(), area.height()], wait_ms=AREA_WAIT_MS)
            self._job.done.connect(self._shot)
            self._job.start(self._bus)

    def _hdr_parts(self) -> dict:
        """Windows: снимки мониторов с HDR, только тех, где область. Нет таких: второй раз не спрашивается."""
        if self._hdr is False:
            return {}
        screens = QGuiApplication.screens()
        mine = [i for i, screen in enumerate(screens) if screen.geometry().intersects(self.rect)]
        shots = _hdr_shots([screens[i] for i in mine])
        if self._hdr is None:
            self._hdr = bool(shots)
        return {mine[k]: shot for k, shot in shots.items()}

    def _shot(self, _job, image) -> None:
        self._job = None
        if image is not None:
            image.setDevicePixelRatio(image.width() / max(1, self.rect.width()))
        self._result(image, AREA_ERROR)

    def _result(self, image, reason: str) -> None:
        if self._stopped:
            return
        self.busy = False
        self.last_ms = round((time.monotonic() - self._t0) * 1000)
        if image is None:
            self.failed.emit(reason)
        else:
            self.ready.emit(image)


def area_unavailable() -> str:
    """Почему AreaGrabber здесь не сможет работать ("" = может, а на GNOME Wayland решит версия дополнения)."""
    if not is_wayland():
        return ""
    if QDBusConnection is None or "GNOME" not in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
        return AREA_WAYLAND
    return ""
