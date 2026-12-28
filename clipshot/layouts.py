# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Есть ли в системе кириллическая раскладка клавиатуры (1.37): пример «Alt+Ц» и галочка про русскую раскладку в
настройках нужны только тому, у кого она есть. Ответ: True, False или None («узнать не удалось»).

GNOME: org.gnome.desktop.input-sources sources; KDE: kxkbrc; X11 и остальное: setxkbmap -query; Windows:
GetKeyboardLayoutList. Внешние программы спрашиваются в отдельном потоке: окно настроек ждёт не дольше WAIT_S."""

import os
import re
import shutil
import subprocess
import sys
import threading

from . import sysenv

WAIT_S = 0.2        # столько окно настроек ждёт ответа; обычный ответ приходит за сотые доли секунды
TIMEOUT_S = 2       # зависшая программа снимается

# xkb: раскладки, у которых основной вариант кириллический
XKB_CYRILLIC = {"ru", "ua", "bg", "by", "rs", "mk", "kz", "kg", "mn", "tj"}
# Windows: младшие 10 бит кода языка (болгарский, русский, украинский, белорусский, таджикский, македонский,
# казахский, киргизский, татарский, башкирский, монгольский, якутский)
WIN_CYRILLIC = {0x02, 0x19, 0x22, 0x23, 0x28, 0x2F, 0x3F, 0x40, 0x44, 0x6D, 0x50, 0x85}

_known = None   # последний полученный ответ


def xkb_is_cyrillic(layout: str, variant: str = "") -> bool:
    """«ru», «ua+phonetic», «us+rus» (английская с русским вариантом) кириллические; «rs+latin» нет."""
    name, _sep, plus = layout.partition("+")
    variant = (variant or plus).lower()
    if variant.startswith(("latin", "latn")):
        return False
    return name.lower() in XKB_CYRILLIC or variant.startswith(("rus", "ukr", "bul", "cyr"))


def parse_gnome_sources(text: str):
    """Ответ gsettings: [('xkb', 'us'), ('xkb', 'ru')]. Пустой список или одни методы ввода: None."""
    found = [value for kind, value in re.findall(r"\('(\w+)',\s*'([^']*)'\)", text or "") if kind == "xkb"]
    return any(xkb_is_cyrillic(v) for v in found) if found else None


def parse_setxkbmap(text: str):
    """Вывод setxkbmap -query: строки «layout: us,ru» и «variant: ,phonetic»."""
    values = dict(re.findall(r"^(layout|variant):[ \t]*(\S*)", text or "", re.M))
    return _pairs(values.get("layout", ""), values.get("variant", ""))


def parse_kxkbrc(text: str):
    """~/.config/kxkbrc: раздел [Layout], LayoutList и VariantList; Use=false: настройка не действует."""
    section = re.search(r"^\[Layout\]\n(.*?)(?=^\[|\Z)", text or "", re.M | re.S)
    if section is None:
        return None
    values = dict(re.findall(r"^(\w+)=(.*)$", section.group(1), re.M))
    if values.get("Use", "").strip().lower() == "false":
        return None
    return _pairs(values.get("LayoutList", "").strip(), values.get("VariantList", "").strip())


def _pairs(layouts: str, variants: str):
    names = [n for n in layouts.split(",") if n]
    if not names:
        return None
    var = variants.split(",")
    return any(xkb_is_cyrillic(n, var[i] if i < len(var) else "") for i, n in enumerate(names))


def windows_handles_cyrillic(handles):
    """Дескрипторы раскладок Windows: младшее слово язык ввода, старшее сама раскладка."""
    if not handles:
        return None
    return any((word & 0x3FF) in WIN_CYRILLIC
               for h in handles for word in (h & 0xFFFF, (h >> 16) & 0xFFFF) if word < 0xF000)


def _windows():
    import ctypes
    user32 = ctypes.windll.user32
    count = user32.GetKeyboardLayoutList(0, None)
    buf = (ctypes.c_void_p * max(count, 0))()
    count = user32.GetKeyboardLayoutList(count, buf)
    return windows_handles_cyrillic([(buf[i] or 0) & 0xFFFFFFFF for i in range(count)])


def _run(args):
    if shutil.which(args[0]) is None:
        return ""
    done = subprocess.run(args, capture_output=True, text=True, timeout=TIMEOUT_S, env=sysenv.child_env(), check=False)
    return done.stdout if done.returncode == 0 else ""


def detect():
    """Спросить систему сейчас (может занять до TIMEOUT_S: из окна вызывается has_cyrillic)."""
    try:
        if sys.platform == "win32":
            return _windows()
        desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
        if any(name in desktop for name in ("GNOME", "UNITY", "BUDGIE")):
            found = parse_gnome_sources(_run(["gsettings", "get", "org.gnome.desktop.input-sources", "sources"]))
            if found is not None:
                return found
            if os.environ.get("XDG_SESSION_TYPE", "") == "wayland":
                return None   # у XWayland своя раскладка, по ней не судить
        if "KDE" in desktop:
            path = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "kxkbrc")
            if os.path.isfile(path):
                with open(path, encoding="utf-8", errors="replace") as f:
                    found = parse_kxkbrc(f.read())
                if found is not None:
                    return found
        if os.environ.get("DISPLAY"):
            return parse_setxkbmap(_run(["setxkbmap", "-query"]))
        return None
    except Exception:   # noqa: BLE001 - не узнали: настройки показываются как раньше
        return None


def has_cyrillic(wait: float = WAIT_S):
    """Ответ для окна настроек: спрашивает заново и ждёт не дольше wait; не успел: прошлый ответ (или None)."""
    def ask():
        global _known
        _known = detect()
    thread = threading.Thread(target=ask, name="clipsd-layouts", daemon=True)
    thread.start()
    thread.join(wait)
    return _known
