# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Уборка остатков прошлых запусков (1.36.4, В6, С11, С12 разбора кода 30.11.2026).

Что было: программа выходит через os._exit, и блоки finally рабочих потоков не выполняются:
- распознавание оставляло полный снимок экрана clipsd-ocr-XXXX/image.png во временной папке навсегда;
- обрыв скачивания или распаковки обновления оставлял скрытые папки versions/.<версия>.partial-* по 100-250 МБ
  и недокачанные *.part;
- временная папка снимков из grab.py (atexit) не убиралась;
- в Windows отчёт о сбое обновления читал update.log, а запускатель пишет launcher.log: «Update log: none».

Проверяется:
1. при запуске убираются свои clipsd-ocr-* старше часа; свежие (распознавание идёт сейчас) и чужие имена остаются;
2. убираются versions/.*.partial-* и updates/**/*.part старше часа; готовые версии и свежий .part остаются;
   пока идёт смена версии (clipsd-switch держит замок), ничего не трогается;
3. временная папка снимков убирается при выходе программы (shutdown), личная XDG_RUNTIME_DIR не трогается;
4. Windows (имитация os.name): отчёт берёт строки launcher.log.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/uborka_zapusk_test.py
"""
import tmpclean  # noqa: F401
import os
import sys
import tempfile
import time

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
base = tempfile.mkdtemp(prefix="clipsd-uborka-")
for name in ("XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
    os.environ[name] = os.path.join(base, name)
tmp = os.path.join(base, "tmp")
os.makedirs(tmp)
os.environ["TMPDIR"] = tmp
tempfile.tempdir = tmp
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication  # noqa: E402

qapp = QApplication(sys.argv[:1])
from clipshot import grab, updater  # noqa: E402

failures, checks = [], [0]


def check(cond, msg):
    checks[0] += 1
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


OLD = time.time() - 3 * 3600


def make_dir(path, old=True, with_file="image.png"):
    os.makedirs(path, exist_ok=True)
    if with_file:
        with open(os.path.join(path, with_file), "wb") as fh:
            fh.write(b"\x89PNG fictional screenshot")
    if old:
        for root, dirs, files in os.walk(path):
            for n in files:
                os.utime(os.path.join(root, n), (OLD, OLD))
        os.utime(path, (OLD, OLD))
    return path


def make_file(path, old=True):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(b"x" * 1024)
    if old:
        os.utime(path, (OLD, OLD))
    return path


try:
    from clipshot import uborka
except ImportError:
    uborka = None
check(uborka is not None, "есть уборка при запуске (clipshot/uborka.py)")

# --- 1. распознавание ------------------------------------------------------------------------------------------------
old_ocr = make_dir(os.path.join(tmp, "clipsd-ocr-old12345"))
fresh_ocr = make_dir(os.path.join(tmp, "clipsd-ocr-fresh123"), old=False)
other = make_dir(os.path.join(tmp, "other-program-x"))
# --- 2. обновление -----------------------------------------------------------------------------------------------------
versions = updater.versions_dir()
partial = make_dir(str(versions / ".2.0.1.partial-44d70a5b"), with_file="clipsd-switch")
ready = make_dir(str(versions / "2.0.0"), with_file="clipsd-switch")
part = make_file(str(updater.downloads_dir() / "2.0.1" / "ClipSD-2.0.1.tar.gz.part"))
fresh_part = make_file(str(updater.downloads_dir() / "2.0.2" / "ClipSD-2.0.2.tar.gz.part"), old=False)
archive = make_file(str(updater.downloads_dir() / "2.0.1" / "ClipSD-2.0.1.tar.gz"))

if uborka is not None:
    # смена версии идёт: ничего не трогается
    real_alive = updater.switch_lock_alive
    updater.switch_lock_alive = lambda: True
    uborka.run(updater_busy=False)
    check(os.path.isdir(partial) and os.path.exists(part), "смена версии идёт: остатки обновления не трогаются")
    check(not os.path.exists(old_ocr), "старое распознавание убирается и во время смены версии")
    old_ocr = make_dir(old_ocr)
    uborka.run(updater_busy=True)
    check(os.path.isdir(partial) and os.path.exists(part), "проверка или скачивание обновления идёт: не трогается")
    updater.switch_lock_alive = real_alive
    uborka.run(updater_busy=False)
check(not os.path.exists(old_ocr), "старая папка распознавания со снимком убрана")
check(os.path.isdir(fresh_ocr), "свежая папка распознавания (идёт сейчас) осталась")
check(os.path.isdir(other), "чужая папка во временной папке не тронута")
check(not os.path.exists(partial), "недораспакованная версия .partial убрана")
check(os.path.isdir(ready), "готовая версия осталась")
check(not os.path.exists(part), "недокачанный .part убран")
check(os.path.exists(fresh_part), "свежий .part (скачивание идёт) остался")
check(os.path.exists(archive), "скачанный архив не тронут")

# --- 3. временная папка снимков --------------------------------------------------------------------------------------
os.environ["XDG_RUNTIME_DIR"] = os.path.join(base, "shared")   # общая папка (не 0700): нужна своя временная
os.makedirs(os.environ["XDG_RUNTIME_DIR"], mode=0o777, exist_ok=True)
os.chmod(os.environ["XDG_RUNTIME_DIR"], 0o777)
grab._private_dir = None
own = grab.private_dir()
check(own.startswith(tmp) and os.path.isdir(own), f"своя временная папка снимков создана: {own}")
from clipshot import app as appmod  # noqa: E402
a = appmod.Clipshot(qapp)
a.save_config = lambda: None
a.shutdown()
check(not os.path.exists(own), "выход программы (shutdown): временная папка снимков убрана")
priv = os.path.join(base, "run")
os.makedirs(priv, mode=0o700)
os.environ["XDG_RUNTIME_DIR"] = priv
grab._private_dir = None
check(grab.private_dir() == priv, "личная XDG_RUNTIME_DIR используется")
a.shutdown()
check(os.path.isdir(priv), "личная XDG_RUNTIME_DIR при выходе не удаляется")

# снимок, который дополнение GNOME дописало уже после выхода программы
if uborka is not None:
    left = make_file(os.path.join(priv, "clipshot-4242-7-0a1b2c3d.png"))
    now_shot = make_file(os.path.join(priv, "clipshot-4242-8-0a1b2c3e.png"), old=False)
    here_shot = make_file(os.path.join(priv, f"clipshot-{os.getpid()}-8-0a1b2c4e.png"), old=False)
    os.utime(here_shot, (time.time() - 60,) * 2)
    fallen = make_file(os.path.join(priv, "clipshot-99999999-8-0a1b2c4f.png"), old=False)     # такого процесса нет
    os.utime(fallen, (time.time() - 60,) * 2)
    alien = [make_file(os.path.join(priv, n)) for n in ("clipshot-notes.png", "clipshot-1-2-0a1b2c3d.png.txt", "other.png")]
    link = os.path.join(priv, "clipshot-4242-9-0a1b2c3f.png")
    os.symlink(alien[2], link)
    uborka.run(updater_busy=False)
    check(not os.path.exists(left), "забытый снимок дополнения GNOME в XDG_RUNTIME_DIR убран")
    check(os.path.exists(now_shot), "только что записанный снимок не тронут")
    check(os.path.exists(here_shot) and not os.path.exists(fallen), "минутной давности: у упавшей программы убран, у живой не тронут")
    check(all(map(os.path.exists, alien)) and os.path.islink(link), "чужие файлы и ссылка с похожим именем не тронуты")
    keep_dir = os.environ.pop("XDG_RUNTIME_DIR")
    check(uborka.stale_shots() == [], "нет XDG_RUNTIME_DIR (Windows): искать негде")
    os.environ["XDG_RUNTIME_DIR"] = keep_dir

# --- 4. Windows: launcher.log ----------------------------------------------------------------------------------------
os.environ["LOCALAPPDATA"] = os.path.join(base, "LocalAppData")
data = os.path.join(os.environ["LOCALAPPDATA"], "ClipSD")   # %LOCALAPPDATA%\ClipSD, как у запускателя
os.makedirs(data, exist_ok=True)
with open(os.path.join(data, "launcher.log"), "w", encoding="utf-8") as fh:
    fh.write("2026-11-30T10:00:00Z pid=1 start\n2026-11-30T10:00:01Z pid=1 rename failed\n")
real_os = updater.os


class FakeOs:
    name = "nt"

    def __getattr__(self, item):
        return getattr(real_os, item)


updater.os = FakeOs()
try:
    tail = updater.helper_log_tail()
finally:
    updater.os = real_os
check(any("rename failed" in line for line in tail), f"Windows: в отчёт попадает журнал запускателя: {tail}")

print("ИТОГ: " + ("все проверки пройдены" if not failures else f"провалов: {len(failures)}") + f" ({checks[0]} проверок)")
sys.exit(1 if failures else 0)
