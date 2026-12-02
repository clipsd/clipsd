# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""1.36.4 (слова владельца 02.12.2026): окно «Сохранить» в сборке Linux было нарисовано Qt, а не системное.

В сборке нет модуля оформления GTK, и Qt брал общее оформление со своим окном выбора файла. При старте программа
выставляет QT_QPA_PLATFORMTHEME=xdgdesktopportal (выбор файла отдаётся системе через xdg-desktop-portal), если человек
не задал оформление сам. Сборка обязана нести модуль libqxdgdesktopportal: скрипт сборки его не удаляет.

Запуск: python3 tests/okno_sohranit_test.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from clipshot import app as appmod  # noqa: E402

failures = []


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


env = {}
check(appmod.native_dialogs_env(env, "linux") and env.get("QT_QPA_PLATFORMTHEME") == "xdgdesktopportal",
      "Linux без своей настройки: оформление через системный портал")
env = {"QT_QPA_PLATFORMTHEME": "gtk3"}
check(not appmod.native_dialogs_env(env, "linux") and env["QT_QPA_PLATFORMTHEME"] == "gtk3", "настройка человека не трогается")
env = {"QT_QPA_PLATFORMTHEME": ""}
check(appmod.native_dialogs_env(env, "linux"), "пустая переменная считается незаданной")
for plat in ("win32", "darwin"):
    env = {}
    check(not appmod.native_dialogs_env(env, plat) and not env, f"{plat}: переменная не выставляется")
# программы, запущенные из ClipSD, переменную не получают; настройка человека остаётся (проверка 1.36.4, круг 16)
from clipshot import sysenv  # noqa: E402
saved = os.environ.pop("QT_QPA_PLATFORMTHEME", None)
try:
    if sys.platform.startswith("linux"):
        appmod.native_dialogs_env()
        check(os.environ.get("QT_QPA_PLATFORMTHEME") == "xdgdesktopportal", "переменная выставлена для самой ClipSD")
        check("QT_QPA_PLATFORMTHEME" not in sysenv.child_env(), "в окружении запускаемых программ её нет")
        os.environ["QT_QPA_PLATFORMTHEME"] = "kde"
        check(sysenv.child_env().get("QT_QPA_PLATFORMTHEME") == "kde", "чужое значение переменной не убирается")
finally:
    os.environ.pop("QT_QPA_PLATFORMTHEME", None)
    sysenv.OWN_ENV.clear()
    if saved is not None:
        os.environ["QT_QPA_PLATFORMTHEME"] = saved
check("QT_QPA_PLATFORMTHEME" not in sysenv.child_env({"PATH": "/usr/bin"}), "без переменной ничего не меняется")
src = open(os.path.join(ROOT, "clipshot", "app.py"), encoding="utf-8").read()
start = src.index("def main(")
check("native_dialogs_env()" in src[start:] and src.index("native_dialogs_env()", start) < src.index("QApplication(sys.argv)", start),
      "настройка выставляется до создания QApplication")
build = open(os.path.join(ROOT, "packaging", "linux", "build_linux.sh"), encoding="utf-8").read()
check("libqxdgdesktopportal" not in "".join(line for line in build.splitlines() if line.lstrip().startswith("rm ")),
      "скрипт сборки не удаляет модуль системного портала")

print("ИТОГ: " + ("все проверки пройдены" if not failures else f"провалов: {len(failures)}"))
sys.exit(1 if failures else 0)
