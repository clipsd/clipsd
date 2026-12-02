# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Испорченный файл настроек (1.36.4, С5 разбора кода 30.11.2026).

Что было: при ошибке разбора config.json настройки молча становились заводскими, копия испорченного файла не
делалась, первая же запись затирала его. Файл с корректным JSON, но не объектом (null, число, список: бывает после
сбоя синхронизации) давал TypeError, и программа не запускалась.

Проверяется (настройки вымышленные, своя папка настроек):
1. обрезанный файл: заводские настройки, испорченный файл переименован в config.json.broken-<дата> и цел,
   первая запись настроек его не трогает, программа знает, что сказать человеку;
2. null, число, список: запуск без ошибки, заводские настройки, файл тоже отложен;
3. в колокольчике и в трее есть сообщение о сброшенных настройках;
4. исправный файл: читается как раньше, ничего не откладывается и не сообщается.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/nastroyki_isporcheny_test.py
"""
import tmpclean  # noqa: F401
import json
import os
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="clipsd-cfg-")
os.environ["APPDATA"] = os.environ["XDG_CONFIG_HOME"]

from PyQt6.QtWidgets import QApplication  # noqa: E402

qapp = QApplication(sys.argv[:1])
from clipshot import app as appmod, notifications  # noqa: E402
from clipshot.i18n import tr  # noqa: E402

failures, checks = [], [0]


def check(cond, msg):
    checks[0] += 1
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


P = appmod.CONFIG_PATH
P.parent.mkdir(parents=True, exist_ok=True)
GOOD = {"save_dir": "~/Документы/Отчёты", "auto_save_dir": "~/Снимки", "language": "ru"}


def broken_files():
    return sorted(f.name for f in P.parent.iterdir() if f.name.startswith("config.json.broken-"))


def clean():
    for f in P.parent.iterdir():
        if f.name.startswith("config.json"):
            f.unlink()


# 1. обрезанный файл
clean()
text = json.dumps(GOOD, ensure_ascii=False, indent=2)
P.write_text(text[: len(text) // 2], encoding="utf-8")
cfg = appmod.load_config()
check(cfg.get("save_dir") == appmod.DEFAULTS["save_dir"], "обрезанный файл: заводские настройки")
names = broken_files()
check(len(names) == 1, f"испорченный файл отложен: {names}")
if names:
    check((P.parent / names[0]).read_text(encoding="utf-8") == text[: len(text) // 2],
          "отложенный файл точно как был (его можно отдать на разбор или поправить)")
check(bool(getattr(appmod, "CONFIG_BROKEN", "")), "программа знает, что настройки сброшены")
appmod.write_json_atomic(P, cfg)
check(broken_files() == names, "первая запись настроек отложенный файл не трогает")

# 2. корректный JSON, но не объект
for bad in ("null", "5", "[1, 2]", '"строка"'):
    clean()
    P.write_text(bad, encoding="utf-8")
    try:
        cfg = appmod.load_config()
        err = None
    except Exception as exc:  # noqa: BLE001
        cfg, err = None, exc
    check(err is None, f"файл {bad!r}: запуск без ошибки ({err!r})")
    check(cfg is not None and cfg.get("save_dir") == appmod.DEFAULTS["save_dir"], f"файл {bad!r}: заводские настройки")
    check(len(broken_files()) == 1, f"файл {bad!r}: отложен ({broken_files()})")

# 3. сообщение человеку: колокольчик и трей
clean()
P.write_text("{\"save_dir\": ", encoding="utf-8")
shown = []
appmod.Clipshot.notify = lambda self, text: shown.append(text)
a = appmod.Clipshot(qapp)
a.save_config = lambda: None
items = notifications.items(a.config) if hasattr(notifications, "items") else []
titles = [i.get("title") for i in items]
check(tr("notifications.config_broken") in titles, f"в колокольчике сообщение о сброшенных настройках: {titles}")
a.config_broken_notice()
check(any(tr("notifications.config_broken") in t for t in shown), f"и всплывающее сообщение у значка: {shown}")

# 4. исправный файл
clean()
P.write_text(json.dumps(GOOD, ensure_ascii=False), encoding="utf-8")
cfg = appmod.load_config()
check(cfg.get("save_dir") == GOOD["save_dir"] and not broken_files() and not appmod.CONFIG_BROKEN,
      "исправный файл: читается как раньше, ничего не откладывается")

print("ИТОГ: " + ("все проверки пройдены" if not failures else f"провалов: {len(failures)}") + f" ({checks[0]} проверок)")
sys.exit(1 if failures else 0)
