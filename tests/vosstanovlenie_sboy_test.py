# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Несохранённый снимок возвращается и после аварийного завершения (1.36.4, «следующий шаг» находки В3 разбора кода
30.11.2026).

Что было: снимки с правками записывались для возврата только при штатном выходе (обновление, выход из сеанса,
SIGTERM). После kill -9, сбоя программы или отключения питания нарисованное и не сохранённое пропадало.

Теперь через Clipshot.CRASH_SAVE_MS после правки несохранённые снимки пишутся в recovery тем же видом, что при выходе
из сеанса (картинка и пометки), PNG в фоне и атомарно. Каждый сценарий в дочернем процессе со своей папкой настроек
(в тесте срок 300 мс вместо 20 с), затем «следующий запуск» в другом процессе. Проверяется:
1. правка, запись, kill -9: при следующем запуске снимок открыт с пометками (и закраской личных данных) и
   несохранённым, сообщение «несохранённое с прошлого раза»; временных файлов записи нет, права файлов 0600;
2. в потоке окна запись быстрая: снимок 3840 x 2160 не дольше 150 мс (PNG пишется в фоне);
3. картинка в записи та же, что при штатном выходе (исходный снимок, закраска фигурой поверх, как и раньше);
4. окно закрыли с «Закрыть без сохранения»: запись и файлы убраны, при следующем запуске ничего не открывается;
5. снимок сохранили (скопировали): при следующей записи его запись убрана;
6. набираемый текст не фиксируется записью (человек ещё пишет), снимок записывается после;
7. новая правка после записи: запись обновляется (пометок при возврате столько же, сколько в окне).

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/vosstanovlenie_sboy_test.py
"""
import tmpclean  # noqa: F401
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
root = os.path.dirname(here)
failures, checks = [], [0]


def check(cond, msg):
    checks[0] += 1
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


PRELUDE = r'''
import json, os, signal, sys, time
from PyQt6.QtCore import QPoint, QPointF, QTimer
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication
qapp = QApplication(sys.argv[:1])
qapp.setQuitOnLastWindowClosed(False)
from clipshot import app as appmod, editor as editor_mod
from clipshot.shapes import BLUR, RECT, Shape
appmod.Clipshot._setup_tray = lambda self, attempt=0: None
appmod.Clipshot._setup_hotkeys = lambda self: None
appmod.Clipshot.CRASH_SAVE_MS = 300
a = appmod.Clipshot(qapp)
shown = []
a.notify = lambda text: shown.append(text)
a.config.update(tour_done=True, theme_chosen=True, auto_save=False)

def snap(color, w=400, h=300):
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    return img

def add(ed, kind, x0, y0, x1, y1):
    s = Shape(kind, QColor("#d60808"), 3, QPointF(x0, y0))
    s.points = [QPointF(x0, y0), QPointF(x1, y1)]
    ed.canvas.push_undo()
    ed.canvas.shapes.append(s)
    ed.canvas.modified = True
    ed.canvas.changed.emit()

def edited(color="#336699", w=400, h=300):
    ed = a.open_editor(snap(color, w, h), QPoint(0, 0))
    add(ed, RECT, 20, 20, 120, 90)
    add(ed, BLUR, 150, 40, 260, 70)   # закраска личных данных («Скрыть личные данные» рисует такие фигуры)
    return ed

def pump(ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.02)
    t = getattr(a, "_crash_thread", None)
    if t is not None:
        t.join(10)

def listed():
    return list(a.config.get(a.RECOVERY_KEY) or [])

def files():
    d = a.recovery_dir()
    return sorted(p.name for p in d.iterdir()) if d.exists() else []

def report(**extra):
    print("REPORT " + json.dumps(dict(listed=len(listed()), files=files(), **extra)), flush=True)
'''

SCENARIOS = {
    "kill": r'''
ed = edited()
pump(900)
names = listed()
modes = [oct(os.stat(n).st_mode & 0o777) for n in names] + [oct(os.stat(n[:-4] + ".json").st_mode & 0o777) for n in names]
same = bool(names) and QImage(names[0]).convertToFormat(QImage.Format.Format_RGB32) == ed.canvas.base.convertToFormat(QImage.Format.Format_RGB32)
report(modes=modes, same=same)
os.kill(os.getpid(), signal.SIGKILL)
''',
    "speed": r'''
ed = edited("#ffffff", 3840, 2160)
t0 = time.perf_counter()
a.crash_save_now()
ui = time.perf_counter() - t0
pump(100)
report(ui_ms=round(ui * 1000), ok=len(listed()) == 1 and len(files()) == 2)
os.kill(os.getpid(), signal.SIGKILL)
''',
    "closed": r'''
ed = edited()
pump(900)
before = len(listed())
editor_mod.ConfirmDialog.exec = lambda self: editor_mod.ConfirmDialog.YES   # «Закрыть без сохранения»
ed.close()
qapp.processEvents()
pump(100)
report(before=before)
os.kill(os.getpid(), signal.SIGKILL)
''',
    "saved": r'''
ed = edited()
pump(900)
before = len(listed())
ed.exported = True   # скопирован или сохранён
ed2 = edited("#884422")   # правка в другом окне: следующая запись
pump(900)
report(before=before, mine=[n for n in listed()])
os.kill(os.getpid(), signal.SIGKILL)
''',
    "typing": r'''
ed = edited()
ed.canvas.text_edit = object()   # человек набирает подпись
committed = []
ed.canvas.commit_text = lambda: committed.append(1)
pump(900)
during = len(listed())
ed.canvas.text_edit = None
pump(900)
report(during=during, committed=len(committed))
os.kill(os.getpid(), signal.SIGKILL)
''',
    "again": r'''
ed = edited()
pump(900)
add(ed, RECT, 30, 150, 90, 200)   # новая правка после записи
pump(900)
report(shapes=len(ed.canvas.shapes))
os.kill(os.getpid(), signal.SIGKILL)
''',
    "leftover": r'''
d = a.recovery_dir()
d.mkdir(parents=True, exist_ok=True)
(d / "1700000000-abcdef012345.png.1a2b3c4d.part").write_bytes(b"half of a picture")
(d / "1700000000-abcdef012345.json.4242.tmp").write_text("{", encoding="utf-8")
n = a.restore_after_restart()
report(opened=n)
''',
    "photo": r'''
from clipshot.shapes import IMAGE
ed = edited()
photo = QImage(4000, 3000, QImage.Format.Format_RGB32)
photo.fill(QColor("#557799"))
import random
rnd = random.Random(7)
bits = photo.bits()
bits.setsize(photo.sizeInBytes())
for y in range(0, 3000, 2):   # шум, как у снимка камеры: PNG сжимается плохо и кодируется долго
    line = rnd.randbytes(4000 * 4)
    bits[y * photo.bytesPerLine():y * photo.bytesPerLine() + len(line)] = line
sh = Shape(IMAGE, QColor("#000000"), 3, QPointF(10, 10))
sh.image = photo
sh.points = [QPointF(10, 10), QPointF(210, 160)]
ed.canvas.shapes.append(sh)
t0 = time.perf_counter()
a.crash_save_now()   # первая запись: фотография кодируется в фоне, один раз
first = time.perf_counter() - t0
pump(300)
a._crash_thread.join(120)
add(ed, RECT, 30, 150, 90, 200)
ed.restart_written = False
t0 = time.perf_counter()
a.crash_save_now()
ui = time.perf_counter() - t0
pump(300)
names = listed()
kept = False
if names:
    data = json.load(open(names[0][:-4] + ".json", encoding="utf-8"))
    kept = any(x.get("image") for x in data["shapes"])
report(ui_ms=round(ui * 1000), first_ms=round(first * 1000), kept=kept)
os.kill(os.getpid(), signal.SIGKILL)
''',
    "next": r'''
n = a.restore_after_restart()
eds = [e for e in a.editors]
info = [dict(shapes=len(e.canvas.shapes), blur=sum(1 for s in e.canvas.shapes if s.kind == BLUR),
             modified=bool(e.canvas.modified), exported=bool(e.exported)) for e in eds]
report(opened=n, editors=info, shown=shown)
''',
}


def run(cfg, name):
    env = dict(os.environ, PYTHONPATH=root + os.pathsep + os.environ.get("PYTHONPATH", ""))
    for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
        env[k] = os.path.join(cfg, k)
    env["APPDATA"] = env["LOCALAPPDATA"] = os.path.join(cfg, "XDG_CONFIG_HOME")
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env["CLIPSD_LANG"] = "ru"
    r = subprocess.run([sys.executable, "-c", PRELUDE + SCENARIOS[name]], capture_output=True, text=True,
                       timeout=180, env=env)
    rep = [line for line in r.stdout.splitlines() if line.startswith("REPORT ")]
    if not rep:
        print(f"--- {name}: rc={r.returncode}\n{r.stdout[-1500:]}\n{r.stderr[-3000:]}")
        return {}
    out = json.loads(rep[-1][7:])
    out["rc"] = r.returncode
    return out


RU_SESSION = "несохранённое с прошлого раза"
killed = -signal.SIGKILL if os.name != "nt" else None

# 1. kill -9
cfg = tempfile.mkdtemp(prefix="clipsd-sboy-")
r = run(cfg, "kill")
check(r.get("rc") == killed, f"программа остановлена силой (kill -9), код {r.get('rc')}")
check(r.get("listed") == 1 and len(r.get("files", [])) == 2, f"до остановки записан снимок: картинка и пометки ({r})")
check(not [f for f in r.get("files", []) if f.endswith((".part", ".tmp"))], f"временных файлов записи нет ({r.get('files')})")
check(os.name == "nt" or set(r.get("modes", [])) == {"0o600"}, f"файлы записи только для владельца ({r.get('modes')})")
check(r.get("same") is True, "в записи исходный снимок, как при штатном выходе (закраска отдельной фигурой)")
n = run(cfg, "next")
eds = n.get("editors") or []
check(n.get("opened") == 1, f"следующий запуск после kill -9: снимок открыт снова ({n.get('opened')})")
check(eds and eds[0]["shapes"] == 2 and eds[0]["blur"] == 1 and eds[0]["modified"] and not eds[0]["exported"],
      f"с пометками и закраской, несохранённый (закрытие спросит): {eds}")
check(any(RU_SESSION in t for t in n.get("shown", [])), f"сообщение «несохранённое с прошлого раза»: {n.get('shown')}")
check(n.get("listed") == 0 and n.get("files") == [], f"после открытия запись и файлы убраны ({n.get('files')})")

# 2. скорость в потоке окна
cfg = tempfile.mkdtemp(prefix="clipsd-sboy-")
r = run(cfg, "speed")
check(r.get("ok") is True, f"снимок 3840 x 2160 записан ({r})")
check(r.get("ui_ms") is not None and r["ui_ms"] <= 150, f"в потоке окна запись {r.get('ui_ms')} мс (не больше 150)")

# 4. закрыли без сохранения
cfg = tempfile.mkdtemp(prefix="clipsd-sboy-")
r = run(cfg, "closed")
check(r.get("before") == 1 and r.get("listed") == 0 and r.get("files") == [],
      f"«Закрыть без сохранения»: запись и файлы убраны ({r})")
check(run(cfg, "next").get("opened") == 0, "и при следующем запуске ничего не открывается")

# 5. сохранён
cfg = tempfile.mkdtemp(prefix="clipsd-sboy-")
r = run(cfg, "saved")
check(r.get("before") == 1 and r.get("listed") == 1 and len(r.get("files", [])) == 2,
      f"сохранённый снимок убран из записи, остался только другой несохранённый ({r})")
n = run(cfg, "next")
check(n.get("opened") == 1, f"при следующем запуске открыт только несохранённый ({n.get('opened')})")

# 6. набор текста
cfg = tempfile.mkdtemp(prefix="clipsd-sboy-")
r = run(cfg, "typing")
check(r.get("during") == 0 and r.get("committed") == 0, f"пока набирается текст, запись ждёт и текст не фиксирует ({r})")
check(r.get("listed") == 1, f"после набора снимок записан ({r.get('listed')})")

# 7. новая правка после записи
cfg = tempfile.mkdtemp(prefix="clipsd-sboy-")
r = run(cfg, "again")
n = run(cfg, "next")
eds = n.get("editors") or []
check(r.get("shapes") == 3 and eds and eds[0]["shapes"] == 3, f"новая правка после записи тоже возвращается ({r}, {eds})")

# обрывки записи (программу убили посреди записи) убираются при следующем запуске (проверка 1.36.4, Ж4)
cfg = tempfile.mkdtemp(prefix="clipsd-sboy-")
r = run(cfg, "leftover")
check(r.get("opened") == 0 and r.get("files") == [], f"обрывки *.part и *.tmp в recovery убраны при запуске ({r})")

# вставленная фотография 4000 x 3000 кодируется один раз, следующие записи окно не тормозят (проверка 1.36.4, Ж5)
cfg = tempfile.mkdtemp(prefix="clipsd-sboy-")
r = run(cfg, "photo")
check(r.get("kept") is True, f"вставленная фотография лежит в записи ({r})")
check(r.get("ui_ms") is not None and r["ui_ms"] <= 150, f"повторная запись с фотографией: {r.get('ui_ms')} мс в потоке окна")
check(r.get("first_ms") is not None and r["first_ms"] <= 150,
      f"первая запись с фотографией: {r.get('first_ms')} мс в потоке окна (кодирование в фоне)")
n = run(cfg, "next")
check(n.get("opened") == 1 and n.get("editors") and n["editors"][0]["shapes"] == 4, f"снимок с фотографией возвращается ({n})")

print("ИТОГ: " + ("все проверки пройдены" if not failures else f"провалов: {len(failures)}") + f" ({checks[0]} проверок)")
sys.exit(1 if failures else 0)
