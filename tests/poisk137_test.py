# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""1.37: поиск по словам в «Истории снимков», проба Сергея 28.12.2026.

1. Одно слово в разных формах находится одинаково («зима», «зиму», «зимой»), разные слова не путаются.
2. Чтение слов не зависит от окна: окно закрыли, чтение идёт дальше; новый снимок читается и без окна.
3. Окно закрывают, пока слова читаются: программа не падает (раньше падала).
4. Пока прочитано не всё, поиск не говорит «Ничего не нашлось», а показывает, сколько прочитано.
5. Читают несколько потоков; распознавание не работает: останавливаются все.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/poisk137_test.py
"""
import tmpclean  # noqa: F401  (временные папки этого теста убираются при его выходе)
import datetime
import gc
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
tmp = tempfile.mkdtemp(prefix="clipsd-poisk-")
os.environ["HOME"] = tmp
for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
    os.environ[name] = os.path.join(tmp, name)
os.environ.pop("CLIPSD_LANG", None)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent  # noqa: E402
from PyQt6.QtGui import QColor, QImage  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

qapp = QApplication(sys.argv[:1])
qapp.setQuitOnLastWindowClosed(False)
from clipshot import app as appmod, i18n, istoriya, istoriya_chtenie  # noqa: E402

i18n.set_language("ru")
failures = []


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def wait(cond, ms=8000):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        if cond():
            return True
        QTest.qWait(10)
    return bool(cond())


# --- 1. формы слов ------------------------------------------------------------------------------------------------
ONE_WORD = """зима зиму зимой зимы зиме|теплый тёплого теплая тёплые тёплом теплую тёплыми|пол пола полу полом полы полов
плёнка плёнки плёнок пленкой плёнку|потолок потолка потолки потолков|терморегулятор терморегуляторы терморегулятора
кабель кабеля кабели кабелей кабелем|отопление отопления отоплением|плитка плиток плиткой плитке
заказ заказа заказы заказов заказом|доставка доставки доставку доставок|счёт счета счету счетов
письмо письма писем письмом|оплатить оплатил оплатила оплатите оплатим|оплачен оплачена оплаченный оплаченного
монтировать монтирует монтируем монтировал|купить купил купит купите|мощность мощности мощностью
цена цены цену ценой|ошибка ошибки ошибок ошибкой|комната комнаты комнат|окно окна окон окном|дом дома домов домом
order orders ordered ordering|delivery deliveries|cable cables|Zahlung Zahlungen|Rechnung Rechnungen|commande commandes
factura facturas|fattura fatture|dostawa dostawy dostawę|küche kuche|плитка плитката|поръчка поръчки поръчката
підлога підлоги підлогу підлогою"""
bad = []
for group in ONE_WORD.replace("\n", "|").split("|"):
    forms = group.split()
    bad += [(a, b) for a in forms for b in forms if not istoriya.matches(a, "на снимке " + b + ", рядом")]
check(not bad, f"любая форма слова находит любую другую: {bad[:5]}")
OTHER = "полёт пол|плата план|домкрат домом|карта карандаш|матч мата|тоска ток|водка вода|плита плитка|столик стола|столица стол"
bad = [p for p in OTHER.split("|") if istoriya.matches(*p.split())]
check(not bad and not istoriya.matches("пол", "использовать") and not istoriya.matches("полом", "полёт"), f"разные слова не путаются: {bad}")
check(istoriya.matches("тёплый пол", "Монтаж теплого пола под плитку") and not istoriya.matches("тёплый пол", "Тёплый приём"),
      "«тёплый пол» находит «теплого пола»; нужны оба слова")
check(istoriya.matches("вт", "Мат 1500Вт") and istoriya.matches("квт", "2,5кВт/ч") and not istoriya.matches("5", "15 шт")
      and not istoriya.matches("вт", "автомат"), "единица измерения слитно с числом; число внутри другого числа не считается")
check(istoriya.matches("ışık", "IŞIK") and istoriya.matches("м'ясо", "м’ясо") and istoriya.matches("слово " * 5000, "слово"),
      "турецкая ı, разные апострофы, в поиск вставили целую страницу")
check(istoriya.matches("термо", "Терморегулятор") and istoriya.matches("регулятор", "Терморегулятор"), "начало слова и длинная часть слова")
check(istoriya.matches("отопление", "Система отопле- ния дома"), "слово, перенесённое на другую строку")
check(istoriya.matches("温控器", "设置 温 控 器 手册"), "китайский: пробелы между иероглифами не мешают")
check(istoriya.matches("28.12.2026 13:45", "28.12.2026 13:45") and istoriya.matches("13-45", "Screenshot_2026-12-28_13-45-01.png")
      and istoriya.matches("a+b (c", "a+b (c)") and istoriya.matches("", "что угодно"), "даты, имена файлов и знаки")
many = [f"Снимок {n}. " + "Заказ отправлен, посылка придёт в пятницу. " * 20 for n in range(3000)]
sum(istoriya.matches("зима", t) for t in many)
t0 = time.monotonic()
found = sum(istoriya.matches("заказов пятница", t) for t in many)
took = (time.monotonic() - t0) * 1000
check(found == 3000 and took < 600, f"3000 снимков просмотрены за {took:.0f} мс")

# --- 2. чтение без окна -----------------------------------------------------------------------------------------------------------
shots = Path(tmp) / "shots"
shots.mkdir()
img = QImage(24, 24, QImage.Format.Format_RGB32)
img.fill(QColor("white"))
img.save(str(shots / "x.png"))
data = (shots / "x.png").read_bytes()
(shots / "x.png").unlink()
start = datetime.datetime(2026, 12, 1, 8)


def fill(count, folder=shots):
    for f in folder.iterdir():
        f.unlink()
    names = [folder / f"Screenshot_{start + datetime.timedelta(minutes=n):%Y-%m-%d_%H-%M-%S}.png" for n in range(count)]
    for f in names:
        f.write_bytes(data)
    return [str(f) for f in names]


app = appmod.Clipshot(qapp)
app.config.update(auto_save_dir=str(shots), history_text=True, ocr_enabled=True, theme_chosen=True, tour_done=True, novoe_enabled=False)
reading = app.reading
real_read, real_probe = istoriya.TextReader._read, istoriya.TextReader._probe
gate, seen, at_once = threading.Event(), set(), []


def slow(self, path):
    seen.add(threading.current_thread().name)
    at_once.append(1)
    gate.wait(20)
    return "купили терморегулятор" if path == names[3] else "другое", ""


names = fill(40)
istoriya.TextReader._read = slow
istoriya.text_threads = lambda: 3
win = app.open_history()
check(wait(lambda: len(at_once) == 3 and reading.progress is not None) and len(seen) == 3, "читают три потока сразу")
win.search.setText("терморегуляторы")
win.apply_filter()
check(win.pages.currentIndex() == 1 and win.empty_title.text() == "Пока ничего не нашлось" and "0 из 40" in win.empty_text.text(),
      f"прочитано не всё: поиск говорит, сколько прочитано ({win.empty_text.text()})")
gate.set()
check(wait(lambda: [e.path for e in win.shown] == [names[3]]) and win.pages.currentIndex() == 0, "дочитал: найденное появилось само")
check(wait(lambda: reading.reader is None), "чтение закончилось")
win.search.setText("кабель")
win.apply_filter()
check(win.empty_title.text() == "Ничего не нашлось", "прочитано всё: «Ничего не нашлось»")
win.close()

istoriya.drop_text()
gate.clear()
win = app.open_history()
wait(lambda: reading.progress is not None)
win.close()
del win
qapp.processEvents()
gate.set()
check(wait(lambda: reading.reader is None) and len(istoriya.load_text()) == 40, "окно закрыли посреди чтения: дочитано без него")
check(reading._later.interval() == istoriya_chtenie.NEW_SHOT_MS >= 5000, "новый снимок читается не сразу: его ещё могут поправить")
reading._later.setInterval(20)
path = app.autosave(img)
check(path and wait(lambda: path in istoriya.load_text()), "новый снимок прочитан без окна истории")
app.config["history_text"] = False
reading._later.stop()
app.autosave(img)
check(not reading._later.isActive(), "поиск по тексту выключен: новые снимки не читаются")
app.config["history_text"] = True

# --- 3. окно закрывают, пока читаются слова ---------------------------------------------------------------------------------
fill(150)
istoriya.TextReader._read = lambda self, p: (time.sleep(0.0005), ("слова", ""))[1]
for n in range(150):
    reading.stop()
    istoriya.drop_text()
    win = app.open_history()
    end = time.monotonic() + 0.004 + 0.002 * (n % 9)
    while time.monotonic() < end:
        qapp.processEvents()
    win.close()
    del win
    qapp.processEvents()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()
check(True, "окно закрыто посреди чтения 150 раз, программа жива")

# --- 4. выключили, сломалось ------------------------------------------------------------------------------------------------------------
app.apply_settings(dict(hotkey_region=app.config["hotkey_region"], hotkey_fullscreen="", history_text=False))
istoriya.flush()
check(reading.reader is None and istoriya.load_text() == {} and istoriya._folded.cache_info().currsize == 0,
      "выключили в настройках без окна: чтение остановлено, слов нет ни на диске, ни в памяти")
app.apply_settings(dict(hotkey_region=app.config["hotkey_region"], hotkey_fullscreen="", history_text=True))
check(wait(lambda: reading.reader is None and len(istoriya.load_text()) == 150), "включили в настройках: прочитано без окна")
istoriya.drop_text()
tries = []


def broken(self, *_a):
    tries.append(1)
    raise RuntimeError("распознавания нет")


istoriya.TextReader._read, istoriya.TextReader._probe = broken, broken
reasons = []
reading.stopped.connect(reasons.append)
reading.wake()
check(wait(lambda: reading.reader is None) and reasons == ["распознавания нет"] and len(tries) <= 6 and reading.broken,
      f"распознавание не работает: остановились все потоки, причина названа один раз ({len(tries)})")
n = len(tries)
reading.wake()
check(reading.reader is None and len(tries) == n, "и сами больше не пробуют, пока человек не откроет окно")
istoriya.TextReader._read, istoriya.TextReader._probe = real_read, real_probe

print("ИТОГ:", "ВСЁ ХОРОШО" if not failures else f"ОШИБОК {len(failures)}", flush=True)
for f in failures:
    print("  -", f)
sys.stdout.flush()
app.reading.stop()
istoriya.flush()
tmpclean.cleanup()
os._exit(1 if failures else 0)
