# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""1.37: «Показать в папке» через настоящий QtDBus и поддельный проводник (org.freedesktop.FileManager1).

Проводник ответил: снимок показан, папка второй раз не открывается. Проводника нет или он отказал: открывается сама папка.
Найдено случайными действиями 28.12.2026: список файлов уходил как «av», проводник принимает только «as» и отказывал, а разбор
отказа сам кончался ошибкой (у ожидания в PyQt6 нет isError): по «Показать в папке» не происходило ничего.

Шина своя (dbus-run-session, конфиг без запуска служб), шина и проводник человека не используются. Нет dbus-run-session или
системного python3 с PyGObject: тест пропускается (SKIP).
Запуск: QT_QPA_PLATFORM=offscreen python3 tests/papka137_test.py
"""
import tmpclean  # временные папки этого теста убираются при его выходе
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYS_PY = "/usr/bin/python3"
MANAGER = """
import sys
from gi.repository import Gio, GLib
XML = '<node><interface name="org.freedesktop.FileManager1"><method name="ShowItems"><arg type="as" direction="in"/>' \\
      '<arg type="s" direction="in"/></method></interface></node>'

def call(_c, _s, _p, _i, _m, params, inv):
    print(*params.unpack()[0], flush=True)
    inv.return_dbus_error("org.test.No", "отказ") if sys.argv[1] == "no" else inv.return_value(None)

Gio.bus_own_name(Gio.BusType.SESSION, "org.freedesktop.FileManager1", 0,
                 lambda c, _n: c.register_object("/org/freedesktop/FileManager1", Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], call),
                 lambda *_: print("готов", flush=True), None)
GLib.MainLoop().run()
"""

if os.environ.get("PAPKA_INNER") != "1":
    if not sys.platform.startswith("linux") or not shutil.which("dbus-run-session") or not os.path.exists(SYS_PY) or subprocess.run(
            [SYS_PY, "-I", "-c", "from gi.repository import Gio, GLib"], capture_output=True).returncode != 0:
        print("SKIP: нет dbus-run-session или системного python3 с PyGObject")
        sys.exit(0)
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    work = tempfile.mkdtemp(prefix="pap-", dir=base if len(base) < 60 else tempfile.gettempdir())
    conf = os.path.join(work, "bus.conf")
    with open(conf, "w", encoding="utf-8") as f:
        f.write(f"""<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>session</type><listen>unix:tmpdir={work}</listen><auth>EXTERNAL</auth>
<policy context="default"><allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/></policy>
</busconfig>
""")
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS")}
    env.update(PAPKA_INNER="1", HOME=work, QT_QPA_PLATFORM="offscreen")
    sys.exit(subprocess.run(["dbus-run-session", f"--config-file={conf}", "--", sys.executable, os.path.abspath(__file__)],
                            env=env, timeout=200).returncode)

sys.path.insert(0, ROOT)
from PyQt6.QtCore import QUrl  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

qapp = QApplication(sys.argv[:1])
from clipshot import sysenv  # noqa: E402

failures, broken, opened = [], [], []
sys.excepthook = lambda *exc: broken.append(repr(exc[1]))
sysenv.open_url = lambda url: opened.append(url.toLocalFile()) or True


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


folder = tempfile.mkdtemp(prefix="Снимки экрана ")
shot = os.path.join(folder, "снимок №1, 100%.png")
for mode, name in (("yes", "проводник ответил: папка второй раз не открывается"), ("no", "проводник отказал: открыта папка"),
                   ("", "проводника нет: открыта папка")):
    manager = subprocess.Popen([SYS_PY, "-I", "-c", MANAGER, mode], stdout=subprocess.PIPE, text=True) if mode else None
    ready = manager is None or manager.stdout.readline().strip() == "готов"
    opened.clear()
    done = sysenv.show_in_folder(shot)
    end = time.monotonic() + 30
    while sysenv._waiting and time.monotonic() < end:
        QTest.qWait(20)
    QTest.qWait(50)
    check(ready and done and not sysenv._waiting and not broken and opened == ([] if mode == "yes" else [folder]),
          f"{name} {opened} {broken}")
    if manager is not None:
        manager.kill()
        asked = manager.communicate()[0].strip()
        check(QUrl(asked).toLocalFile() == shot, f"проводнику назван сам снимок, буквы и знаки в имени целы: {asked}")
print("ИТОГ:", "все проверки пройдены" if not failures else f"ОШИБОК {len(failures)}", flush=True)
tmpclean.cleanup()
os._exit(1 if failures else 0)
