# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Выход из программы во время распознавания (1.36.4, находка В6 разбора кода 30.11.2026).

Что было: программа выходит через os._exit (exitutil.quick_exit), блоки finally рабочего потока не выполняются.
Tesseract продолжал работу уже без ClipSD, а картинка снимка без закраски (clipsd-ocr-XXXX/image.png) оставалась во
временной папке.

Проверяется в дочернем процессе тем же путём, что main(): Clipshot.shutdown() и exitutil.quick_exit() (там распознавание и останавливается). Вместо
Tesseract маленькая программа, которая записывает свой номер процесса и долго ждёт (как распознавание большого
снимка). После выхода ClipSD:
1. процесс «распознавания» не работает;
2. временной папки распознавания с картинкой нет;
3. выход занял не больше нескольких секунд (не ждал конца распознавания);
4. после остановки новые процессы распознавания не запускаются (окно ошибки, а не зависший Tesseract).

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/ocr_vyhod_test.py
"""
import tmpclean  # noqa: F401
import glob
import os
import subprocess
import sys
import tempfile
import time

here = os.path.dirname(os.path.abspath(__file__))
root = os.path.dirname(here)
failures, checks = [], [0]


def check(cond, msg):
    checks[0] += 1
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:   # процесс-зомби (родитель уже вышел, init ещё не забрал) не работает
        with open(f"/proc/{pid}/stat", encoding="ascii") as fh:
            return fh.read().split(")")[-1].split()[0] != "Z"
    except OSError:
        return True


if os.name == "nt":
    print("ИТОГ: пропущено (проверка процессов для Linux)")
    sys.exit(0)

work = tempfile.mkdtemp(prefix="clipsd-ocrexit-")
tmp = os.path.join(work, "tmp")
os.makedirs(tmp)
fake = os.path.join(work, "tesseract")
with open(fake, "w", encoding="utf-8") as fh:
    fh.write(f"#!{sys.executable}\n" + r'''
import os, sys, time
if "--list-langs" in sys.argv:
    print("List of available languages (1):\neng")
    sys.exit(0)
with open(sys.argv[0] + ".pid", "w") as fh:
    fh.write(str(os.getpid()))
time.sleep(60)
''')
os.chmod(fake, 0o755)

CHILD = r'''
import os, sys, time
from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication
qapp = QApplication(sys.argv[:1])
qapp.setQuitOnLastWindowClosed(False)
from clipshot import app as appmod, exitutil, ocr
appmod.Clipshot._setup_tray = lambda self, attempt=0: None
appmod.Clipshot._setup_hotkeys = lambda self: None
a = appmod.Clipshot(qapp)
a.config.update(tour_done=True, theme_chosen=True, auto_save=False)
FAKE = sys.argv[1]
ocr.find_tesseract = lambda: FAKE
img = QImage(800, 400, QImage.Format.Format_RGB32)
img.fill(QColor("#ffffff"))
got = []
job = ocr.start(img, lambda *r: got.append(r), "eng")
for _ in range(400):
    qapp.processEvents()
    if os.path.exists(FAKE + ".pid"):
        break
    time.sleep(0.05)
left = [p for p in os.listdir(os.environ["TMPDIR"]) if p.startswith("clipsd-ocr-")]
print("STARTED", os.path.exists(FAKE + ".pid"), len(left), flush=True)
t0 = time.monotonic()
a.shutdown()
print("SHUTDOWN %.2f" % (time.monotonic() - t0), flush=True)
exitutil.quick_exit(0)
'''
env = dict(os.environ, TMPDIR=tmp, QT_QPA_PLATFORM="offscreen", PYTHONPATH=root)
t0 = time.monotonic()
r = subprocess.run([sys.executable, "-c", CHILD, fake], capture_output=True, text=True, timeout=120, env=env)
took = time.monotonic() - t0
print(r.stdout.strip())
if r.returncode != 0:
    print(r.stderr[-2000:])
check("STARTED True 1" in r.stdout, "распознавание запущено, его временная папка с картинкой есть")
pid = int(open(fake + ".pid").read()) if os.path.exists(fake + ".pid") else 0
check(r.returncode == 0, f"программа вышла нормально (код {r.returncode})")
time.sleep(0.5)
check(pid and not alive(pid), f"после выхода процесс распознавания не работает (pid {pid}, жив: {bool(pid) and alive(pid)})")
left = glob.glob(os.path.join(tmp, "clipsd-ocr-*"))
check(not left, f"временной папки распознавания с картинкой не осталось ({[os.listdir(p) for p in left]})")
check(took < 30, f"выход не ждал конца распознавания ({took:.1f} с)")
# после остановки (exitutil.quick_exit, до os._exit) новые процессы не запускаются: поток, ещё не дошедший до запуска
# Tesseract, не оставит его работать после выхода
r2 = subprocess.run([sys.executable, "-c", "import sys\nfrom clipshot import ocr\nocr.stop_children()\n"
                     "print('LANGS', sorted(ocr.tesseract_langs(sys.argv[1])))\n"
                     "try:\n    ocr._child_folder()\n    print('FOLDER made')\nexcept ocr.OcrError:\n    print('FOLDER none')",
                     fake],
                    capture_output=True, text=True, timeout=60, env=env)
check("LANGS []" in r2.stdout, f"после остановки новые процессы распознавания не запускаются ({r2.stdout.strip()!r})")
check("FOLDER none" in r2.stdout, f"после остановки новая папка для картинки не создаётся ({r2.stdout.strip()!r})")
if pid and alive(pid):
    os.kill(pid, 9)
subprocess.run(["gio", "trash", work], check=False)

print("ИТОГ: " + ("все проверки пройдены" if not failures else f"провалов: {len(failures)}") + f" ({checks[0]} проверок)")
sys.exit(1 if failures else 0)
