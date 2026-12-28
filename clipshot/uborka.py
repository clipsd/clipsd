# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later. Распространяется по лицензии GNU GPL v3 или более поздней,
# без каких-либо гарантий; полный текст: файл LICENSE или <https://www.gnu.org/licenses/gpl-3.0.html>.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Уборка остатков прошлых запусков (1.36.4, В6 и С11 разбора кода 30.11.2026).

Программа выходит через os._exit (exitutil.quick_exit), и блоки finally рабочих потоков не выполняются:
- распознавание оставляло во временной папке clipsd-ocr-XXXX/image.png: полный снимок экрана без закраски;
- обрыв скачивания или распаковки обновления оставлял versions/.<версия>.partial-* (100-250 МБ) и *.part.
- снимок, который дополнение GNOME дописало после выхода или сбоя программы, оставался в XDG_RUNTIME_DIR (1.37).
Через минуту после запуска (Clipshot._start) убирается то, что старше часа: распознавание идёт не дольше 90 с,
скачивание и распаковка обновляют файлы непрерывно, так что свежее (идёт сейчас, в том числе у соседней сборки)
не трогается. Остатки обновления не трогаются, пока идёт проверка или скачивание, или смена версии (clipsd-switch).
Модуль лёгкий: распознавание (ocr.py) не загружается."""
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

STALE_S = 3600   # старше часа: точно остаток, а не работа, которая идёт сейчас
OCR_PREFIX = "clipsd-ocr-"
SHOT_RE = re.compile(r"clipshot-(\d+)-\d+-[0-9a-f]{8}\.png")   # grab._temp_png: номер процесса, номер снимка
SHOT_STALE_S = 300   # такой файл живёт доли секунды, при отказе не дольше минуты
SHOT_DEAD_S = 30     # программы с таким номером процесса уже нет: файл никто не ждёт


def _old(path: Path, now: float, age: float = STALE_S) -> bool:
    try:
        st = path.lstat()
    except OSError:
        return False
    if hasattr(os, "getuid") and st.st_uid != os.getuid():
        return False   # чужое (общая /tmp): не наше дело
    return now - st.st_mtime > age


def _newest(path: Path) -> float:
    """Самое свежее время изменения в папке: идущая распаковка дописывает файлы глубоко внутри."""
    newest = 0.0
    for root, dirs, files in os.walk(path):
        for n in dirs + files:
            try:
                newest = max(newest, os.lstat(os.path.join(root, n)).st_mtime)
            except OSError:
                pass
    return newest


def _remove(path: Path) -> bool:
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
        return True
    except OSError:
        return False


def stale_ocr(tmp=None, now=None) -> list:
    now = now or time.time()
    folder = Path(tmp or tempfile.gettempdir())
    try:
        names = list(folder.glob(OCR_PREFIX + "*"))
    except OSError:
        return []
    return [p for p in names if p.is_dir() and not p.is_symlink() and _old(p, now)
            and now - _newest(p) > STALE_S]


def stale_shots(folder=None, now=None) -> list:
    """Файлы снимков, которые дополнение GNOME писало для программы, а забрать их стало некому."""
    folder, now = folder or os.environ.get("XDG_RUNTIME_DIR"), now or time.time()
    if not folder:
        return []
    try:
        return [p for p in Path(folder).iterdir()
                if (m := SHOT_RE.fullmatch(p.name)) and p.is_file() and not p.is_symlink()
                and _old(p, now, SHOT_STALE_S if os.path.exists(f"/proc/{m.group(1)}") else SHOT_DEAD_S)]
    except OSError:
        return []


def stale_update(now=None) -> list:
    from . import updater
    now = now or time.time()
    out = []
    try:
        out += [p for p in updater.versions_dir().glob(".*.partial-*")
                if p.is_dir() and not p.is_symlink() and _old(p, now) and now - _newest(p) > STALE_S]
    except OSError:
        pass
    try:
        out += [p for p in updater.downloads_dir().rglob("*.part") if p.is_file() and _old(p, now)]
    except OSError:
        pass
    return out


def run(updater_busy: bool = False) -> int:
    """Убрать остатки; возвращает, сколько убрано. updater_busy: проверка или скачивание обновления идёт сейчас."""
    gone = sum(_remove(p) for p in stale_ocr() + stale_shots())
    from . import updater
    try:
        switching = updater.switch_lock_alive()
    except Exception:   # noqa: BLE001 - не узнали: не трогать
        switching = True
    if not updater_busy and not switching:
        gone += sum(_remove(p) for p in stale_update())
    return gone
