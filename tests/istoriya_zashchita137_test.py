# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""1.37: «История снимков», находки независимой проверки 28.12.2026.

1. Закрасили и скопировали: прежняя запись с открытым исходником убрана сразу, даже если новая не записалась; пока новая
   пишется, снимок из истории уже открывается с правками.
2. Файл снимка переписала другая программа: уборка убирает запись с прежним исходником.
3. Поиск по тексту выключили посреди чтения: слова не возвращаются, в каком бы порядке ни остановили чтение.
4. Исходник фото хранится в JPEG, снимка экрана без потерь.
5. Фото без записи правок не уменьшается настройкой «как на экране».
6. Тысячи выбранных снимков: выбор после обновления списка одним разом; удаление сотен не переписывает указатель сотни раз.
7. Зачёркнутое карандашом вплавляется, обычные линии и кружки остаются правимыми; пометки за краем снимка не хранятся.
8. Папки снимков ещё нет: первый снимок появляется в открытом окне сам.
9. Сообщения остановленного чтения не трогают новое; распознавание выключено: по истории ничего не читается.
11. Повторная проверка: сбой фонового потока не вешает выход; сноска над текстом вплавляется; удалённая папка; снимок,
    который исправили в другой программе, пока он открыт; новые и негодные снимки в поиске по тексту.
10. Windows: занятый файл заменяется со второй попытки. Папка истории недоступна: «Скопировать» работает как обычно.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/istoriya_zashchita137_test.py
"""
import tmpclean  # noqa: F401  (временные папки этого теста убираются при его выходе)
import datetime
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
tmp = tempfile.mkdtemp(prefix="clipsd-hist-")
os.environ["HOME"] = tmp
for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
    os.environ[name] = os.path.join(tmp, name)
os.makedirs(os.environ["XDG_DATA_HOME"])   # корзина рабочего стола живёт здесь
os.environ.pop("CLIPSD_LANG", None)        # язык меняется по ходу проверки
_screen = os.path.join(tmp, "screen.json")
with open(_screen, "w", encoding="utf-8") as _f:
    json.dump({"screens": [{"name": "demo", "x": 0, "y": 0, "width": 1280, "height": 800,
                            "logicalDpi": 96, "logicalBaseDpi": 96}]}, _f)
os.chdir(os.path.dirname(_screen))
os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=" + os.path.basename(_screen)

from PyQt6.QtCore import QPointF  # noqa: E402
from PyQt6.QtGui import QColor, QImage  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

qapp = QApplication(sys.argv[:1])
qapp.setQuitOnLastWindowClosed(False)
from clipshot import app as appmod, hidpi, i18n, istoriya  # noqa: E402
from clipshot.shapes import ARROW, BLUR, CALLOUT, PENCIL, RECT, TEXT, Shape  # noqa: E402

i18n.set_language("ru")
failures = []


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def wait(cond, ms=4000):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        if cond():
            return True
        QTest.qWait(20)
    return bool(cond())


shots = Path(tmp) / "shots"
shots.mkdir()
SECRET = QColor("#12ab34")      # цвет «личных данных» на исходном снимке: в записи его быть не должно


def picture(w=640, h=400, dpr=1.0):
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor("#ffffff"))
    for x in range(100, 200):
        for y in range(100, 160):
            img.setPixelColor(x, y, SECRET)
    img.setDevicePixelRatio(dpr)
    return img


def shot_name(when, n=1, ext="png"):
    return f"Screenshot_{when:%Y-%m-%d_%H-%M-%S}{'' if n == 1 else f'_{n}'}.{ext}"


def make(when, n=1, ext="png", **kw):
    path = shots / shot_name(when, n, ext)
    assert appmod.hidpi.save_image(picture(**kw), str(path))
    return str(path)


def shape(kind, a, b, color="#d60808", filled=False, text="", number=0):
    s = Shape(kind, color, 2, QPointF(*a), filled)
    s.points = [QPointF(*a), QPointF(*b)]
    s.text, s.number = text, number
    return s


def same(a, b):
    return a.size() == b.size() and a.convertToFormat(QImage.Format.Format_ARGB32) == b.convertToFormat(QImage.Format.Format_ARGB32)


def has_color(img, color, tol=6):
    img = img.convertToFormat(QImage.Format.Format_RGB32)
    for y in range(0, img.height(), 2):
        for x in range(0, img.width(), 2):
            c = img.pixelColor(x, y)
            if abs(c.red() - color.red()) <= tol and abs(c.green() - color.green()) <= tol and abs(c.blue() - color.blue()) <= tol:
                return True
    return False


today = datetime.datetime.now().replace(hour=0, minute=0, second=5, microsecond=0)
app = appmod.Clipshot(qapp)
app.config.update(auto_save_dir=str(shots), theme_chosen=True, tour_done=True, novoe_enabled=False, save_ask=False,
                  save_dir=str(Path(tmp) / "save"))
app.save_config()
root = istoriya.folder()


def edit(path, shapes):
    ed = app.open_from_history(path)
    ed.canvas.shapes = shapes
    ed.canvas.modified = True
    ed.copy_to_clipboard()
    ed.canvas.modified = False
    ed.close()
    qapp.processEvents()


def stroke(points, size=3):
    s = Shape(PENCIL, "#d60808", size, QPointF(*points[0]), False)
    s.points = [QPointF(*p) for p in points]
    return s


def leaked():
    """Картинки записей, где видны «личные данные»."""
    return [f.name for f in root.iterdir() if f.suffix in (".png", ".jpg") and has_color(QImage(str(f)), SECRET, 14)]


arrow = shape(ARROW, (300, 60), (420, 120))
cover = shape(RECT, (90, 90), (210, 170), "#000000", True)

# --- 1. прежняя запись -------------------------------------------------------------------------------------------
a = make(today)
edit(a, [arrow])
istoriya.flush()
check(len(leaked()) == 1, "первая правка без закраски: исходник в записи открыт (проверка самой проверки)")
gate, real_encode = threading.Event(), istoriya._encode
istoriya._encode = lambda image, info: (gate.wait(20), real_encode(image, info))[1]
edit(a, [arrow, cover])
check(leaked() == [] and not list(root.glob("*.json")), "закрасили: открытого исходника на диске нет ещё до того, как готова новая запись")
opened = istoriya.load(a)
check(opened.editable and len(opened.shapes) == 1 and not has_color(opened.image, SECRET), "новая ещё пишется, а снимок уже открывается с правками")
check(istoriya.scan(str(shots))[0].editable, "и отметка «правки» есть")
gate.set()
istoriya.flush()
check(istoriya.load(a).editable and leaked() == [], "запись дописана, закрытого в ней нет")
istoriya._encode = real_encode
a = make(today)
edit(a, [arrow])
istoriya.flush()
real_write = istoriya._write_private


def no_space(path, data):
    raise OSError(28, "No space left on device")


istoriya._write_private = no_space
edit(a, [arrow, cover])
istoriya.flush()
istoriya._write_private = real_write
check(leaked() == [] and not list(root.iterdir()), "место кончилось, новая запись не вышла: старой с открытым исходником тоже нет")
check(not istoriya.load(a).editable and not has_color(istoriya.load(a).image, SECRET), "открывается готовый снимок")

# --- 2. чужая правка файла -------------------------------------------------------------------------------------------
b = make(today, 2)
edit(b, [arrow])
istoriya.flush()
os.utime(b, (time.time() - 50,) * 2)
check(istoriya.cleanup() == 0 and istoriya.load(b).editable, "у файла сменилось только время: запись остаётся")
data = Path(b).read_bytes()
Path(b).write_bytes(data[:-20] + bytes(20))
os.utime(b, (time.time() - 90,) * 2)
check(istoriya.cleanup() == 1 and leaked() == [], "файл переписала другая программа (размер тот же): запись убрана")
b = make(today, 2)
edit(b, [arrow])
istoriya.flush()
picture().scaled(300, 200).save(b)
check(istoriya.cleanup() == 1 and leaked() == [], "и когда размер другой")

# --- 3. поиск по тексту выключили посреди чтения --------------------------------------------------------------------------
b = make(today, 2)
entries = istoriya.scan(str(shots))
for name, last in (("удалили, потом остановили", lambda r: (istoriya.drop_text(), r.stop())),
                   ("остановили, потом удалили", lambda r: (r.stop(), istoriya.drop_text())),
                   ("удалили, остановить не успели", lambda r: istoriya.drop_text())):
    istoriya.TextReader(entries, "auto", reader=lambda p: ("слова", "")).run()
    istoriya.flush()
    was = (root / "text.json").exists()
    late = istoriya.TextReader(entries, "auto", reader=lambda p: (last(late), ("слова", ""))[1])
    late.run()
    istoriya.flush()
    check(was and not (root / "text.json").exists() and istoriya.load_text() == {}, f"{name}: слова не вернулись")
other = Path(tmp) / "other"
other.mkdir()
(other / shot_name(today, 5)).write_bytes(Path(a).read_bytes())
istoriya.TextReader(entries + istoriya.scan(str(other)), "auto", reader=lambda p: ("слова", "")).run()
os.unlink(b)
asked, real_missing = [], istoriya._missing
istoriya._missing = lambda shot, dev=None: (asked.append(shot), real_missing(shot, dev))[1]
gone_too = other / shot_name(today, 5)
kept = gone_too.read_bytes()
gone_too.unlink()
istoriya.prune_text(istoriya.scan(str(shots)), str(shots))
istoriya._missing = real_missing
gone_too.write_bytes(kept)
check(set(istoriya.load_text()) == {a, str(gone_too)} and asked == [b], "слова удалённого снимка убраны, прежнюю папку окно не спрашивает")
mount = Path(tmp) / "podklyucheniya"
(mount / "server" / "snimki").mkdir(parents=True)
far = str(mount / "server" / "snimki" / shot_name(today, 5))
dev = os.stat(mount).st_dev
check(istoriya._missing(far, dev), "папка на месте и пуста, диск тот же: снимок удалён")
(mount / "server" / "snimki").rmdir()
check(istoriya._missing(far, dev), "папки снимков нет, папка над ней на месте: удалён")
(mount / "server").rmdir()
check(istoriya._missing(far, dev), "нет и её: тоже")
real_ismount, real_net = os.path.ismount, istoriya.NET_FOLDERS
os.path.ismount = lambda p: str(p) == str(mount) or real_ismount(p)
check(istoriya._missing(far, dev), "папка лежала прямо на отдельном диске, её удалили: снимок удалён")
istoriya.NET_FOLDERS = tmp
check(not istoriya._missing(far, dev), "от пути осталась общая точка сетевых папок: папка не подключена, снимок не удалён")
os.path.ismount, istoriya.NET_FOLDERS = real_ismount, real_net
was = Path(a).read_bytes()
Path(a).write_bytes(was + b" ")
istoriya.prune_text()
check(a not in istoriya.load_text(), "снимок переписали в другой программе: прежних слов нет")
Path(a).write_bytes(was)
istoriya.TextReader(istoriya.scan(str(shots)), "auto", reader=lambda p: ("слова", "")).run()
for f in list(shots.iterdir()):
    f.unlink()
istoriya.cleanup()
check(a not in istoriya.load_text(), "папка опустела: уборка убрала слова её снимков")
make(today)
make(today, 2)
(other / "заметка.txt").write_text("папка не пуста: она на месте, а снимка в ней нет", encoding="utf-8")
os.unlink(other / shot_name(today, 5))
istoriya.prune_text()
istoriya.flush()
check(istoriya.load_text() == {} and not (root / "text.json").exists(), "снимок прежней папки удалён: его слов тоже нет, пустой указатель не хранится")

# --- 4 и 5. фото --------------------------------------------------------------------------------------------------------
photo = str(shots / shot_name(today, 6, "jpg"))
big = picture(1500, 1200, dpr=3.0)
assert hidpi.save_image(big, photo, {"snapshot_size": "full"}, 92)
app.config["snapshot_size"] = "screen"
ed = app.open_from_history(photo)
check(abs(ed.canvas.base.devicePixelRatio() - 3.0) < 0.01, "фото с телефона открыто в своём масштабе")
ed.canvas.shapes = [arrow]
ed.canvas.modified = True
size = Path(photo).stat().st_size
ed.copy_to_clipboard()
istoriya.flush()
ed.close()
check(QImage(photo).width() == 1500, f"«как на экране»: файл без записи правок не уменьшился ({QImage(photo).width()} из 1500)")
check(Path(photo).stat().st_size > size * 0.7, "и не пережат с низким качеством")
app.config["snapshot_size"] = "full"
opaque = picture().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
check(istoriya._encode(opaque, {"photo": True, "file": "x.jpg"})[1] == "jpg", "исходник фото хранится в JPEG")
check(istoriya._encode(opaque, {"photo": False, "file": "x.png"})[1] == "png", "снимка экрана без потерь")
large = QImage(4000, 3200, QImage.Format.Format_ARGB32_Premultiplied)
large.fill(QColor("#ffffff"))
check(istoriya._encode(large, {"file": "x.png"})[1] == "png" and istoriya._encode(large, {"file": "x.jpg"})[1] == "jpg",
      "большой: как сам файл снимка")
large.setPixelColor(0, 0, QColor(0, 0, 0, 0))
check(istoriya._encode(large, {"photo": True, "file": "x.jpg"})[1] == "png", "с прозрачностью в PNG")

# --- 7. зачёркнутое ---------------------------------------------------------------------------------------------------------
zig = [(95 + i * 4, 100 if i % 2 else 160) for i in range(30)]
check(istoriya.scribbled(stroke(zig, 4)), "зачеркнули карандашом туда-сюда: закрыто")
check(istoriya.scribbled(stroke([(90, 130), (210, 130)], 5)), "провели самой толстой линией по строке: закрыто")
import math  # noqa: E402
ring = [(150 + 60 * math.cos(i / 6), 130 + 40 * math.sin(i / 6)) for i in range(39)]
check(not istoriya.scribbled(stroke(ring, 3)), "обвели кружком: не закрыто, правится")
check(not istoriya.scribbled(stroke([(90, 170), (150, 172), (210, 170)], 3)), "подчеркнули: правится")
check(not istoriya.scribbled(stroke([(100, 120), (115, 140), (150, 90)], 3)), "поставили галочку: правится")
c = make(today, 7)
dense = [(95 + i * 2, 96 if i % 2 else 164) for i in range(57)]
edit(c, [stroke(dense, 4), arrow, shape(TEXT, (900, 900), (950, 930), text="за краем")])
istoriya.flush()
record = json.loads((root / f"{istoriya.key_of(c)}.json").read_text(encoding="utf-8"))
check([s["kind"] for s in record["shapes"]] == [ARROW] and "за краем" not in json.dumps(record, ensure_ascii=False),
      "в записи: зачёркнутое вплавлено, стрелка правится, отрезанная пометка не хранится")

# --- 6. тысячи снимков --------------------------------------------------------------------------------------------------------
many = Path(tmp) / "many"
many.mkdir()
small = Path(a).read_bytes()
for n in range(1500):
    (many / shot_name(today + datetime.timedelta(days=-(n // 40)), n % 40 + 1)).write_bytes(small)
app.config["auto_save_dir"] = str(many)
app.reading.wake = lambda *_a, **_k: None   # слова здесь читает сам тест; при выключенном поиске окно бы их убрало
win = app.open_history()
win.view.selectAll()
check(len(win.selected()) == 1500, "выбраны все 1500")
calls = []
win.view.selectionModel().selectionChanged.connect(lambda *_: calls.append(1))
win.reload()
check(len(win.selected()) == 1500 and len(calls) <= 3, f"список обновился, выбор на месте, пересчётов {len(calls)}")
istoriya.TextReader(win.entries[:300], "auto", reader=lambda p: ("слово " * 50, "")).run()
istoriya.flush()
writes, real_text = [], istoriya._write_text
istoriya._write_text = lambda: (writes.append(1), real_text())[1]
win.view.clearSelection()
rows = [win.model.row_of[e.path] for e in win.entries[:200]]
for r in rows:
    win.view.selectionModel().select(win.model.index(r, 0), win.view.selectionModel().SelectionFlag.Select)
win.delete_selected()
istoriya.flush()
istoriya._write_text = real_text
check(len(win.entries) == 1300 and len(istoriya.load_text()) == 100 and len(writes) <= 2,
      f"удалили 200 снимков: осталось {len(win.entries)}, слов {len(istoriya.load_text())}, указатель переписан {len(writes)} раз")
win.close()
del app.reading.wake
qapp.processEvents()
istoriya.drop_text()

# --- 8. папки ещё нет ------------------------------------------------------------------------------------------------------------
later = Path(tmp) / "Изображения" / "ClipSD"
app.config["auto_save_dir"] = str(later)
win = app.open_history()
check(win.pages.currentIndex() == 1, "снимков ещё нет")
later.mkdir(parents=True)
check(wait(lambda: str(later) in win.watcher.directories(), 6000), "папка появилась: окно следит за ней")
(later / shot_name(today)).write_bytes(small)
check(wait(lambda: len(win.entries) == 1, 6000), "первый снимок появился в окне сам")

# --- 9. чтение -------------------------------------------------------------------------------------------------------------------------
hold = threading.Event()
real_read = istoriya.TextReader._read
istoriya.TextReader._read = lambda self, p: (hold.wait(20), ("слова", ""))[1]
app.config["history_text"] = True
app.reading.wake()
first = app.reading.reader
app.reading.stop()
istoriya.drop_text()
app.reading.wake()
second = app.reading.reader
check(first is not None and second is not first, "чтение остановили и начали заново")
wait(lambda: app.reading.progress is not None)
first.on_progress(7, 9)
first.on_done("")
qapp.processEvents()
check(app.reading.reader is second and app.reading.progress == (0, 1), "сообщения прежнего чтения новое не трогают")
hold.set()
check(wait(lambda: app.reading.reader is None and win.index), "новое дочитано")
istoriya.TextReader._read = real_read
app.apply_settings(dict(hotkey_region=app.config["hotkey_region"], hotkey_fullscreen="", ocr_enabled=False))
istoriya.flush()
check(app.reading.reader is None and win.index == {} and not (root / "text.json").exists() and not istoriya.text_enabled(app.config),
      "распознавание выключили: по истории ничего не читается, прочитанное удалено")
(root / "text.json").write_text("{}", encoding="utf-8")   # Windows: в ту минуту файл был занят и остался
app.reading.wake()
check(not (root / "text.json").exists(), "файл слов остался после выключения: убран при следующем случае")
app.config.update(ocr_enabled=True, history_text=False)
win.close()
qapp.processEvents()
app.config["auto_save_dir"] = str(shots)

# --- 10. занятый файл и недоступная папка ----------------------------------------------------------------------------------------------------
real_replace, tries = os.replace, []


def busy(src, dst):
    tries.append(1)
    if len(tries) < 3:
        raise PermissionError(13, "The process cannot access the file")
    real_replace(src, dst)


hidpi.REPLACE_TRIES, was = 6, hidpi.REPLACE_TRIES
os.replace = busy
saved = hidpi.save_image(picture(), a)
os.replace = real_replace
hidpi.REPLACE_TRIES = was
check(saved and len(tries) == 3, "файл занят на миг: заменён с третьей попытки")
if os.name != "nt" and os.geteuid() != 0:
    ed = app.open_from_history(a)
    ed.canvas.shapes = [arrow]
    ed.canvas.modified = True
    os.chmod(root, 0o000)
    try:
        ed.copy_to_clipboard()
        ok = QImage(a) == ed.render_image().convertToFormat(QImage(a).format()) or same(QImage(a), ed.render_image())
    finally:
        os.chmod(root, 0o700)
    check(ok and ed.exported, "папка истории недоступна: «Скопировать» работает как обычно")
    ed.canvas.modified = False
    ed.close()

# --- 11. повторная проверка ------------------------------------------------------------------------------------------------------------------
a, b = make(today), make(today, 2)


def broken_encode(image, info):
    if info["file"] == a:
        raise MemoryError("не хватило памяти")
    return real_encode(image, info)


istoriya._encode = broken_encode
gate.clear()
edit(a, [arrow])
edit(b, [arrow])
check(istoriya.flush(20) and istoriya.load(b).editable and not istoriya.load(a).editable and not istoriya._queue,
      "одна запись сорвалась: остальные записаны, очередь пуста")
istoriya._encode = real_encode
dead = threading.Thread(target=lambda: None)
dead.start()
dead.join()
istoriya._worker, t0 = dead, time.monotonic()
check(istoriya.flush(3) is False and time.monotonic() - t0 < 2.5, "поток записи умер: выход из программы его не ждёт")
istoriya._worker = None
edit(a, [arrow])
check(istoriya.flush() and istoriya.load(a).editable, "и следующая правка записывается новым потоком")

# сноска
over = shape(CALLOUT, (300, 300), (95, 105), "#ffffff", text="поверх данных")
free = shape(CALLOUT, (300, 60), (420, 300), "#ffffff", text="на пустом месте")
edit(a, [over, free])
istoriya.flush()
back = istoriya.load(a)
check([s.text for s in back.shapes] == ["на пустом месте"], f"сноска над текстом вплавлена, на пустом месте правится: {[s.text for s in back.shapes]}")
box = over.callout_box().toRect().adjusted(2, 2, -2, -2)
check(not has_color(back.image.copy(box), SECRET), "под вплавленной сноской исходника нет")
patch = shape(RECT, (420, 280), (560, 360), "#3366cc")
patch.filled = True
above = shape(CALLOUT, (300, 60), (430, 300), "#ffffff", text="поверх вплавленной")
below = shape(CALLOUT, (300, 60), (430, 300), "#ffffff", text="под вплавленной")
aside = shape(CALLOUT, (300, 60), (430, 200), "#ffffff", text="рядом")
edit(a, [below, patch, above, aside])
istoriya.flush()
check([s.text for s in istoriya.load(a).shapes] == ["рядом"], f"сноски над и под вплавленной фигурой вплавлены, соседняя правится: {[s.text for s in istoriya.load(a).shapes]}")

# уборка уступает сохранению и выходу
slow_calls, real_useless = [], istoriya._useless


def slow_useless(f, data, oldest):
    slow_calls.append(f)
    time.sleep(0.4)
    return real_useless(f, data, oldest)


istoriya._useless = slow_useless
extra = [root / f"{n:032x}.json" for n in range(20)]
for f in extra:
    f.write_text("{}", encoding="utf-8")
istoriya.tidy_later()
check(wait(lambda: slow_calls), "уборка началась")
t0 = time.monotonic()
edit(a, [arrow])
check(wait(lambda: istoriya.key_of(a) not in istoriya._queue) and time.monotonic() - t0 < 2.5, f"правка записана посреди уборки, не после неё ({time.monotonic() - t0:.1f} с)")
n = len(slow_calls)
check(wait(lambda: len(slow_calls) > n + 1) and len(set(slow_calls)) == len(slow_calls), "и уборка идёт дальше, а не с начала")
t0 = time.monotonic()
check(istoriya.flush(5, leaving=True) and time.monotonic() - t0 < 2, f"выход из программы уборку не ждёт ({time.monotonic() - t0:.1f} с)")
istoriya._useless = real_useless
check(any(f.exists() for f in extra), "брошена на полпути")
istoriya._slow.add(("x", 1, 1))
istoriya.tidy_later()
check(istoriya.flush() and not any(f.exists() for f in extra) and istoriya.load(a).editable and not istoriya._tidy_due
      and not istoriya._slow, "в другой раз доводится до конца, не успевшие снимки пробуются снова")

# пустой и испорченный
rec = root / f"{istoriya.key_of(b)}.json"
edit(b, [arrow])
istoriya.flush()
rec.write_text(json.dumps(dict(json.loads(rec.read_text(encoding="utf-8")), saved="вчера")), encoding="utf-8")
check(istoriya.cleanup() == 1 and not rec.exists() and istoriya.load(a).editable, "запись с испорченной датой убрана, уборка не сорвалась")
reads, real_json = [], istoriya._read_json
istoriya.scan(str(shots))
istoriya._read_json = lambda p: (reads.append(p), real_json(p))[1]
listed = istoriya.scan(str(shots))
istoriya._read_json = real_json
check(reads == [] and [e.path for e in listed if e.editable and e.path in (a, b)] == [a], "список снимков второй раз записи не перечитывает, отметка верная")
part = root / "text.0a1b2c3d.part"
part.write_bytes(b"{}")
istoriya.drop_all_edits()
check(part.exists() and not list(root.glob("*-*.png")), "правки больше не хранить: указатель слов, который сейчас пишется, не тронут")
part.unlink()

# файл изменила другая программа, пока снимок открыт
ed = app.open_from_history(a)
told = []
app.notify = lambda text, *_: told.append(text)
other_work = picture(700, 300)
other_work.save(a)
theirs = Path(a).read_bytes()
ed.canvas.shapes = [arrow]
ed.canvas.modified = True
ed.copy_to_clipboard()
mine = ed.autosave_path
check(Path(a).read_bytes() == theirs and mine != a and os.path.dirname(mine) == str(shots) and istoriya.parse_name(os.path.basename(mine))
      and same(QImage(mine), ed.render_image()), f"чужая правка файла цела, своя рядом: {os.path.basename(mine)}")
check(len(told) == 1 and mine in told[0], f"и человеку сказано где: {told}")
ed.canvas.shapes = [arrow, cover]
ed.canvas.modified = True
ed.copy_to_clipboard()
check(ed.autosave_path == mine and len(told) == 1 and same(QImage(mine), ed.render_image()), "дальше правится этот файл, без новых копий")
istoriya.flush()
os.utime(mine, (time.time() + 60,) * 2)
ed.canvas.modified = True
ed.copy_to_clipboard()
check(ed.autosave_path == mine and len(told) == 1, "у файла сменилось только время (копия, синхронизация): файл тот же")
istoriya.flush()
body = Path(mine).read_bytes()
Path(mine).write_bytes(body[:-20] + bytes(20))
os.utime(mine, (time.time() + 90,) * 2)
ed.canvas.modified = True
ed.copy_to_clipboard()
check(ed.autosave_path not in (mine, a) and len(told) == 2, "переписан другой программой с тем же размером: снова отдельно")
Path(ed.autosave_path).unlink()
ed.canvas.modified = True
ed.copy_to_clipboard()
check(len(told) == 2 and Path(ed.autosave_path).stat().st_size > 0, "файла нет: записан на прежнее место, как раньше")
saved_to = ed.autosave_path
Path(saved_to).write_bytes(theirs)
real_save = hidpi.save_image
hidpi.save_image = lambda *a_, **k: False
count = len(list(shots.iterdir()))
ed.canvas.modified = True
ed.copy_to_clipboard()
hidpi.save_image = real_save
check(ed.autosave_path == saved_to and len(list(shots.iterdir())) == count and Path(saved_to).read_bytes() == theirs,
      "а записать не вышло: чужой файл цел, пустых не осталось")
ed.copy_to_clipboard()
check(Path(saved_to).read_bytes() == theirs and ed.autosave_path != saved_to, "и со второго раза чужое не затёрто")
from clipshot import editor as editor_module  # noqa: E402
real_ask, n, count = editor_module.ask_save_path, len(told), len(list(shots.iterdir()))
mine = ed.autosave_path
editor_module.ask_save_path = lambda *a_, **k: mine
ed.canvas.shapes = [arrow]
ed.canvas.modified = True
ed.save_and_close()
editor_module.ask_save_path = real_ask
istoriya.flush()
check(len(list(shots.iterdir())) == count and len(told) == n + 1 and istoriya.load(mine).editable and same(QImage(mine), ed.render_image()),
      f"«Сохранить» в сам файл снимка: один файл, без копии рядом ({told[n:]})")
ed.canvas.modified = False
ed.close()
istoriya.flush()

# программа упала, а пока её не было, файл снимка изменила другая
for foreign in (False, True):
    shot = make(today, 9 + foreign)
    ed = app.open_from_history(shot)
    ed.canvas.shapes = [arrow]
    ed.canvas.modified = True
    ed.exported = ed.restart_written = False
    app.crash_save_now()
    app._crash_save_wait()
    ed.canvas.modified = False      # «сбой»: окна больше нет, запись осталась
    app._recovery_saved = []
    app.editors.remove(ed)
    if foreign:
        other_work.save(shot)
    body = Path(shot).read_bytes()
    n = len(app.editors)
    app.restore_after_restart()
    back, told[:] = app.editors[-1], []
    check(len(app.editors) == n + 1 and back.autosave_path == shot and len(back.canvas.shapes) == 1, "после сбоя снимок открыт с пометкой и помнит свой файл")
    back.canvas.modified = True
    back.copy_to_clipboard()
    istoriya.flush()
    check((Path(shot).read_bytes() == body) == foreign and (back.autosave_path != shot) == foreign and len(told) == foreign,
          "чужая правка цела, своя рядом" if foreign else "файл прежний: правка записана в него")
    back.canvas.modified = False
    back.close()

# поиск по тексту: новые и негодные снимки
istoriya.drop_text()
for f in shots.iterdir():
    f.unlink()
names = [make(today + datetime.timedelta(seconds=n)) for n in range(8)]
bad, late, asked, alive = set(names[-3:]), names[2], [], [False]   # три самых новых читаются первыми и не читаются никогда


def read(self, path):
    asked.append(path)
    if path == late:
        raise ocr.OcrError("ocr.err_timeout")
    if path in bad or not alive[0]:
        raise RuntimeError("не прочитан")
    return "слова " + os.path.basename(path), ""


def probe(self):
    if not alive[0]:
        raise RuntimeError("распознавания нет")


from clipshot import ocr  # noqa: E402
istoriya.TextReader._read, istoriya.TextReader._probe = read, probe
app.config["history_text"] = True
win = app.open_history()
check(wait(lambda: app.reading.reader is None and len(asked) >= 1), "распознавание не работает: чтение остановилось")
qapp.processEvents()
n = len(asked)
win.reload()
qapp.processEvents()
check(1 <= n <= istoriya.text_threads() and app.reading.reader is None and len(asked) == n, f"на первых же снимках, и само не начинается заново от каждой перемены в папке ({n})")
win.close()
qapp.processEvents()
alive[0] = True
win = app.open_history()
check(wait(lambda: app.reading.reader is None and len(win.index) == 7), f"заработало, окно открыли снова: прочитаны все, кроме не успевшего за срок ({len(win.index)})")
check(all(istoriya.load_text()[p][2] == "" for p in bad), "три негодных подряд записаны без слов, остальным они не помешали")
n = len(asked)
win.reload()
qapp.processEvents()
check(wait(lambda: app.reading.reader is None) and late not in istoriya.load_text() and istoriya.unread(win.entries, win.index) == []
      and len(asked) == n, "не успевший пустым не записан и до уборки больше не пробуется")
fresh = make(today + datetime.timedelta(seconds=20))
check(wait(lambda: fresh in win.index and app.reading.reader is None, 8000), "новый снимок при открытом окне: слова прочитаны сами")
win.search.setText(os.path.basename(fresh)[11:30])
win.apply_filter()
check([e.path for e in win.shown] == [fresh], "и он находится")
istoriya.TextReader._read = real_read
win.close()
qapp.processEvents()

print("ИТОГ:", "ВСЁ ХОРОШО" if not failures else f"ОШИБОК {len(failures)}", flush=True)
for f in failures:
    print("  -", f)
sys.stdout.flush()
tmpclean.cleanup()
os._exit(1 if failures else 0)   # окна Qt без порядка удаления: выход сразу, как у программы
