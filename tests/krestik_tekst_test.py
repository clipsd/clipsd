# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Крестик или Alt+F4, пока набирается текст (1.36.4, С6 разбора кода 30.11.2026).

Что было: closeEvent вызывал cancel_text(): набранная подпись или сноска пропадала, правка готового текста
откатывалась, окно оставалось открытым, а отменой набранное не вернуть.

Проверяется (вопрос «Сохранить?» подменён ответом):
1. новый текст + крестик: текст остаётся на снимке, окно спрашивает о несохранённом; ответ «вернуться» (Esc):
   окно открыто, текст на месте;
2. правка готового текста + крестик: новая редакция остаётся;
3. ответ «Закрыть без сохранения»: окно закрывается;
4. Esc в поле ввода по-прежнему отменяет набор (это не крестик).

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/krestik_tekst_test.py
"""
import tmpclean  # noqa: F401
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QImage  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
from clipshot import app as appmod, editor  # noqa: E402
from clipshot import shapes as sh  # noqa: E402
from clipshot.editor import ConfirmDialog, EditorWindow  # noqa: E402

failures, checks = [], [0]


def check(cond, msg):
    checks[0] += 1
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


asked = []
answer = [ConfirmDialog.CANCEL if hasattr(ConfirmDialog, "CANCEL") else 0]


def fake_exec(self):
    asked.append(True)
    return answer[0]


ConfirmDialog.exec = fake_exec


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


def settle():
    for _ in range(5):
        app.processEvents()
        QTest.qWait(10)


def mk():
    im = QImage(800, 500, QImage.Format.Format_RGB32)
    im.fill(QColor("#ffffff"))
    ed = EditorWindow(im, Ctx(), QPoint(0, 0))
    ed.present()
    settle()
    return ed


TYPED = "Иван Петров: проверить счёт 12345 до пятницы"   # вымышленное

# 1. новый текст + крестик
ed = mk()
cv = ed.canvas
cv.start_text(QPointF(50, 50), sh.TEXT)
cv.text_edit.setPlainText(TYPED)
settle()
del asked[:]
ed.close()
settle()
texts = [s.text for s in cv.shapes if s.kind == sh.TEXT]
check(TYPED in texts, f"новый текст + крестик: набранное осталось на снимке: {texts}")
check(cv.text_edit is None, "поле ввода закрыто, текст стал пометкой")
check(bool(asked), "окно спросило о несохранённом")
check(ed.isVisible(), "ответ «вернуться к редактированию»: окно открыто")

# 2. правка готового текста + крестик
s = sh.Shape(sh.TEXT, QColor("#f00"), 3, QPointF(30, 200))
s.text = "старый текст"
cv.shapes.append(s)
cv.edit_text(s)
cv.text_edit.setPlainText("старый текст и новая строка")
settle()
ed.close()
settle()
texts = [x.text for x in cv.shapes if x.kind == sh.TEXT]
check("старый текст и новая строка" in texts and "старый текст" not in texts,
      f"правка готового текста + крестик: новая редакция осталась: {texts}")

# 4. Esc в поле ввода отменяет набор, как раньше
cv.start_text(QPointF(50, 300), sh.TEXT)
cv.text_edit.setPlainText("черновик")
settle()
QTest.keyClick(cv.text_edit, Qt.Key.Key_Escape)
settle()
check(cv.text_edit is None and "черновик" not in [x.text for x in cv.shapes], "Esc в поле ввода отменяет набор")

# 3. «Закрыть без сохранения»
cv.start_text(QPointF(50, 400), sh.TEXT)
cv.text_edit.setPlainText("ещё строка")
settle()
answer[0] = ConfirmDialog.YES
ed.close()
settle()
from PyQt6 import sip  # noqa: E402
check(sip.isdeleted(ed) or not ed.isVisible(), "ответ «Закрыть без сохранения»: окно закрыто")

print("ИТОГ: " + ("все проверки пройдены" if not failures else f"провалов: {len(failures)}") + f" ({checks[0]} проверок)")
sys.exit(1 if failures else 0)
