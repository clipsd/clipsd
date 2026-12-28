# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""1.37: «История снимков» (clipshot/istoriya.py, istoriya_ui.py).

1. Список: только файлы ClipSD из папки автосохранения, новые первыми, пустые и чужие не попадают.
2. Правки: «Скопировать» кладёт запись; из истории снимок открывается с теми же пометками, формой, рамкой и полями,
   готовая картинка та же до пикселя; дальнейшая правка обновляет тот же файл.
3. Закрытое остаётся закрытым: в записи нет ни исходника под размытием и заливкой, ни текста пометок под ними, ни
   того, что за формой снимка.
4. Файл изменила другая программа, запись испорчена, правки выключены: открывается сама картинка; запись убирается.
5. Уборка: без файла снимка, старше срока, сверх объёма; снимки человека не трогаются; недоступная папка не «удаление».
6. Права: папка 0700, файлы 0600.
7. Поиск: дата, имя, текст; указатель появляется только по включению и удаляется при выключении; изменённый и удалённый
   снимок теряет свои слова сразу.
8. Окно: заголовки дней не выбираются, Enter открывает, Delete в корзину, Ctrl+C, меню, пустые состояния, папка
   изменилась: список обновился; снимок, открытый в редакторе, второй раз не открывается.
9. Команда --history, пункт меню значка, кнопка и Ctrl+H в редакторе, настройки.
10. После перезапуска для обновления снимок возвращается с рамкой, тенью и полями (ошибка до 1.37).
11. 12 языков: все строки есть, подписи кнопок не обрезаны ни на одном языке на экранах 1280 и 800.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/istoriya137_test.py
"""
import tmpclean  # noqa: F401  (временные папки этого теста убираются при его выходе)
import datetime
import json
import os
import stat
import sys
import tempfile
import time
import types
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

from PyQt6.QtCore import QDate, QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

qapp = QApplication(sys.argv[:1])
qapp.setQuitOnLastWindowClosed(False)
from clipshot import app as appmod, forma, i18n, ipc, istoriya, istoriya_ui, ocr, ten_ramka  # noqa: E402
from clipshot.shapes import ARROW, BLUR, NUMBER, RECT, TEXT, Shape  # noqa: E402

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


now = datetime.datetime.now().replace(microsecond=0)
today = now.replace(hour=0, minute=0, second=5)
yesterday = today - datetime.timedelta(days=1)
old = datetime.datetime(2025, 3, 8, 14, 5, 9)

app = appmod.Clipshot(qapp)
app.config.update(auto_save_dir=str(shots), theme_chosen=True, tour_done=True, novoe_enabled=False, save_ask=False,
                  save_dir=str(Path(tmp) / "save"))
app.save_config()

# --- 1. список -----------------------------------------------------------------------------------
a = make(today)
b = make(today, 2)
c = make(yesterday, ext="jpg")
d = make(old)
(shots / shot_name(today, 3)).write_bytes(b"")
(shots / "photo.png").write_bytes(b"x")
(shots / "Screenshot_2025-13-40_10-10-10.png").write_bytes(b"x")
(shots / (shot_name(today, 4) + ".123.part")).write_bytes(b"x")
(shots / shot_name(today, 5)).mkdir()
names = [e.path for e in istoriya.scan(str(shots))]
check(names == [b, a, c, d], "в списке только снимки ClipSD, новые первыми, пустые и чужие файлы не попали")
check(istoriya.scan(str(shots / "нет")) == [], "папки нет: список пустой, без ошибки")
check(all(not e.editable for e in istoriya.scan(str(shots))), "у снимков без правок отметки «правки» нет")

# --- 2. правки ------------------------------------------------------------------------------------
editor = app.open_from_history(a)
check(editor is not None and editor.autosave_path == a and not editor.canvas.modified and not editor.only_in_memory,
      "снимок из истории открыт: тот же файл, без отметки «изменено»")
check(app.open_from_history(a) is editor and len(app.editors) == 1, "уже открытый снимок второй раз не открывается")
editor.copy_to_clipboard()
istoriya.flush()
check(not istoriya.scan(str(shots))[1].editable, "скопировали без правок: файл и история не тронуты")
arrow = shape(ARROW, (300, 60), (420, 120))
number = shape(NUMBER, (500, 300), (500, 300), number=3)
note = shape(TEXT, (320, 300), (420, 330), text="смотри сюда")
editor.canvas.shapes = [arrow, number, note]
editor.canvas.deco = ten_ramka.Deco(shadow=True, frame=True, margin_on=True, margin=40)
editor.canvas.modified = True
editor.copy_to_clipboard()
check(istoriya.flush(), "запись истории дописана")
ready = editor.render_image()
entry = next(e for e in istoriya.scan(str(shots)) if e.path == a)
check(entry.editable, "после «Скопировать» у снимка есть отметка «правки»")
check(same(QImage(a), ready), "файл снимка обновлён готовой картинкой")
editor.close()
qapp.processEvents()
check(app.editors == [], "редактор закрылся без вопроса")
editor = app.open_from_history(a)
got = editor.canvas.shapes
check([s.kind for s in got] == [ARROW, NUMBER, TEXT] and got[2].text == "смотри сюда" and got[1].number == 3,
      "пометки вернулись правимыми")
check(editor.canvas.deco.active and editor.canvas.deco.margin == 40 and editor.canvas.deco.shadow, "рамка, тень и поля вернулись")
check(same(editor.render_image(), ready), "готовая картинка та же до пикселя")
check(not editor.canvas.modified, "открытый снимок не считается изменённым")
del editor.canvas.shapes[2]
editor.canvas.deco = ten_ramka.Deco()
editor.canvas.modified = True
editor.copy_to_clipboard()
istoriya.flush()
check(same(QImage(a), editor.render_image()), "дальнейшая правка обновила тот же файл")
editor.close()
opened = istoriya.load(a)
check(opened.editable and len(opened.shapes) == 2 and opened.deco is None, "запись заменена новой, прежней текстовой пометки нет")
pictures = [f for f in istoriya.folder().iterdir() if f.suffix in (".png", ".jpg")]
check(len(pictures) == 1, f"прежняя картинка записи убрана ({len(pictures)})")

# --- 3. закрытое остаётся закрытым ------------------------------------------------------------------
def record_of(path):
    data = json.loads((istoriya.folder() / f"{istoriya.key_of(path)}.json").read_text(encoding="utf-8"))
    return data, QImage(str(istoriya.folder() / data["image"]))


check(has_color(picture(), SECRET), "на исходном снимке личные данные есть (проверка самой проверки)")
for what, cover in (("размытие", shape(BLUR, (90, 90), (210, 170))),
                    ("заливка", shape(RECT, (90, 90), (210, 170), "#000000", True))):
    if what == "размытие":
        cover.solid = True
    editor = app.open_from_history(b)
    under = shape(TEXT, (110, 110), (190, 140), text="пароль под закраской")
    free = shape(ARROW, (300, 60), (420, 120))
    above = shape(ARROW, (80, 80), (220, 180), "#1e78ff")
    editor.canvas.shapes = [under, free, cover, above]
    editor.canvas.modified = True
    editor.copy_to_clipboard()
    istoriya.flush()
    ready = editor.render_image()
    editor.close()
    data, base = record_of(b)
    check(not has_color(base, SECRET), f"{what}: в картинке записи закрытого нет")
    check("пароль" not in json.dumps(data, ensure_ascii=False), f"{what}: текст пометки под закраской в запись не попал")
    check(len(data["shapes"]) == 2, f"{what}: правимыми остались стрелки, закраска и текст под ней вплавлены")
    editor = app.open_from_history(b)
    check(same(editor.render_image(), ready), f"{what}: готовая картинка из истории та же до пикселя")
    editor.close()
    make(today, 2)   # исходный снимок снова на месте: запись к нему больше не подходит
    istoriya.drop(b)

editor = app.open_from_history(b)
editor.canvas.form = forma.Form(forma.CIRCLE, QPointF(500, 200), 90)
editor.canvas.modified = True
editor.copy_to_clipboard()
istoriya.flush()
ready = editor.render_image()
editor.close()
data, base = record_of(b)
check(data["form"] and not has_color(base, SECRET), "форма снимка: того, что за кругом, в записи нет")
editor = app.open_from_history(b)
check(not editor.canvas.form.is_rect, "форма вернулась")
check(same(editor.render_image(), ready), "форма: готовая картинка та же до пикселя")
editor.close()

# --- 4. запись не подходит ----------------------------------------------------------------------------
make(today)
opened = istoriya.load(a)
check(not opened.editable and same(opened.image, picture()), "файл изменила другая программа: открывается сам файл")
check(not next(e for e in istoriya.scan(str(shots)) if e.path == a).editable, "и отметки «правки» нет")
rec = istoriya.folder() / f"{istoriya.key_of(b)}.json"
good = rec.read_bytes()
for bad in (b"{", b"[]", b'{"v": 1}', b'{"v": 99}', b"\xff\xfe"):
    rec.write_bytes(bad)
    opened = istoriya.load(b)
    if opened is None or opened.editable:
        check(False, f"испорченная запись {bad!r}: открывается картинка")
        break
else:
    check(True, "испорченная запись: открывается сама картинка, программа не падает")
data = json.loads(good)
data["image"] = "../../../etc/passwd"
rec.write_text(json.dumps(data), encoding="utf-8")
check(not istoriya.load(b).editable, "имя картинки в записи только из своей папки")
rec.write_bytes(good)
check(istoriya.load(b).editable, "запись цела: правки на месте (проверка самой проверки)")
(shots / shot_name(old, 9)).write_bytes(b"not a picture")
check(istoriya.load(str(shots / shot_name(old, 9))) is None and app.open_from_history(str(shots / shot_name(old, 9))) is None,
      "битый файл снимка: ничего не открывается, без падения")
os.unlink(shots / shot_name(old, 9))
app.config["history_edits"] = False
editor = app.open_from_history(b)
editor.canvas.shapes = [shape(ARROW, (300, 60), (420, 120))]
editor.canvas.modified = True
editor.copy_to_clipboard()
editor.close()
istoriya.flush()
check(not rec.exists(), "правки выключены: запись не пишется, прежняя (уже неверная) убрана")
app.config["history_edits"] = True

# масштаб экрана: снимок с экрана 150 % открывается в своём размере
e150 = make(old, 2, dpr=1.5)
check(abs(istoriya.load(e150).image.devicePixelRatio() - 1.5) < 0.01, "снимок с экрана 150 % открывается в том же размере")
check(istoriya.load(d).image.devicePixelRatio() == 1.0, "снимок с экрана 100 % как есть")
os.unlink(e150)

# --- 5. уборка --------------------------------------------------------------------------------------------


def edited(path):
    ed = app.open_from_history(path)
    ed.canvas.shapes = [shape(ARROW, (300, 60), (420, 120))]
    ed.canvas.modified = True
    ed.copy_to_clipboard()
    ed.close()
    istoriya.flush()


for p in (a, b, d):
    edited(p)
root = istoriya.folder()
check(len(list(root.glob("*.json"))) == 3, "три записи")
if os.name != "nt":
    check(stat.S_IMODE(root.stat().st_mode) == 0o700 and
          all(stat.S_IMODE(f.stat().st_mode) == 0o600 for f in root.iterdir()), "папка 0700, файлы 0600")
check(istoriya.cleanup() == 0, "нужное не убирается")
os.unlink(d)
check(istoriya.cleanup() == 1 and len(list(root.iterdir())) == 4, "снимок удалён: его запись убрана вместе с картинкой")
check(istoriya.cleanup(keep_bytes=1) == 2 and Path(a).exists() and Path(b).exists(), "сверх объёма: записи убраны, снимки целы")
edited(a)
check(istoriya.cleanup(now=time.time() + 181 * 86400) == 1 and Path(a).exists(), "старше срока: запись убрана, снимок цел")
edited(a)
away = shots.with_name("shots-away")
shots.rename(away)
rec = root / f"{istoriya.key_of(a)}.json"
data = json.loads(rec.read_text(encoding="utf-8"))
rec.write_text(json.dumps(dict(data, dev=data["dev"] + 1)), encoding="utf-8")
check(istoriya.cleanup() == 0 and rec.exists(), "папка снимков была на другом диске, диск вынули: записи не убираются")
rec.write_text(json.dumps(dict(data, dev=None)), encoding="utf-8")
check(istoriya.cleanup() == 0 and rec.exists(), "диск неизвестен: тоже")
rec.write_text(json.dumps(data), encoding="utf-8")
check(istoriya.cleanup() == 1 and not rec.exists(), "папку снимков удалили целиком: записи её снимков убраны")
away.rename(shots)
edited(a)
stray = root / ("0" * 32 + "-00000000.png")
stray.write_bytes(b"x")
istoriya.cleanup()
check(stray.exists(), "свежая картинка без записи не трогается (идёт запись)")
os.utime(stray, (time.time() - 7200,) * 2)
istoriya.cleanup()
check(not stray.exists(), "остаток обрыва старше часа убран")

# --- 7. поиск -----------------------------------------------------------------------------------------------
check(not istoriya.text_enabled(appmod.DEFAULTS), "чтение текста со снимков выключено, пока человек не включит")
words = {a: "Счёт на оплату Варна", b: "Инструкция терморегулятор"}
done = []
reader = istoriya.TextReader(istoriya.scan(str(shots)), "auto", on_progress=lambda n, t: done.append((n, t)),
                             on_done=lambda r: done.append(r), reader=lambda p: (words.get(p, ""), ""))
reader.run()
check(done == [(0, 3), (1, 3), (2, 3), (3, 3), ""], "прочитаны все снимки")
istoriya.flush()   # указатель на диск пишется в фоне
index = istoriya.load_text()
entries = {e.path: e for e in istoriya.scan(str(shots))}
check(istoriya.text_of(entries[a], index).startswith("Счёт") and istoriya.unread(entries.values(), index) == [], "слова в указателе")
check(istoriya.matches("счет варна", istoriya.text_of(entries[a], index)) and not istoriya.matches("счёт софия", "Счёт Варна"),
      "поиск: все слова, без разницы е/ё и регистра")
if os.name != "nt":
    check(stat.S_IMODE((root / "text.json").stat().st_mode) == 0o600, "указатель 0600")
edited(a)
check(istoriya.text_of(entries[a], istoriya.load_text()) == "" and a not in istoriya.load_text(),
      "снимок изменили (закрасили): прежних слов в указателе нет сразу")


def failing(_p):
    raise RuntimeError("распознавания нет")


done.clear()
istoriya.TextReader([entries[b]] * 5, "auto", on_done=done.append, reader=failing, probe=lambda: failing(0)).run()
check(done == ["распознавания нет"], "распознавание не работает: чтение останавливается и говорит причину")
istoriya.drop_text()
late = istoriya.TextReader([entries[b]], "auto", reader=lambda p: (istoriya.drop_text(), late.stop(), ("слова", ""))[2])
late.run()
istoriya.flush()
check(not (root / "text.json").exists(), "поиск по тексту выключили посреди чтения: указатель не появляется снова")

from PyQt6.QtCore import QRectF  # noqa: E402
from clipshot import ocr  # noqa: E402
tall = str(Path(tmp) / "tall.png")
page = QImage(200, 7000, QImage.Format.Format_RGB32)
page.fill(QColor("white"))
for y in range(7000):      # цвет строки: её номер
    page.setPixelColor(0, y, QColor.fromRgb(y))
page.save(tall)
parts, real_ocr = [], ocr.recognize_background
ocr.recognize_background = lambda im, langs: (parts.append((im.pixel(0, 0) & 0xFFFFFF, im.height())),
                                                [ocr.Word("ы" * 9000, QRectF(5, 7, 30, 12), 0), ocr.Word("лишнее", QRectF(), 1)])[1]
reader = istoriya.TextReader([], "auto")
text, boxes = reader._read(tall)
check(parts == [(0, 3000), (2920, 3000), (5840, 1160)] and len(text) == 3 * istoriya.TEXT_LIMIT + 2,
      f"длинный снимок читается полосами с перекрытием, до самого низа: {parts}")
file_now = os.stat(tall)
item = [file_now.st_size, file_now.st_mtime_ns, text, 0, boxes]
at = types.SimpleNamespace(path=tall, size=item[0], mtime_ns=item[1])
check(istoriya.boxes_of(at, {tall: item}) == [(5, y + 7, 30, 12) for y in (0, 2920, 5840)], "места слов посчитаны от верха всего снимка")
check(istoriya.boxes_of(at, {tall: item[:4] + ["AAA"]}) == istoriya.boxes_of(at, {tall: item[:4] + [None]}) == istoriya.boxes_of(at, {}) == [],
      "мест нет или они испорчены: слова ищутся, рамок просто нет")
check(istoriya.unread([at], {tall: item}) == [] and istoriya.unread([at], {tall: item[:4] + [None]}) == [at], "без мест снимок перечитается")
parts.clear()
page.copy(0, 0, 200, 3000).save(tall)
reader._read(tall)
check(parts == [(0, 3000)], "обычный снимок целиком")
page.save(tall)
parts.clear()
ocr.recognize_background = lambda im, langs: (parts.append(1), reader.stop(), [])[2]
check(reader._read(tall) is None and len(parts) == 1, "окно закрыли посреди длинного снимка: чтение бросается, половина слов не записывается")
ocr.recognize_background = real_ocr
if ocr.find_tesseract():
    istoriya.TextReader([], "eng")._probe()
    check(True, "пустая картинка читается настоящим Tesseract без ошибки")

# --- 8. окно -------------------------------------------------------------------------------------------------
e = make(old)
app.handle_command("history")
win = app._history
check(isinstance(win, istoriya_ui.HistoryWindow) and win.isVisible(), "команда history открывает окно")
check(app.open_history() is win, "второй раз поднимается то же окно")
rows = win.model.rows
check([r[0] for r in rows] == ["head", "shot", "shot", "head", "shot", "head", "shot"], "дни заголовками, снимки под ними")
check(rows[0][1] == "Сегодня" and rows[0][2] == 2 and rows[3][1] == "Вчера" and "2025" in rows[5][1] and "март" in rows[5][1],
      f"заголовки: {rows[0][1]}, {rows[3][1]}, {rows[5][1]}")
check(istoriya_ui.day_title(datetime.date(2026, 1, 1), QDate(2026, 1, 2)) == "Вчера", "«Вчера» через границу года")
check([x.path for x in win.selected()] == [b], "сразу выбран самый новый")
QTest.keyClick(win.view, Qt.Key.Key_Right)
QTest.keyClick(win.view, Qt.Key.Key_Right)
check([x.path for x in win.selected()] == [c], "стрелка вправо перешагивает заголовок дня")
QTest.keyClick(win.view, Qt.Key.Key_Left)
check([x.path for x in win.selected()] == [a], "стрелка влево тоже")
QTest.keyClick(win.view, Qt.Key.Key_Home)
check([x.path for x in win.selected()] == [b], "Home: первый снимок, а не заголовок")
check(not win.model.flags(win.model.index(0, 0)), "заголовок дня не выбирается")
check(wait(lambda: win.thumbs.cache), "картинки прочитаны в фоне")
check(all(not p.isNull() and p.width() <= win.delegate.thumb_box().width() for p in win.thumbs.cache.values()), "и уменьшены")
QTest.keyClick(win.view, Qt.Key.Key_Return)
check(len(app.editors) == 1 and app.editors[0].autosave_path == b, "Enter открывает в редакторе")
ed = app.editors[0]
QGuiApplication.clipboard().clear()
QTest.keyClick(win.view, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
check(QGuiApplication.clipboard().mimeData().hasImage(), "Ctrl+C: снимок в буфере картинкой")
win.view.selectAll()
check(len(win.selected()) == 4 and not win.open_button.isEnabled() and win.copy_button.isEnabled(), "выбраны все: открыть нельзя, копировать можно")
win.copy_selected()
check(len(QGuiApplication.clipboard().mimeData().urls()) == 4, "несколько снимков копируются файлами")
check("4" in win.status.text(), f"строка: {win.status.text()}")
mime = win.model.mimeData([win.model.index(1, 0), win.model.index(0, 0)])
check([os.path.normpath(u.toLocalFile()) for u in mime.urls()] == [os.path.normpath(b)], "перетаскивание наружу: файл снимка")
win.search.setText("вчера")
win.apply_filter()
check([x.path for x in win.shown] == [c], "поиск «вчера»")
win.search.setText("8 марта 2025")
win.apply_filter()
check([x.path for x in win.shown] == [e], "поиск по дате словами")
win.search.setText("08.03.2025")
win.apply_filter()
check([x.path for x in win.shown] == [e], "поиск по дате цифрами")
win.search.setText("такого нет")
win.apply_filter()
check(win.pages.currentIndex() == 1 and "Ничего" in win.empty_title.text() and win.empty_button.isVisibleTo(win), "ничего не нашлось: понятное сообщение")
win._empty_action()
win.apply_filter()
check(len(win.shown) == 4 and win.pages.currentIndex() == 0, "«Сбросить поиск» возвращает список")
QTest.keyClicks(win.view, "8")
check(win.search.text() == "8", "набор в списке уходит в поиск")
win.search.clear()
win.apply_filter()

# удаление
win.view.setFocus()
row = win.model.row_of[b]
win.view.selectionModel().setCurrentIndex(win.model.index(row, 0), istoriya_ui.QItemSelectionModel.SelectionFlag.ClearAndSelect)
edited_before = (root / f"{istoriya.key_of(b)}.json").exists()
QTest.keyClick(win.view, Qt.Key.Key_Delete)
check(not Path(b).exists() and b not in win.model.row_of, "Delete: снимка в папке и в списке нет")
trash = Path(os.environ["XDG_DATA_HOME"]) / "Trash" / "files" / Path(b).name
check(sys.platform != "linux" or trash.exists(), "файл в корзине, вернуть можно")
check(not (root / f"{istoriya.key_of(b)}.json").exists(), f"запись правок удалённого снимка убрана (была: {edited_before})")
check([x.path for x in win.selected()] == [a], "выбор остался рядом")
check(ed.autosave_path is None and ed.only_in_memory, "удалённый снимок открыт в редакторе: файл сам не вернётся, при закрытии будет вопрос")
ed.only_in_memory = False
ed.canvas.modified = False
ed.close()

# папка изменилась снаружи
f2 = make(today, 7)
check(wait(lambda: f2 in win.model.row_of), "новый снимок появился в списке сам")
os.unlink(f2)
check(wait(lambda: f2 not in win.model.row_of), "удалённый в проводнике исчез сам")
gone = win.entries[0]
os.unlink(e)
win.view.selectionModel().setCurrentIndex(win.model.index(win.model.row_of[e], 0), istoriya_ui.QItemSelectionModel.SelectionFlag.ClearAndSelect)
win.open_selected()
check(e not in win.model.row_of and app.editors == [], "файл пропал за миг до открытия: сообщение, список обновлён")

# поиск по тексту из окна (распознавание подменено)
real_read, real_help = istoriya.TextReader._read, ocr.engine_help
istoriya.TextReader._read = lambda self, p: (words.get(p, ""), "")
ocr.engine_help = lambda langs=None: None
win.text_box.click()
check(app.config["history_text"] is True and wait(lambda: app.reading.reader is None and bool(win.index)), "галочка включает чтение текста")
win.search.setText("оплату")
win.apply_filter()
check([x.path for x in win.shown] == [a], "нашлось по слову на снимке")
check("тексту на снимке" in win.search.placeholderText(), "подсказка поля поиска говорит о тексте")
app.apply_settings(dict(hotkey_region=app.config["hotkey_region"], hotkey_fullscreen="", history_text=False))
check(not win.text_box.isChecked() and not (root / "text.json").exists() and win.index == {}, "выключили в настройках: прочитанное удалено, окно знает")
istoriya.TextReader._read, ocr.engine_help = real_read, real_help
win.search.clear()
win.apply_filter()
app.apply_settings(dict(hotkey_region=app.config["hotkey_region"], hotkey_fullscreen="", history_edits=False))
check(not list(root.glob("*.json")), "«Хранить правки» выключили: записи убраны")
check(Path(a).exists() and Path(c).exists(), "снимки целы")
app.config["history_edits"] = True

# смена языка при открытом окне
app.set_language("en")
check(app._history is not None and app._history.windowTitle() == "Screenshot history", "язык сменили: окно истории на новом языке")
app.set_language("ru")
win = app._history
check(wait(win.isActiveWindow), "новое окно истории впереди")
QTest.keyClick(win, Qt.Key.Key_Escape)
qapp.processEvents()
check(app._history is None, "Esc закрывает окно")
app.config["auto_save"] = False
app.config["auto_save_dir"] = str(shots / "пусто")
win = app.open_history()
check("выключено" in win.empty_title.text() and win.empty_button.text() == "Открыть настройки", "автосохранение выключено: объяснение и кнопка")
app.config["auto_save"] = True
win.reload()
check("появятся" in win.empty_title.text() and not win.empty_button.isVisibleTo(win), "снимков ещё нет: понятное сообщение")
win.close()
app.config["auto_save_dir"] = str(shots)

# --- 9. откуда открывается --------------------------------------------------------------------------------------
check(ipc.command_from_args(["--history"]) == "history", "clipsd --history")
menu = app._build_tray_menu()
item = next((x for x in menu.actions() if x.data() == "history"), None)
check(item is not None and item.text() == "История снимков" and not item.icon().isNull(), "пункт в меню значка")
editor = app.open_from_history(a)
check(editor.history_button.isVisible() and "Ctrl+H" in editor.history_button.toolTip() and editor.history_button.accessibleName(),
      "часы в шапке редактора с подсказкой и именем для диктора")
editor.history_button.click()
check(app._history is not None, "кнопка открывает историю")
app._history.close()
qapp.processEvents()

# --- 10. перезапуск для обновления ---------------------------------------------------------------------------------
editor.canvas.shapes = [shape(ARROW, (300, 60), (420, 120))]
editor.canvas.deco = ten_ramka.Deco(shadow=True, frame=True, margin_on=True, margin=32)
editor.canvas.modified = True
before = editor.render_image()
check(app._save_editors_for_restart() == 1, "снимок записан для возврата после обновления")
editor.canvas.modified = False
editor.close = lambda: None
names = list(app.config.get("restore_images") or [])
app.editors.clear()
app.restore_after_restart()
back = app.editors[-1] if app.editors else None
check(back is not None and back.canvas.deco.active and back.canvas.deco.margin == 32 and same(back.render_image(), before),
      "после перезапуска снимок вернулся с рамкой, тенью и полями")

# --- 11. языки -------------------------------------------------------------------------------------------------------
keys = set(json.loads((Path(i18n.__file__).parent / "ru" / "istoriya.json").read_text(encoding="utf-8")))
for lang in ("ru", "en", "bg", "uk", "de", "fr", "es", "it", "pt", "pl", "tr", "zh"):
    cat = json.loads((Path(i18n.__file__).parent / lang / "istoriya.json").read_text(encoding="utf-8"))
    flat = json.dumps(cat, ensure_ascii=False)
    i18n.set_language(lang)
    win = istoriya_ui.HistoryWindow(app)
    win.open_centered()
    bad = []
    for width in (win.width(), 800, win.minimumWidth()):
        win.resize(width, 520)
        qapp.processEvents()
        for btn in (win.delete_button, win.reveal_button, win.pin_button, win.copy_button, win.open_button, win.folder_button, win.text_box):
            if btn.isVisible() and btn.width() < btn.sizeHint().width():
                bad.append((width, btn.text(), btn.width(), btn.sizeHint().width()))
        if not (win.open_button.isVisible() and win.copy_button.isVisible() and win.delete_button.isVisible()):
            bad.append((width, "главные кнопки спрятаны"))
        if win.width() > 1280:
            bad.append((width, "шире экрана"))
    ok = set(cat) == keys and "\u2014" not in flat and win.minimumWidth() <= 780 and not bad
    check(ok, f"{lang}: все строки, кнопки не обрезаны, наименьшая ширина {win.minimumWidth()} {bad or ''}")
    win.close()
i18n.set_language("ru")

print("ИТОГ:", "ВСЁ ХОРОШО" if not failures else f"ОШИБОК {len(failures)}", flush=True)
for f in failures:
    print("  -", f)
sys.stdout.flush()
tmpclean.cleanup()
os._exit(1 if failures else 0)   # окна Qt без порядка удаления: выход сразу, как у программы
