# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Выход из сеанса, выключение и SIGTERM с несохранённым снимком (1.36.4, В3 и С10 разбора кода 30.11.2026).

Что было: SIGTERM (служба clipshot.service при выходе из сеанса, systemctl stop) только записывал настройки и выходил;
обработчика конца сеанса (commitDataRequest: Windows WM_QUERYENDSESSION) не было. Нарисованное и не сохранённое
пропадало без вопроса, при выключенном автосохранении пропадал и сам снимок. Перед обновлением список снимков для
возврата записывался только после записи всех снимков.

Каждый сценарий идёт в дочернем процессе со своей папкой настроек, затем «следующий запуск» в другом процессе
(restore_after_restart, тот же механизм, что после обновления). Проверяется:
1. настоящий SIGTERM: несохранённый снимок записан и открывается при следующем запуске с пометками, несохранённым,
   с сообщением «несохранённое с прошлого раза»; сохранённый (скопированный) снимок не записывается;
2. конец сеанса (commitDataRequest) подключён и записывает несохранённое; если выход отменили и человек сам закрыл
   окно, запись убирается;
3. выход без вопроса (цикл событий кончился, как при WM_ENDSESSION в Windows): несохранённое записано;
4. обычный выход человека («Выход» в трее) с ответом «Закрыть без сохранения»: при следующем запуске ничего не
   возвращается;
5. список снимков для возврата пополняется после каждого снимка.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/vyhod_seans_test.py
"""
import tmpclean  # noqa: F401
import json
import os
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
import json, os, signal, sys
from PyQt6.QtCore import QPoint, QPointF, QTimer
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication
qapp = QApplication(sys.argv[:1])
qapp.setQuitOnLastWindowClosed(False)
from clipshot import app as appmod, editor as editor_mod
from clipshot.shapes import RECT, Shape
appmod.Clipshot._setup_tray = lambda self, attempt=0: None
appmod.Clipshot._setup_hotkeys = lambda self: None
a = appmod.Clipshot(qapp)
shown = []
a.notify = lambda text: shown.append(text)
a.config.update(tour_done=True, theme_chosen=True, auto_save=False)

def snap(color):
    img = QImage(400, 300, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    return img

def unsaved_editor():
    ed = a.open_editor(snap("#336699"), QPoint(0, 0))
    s = Shape(RECT, QColor("#d60808"), 3, QPointF(20, 20))
    s.points = [QPointF(20, 20), QPointF(120, 90)]
    ed.canvas.push_undo()
    ed.canvas.shapes.append(s)
    ed.canvas.modified, ed.exported = True, False
    return ed

def copied_editor():
    ed = a.open_editor(snap("#ffffff"), QPoint(0, 0))
    ed.canvas.modified, ed.exported = True, True
    return ed

def listed():
    return list(a.config.get(a.RECOVERY_KEY) or [])

def report(**extra):
    print("REPORT " + json.dumps(dict(listed=len(listed()), **extra)), flush=True)
'''

SCENARIOS = {
    "sigterm": r'''
unsaved_editor(); copied_editor()
a.install_signal_handlers()
QTimer.singleShot(300, lambda: os.kill(os.getpid(), signal.SIGTERM))
QTimer.singleShot(8000, lambda: (print("NO EXIT ON SIGTERM", flush=True), qapp.exit(3)))
rc = qapp.exec()
report(rc=rc, reason=a.quit_reason)
''',
    "commit": r'''
ed = unsaved_editor()
connected = qapp.receivers(qapp.commitDataRequest) > 0
a._on_commit_data(None)
after_commit = len(listed())
# выход отменили, программа работает дальше; человек закрывает окно сам, «Закрыть без сохранения»
editor_mod.ConfirmDialog.exec = lambda self: editor_mod.ConfirmDialog.YES
ed.close()
qapp.processEvents()
report(connected=connected, after_commit=after_commit)
''',
    "loop_end": r'''
unsaved_editor()
QTimer.singleShot(200, lambda: qapp.exit(0))
qapp.exec()
report()
''',
    "human": r'''
unsaved_editor(); unsaved_editor()
asked = []
editor_mod.ConfirmDialog.exec = lambda self: (asked.append(1), editor_mod.ConfirmDialog.YES)[1]
QTimer.singleShot(200, qapp.quit)   # «Выход» в трее
QTimer.singleShot(8000, lambda: qapp.exit(3))
rc = qapp.exec()
report(asked=len(asked), rc=rc)
''',
    "each": r'''
for _ in range(3):
    unsaved_editor()
counts = []
real = a.save_config
def spy():
    counts.append(len(listed()))
    real()
a.save_config = spy
a.save_for_session_end("test")
report(counts=counts)
''',
    "next": r'''
n = a.restore_after_restart()
eds = [e for e in a.editors]
info = [dict(shapes=len(e.canvas.shapes), modified=bool(e.canvas.modified), exported=bool(e.exported)) for e in eds]
report(opened=n, editors=info, shown=shown)
''',
}


def run(cfg, name):
    env = dict(os.environ, PYTHONPATH=root + os.pathsep + os.environ.get("PYTHONPATH", ""))
    for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
        env[k] = os.path.join(cfg, k)
    env["APPDATA"] = env["LOCALAPPDATA"] = os.path.join(cfg, "XDG_CONFIG_HOME")
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env.pop("CLIPSD_LANG", None)
    env["CLIPSD_LANG"] = "ru"
    r = subprocess.run([sys.executable, "-c", PRELUDE + SCENARIOS[name]], capture_output=True, text=True,
                       timeout=180, env=env)
    rep = [line for line in r.stdout.splitlines() if line.startswith("REPORT ")]
    if not rep:
        print(f"--- {name}: rc={r.returncode}\n{r.stdout[-1500:]}\n{r.stderr[-3000:]}")
        return {}
    return json.loads(rep[-1][7:])


RU_SESSION = "несохранённое с прошлого раза"

# 1. SIGTERM
cfg = tempfile.mkdtemp(prefix="clipsd-seans-")
r = run(cfg, "sigterm")
check(r.get("rc") == 0 and r.get("reason") == "signal", f"SIGTERM: программа вышла сама ({r})")
check(r.get("listed") == 1, f"SIGTERM: записан один несохранённый снимок, скопированный не записан ({r.get('listed')})")
n = run(cfg, "next")
check(n.get("opened") == 1, f"следующий запуск: снимок открыт снова ({n.get('opened')})")
eds = n.get("editors") or []
check(eds and eds[0]["shapes"] == 1 and eds[0]["modified"] and not eds[0]["exported"],
      f"следующий запуск: с пометкой и несохранённый (закрытие спросит): {eds}")
check(any(RU_SESSION in t for t in n.get("shown", [])), f"сообщение «несохранённое с прошлого раза»: {n.get('shown')}")
check(n.get("listed") == 0, "после открытия запись убрана")
n = run(cfg, "next")
check(n.get("opened") == 0, "третий запуск: повторно ничего не открывается")

# 2. конец сеанса (commitDataRequest)
cfg = tempfile.mkdtemp(prefix="clipsd-seans-")
r = run(cfg, "commit")
check(r.get("connected") is True, "commitDataRequest подключён")
check(r.get("after_commit") == 1, f"конец сеанса: несохранённый снимок записан ({r.get('after_commit')})")
check(r.get("listed") == 0, f"выход отменили, человек закрыл окно сам: запись убрана ({r.get('listed')})")
check(run(cfg, "next").get("opened") == 0, "и при следующем запуске ничего не открывается")

# 3. цикл событий кончился без вопроса
cfg = tempfile.mkdtemp(prefix="clipsd-seans-")
r = run(cfg, "loop_end")
check(r.get("listed") == 1, f"выход без вопроса (WM_ENDSESSION): несохранённый записан ({r.get('listed')})")
check(run(cfg, "next").get("opened") == 1, "и открыт при следующем запуске")

# 4. обычный выход человека: «Закрыть без сохранения»
cfg = tempfile.mkdtemp(prefix="clipsd-seans-")
r = run(cfg, "human")
check(r.get("asked") == 2 and r.get("rc") == 0, f"«Выход»: оба окна спросили и закрылись ({r})")
check(r.get("listed") == 0, f"«Закрыть без сохранения»: ничего не записано ({r.get('listed')})")
check(run(cfg, "next").get("opened") == 0, "«Закрыть без сохранения»: при следующем запуске ничего не возвращается")

# 5. список после каждого снимка
cfg = tempfile.mkdtemp(prefix="clipsd-seans-")
r = run(cfg, "each")
check(r.get("counts") == [1, 2, 3] and r.get("listed") == 3,
      f"список снимков для возврата записывается после каждого снимка: {r.get('counts')}")

print("ИТОГ: " + ("все проверки пройдены" if not failures else f"провалов: {len(failures)}") + f" ({checks[0]} проверок)")
sys.exit(1 if failures else 0)
