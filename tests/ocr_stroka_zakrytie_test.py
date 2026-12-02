# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Windows: окно «Настройки» закрыли раньше, чем PowerShell ответил о языках распознавания (1.36.4, В2 разбора кода).

Что было: фоновое задание строки «Распознавание: …» (_CodesJob) держалось только полем строки. Окно закрыли, строка
удалилась, и Qt уничтожал работающий поток: «QThread: Destroyed while thread is still running», падала вся программа
(с несохранёнными снимками в открытых редакторах).

Ветка Windows имитируется подменой ocr.sys.platform, ответ PowerShell подменён ожиданием 1,5 с. Сценарий идёт в
дочернем процессе: падение там не роняет сам тест. Проверяется:
1. закрытие окна настроек до ответа: процесс не падает и выходит нормально;
2. задание после конца убирается из списка живых заданий;
3. окно, дождавшееся ответа, показывает языки, как раньше.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/ocr_stroka_zakrytie_test.py
"""
import tmpclean  # noqa: F401
import os
import subprocess
import sys

here = os.path.dirname(os.path.abspath(__file__))
root = os.path.dirname(here)
failures, checks = [], [0]


def check(cond, msg):
    checks[0] += 1
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


CHILD = r'''
import gc, sys, time, types
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QWidget
app = QApplication(sys.argv[:1])
from clipshot import ocr
ocr.installed_codes = lambda: (time.sleep(1.5), ["eng", "rus"])[1]
real_sys = ocr.sys
ocr.sys = types.SimpleNamespace(**{k: getattr(real_sys, k) for k in ("excepthook", "exc_info", "stderr", "stdout")},
                                platform="win32")
MODE = sys.argv[1]
win = QWidget()
row = ocr.OcrStatusRow(parent=win)
ocr.sys = real_sys
print("checking:", row.label.text() != "", flush=True)
if MODE == "close":
    del row
    QTimer.singleShot(200, lambda: (win.close(), win.deleteLater()))
    QTimer.singleShot(500, gc.collect)
    def end():
        print("jobs left:", len(getattr(ocr, "_codes_jobs", [])), flush=True)
        app.quit()
    QTimer.singleShot(3000, end)
else:
    def end():
        print("codes:", row.codes, flush=True)
        app.quit()
    QTimer.singleShot(3000, end)
app.exec()
print("normal exit", flush=True)
'''

env = dict(os.environ, PYTHONPATH=root + os.pathsep + os.environ.get("PYTHONPATH", ""))
env.setdefault("QT_QPA_PLATFORM", "offscreen")
r = subprocess.run([sys.executable, "-c", CHILD, "close"], capture_output=True, text=True, timeout=120, env=env)
out = r.stdout + r.stderr
check(r.returncode == 0, f"окно настроек закрыто до ответа PowerShell: программа не упала (код {r.returncode})")
check("Destroyed while thread" not in out, "нет «QThread: Destroyed while thread is still running»")
check("normal exit" in r.stdout, "выход нормальный")
check("jobs left: 0" in r.stdout, f"задание после конца убрано из списка живых: {r.stdout.strip()!r}")

r = subprocess.run([sys.executable, "-c", CHILD, "wait"], capture_output=True, text=True, timeout=120, env=env)
check(r.returncode == 0 and "codes: ['eng', 'rus']" in r.stdout,
      f"окно дождалось ответа: языки показаны ({r.returncode}, {r.stdout.strip()!r})")

print("ИТОГ: " + ("все проверки пройдены" if not failures else f"провалов: {len(failures)}") + f" ({checks[0]} проверок)")
sys.exit(1 if failures else 0)
