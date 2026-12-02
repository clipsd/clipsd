# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Запись PNG и JPG при нехватке места (1.36.4, В4 разбора кода 30.11.2026).

Что было: PNG писался прямо поверх файла, JPG через QImage.save(path) тоже поверх. Обрыв записи (диск полон, сетевая
папка отвалилась) оставлял обрезанный файл, который не открывается, а прежняя версия терялась. После Ctrl+C,
«Закрепить», «Печать» результат обновления автосохранённого файла не проверялся: окно считало работу сохранённой
(exported) и закрывалось без вопроса.

Полный диск имитируется пределом размера файла (RLIMIT_FSIZE, сигнал SIGXFSZ выключен). Проверяется:
1. перезапись существующего PNG и JPG при обрыве: save_image возвращает False, прежний файл цел и открывается,
   рядом не остаётся временного .part; без обрыва файл обновлён;
2. Ctrl+C в редакторе с автосохранением при обрыве: снимок цел, окно не считает работу сохранённой и говорит, что файл
   не обновлён; без обрыва файл обновлён, работа сохранена;
3. «Скопировать и закрыть» при обрыве: окно остаётся открытым.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/zapis_polnyy_disk_test.py
"""
import tmpclean  # noqa: F401
import os
import resource
import signal
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint, QPointF  # noqa: E402
from PyQt6.QtGui import QColor, QImage  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
from clipshot import app as appmod, hidpi  # noqa: E402
from clipshot import shapes as sh  # noqa: E402
from clipshot.editor import EditorWindow  # noqa: E402
from clipshot.i18n import tr  # noqa: E402

failures, checks = [], [0]


def check(cond, msg):
    checks[0] += 1
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


signal.signal(signal.SIGXFSZ, signal.SIG_IGN)


class full_disk:
    """Внутри блока файл больше limit байт записать нельзя (как полный диск)."""

    def __init__(self, limit):
        self.limit = limit

    def __enter__(self):
        resource.setrlimit(resource.RLIMIT_FSIZE, (self.limit, resource.RLIM_INFINITY))

    def __exit__(self, *exc):
        resource.setrlimit(resource.RLIMIT_FSIZE, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))


def noisy(w=1600, h=900, seed=1):
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor("#ffffff"))
    for y in range(0, h, 5):
        for x in range(0, w, 9):
            img.setPixelColor(x, y, QColor((x * 7 + seed) % 255, (y * 3) % 255, (x + y + seed) % 255))
    return img


def readable(path):
    return not QImage(path).isNull()


def parts(folder):
    return [n for n in os.listdir(folder) if n.endswith(".part")]


folder = tempfile.mkdtemp(prefix="clipsd-fulldisk-")

# --- 1. save_image ---------------------------------------------------------------------------------------------------
for ext in ("png", "jpg"):
    path = os.path.join(folder, f"отчёт.{ext}")
    check(hidpi.save_image(noisy(), path, {}), f"{ext}: обычная запись")
    size0 = os.path.getsize(path)
    with full_disk(size0 // 3):
        ok = hidpi.save_image(noisy(seed=50), path, {})
    check(ok is False, f"{ext}: обрыв записи: save_image сообщает о неудаче ({ok})")
    check(os.path.getsize(path) == size0 and readable(path),
          f"{ext}: прежний файл цел ({size0} -> {os.path.getsize(path)} байт, открывается: {readable(path)})")
    check(not parts(folder), f"{ext}: временный файл не остался: {parts(folder)}")
    check(hidpi.save_image(noisy(seed=90), path, {}) and readable(path) and os.path.getsize(path) != size0,
          f"{ext}: без обрыва файл обновлён")
    check(not parts(folder), f"{ext}: после удачной записи временного файла нет")


# --- 2, 3. редактор ------------------------------------------------------------------------------------------------
class Ctx:
    def __init__(self):
        self.config = dict(appmod.DEFAULTS, tour_done=True, theme_chosen=True)
        self.icon = appmod.make_icon()

    def save_config(self):
        pass

    def notify(self, text):
        pass

    def copy_image(self, image, config=None):
        pass


def editor_with_autosave(name):
    path = os.path.join(folder, name)
    img = noisy()
    assert hidpi.save_image(img, path, {})
    ed = EditorWindow(img, Ctx(), QPoint(0, 0))
    ed.present()
    QTest.qWait(50)
    ed.autosave_path = path
    s = sh.Shape(sh.ARROW, QColor("#f00"), 3, QPointF(10, 10))
    s.points.append(QPointF(500, 400))
    ed.canvas.push_undo()
    ed.canvas.shapes.append(s)
    ed.canvas.changed.emit() if hasattr(ed.canvas, "changed") else None
    toasts = []
    real = ed.show_toast
    ed.show_toast = lambda text, ms=None: (toasts.append(text), real(text, ms))
    return ed, path, os.path.getsize(path), toasts


ed, path, size0, toasts = editor_with_autosave("Screenshot_2026-11-30_10-00-00.png")
with full_disk(size0 // 3):
    ed.copy_to_clipboard()
check(os.path.getsize(path) == size0 and readable(path), "Ctrl+C при полном диске: автосохранённый снимок цел")
check(ed.exported is False, f"Ctrl+C при полном диске: работа не считается сохранённой (exported={ed.exported})")
check(tr("editor.autosave_failed") in toasts, f"Ctrl+C при полном диске: человеку сказано, что файл не обновлён: {toasts}")
del toasts[:]
ed.copy_to_clipboard()
check(readable(path) and os.path.getsize(path) != size0, "Ctrl+C без обрыва: файл обновлён")
check(ed.exported is True and tr("editor.copied_toast") in toasts, "Ctrl+C без обрыва: как раньше, «Скопировано»")
ed.canvas.modified, ed.exported = False, True
ed.close()
QTest.qWait(30)

ed, path, size0, toasts = editor_with_autosave("Screenshot_2026-11-30_10-00-01.png")
with full_disk(size0 // 3):
    ed.copy_and_close()
QTest.qWait(30)
check(ed.isVisible(), "«Скопировать и закрыть» при полном диске: окно остаётся, правки не теряются")
check(not parts(folder), f"временных файлов не осталось: {parts(folder)}")
ed.canvas.modified, ed.exported = False, True
ed.close()

print("ИТОГ: " + ("все проверки пройдены" if not failures else f"провалов: {len(failures)}") + f" ({checks[0]} проверок)")
sys.exit(1 if failures else 0)
