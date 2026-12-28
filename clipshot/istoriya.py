# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later. Распространяется по лицензии GNU GPL v3 или более поздней,
# без каких-либо гарантий; полный текст: файл LICENSE или <https://www.gnu.org/licenses/gpl-3.0.html>.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""История снимков (1.37): хранилище. Окно лежит в istoriya_ui.py.

Что показывает история. Файлы папки автосохранения с именами ClipSD (Screenshot_ДАТА_ВРЕМЯ.png/.jpg). Второй копии
снимков нет: удалили файл в проводнике, его нет и в истории; старые снимки видны сразу после обновления.

Правки. Когда снимок с пометками скопирован, сохранён, закреплён или напечатан, редактор обновляет файл готовой
картинкой, а сюда рядом кладёт запись: исходная картинка и пометки. Из истории такой снимок открывается с теми же
пометками, их можно двигать, менять и удалять. Нет записи (снимок без пометок, правки выключены в настройках, файл с
тех пор изменила другая программа): открывается сама картинка.

Закрытое остаётся закрытым. Размытие, «Скрыть личные данные», залитые фигуры, наклейки и вставленные картинки (то же
правило, что в hidden_text.covers) вплавляются в исходную картинку записи, и пометки под ними тоже; за формой снимка
исходник закрашивается. То, что человек закрыл, на диск второй раз не пишется, поэтому закраску из истории снять
нельзя. Стрелки, текст, номера, рамки, линии и маркер остаются правимыми.

Где лежит: папка history рядом с recovery (Linux ~/.config/clipsd, Windows %LOCALAPPDATA%\\ClipSD), права 0700, файлы
0600. Каждая запись это <ключ>.json и картинка, имя которой записано в JSON. Файл снимка обновлён: прежняя запись
убирается сразу, до того как готова новая (в прежней могло быть открыто то, что человек только что закрасил), затем
пишется картинка, последним атомарно JSON. Обрыв на любом шаге не даёт пару из разных правок.
Уборка: запись без файла снимка или к другому файлу (снимок переписала другая программа), старше KEEP_DAYS дней или
сверх KEEP_BYTES (сначала самые старые). Папку снимков удалили целиком: записи тоже убираются; диск с ней вынули:
остаются (_missing). Сами снимки человека программа не удаляет никогда.

Поиск по тексту (выключен, пока человек не включит): слова со снимков читает то же распознавание, что «Копировать
текст», на этом компьютере, без интернета; указатель text.json в той же папке. Выключили: файл удаляется. Когда читать,
решает istoriya_chtenie.py, формы слов в slova.py. Вместе со словами хранится, где они на снимке: окно показывает, что
именно нашлось (istoriya_prosmotr.py).
"""
import array
import base64
import contextlib
import datetime
import functools
import hashlib
import json
import math
import os
import re
import sys
import threading
import time
import uuid
from pathlib import Path

from . import hidpi

NAME_RE = re.compile(r"^Screenshot_(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})-(\d{2})(?:_(\d+))?\.(png|jpe?g)$", re.IGNORECASE)
VERSION = 1
KEEP_DAYS = 180
KEEP_BYTES = 300 * 1024 * 1024
ORPHAN_S = 3600                 # картинка без записи старше часа: остаток обрыва, а не запись, которая идёт сейчас
PNG_MAX_PIXELS = 12_000_000     # файл снимка JPEG и точек больше этого: исходник записи тоже JPEG (95), PNG весил бы
                                # десятки МБ; фото с телефона всегда JPEG, снимок экрана в PNG всегда без потерь
CLEANUP_EVERY = 6 * 3600        # программа работает неделями: уборка и после записи, не чаще этого (секунд)
CLEANUP_SLACK = 0.9             # сверх объёма: убрать с запасом, чтобы не убирать после каждой записи
NET_FOLDERS = "/run/user/"      # здесь GNOME (gvfs) и KDE (kio-fuse) показывают сетевые папки
SCRIBBLE_TURNS = 2.5            # карандаш прошёл по одному месту столько раз (длина к большей стороне)
SCRIBBLE_SHARE = 0.4            # и закрыл столько площади: это зачёркивание, а не рисунок
THICK_LINE = 12                 # линия такой толщины закрывает строку текста под собой
FLAT_SPREAD = 24                # ровный фон: яркость каждого цвета гуляет не больше
TEXT_LIMIT = 6000               # знаков текста одного снимка в указателе (длинного: с каждой его полосы)
TEXT_MAX = 60_000               # и всего с одного снимка
TEXT_STRIP = 3000               # длинный снимок читается полосами такой высоты: целиком он не успел бы за срок
TEXT_OVERLAP = 80               # строка на стыке полос попадает целиком хотя бы в одну
TEXT_WRITE_S = 30               # указатель пополняется с каждым снимком, а на диск целиком пишется не чаще этого
BIG_PIXELS = 20_000_000         # снимки крупнее читаются по одному: каждый занимает в памяти сотню мегабайт
DPM_100 = 96.0 / 0.0254         # плотность снимка с экрана 100 % (hidpi.dots_per_meter)

_lock = threading.RLock()       # записи истории пишутся в фоне по одной; чтение и удаление ждут
_queue = {}                     # ключ записи: последнее задание; более раннее для того же снимка не нужно
_worker = None
_cleaned = time.monotonic()     # когда убирали в прошлый раз
_text = None                    # указатель поиска в памяти; None: ещё не читали с диска
_text_turn = 0                  # растёт, когда указатель удаляют: чтение, начатое раньше, в новый уже не пишет
_text_dirty = False             # память новее диска: допишет фоновый поток
_text_written = 0.0             # когда указатель писали на диск
_tidy_due = False               # уборку попросили (через минуту после запуска): её делает фоновый поток
_sizes = {}                     # {имя json: (время, его размер, размер снимка)}: список окна не читает каждую запись заново
_slow = set()                   # (путь, размер, время) снимков, которые не прочитались за срок: ждут следующей уборки
_leaving = False                # программа выходит: дописать правки, уборка подождёт следующего запуска


# --- где лежит ---------------------------------------------------------------------------------------------------

def folder() -> Path:
    from . import paths
    if sys.platform == "win32":   # не в Roaming: картинки не должны ездить за профилем по сети
        from .errorlog import data_folder
        return data_folder() / "history"
    return paths.config_file().parent / "history"


def _ensure_folder() -> Path:
    path = folder()
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def enabled(config) -> bool:
    """Хранить правки для продолжения (настройка history_edits)."""
    return bool((config or {}).get("history_edits", True))


def shots_folder(config) -> str:
    from .app import DEFAULTS
    return os.path.expanduser((config or {}).get("auto_save_dir") or DEFAULTS["auto_save_dir"])


def key_of(path) -> str:
    return hashlib.sha256(os.path.normcase(os.path.abspath(str(path))).encode("utf-8", "surrogatepass")).hexdigest()[:32]


# --- список снимков ----------------------------------------------------------------------------------------------

class Entry:
    """Один снимок истории."""

    __slots__ = ("path", "name", "when", "size", "mtime_ns", "editable")

    def __init__(self, path, name, when, size, mtime_ns, editable=False):
        self.path, self.name, self.when = path, name, when
        self.size, self.mtime_ns, self.editable = size, mtime_ns, editable

    def __repr__(self):
        return f"Entry({self.name!r})"


def parse_name(name: str):
    """(дата и время, номер в секунде) из имени файла снимка или None."""
    m = NAME_RE.match(name)
    if not m:
        return None
    try:
        return datetime.datetime(*(int(v) for v in m.groups()[:6])), int(m.group(7) or 1)
    except ValueError:
        return None


def scan(directory) -> list:
    """Снимки папки, новые первыми. Пустые файлы (имя занято, запись ещё идёт) пропускаются."""
    found = []
    try:
        with os.scandir(directory) as it:
            for item in it:
                parsed = parse_name(item.name)
                if parsed is None:
                    continue
                try:
                    if not item.is_file():
                        continue
                    st = item.stat()
                except OSError:
                    continue
                if st.st_size <= 0:
                    continue
                found.append((parsed, Entry(item.path, item.name, parsed[0], st.st_size, st.st_mtime_ns)))
    except OSError:
        return []
    found.sort(key=lambda pair: (pair[0], pair[1].name), reverse=True)
    entries = [entry for _key, entry in found]
    have = _known_keys()
    for entry in entries:
        entry.editable = have.get(key_of(entry.path)) == entry.size
    return entries


def _known_keys() -> dict:
    """{ключ: размер файла снимка в записи}: быстрая отметка «можно править»; содержимое сверяет load()."""
    global _sizes
    with _lock:   # записи, которые сейчас пишутся
        out = {key: job[1].get("size") for key, job in _queue.items()}
    known = {}
    try:
        with os.scandir(folder()) as it:
            for item in it:
                stem, ext = os.path.splitext(item.name)
                if ext != ".json" or len(stem) != 32:
                    continue
                try:
                    st = item.stat()
                except OSError:   # запись убирают прямо сейчас
                    continue
                mark = (st.st_mtime_ns, st.st_size)
                old = _sizes.get(item.name)
                if old is None or old[:2] != mark:
                    old = mark + ((_read_json(item.path) or {}).get("size"),)
                known[item.name] = old
                if old[2] is not None:
                    out.setdefault(stem, old[2])
    except OSError:
        return out
    _sizes = known
    return out


def _read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("v") == VERSION else None


# --- закрытое вплавляется ----------------------------------------------------------------------------------------

def scribbled(shape) -> bool:
    """Карандаш или линия, которыми зачеркнули: под ними могли спрятать пароль или номер."""
    from . import hidden_text
    from .shapes import FLINE, LINE, PENCIL
    if shape.kind not in (PENCIL, LINE, FLINE) or shape.color.alpha() < hidden_text.MIN_ALPHA:
        return False
    width = shape.pen_width
    if width >= THICK_LINE:
        return True
    xs, ys = [pt.x() for pt in shape.points], [pt.y() for pt in shape.points]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    length = sum(math.hypot(b.x() - a.x(), b.y() - a.y()) for a, b in zip(shape.points, shape.points[1:]))
    return length > SCRIBBLE_TURNS * max(w, h, 1.0) and length * width > SCRIBBLE_SHARE * (w + width) * (h + width)


def _solid_callout(shape) -> bool:
    from . import hidden_text
    from .shapes import CALLOUT
    return shape.kind == CALLOUT and shape.color.alpha() >= hidden_text.MIN_ALPHA


def lies_on_detail(shape, base) -> bool:
    """Сноска, под блоком которой не ровный фон: под ней текст или картинка, в исходнике их быть не должно. На пустом
    месте страницы сноска остаётся правимой."""
    from PyQt6.QtCore import QRect
    from PyQt6.QtGui import QImage
    if not _solid_callout(shape):
        return False
    k, box = base.devicePixelRatio() or 1.0, shape.callout_box()
    area = QRect(math.floor(box.x() * k), math.floor(box.y() * k), math.ceil(box.width() * k) + 1,
                 math.ceil(box.height() * k) + 1).intersected(base.rect())
    if area.isEmpty():
        return False
    part = base.copy(area).convertToFormat(QImage.Format.Format_RGB32)
    bits = part.constBits()
    bits.setsize(part.sizeInBytes())
    data = bytes(bits)      # в RGB32 строки идут без промежутков
    return any(max(data[c::4]) - min(data[c::4]) > FLAT_SPREAD for c in range(3))


def bake(base, shapes, form=None, background="#ffffff"):
    """(исходник без закрытого, правимые пометки). Закрывающие фигуры и пометки под ними рисуются в картинку теми же
    методами, что готовый снимок; за формой снимка картинка закрашивается. Пометки целиком за краем снимка (отрезаны
    «Обрезкой») или за его формой отбрасываются: на снимке их нет."""
    from PyQt6.QtGui import QColor, QImage, QPainter, QPainterPathStroker
    from . import forma, hidden_text
    size = base.deviceIndependentSize()
    whole = _whole(size)
    shapes = [s for s in shapes if s.bounding_rect().intersects(whole.boundingRect())]
    covers = {i for i, s in enumerate(shapes) if hidden_text.covers([s]) or scribbled(s) or lies_on_detail(s, base)}
    if covers:
        rects = [s.bounding_rect().adjusted(-2, -2, 2, 2) for s in shapes]
        blocks = {i: s.callout_box() for i, s in enumerate(shapes) if _solid_callout(s)}
        grown = True
        while grown:   # пометка под вплавленной тоже вплавляется: иначе её текст лежал бы в записи, а сама она всплыла бы.
            grown = False   # И сноска над вплавленной: под её блоком теперь часть картинки
            for i in range(len(shapes)):
                if i not in covers and any(rects[i].intersects(rects[j]) if j > i else
                                           i in blocks and blocks[i].intersects(rects[j]) for j in covers):
                    covers.add(i)
                    grown = True
    shaped = form is not None and not form.is_rect
    if not covers and not shaped:
        return QImage(base), list(shapes)
    out = base.copy()
    out.setDevicePixelRatio(base.devicePixelRatio())
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    for i, shape in enumerate(shapes):
        if i in covers:
            shape.paint(p, base)
    rest = [s for i, s in enumerate(shapes) if i not in covers]
    if shaped:
        contour = forma.path(form, size.width(), size.height())
        stroker = QPainterPathStroker()
        stroker.setWidth(4.0)   # край формы сглажен: у самой границы картинка остаётся
        keep = contour.united(stroker.createStroke(contour))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.fillPath(whole.subtracted(keep), QColor(background))
        box = forma.frame(form, size.width(), size.height())
        rest = [s for s in rest if s.bounding_rect().intersects(box)]
    p.end()
    return out, rest


def _whole(size):
    from PyQt6.QtCore import QRectF
    from PyQt6.QtGui import QPainterPath
    path = QPainterPath()
    path.addRect(QRectF(0, 0, size.width(), size.height()))
    return path


# --- запись ------------------------------------------------------------------------------------------------------

def _device(path):
    """Номер диска, на котором лежит папка снимка: по нему удалённая папка отличается от вынутого диска (_missing)."""
    try:
        return os.stat(os.path.dirname(os.path.abspath(path))).st_dev
    except OSError:
        return None


def _digest(path) -> tuple:
    h, size = hashlib.sha256(), 0
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def remember(path, canvas, config, photo=False, quality=None) -> bool:
    """Файл снимка только что обновлён готовой картинкой: положить рядом исходник и пометки. Зовётся в потоке окна:
    здесь только вплавление закрытого и сверка файла (миллисекунды), картинка кодируется и пишется в фоне.
    photo и quality: фото с телефона (пиксели не уменьшаются под экран) и качество его JPEG."""
    from PyQt6.QtGui import QImage
    from .app import Clipshot
    from .shapes import shape_to_dict
    path = str(path)
    try:
        forget_text(path)   # слова прежней картинки (до закраски) уходят из поиска
        drop(path)          # и прежняя запись: её исходник мог быть без закраски, а новая может не записаться
        if not enabled(config) or parse_name(os.path.basename(path)) is None:
            return False
        base, rest = bake(canvas.base, canvas.shapes, canvas.form, canvas.background)
        digest, size = _digest(path)
        info = {"v": VERSION, "file": os.path.abspath(path), "size": size, "mtime_ns": os.stat(path).st_mtime_ns,
                "sha256": digest, "saved": time.time(), "dev": _device(path),
                "dpr": float(base.devicePixelRatio() or 1.0), "shapes": [shape_to_dict(s) for s in rest],
                "form": Clipshot._form_to_dict(canvas.form), "deco": deco_to_dict(canvas.deco),
                "photo": bool(photo), "quality": quality}
        _enqueue(key_of(path), QImage(base), info)
    except Exception as exc:   # noqa: BLE001 - история не должна мешать копированию и сохранению
        print(f"История: запись не подготовлена: {exc}", flush=True)
        return False
    return True


def _enqueue(key, image, info):
    with _lock:
        _queue[key] = (image, info)
        _wake()


def _wake():
    """Фоновый поток записи. Зовётся с _lock."""
    global _worker
    if _worker is None or not _worker.is_alive():
        _worker = threading.Thread(target=_work, name="clipsd-history", daemon=True)
        _worker.start()


def _work():
    """Картинки сжимаются и пишутся без _lock: окно их не ждёт. Сбой на одном снимке поток не останавливает: иначе
    остальные ждали бы записи до следующего запуска."""
    global _worker, _tidy_due
    while True:
        with _lock:
            if not _queue and not _text_dirty and (not _tidy_due or _leaving):
                _worker = None
                return
        saved = _save_next()
        if not saved and _text_dirty:
            try:
                _write_text()
            except Exception as exc:   # noqa: BLE001
                print(f"История: указатель поиска не записан: {type(exc).__name__}: {exc}", flush=True)
        if saved or _tidy_due:
            _tidy()


def _save_next() -> bool:
    """Записать одну правку из очереди. False: очередь пуста."""
    with _lock:
        key = next(iter(_queue), None)
        if key is None:
            return False
        image, info = _queue[key]
    try:
        _save(key, image, info)
    except Exception as exc:   # noqa: BLE001
        print(f"История: запись не удалась: {type(exc).__name__}: {exc}", flush=True)
        with _lock:
            if _queue.get(key, (None, None))[1] is info:
                del _queue[key]
    return True


def _save(key, image, info):
    name = _write_image(key, *_encode(image, info))
    with _lock:
        job = _queue.get(key)
        if job is None or job[1] is not info:   # пришла новая правка, снимок удалили или правки выключили
            if name:
                _unlink(folder() / name)
            return
        del _queue[key]
        if name:
            _write_record(key, name, info)


def tidy_later():
    """Уборка в фоновом потоке: сверка тысяч снимков окно не задерживает."""
    global _tidy_due
    with _lock:
        _tidy_due = True
        _wake()


class _Leaving(Exception):
    """Программа выходит: уборка бросается на полпути."""


def _urgent_first():
    """Фоновая уборка сверяет сотни файлов (на сетевой папке это минуты): только что сохранённая правка пишется
    посреди неё, выход из программы её не ждёт."""
    if threading.current_thread() is not _worker:
        return
    while _save_next():
        pass
    if _leaving:
        raise _Leaving


def _tidy():
    global _tidy_due
    with _lock:
        due, _tidy_due = _tidy_due, False
    try:
        if due or time.monotonic() - _cleaned > CLEANUP_EVERY or used_bytes() > KEEP_BYTES:
            cleanup()
    except _Leaving:
        pass
    except Exception as exc:   # noqa: BLE001
        print(f"История: уборка не удалась: {exc}", flush=True)


def flush(timeout: float = 5.0, leaving: bool = False) -> bool:
    """Дождаться записи (выход из программы, тесты). leaving: программа выходит, уборка бросается на полпути. False: не
    успели за timeout или поток умер, ничего не дописав: выход из программы ждать его вечно не должен."""
    global _leaving
    end, _leaving = time.monotonic() + timeout, leaving
    with _lock:
        if _text_dirty:   # прочитанные слова ждали своей очереди на запись
            _wake()
    try:
        while True:
            worker = _worker
            if worker is None:
                return True
            worker.join(max(0.0, end - time.monotonic()))
            if worker.is_alive() or worker is _worker:
                return False
    finally:
        _leaving = False


def _encode(image, info) -> tuple:
    from PyQt6.QtCore import QBuffer, QIODevice
    from . import forma
    jpeg = str(info.get("file")).lower().endswith((".jpg", ".jpeg"))
    lossy = (info.get("photo") or (jpeg and image.width() * image.height() > PNG_MAX_PIXELS)) \
        and not forma.has_transparency(image)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    ok = image.save(buf, "JPG", 95) if lossy else image.save(buf, "PNG")
    return (bytes(buf.data()) if ok else b""), ("jpg" if lossy else "png")


def _write_private(path: Path, data: bytes):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def _write_image(key, body: bytes, ext: str) -> str:
    """Имя записанной картинки или пустая строка."""
    if not body:
        return ""
    name = f"{key}-{uuid.uuid4().hex[:8]}.{ext}"
    root = None
    try:
        root = _ensure_folder()
        _write_private(root / name, body)
        return name
    except OSError as exc:
        print(f"История: запись не удалась: {exc}", flush=True)
        if root is not None:
            _unlink(root / name)
        return ""


def _write_record(key, name, info) -> bool:
    """JSON к уже записанной картинке name. Зовётся с _lock."""
    root = folder()
    part = root / f"{key}.{uuid.uuid4().hex[:8]}.part"
    try:
        old = _read_json(root / f"{key}.json")
        info["image"] = name
        _write_private(part, json.dumps(info, ensure_ascii=False).encode("utf-8"))
        hidpi.replace_file(part, root / f"{key}.json")
        if old and old.get("image") != name:
            _unlink(root / _safe_image(old))
        return True
    except OSError as exc:
        print(f"История: запись не удалась: {exc}", flush=True)
        _unlink(root / name)
        _unlink(part)
        return False


def _safe_image(data) -> str:
    """Имя картинки из записи: только файл этой же папки."""
    name = data.get("image")
    return name if isinstance(name, str) and re.fullmatch(r"[0-9a-f]{32}-[0-9a-f]{8}\.(png|jpg)", name) else "-"


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def drop(path) -> bool:
    """Убрать запись снимка (снимок удалили или правки больше не хранятся)."""
    key = key_of(path)
    with _lock:
        waiting = _queue.pop(key, None) is not None
        root = folder()
        data = _read_json(root / f"{key}.json")
        if data is None and not os.path.exists(root / f"{key}.json"):   # Path.exists без прав на папку бросает ошибку
            return waiting
        _unlink(root / f"{key}.json")
        if data is not None:
            _unlink(root / _safe_image(data))
        return True


# --- оформление (тень, рамка, поля) в словарь ----------------------------------------------------------------------

def deco_to_dict(deco):
    from . import ten_ramka
    if deco is None or not deco.active:
        return None
    return {k: getattr(deco, k) for k in ten_ramka._KEYS}


def deco_from_dict(d):
    from . import ten_ramka
    if not isinstance(d, dict):
        return None
    try:
        return ten_ramka.Deco(**{k: d[k] for k in ten_ramka._KEYS if k in d})
    except TypeError:
        return None


# --- открыть -----------------------------------------------------------------------------------------------------

class Opened:
    """Снимок из истории: картинка и, если есть запись, правимые пометки, форма и оформление."""

    __slots__ = ("image", "shapes", "form", "deco", "editable", "photo", "quality")

    def __init__(self, image, shapes=(), form=None, deco=None, editable=False, photo=False, quality=None):
        self.image, self.shapes, self.form = image, list(shapes), form
        self.deco, self.editable, self.photo, self.quality = deco, editable, photo, quality


def load(path):
    """Opened или None (файл не читается). Запись берётся, только если файл снимка тот же, что при её сохранении."""
    path = str(path)
    opened = _load_record(path)
    if opened is not None:
        return opened
    from PyQt6.QtGui import QImage
    image = QImage(path)
    if image.isNull():
        return None
    image.setDevicePixelRatio(ratio_from_density(image))
    return Opened(image)


def _load_record(path):
    from PyQt6.QtGui import QImage
    from .app import Clipshot
    from .shapes import shape_from_dict
    key = key_of(path)
    with _lock:
        try:
            if key in _queue:   # правку только что сохранили и сразу открыли: запись ещё пишется
                image, data = _queue[key]
                image = QImage(image)
            else:
                data = _read_json(folder() / f"{key}.json")
                image = None
            if data is None:
                return None
            digest, size = _digest(path)
            if (digest, size) != (data.get("sha256"), data.get("size")):
                return None   # файл с тех пор изменила другая программа: показать надо его, а не прежние правки
            if image is None:
                image = QImage(str(folder() / _safe_image(data)))
            if image.isNull():
                return None
            dpr = float(data.get("dpr") or 1.0)
            image.setDevicePixelRatio(dpr if 0.5 <= dpr <= 8.0 else 1.0)
            shapes = [shape_from_dict(d) for d in data.get("shapes") or []]
        except Exception as exc:   # noqa: BLE001 - запись испорчена: откроется сама картинка
            print(f"История: запись не прочитана: {exc}", flush=True)
            return None
    quality = data.get("quality")
    return Opened(image, shapes, Clipshot._form_from_dict(data.get("form")), deco_from_dict(data.get("deco")), True,
                  bool(data.get("photo")), quality if isinstance(quality, int) and 1 <= quality <= 100 else None)


def ratio_from_density(image) -> float:
    """Масштаб экрана, на котором сделан снимок, по плотности файла (hidpi пишет 96 dpi × масштаб): снимок с экрана
    150 % открывается в том же размере, а не в полтора раза крупнее."""
    dpm = image.dotsPerMeterX()
    ratio = round(dpm / DPM_100 * 20) / 20 if dpm > 0 else 1.0
    return ratio if 1.0 <= ratio <= 8.0 else 1.0


# --- уборка ------------------------------------------------------------------------------------------------------

def cleanup(now: float = None, keep_bytes: int = None, keep_days: int = None) -> int:
    """Убрать лишние записи (правки, не снимки) и слова снимков, которых больше нет. Возвращает, сколько записей убрано.
    Записи читаются и сверяются без _lock: сверка сотен файлов не держит «Скопировать»."""
    global _cleaned
    _cleaned = time.monotonic()
    _slow.clear()   # программа работает неделями: не успевший за срок снимок пробуется снова
    now = time.time() if now is None else now
    keep_bytes = KEEP_BYTES if keep_bytes is None else keep_bytes
    keep_days = KEEP_DAYS if keep_days is None else keep_days
    root = folder()
    try:
        files = [f for f in root.iterdir() if f.is_file() and not f.is_symlink()]
    except OSError:
        return 0
    gone, alive, used = 0, [], set()
    for f in files:
        if f.suffix != ".json" or len(f.stem) != 32:
            continue
        _urgent_first()
        data = _read_json(f)
        saved = _useless(f, data, now - keep_days * 86400)
        if saved is None:
            gone += _discard(f, data)
            continue
        image = root / _safe_image(data)
        used.add(image.name)
        try:
            alive.append((saved, f, data, image.stat().st_size + f.stat().st_size))
        except OSError:   # запись убрали или заменили прямо сейчас
            pass
    for f in files:
        if f.suffix in (".png", ".jpg", ".part") and f.name not in used:
            try:
                if now - f.stat().st_mtime > ORPHAN_S:
                    _unlink(f)
            except OSError:
                pass
    total = sum(item[3] for item in alive)
    enough = keep_bytes * CLEANUP_SLACK if total > keep_bytes else total
    for _saved, f, data, size in sorted(alive, key=lambda item: item[0]):
        if total <= enough:
            break
        gone += _discard(f, data)
        total -= size
    prune_text()
    return gone


def _useless(f, data, oldest: float):
    """Когда сохранена запись f, или None: она испорчена, старше oldest или её снимка больше нет."""
    if data is None:
        return None
    shot = str(data.get("file") or "")
    try:
        saved = float(data.get("saved") or 0)
    except (TypeError, ValueError):
        return None
    if not (saved >= oldest and (f.parent / _safe_image(data)).is_file()):   # NaN тоже сюда
        return None
    return None if _missing(shot, data.get("dev")) or _foreign(shot, data) else saved


def _discard(f, data) -> bool:
    """Убрать запись, если за время сверки её не заменила новая (у каждой записи своё имя картинки)."""
    with _lock:
        now = _read_json(f)
        if (now or {}).get("image") != (data or {}).get("image"):
            return False
        _unlink(f)
        if data is not None:
            _unlink(f.parent / _safe_image(data))
        return True


def _foreign(shot: str, data: dict) -> bool:
    """Файл снимка с тех пор переписан не ClipSD (например, закрашен в другой программе): правки к нему не подойдут, а
    исходник без закраски остался бы лежать. Время то же: файл тот же, иначе сверяется содержимое."""
    try:
        st = os.stat(shot)
        if st.st_size != data.get("size"):
            return True
        return st.st_mtime_ns != data.get("mtime_ns") and _digest(shot)[0] != data.get("sha256")
    except OSError:
        return False   # папка снимков сейчас недоступна


def rewritten(path) -> bool:
    """Файл снимка не тот, к которому сохранены правки: его переписала другая программа. Правок нет: сказать нечего."""
    data = _read_json(folder() / f"{key_of(path)}.json")
    try:
        return data is not None and _digest(path)[0] != data.get("sha256")
    except OSError:
        return False


def _missing(shot: str, dev=None) -> bool:
    """Снимок удалён. dev: номер диска, на котором лежала его папка (_device). Папка на месте и не пуста: удалён. Папки
    нет или она пуста: удалён, только если то, что от пути осталось, на том же диске; иначе это вынутый диск или сеть,
    и снимок не удалён, а не виден. Сетевые папки GNOME и KDE лежат в одной общей точке подключения внутри
    /run/user: номер диска у неё тот же и тогда, когда сама сетевая папка ещё не подключена."""
    if not shot or os.path.exists(shot):
        return not shot
    home = place = os.path.dirname(shot)
    while True:
        try:
            with os.scandir(place) as it:
                if place == home and next(it, None) is not None:
                    return True
            return dev is not None and os.stat(place).st_dev == dev \
                and not (place != home and place.startswith(NET_FOLDERS) and os.path.ismount(place))
        except (FileNotFoundError, NotADirectoryError):
            place, below = os.path.dirname(place), place
            if place == below:
                return False
        except OSError:   # нет прав, сеть не отвечает: судить не о чем
            return False


def used_bytes() -> int:
    """Сколько места занимают правки (указатель поиска не считается: уборка по объёму его не трогает)."""
    try:
        return sum(f.stat().st_size for f in folder().iterdir() if f.is_file() and f.name != TEXT_FILE)
    except OSError:
        return 0


def drop_all_edits() -> int:
    """Настройку «хранить правки» выключили: все записи убираются, снимки остаются."""
    n = 0
    with _lock:
        _queue.clear()
        root = folder()
        try:
            files = [f for f in root.iterdir() if f.is_file() and not f.name.startswith("text.")]
        except OSError:
            return 0
        for f in files:
            n += f.suffix == ".json"
            _unlink(f)
    return n


# --- поиск -------------------------------------------------------------------------------------------------------

TEXT_FILE = "text.json"


def text_enabled(config) -> bool:
    """Искать по словам на снимках. Распознавание выключено целиком: и по истории ничего не читается."""
    config = config or {}
    return bool(config.get("history_text", False)) and bool(config.get("ocr_enabled", True))


def _text_path() -> Path:
    return folder() / TEXT_FILE


def load_text() -> dict:
    """Указатель {путь снимка: [размер, время файла, текст, номер диска, рамки слов]}: копия, менять её можно свободно."""
    with _lock:
        return dict(_index())


def _index() -> dict:
    """Указатель в памяти; с диска читается один раз. Зовётся с _lock."""
    global _text
    if _text is None:
        try:
            data = json.loads(_text_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        # без рамок (None) читали пробные сборки 1.37: искать по словам можно, снимок перечитается
        _text = {k: (v + [None])[:5] for k, v in data.items() if isinstance(k, str) and isinstance(v, list)
                 and len(v) in (4, 5) and isinstance(v[2], str)} if isinstance(data, dict) else {}
    return _text


def _text_changed(later: bool = False) -> None:
    """Указатель изменён в памяти: на диск его пишет фоновый поток. later: не чаще раза в TEXT_WRITE_S. Зовётся с _lock."""
    global _text_dirty
    _text_dirty = True
    if not later or time.monotonic() - _text_written >= TEXT_WRITE_S:
        _wake()


def _write_text() -> None:
    global _text_dirty, _text_written
    with _lock:
        _text_dirty, turn, data = False, _text_turn, dict(_text or {})
        _text_written = time.monotonic()
    part = None
    try:
        if data:
            part = _ensure_folder() / f"text.{uuid.uuid4().hex[:8]}.part"
            _write_private(part, json.dumps(data, ensure_ascii=False).encode("utf-8"))
        with _lock:
            if turn != _text_turn:   # поиск по тексту выключили, пока указатель писался
                if part is not None:
                    _unlink(part)
            elif part is None:
                _unlink(_text_path())
            else:
                hidpi.replace_file(part, _text_path())
    except OSError as exc:
        print(f"История: указатель поиска не записан: {exc}", flush=True)
        if part is not None:
            _unlink(part)


def forget_text(*paths) -> None:
    """Снимки изменили или удалили: их слов в указателе больше нет."""
    with _lock:
        if _text is None and not os.path.exists(_text_path()):
            return
        index, gone = _index(), False
        for path in paths:
            gone = index.pop(os.path.abspath(str(path)), None) is not None or gone
        if gone:
            _folded.cache_clear()
            _text_changed()


def text_left() -> bool:
    """Прочитанные слова ещё есть на диске."""
    return os.path.exists(_text_path())


def drop_text() -> None:
    """Поиск по тексту выключили: указателя нет ни в памяти, ни на диске, и начатое чтение его не вернёт."""
    global _text, _text_turn
    with _lock:
        _text = {}
        _text_turn += 1
        _unlink(_text_path())
        if os.path.exists(_text_path()):   # Windows: файл кто-то держит; фоновый поток уберёт его чуть позже
            _text_changed()
    _folded.cache_clear()


def text_of(entry, index: dict) -> str:
    item = index.get(os.path.abspath(entry.path))
    return item[2] if item and item[0] == entry.size and item[1] == entry.mtime_ns else ""


def boxes_of(entry, index: dict) -> list:
    """Рамки слов text_of() в пикселях снимка: [(x, y, ширина, высота)] или [], если их нет."""
    text = text_of(entry, index)
    numbers = array.array("H")
    try:
        numbers.frombytes(base64.b64decode(index[os.path.abspath(entry.path)][4] or "" if text else ""))
    except (TypeError, ValueError):
        return []
    if sys.byteorder == "big":
        numbers.byteswap()
    return list(zip(*[iter(numbers)] * 4)) if len(numbers) == 4 * len(text.split()) else []


def _pack(numbers) -> str:
    """Рамки слов строкой: по два байта на число, младший первым."""
    out = array.array("H", (min(65535, max(0, round(v))) for v in numbers))
    if sys.byteorder == "big":
        out.byteswap()
    return base64.b64encode(out.tobytes()).decode("ascii")


def unread(entries, index: dict) -> list:
    """Снимки, текст которых ещё не прочитан или прочитан до правки, кроме тех, что недавно не успели за срок."""
    out = []
    for entry in entries:
        item = index.get(os.path.abspath(entry.path))
        if (not item or item[0] != entry.size or item[1] != entry.mtime_ns or item[4] is None) and mark(entry) not in _slow:
            out.append(entry)
    return out


def mark(entry) -> tuple:
    """Снимок в том виде, в каком он есть сейчас: изменился файл, и это уже другой снимок."""
    return os.path.abspath(entry.path), entry.size, entry.mtime_ns


def matches(query: str, *fields) -> bool:
    """Все слова запроса есть в полях (имя файла, дата словами, текст снимка), каждое в любой форме."""
    from . import slova
    return slova.matches(query, _folded(tuple(f for f in fields if f)))


@functools.lru_cache(maxsize=20_000)
def _folded(fields: tuple) -> str:
    """Поиск идёт после каждой буквы запроса: готовить текст снимка каждый раз заново незачем."""
    from . import slova
    return slova.fold("\n".join(fields))


def text_threads() -> int:
    """Сколько снимков читать сразу: четверть ядер, не больше четырёх (приоритет у чтения низший)."""
    return max(1, min(4, (os.cpu_count() or 1) // 4))


class TextReader(threading.Thread):
    """Читает слова со снимков с низким приоритетом и пополняет указатель. entries: снимки или функция, которая их найдёт
    (уже в этом потоке). reader(путь): (слова через пробел, их рамки строкой) или None. on_progress(прочитано, всего) и on_done(причина сбоя или "") зовутся из фоновых потоков. Снимок не
    прочитался: пробуется пустая картинка. Не читается и она: распознавание не работает, чтение останавливается. Читается:
    дело в снимке, он записывается без слов."""

    SAVE_EVERY = 10

    def __init__(self, entries, langs, on_progress=None, on_done=None, reader=None, probe=None, threads=1):
        super().__init__(name="clipsd-history-text", daemon=True)
        self.entries, self.langs, self.threads = entries, langs, threads
        self.on_progress, self.on_done = on_progress, on_done
        self.reader, self.probe = reader or self._read, probe or self._probe
        self.stopping = threading.Event()
        self.turn = _text_turn
        self._gate, self._big = threading.Lock(), threading.Lock()
        self._left, self._total, self._ready, self._fresh, self._reason = iter(()), 0, 0, {}, ""

    def stop(self):
        self.stopping.set()

    def _read(self, path):
        from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
        from PyQt6.QtGui import QImage, QImageReader
        try:
            data = QByteArray(Path(path).read_bytes())   # файл не занят, пока слова читаются (Windows)
        except OSError:   # снимок удалили, пока очередь до него дошла
            return "", ""
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        size = QImageReader(buffer).size()
        with self._big if size.width() * size.height() > BIG_PIXELS else contextlib.nullcontext():
            return self._read_image(QImage.fromData(data))

    def _read_image(self, image):
        from . import ocr
        words, boxes, used = [], [], 0
        for y in range(0, max(1, image.height() - TEXT_OVERLAP), TEXT_STRIP - TEXT_OVERLAP):
            if self.stopping.is_set():
                return None
            if image.isNull():
                break
            part = image if image.height() <= TEXT_STRIP else image.copy(0, y, image.width(), min(TEXT_STRIP, image.height() - y))
            left = min(TEXT_LIMIT, TEXT_MAX - used)
            for word in ocr.recognize_background(part, self.langs):
                for piece in word.text.split():
                    piece = piece[:max(0, left)]
                    if piece:
                        words.append(piece)
                        boxes += (word.rect.x(), word.rect.y() + y, word.rect.width(), word.rect.height())
                        left -= len(piece) + 1
                        used += len(piece) + 1
        return " ".join(words), _pack(boxes)

    def _probe(self):
        from PyQt6.QtGui import QImage
        from . import ocr
        blank = QImage(200, 100, QImage.Format.Format_RGB32)
        blank.fill(0xFFFFFFFF)
        ocr.recognize_background(blank, self.langs)

    def _words(self, entry) -> tuple:
        """(слова и их рамки или None: записывать нечего; почему не работает распознавание)."""
        for again in (False, True):
            try:
                return self.reader(entry.path), ""
            except Exception as exc:   # noqa: BLE001 - один снимок не прочитался: дальше
                if getattr(exc, "key", "") == "ocr.err_timeout":   # компьютер занят или снимок огромный: слова ещё могут
                    _slow.add(mark(entry))                         # прочитаться в другой раз
                    return None, ""
            try:
                if not again:
                    self.probe()
            except Exception as exc:   # noqa: BLE001
                return None, str(exc) or type(exc).__name__
        return ("", ""), ""

    def run(self):
        try:
            entries = list(self.entries() if callable(self.entries) else self.entries)
            self._left, self._total = iter(entries), len(entries)
            if entries and self.on_progress is not None and not self.stopping.is_set():
                self.on_progress(0, len(entries))
            helpers = [threading.Thread(target=self._pull, name=f"clipsd-history-text-{n}", daemon=True)
                       for n in range(2, min(self.threads, len(entries)) + 1)]
            for helper in helpers:
                helper.start()
            self._pull()
            for helper in helpers:
                helper.join()
        finally:
            try:
                self._store(self._fresh, last=True)
            finally:
                self._fresh = {}   # слова не живут дольше указателя, даже если это чтение кто-то ещё держит
                if self.on_done is not None:
                    self.on_done(self._reason)

    def _pull(self):
        """Брать снимки по одному, пока они есть."""
        while not self.stopping.is_set():
            with self._gate:
                entry = None if self._reason else next(self._left, None)
            if entry is None:
                return
            words, reason = self._words(entry)
            with self._gate:
                if reason:
                    self._reason = self._reason or reason
                    return
                self._ready += 1
                if words is not None:
                    self._fresh[os.path.abspath(entry.path)] = [entry.size, entry.mtime_ns, words[0],
                                                                _device(entry.path), words[1]]
                if len(self._fresh) >= self.SAVE_EVERY:
                    self._store(self._fresh)
                    self._fresh = {}
                if self.on_progress is not None:
                    self.on_progress(self._ready, self._total)

    def _store(self, fresh, last=False):
        with _lock:   # снимок могли изменить, пока он читался: слова прежней картинки в указатель не попадают
            if self.turn != _text_turn:
                return   # поиск по тексту выключили посреди чтения
            index = _index()
            for path, item in fresh.items():
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                if [st.st_size, st.st_mtime_ns] == item[:2]:
                    index[path] = item
            if fresh or _text_dirty:
                _text_changed(later=not last)


def prune_text(entries=(), directory=None) -> None:
    """Убрать из указателя слова удалённых и изменённых снимков. entries: только что прочитанный список папки, чтобы не
    спрашивать диск о каждом снимке второй раз. directory: только снимки этой папки (окно не ждёт прежнюю, она может
    быть на сетевом диске). Снимки прежней папки остаются, пока есть их файлы: вернётся человек к ней, читать заново не
    придётся."""
    with _lock:
        if _text is None and not os.path.exists(_text_path()):
            return
        items = dict(_index())
    seen, gone = {os.path.abspath(e.path): [e.size, e.mtime_ns] for e in entries}, []
    here = None if directory is None else os.path.abspath(directory)
    for path, item in items.items():
        if here is not None and os.path.dirname(path) != here:
            continue
        _urgent_first()
        now = seen.get(path)
        if now is None:
            try:
                st = os.stat(path)
                now = [st.st_size, st.st_mtime_ns]
            except OSError:
                if _missing(path, item[3]):
                    gone.append(path)
                continue
        if now != item[:2]:
            gone.append(path)
    with _lock:   # пока сверяли, снимок могли прочитать заново
        index = _index()
        gone = [path for path in gone if index.get(path) is items[path]]
        if gone:
            forget_text(*gone)
