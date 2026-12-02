# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Папка прошлого сохранения недоступна (1.36.4, С7 разбора кода 30.11.2026).

Что было: ask_save_path делал os.makedirs(save_dir) без проверки. Флешку вынули или сетевой диск отключён: создать
папку нельзя, PermissionError вылетал до окна выбора, Ctrl+S и «Сохранить» показывали «Непредвиденная ошибка», и
сохранить снимок было нельзя, пока папку не сменят в настройках.

Проверяется (папка «флешки» имитируется папкой без права записи):
1. с вопросом: окно выбора места открывается, начиная с «Загрузок» (или домашней папки), ошибки нет;
2. без вопроса: путь в запасной папке, файл туда записывается;
3. доступная папка: как раньше, окно начинается с неё.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/papka_sohraneniya_test.py
"""
import tmpclean  # noqa: F401
import os
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QColor, QImage  # noqa: E402
from PyQt6.QtWidgets import QApplication, QFileDialog  # noqa: E402

app = QApplication(sys.argv[:1])
from clipshot import editor, hidpi  # noqa: E402

failures, checks = [], [0]


def check(cond, msg):
    checks[0] += 1
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


home = tempfile.mkdtemp(prefix="clipsd-home-")
os.environ["HOME"] = home
os.makedirs(os.path.join(home, "Downloads"))
ro = tempfile.mkdtemp(prefix="clipsd-ro-")
os.chmod(ro, 0o500)   # как /media/<пользователь> без флешки: писать нельзя
gone = os.path.join(ro, "USB", "Снимки")
started = []


def fake_dialog(parent, title, start, filters, selected):
    started.append(start)
    return os.path.join(os.path.dirname(start), "снимок.png"), selected


QFileDialog.getSaveFileName = staticmethod(fake_dialog)
try:
    # 1. с вопросом
    try:
        path = editor.ask_save_path(None, {"save_dir": gone, "save_ask": True})
        err = None
    except OSError as exc:
        path, err = None, exc
    check(err is None, f"папка недоступна: окно выбора открывается без ошибки ({err})")
    first = os.path.dirname(started[-1]) if started else ""
    check(first in (os.path.join(home, "Downloads"), os.path.join(home, "Загрузки"), home),
          f"окно начинается с «Загрузок» или домашней папки: {first}")
    check(bool(path) and not path.startswith(ro), f"выбранный путь не на пропавшей папке: {path}")

    # 2. без вопроса
    try:
        path = editor.ask_save_path(None, {"save_dir": gone, "save_ask": False})
        err = None
    except OSError as exc:
        path, err = None, exc
    check(err is None and bool(path) and not path.startswith(ro), f"без вопроса: путь в запасной папке: {path} ({err})")
    img = QImage(64, 64, QImage.Format.Format_RGB32)
    img.fill(QColor("#336699"))
    check(bool(path) and hidpi.save_image(img, path, {}) and os.path.getsize(path) > 0,
          "без вопроса: снимок записан в запасную папку")

    # 3. доступная папка
    ok_dir = os.path.join(home, "Снимки")
    del started[:]
    editor.ask_save_path(None, {"save_dir": ok_dir, "save_ask": True})
    check(started and os.path.dirname(started[-1]) == ok_dir and os.path.isdir(ok_dir),
          "доступная папка: окно начинается с неё, как раньше")
finally:
    os.chmod(ro, 0o700)

print("ИТОГ: " + ("все проверки пройдены" if not failures else f"провалов: {len(failures)}") + f" ({checks[0]} проверок)")
sys.exit(1 if failures else 0)
