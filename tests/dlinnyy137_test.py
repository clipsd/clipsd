# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later. Распространяется по лицензии GNU GPL v3 или более поздней,
# без каких-либо гарантий; полный текст: файл LICENSE или <https://www.gnu.org/licenses/gpl-3.0.html>.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""«Длинный снимок» (1.37), склейка кадров (clipshot/dlinnyy.py) на нарисованной странице с вымышленным текстом:
готовый снимок сверяется со страницей точка в точку. Запуск: python3 tests/dlinnyy137_test.py"""

import tmpclean  # noqa: F401  (временные папки этого теста убираются при его выходе)
import os
import random
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("XDG_CONFIG_HOME", tempfile.mkdtemp(prefix="clipsd-dlin-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtCore import QPoint, QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QImage, QPainter
from PyQt6.QtWidgets import QApplication

app = QApplication.instance() or QApplication(sys.argv[:1])

from clipshot import dlinnyy as D

bad = 0


def check(name, ok, info=""):
    global bad
    print(("ok   " if ok else "FAIL ") + name + (f"  [{info}]" if info != "" else ""), flush=True)
    bad += 0 if ok else 1


WORDS = ("лампа стол окно дорога река берег письмо чашка мост поле ветер книга полка утро вечер карта парус сахар "
         "зерно крыша лестница забор тропа камень облако").split()


def page(width, height, seed=1, table=False):
    """Страница: абзацы, картинки, цветные полосы. table: одинаковые строки таблицы, разные только числа."""
    rnd = random.Random(seed)
    img = QImage(width, height, QImage.Format.Format_RGB32)
    img.fill(Qt.GlobalColor.white)
    p = QPainter(img)
    font = QFont()
    font.setPixelSize(15)
    p.setFont(font)
    y = 30
    while y < height:
        kind = rnd.random()
        if table:
            p.setPen(QColor("#c8d0db"))
            p.drawLine(0, y + 9, width, y + 9)
            p.setPen(QColor("#16181c"))
            p.drawText(20, y, "Товар на складе")
            p.drawText(width // 2, y, "в наличии")
            p.drawText(width - 160, y, str(rnd.randrange(10000, 99999)))
            y += 30
        elif kind < 0.08:
            p.fillRect(20, y, width - 60, 90, QColor.fromHsv(rnd.randrange(360), 120, 220))
            for _ in range(12):
                p.fillRect(rnd.randrange(20, width - 80), y + rnd.randrange(70), 30, 14, QColor.fromHsv(rnd.randrange(360), 200, 160))
            y += 120
        elif kind < 0.2:
            y += rnd.randrange(20, 70)
        else:
            p.setPen(QColor("#16181c"))
            p.drawText(20, y, " ".join(rnd.choice(WORDS) for _ in range(max(2, width // 75))))
            y += 23
    p.end()
    return img


class View:
    """Окно просмотра страницы: прокрутка, шапка, подвал, боковое меню, кнопка внизу, полоса прокрутки, наведение."""

    def __init__(self, doc, h, head=0, foot=0, side=0, button=False, bar=True, hover=None, lazy=None):
        self.doc, self.h, self.head, self.foot, self.side = doc, h, head, foot, side
        self.button, self.bar, self.hover, self.lazy = button, bar, hover, lazy or {}
        self.w = doc.width()

    def shot(self, y, tick=0, head=None):
        head = self.head if head is None else head
        img = QImage(self.w, self.h, QImage.Format.Format_RGB32)
        img.fill(Qt.GlobalColor.white)
        p = QPainter(img)
        p.drawImage(QPoint(0, 0), self.doc, QRect(0, y, self.w, self.h))
        for (a, b), ready in self.lazy.items():      # картинка страницы ещё не загрузилась
            if tick < ready:
                p.fillRect(0, a - y, self.w, b - a, QColor("#e3e6eb"))
        if self.hover is not None:
            p.fillRect(0, self.hover, self.w, 24, QColor(30, 120, 255, 40))
        f = QFont()
        f.setPixelSize(14)
        p.setFont(f)
        if self.side:
            p.fillRect(0, 0, self.side, self.h, QColor("#eef1f5"))
            for i in range(self.h // 28):
                p.drawText(8, 20 + i * 28, WORDS[i % len(WORDS)])
        if head:
            p.fillRect(0, 0, self.w, head, QColor("#20304a"))
            p.setPen(Qt.GlobalColor.white)
            p.drawText(16, head // 2 + 5, "Пример сайта    Главная    Каталог    Доставка")
        if self.foot:
            p.fillRect(0, self.h - self.foot, self.w, self.foot, QColor("#f4f0e6"))
            p.setPen(Qt.GlobalColor.black)
            p.drawText(16, self.h - self.foot // 2 + 5, "Введите сообщение")
        if self.button:
            p.setBrush(QColor("#157a40"))
            p.setPen(Qt.GlobalColor.white)
            p.drawEllipse(self.w - 90, self.h - 80, 50, 50)
            p.drawText(self.w - 72, self.h - 50, "?")
        if self.bar:
            p.fillRect(self.w - 14, 0, 14, self.h, QColor("#f0f0f0"))
            t = round(y * self.h / self.doc.height())
            p.fillRect(self.w - 12, t, 10, 40, QColor("#9aa1ab"))
        p.end()
        return img


def run(view, ys, **kw):
    s = D.Stitcher(**kw)
    states = [s.add(view.shot(y, i)) for i, y in enumerate(ys)]
    return s, states


def diff_rows(got, want, right=14, left=0, skip=()):
    """Строки, где картинки отличаются (без полосы прокрутки справа)."""
    if got.size() != want.size():
        return [f"размер {got.width()}x{got.height()} вместо {want.width()}x{want.height()}"]
    a, b = got.convertToFormat(QImage.Format.Format_RGB32), want.convertToFormat(QImage.Format.Format_RGB32)
    out = []
    pa, pb = a.constBits(), b.constBits()
    pa.setsize(a.sizeInBytes()), pb.setsize(b.sizeInBytes())
    da, db, st = bytes(pa), bytes(pb), a.bytesPerLine()
    for y in range(a.height()):
        if any(m <= y < n for m, n in skip):
            continue
        if da[y * st + left * 4:y * st + (a.width() - right) * 4] != db[y * st + left * 4:y * st + (a.width() - right) * 4]:
            out.append(y)
    return out


def brief(rows):
    return f"{len(rows)} строк: {rows[:3]}...{rows[-3:]}" if rows else ""


print("--- простая страница вниз")
doc = page(800, 5000)
v = View(doc, 600)
ys = list(range(0, 4400, 130)) + [4400]
s, st = run(v, ys)
check("все кадры встали на место", st[0] == D.FIRST and set(st[1:]) == {D.MOVED}, set(st))
check("снимок равен странице", not (d := diff_rows(s.result(), doc)), brief(d))
check("число кадров и высота", s.frames == len(ys) - 1 and s.height == 5000, (s.frames, s.height))
check("шапки и подвала нет", (s.head, s.foot) == (0, 0), (s.head, s.foot))

print("--- стоим на месте, мигает курсор, прокрутка туда и обратно")
s = D.Stitcher()
s.add(v.shot(0))
check("тот же кадр: SAME", s.add(v.shot(0)) == D.SAME)
blink = v.shot(0)
p = QPainter(blink)
p.fillRect(300, 300, 2, 9, QColor("black"))
p.end()
check("мигнул курсор ввода: SAME, снимок не вырос", s.add(blink) == D.SAME and s.height == 600, s.height)
check("погас: и в снимке его нет", s.add(v.shot(0)) == D.SAME and not diff_rows(s.result(), doc.copy(0, 0, 800, 600)))
for y in (200, 400, 380, 150, 90, 300, 700, 1100):
    s.add(v.shot(y))
check("назад и снова вниз: повторов нет", s.height == 1700 and not (d := diff_rows(s.result(), doc.copy(0, 0, 800, 1700))),
      (s.height, brief(d) if s.height == 1700 else ""))

print("--- начали с середины, сначала вверх, потом вниз")
s, st = run(v, [2000, 1800, 1500, 1300, 1700, 2100, 2500, 2900])
check("снимок от 1300 до 3500", s.height == 2200 and not (d := diff_rows(s.result(), doc.copy(0, 1300, 800, 2200))),
      (s.height, st))

print("--- шапка и строка ввода стоят на месте")
v = View(doc, 700, head=64, foot=52)
ys = list(range(0, 4300, 170)) + [4300]
s, st = run(v, ys)
want = QImage(800, 5000, QImage.Format.Format_RGB32)
p = QPainter(want)
p.drawImage(0, 0, doc)
p.drawImage(QPoint(0, 0), v.shot(0), QRect(0, 0, 800, 64))
p.drawImage(QPoint(0, 5000 - 52), v.shot(4300), QRect(0, 648, 800, 52))
p.end()
check("шапка и подвал найдены точно", (s.head, s.foot) == (64, 52), (s.head, s.foot))
check("в снимке шапка один раз сверху, подвал один раз снизу", not (d := diff_rows(s.result(), want)), brief(d))
s, st = run(v, [1500, 1350, 1200, 1000])
got = s.result()
check("то же при прокрутке вверх", s.height == 1200 and not (d := diff_rows(got.copy(0, 64, 800, 1000), doc.copy(0, 1064, 800, 1000))),
      (s.height, brief(d) if s.height == 1200 else st))

print("--- боковое меню стоит, страница едет")
v = View(doc, 700, side=180)
s, st = run(v, list(range(0, 3000, 150)))
check("сдвиг найден, меню не мешает", set(st[1:]) == {D.MOVED} and s.height == 700 + 2850, (set(st), s.height))
check("страница рядом с меню верна", not (d := diff_rows(s.result(), doc.copy(0, 0, 800, s.height), left=180)), brief(d))

print("--- плавающая кнопка внизу")
v = View(doc, 700, button=True)
s, st = run(v, list(range(0, 3000, 150)))
got = s.result()
check("кнопка в снимке один раз, у нижнего края", not (d := diff_rows(got.copy(0, 0, 800, s.height - 90), doc.copy(0, 0, 800, s.height - 90))),
      (brief(d), s.foot))

print("--- подсветка строки под мышью")
v = View(doc, 700, hover=350)
s, st = run(v, list(range(0, 3000, 150)))
check("кадры встают на место", set(st[1:]) == {D.MOVED} and s.height == 3550, (set(st), s.height))
check("подсветки в снимке почти нет", len(d := diff_rows(s.result(), doc.copy(0, 0, 800, s.height))) <= 60, brief(d))

print("--- таблица с одинаковыми строками")
tab = page(700, 4000, table=True)
v = View(tab, 600)
for step in (30, 60, 45, 210):
    ys = list(range(0, 3400, step)) + [3400]
    s, st = run(v, ys)
    check(f"шаг {step}: снимок равен таблице", s.height == 4000 and not (d := diff_rows(s.result(), tab)),
          (s.height, set(st), s.head, s.foot, brief(d) if s.height == 4000 else ""))

print("--- картинка догружается")
v = View(doc, 700, lazy={(900, 1300): 6, (2200, 2400): 17})
s, st = run(v, list(range(0, 3000, 120)))
check("в снимке загруженные картинки", s.height == 700 + 2880 and not (d := diff_rows(s.result(), doc.copy(0, 0, 800, s.height))),
      (s.height, set(st), brief(d) if s.height == 3580 else ""))
v = View(doc, 700, lazy={(1000, 1150): 5})
s, st = run(v, [0, 200, 400, 600, 600, 600])
check("догрузилась, когда уже стоим", not (d := diff_rows(s.result(), doc.copy(0, 0, 800, 1300))), (st, brief(d)))

print("--- слишком быстро, потом назад")
v = View(doc, 600)
s, st = run(v, [0, 200, 1500, 1500, 600, 1000])
check("потерянный кадр в снимок не попал, после возврата продолжили", st == [D.FIRST, D.MOVED, D.LOST, D.LOST, D.MOVED, D.MOVED]
      and not (d := diff_rows(s.result(), doc.copy(0, 0, 800, 1600))), (st, s.height))
other = View(page(800, 3000, seed=9), 600)
check("другая страница: LOST, снимок прежний", s.add(other.shot(500)) == D.LOST and s.height == 1600, s.height)
check("кадр другого размера: LOST", s.add(View(doc, 500).shot(0)) == D.LOST)
check("пустой кадр: LOST", s.add(QImage()) == D.LOST)

print("--- дробный масштаб: содержимое сдвигается на доли точки")


def soft(y, size=600):
    """Кадр со сдвигом на долю точки: страница рисуется со сглаживанием."""
    img = QImage(800, size, QImage.Format.Format_RGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawImage(QRectF(0, 0, 800, size), doc, QRectF(0, y, 800, size))
    p.end()
    return img


s = D.Stitcher()
ys = [i * 97.37 for i in range(1, 30)]
st = [s.add(soft(y)) for y in ys]
check("приблизительный сдвиг найден", set(st[1:]) <= {D.MOVED} and abs(s.height - (600 + ys[-1] - ys[0])) <= 12,
      (set(st), s.height, round(600 + ys[-1] - ys[0])))

print("--- предел высоты")
s, st = run(View(doc, 600), list(range(0, 4000, 200)), max_height=2000)
check("дошли до предела: LIMIT, ровно 2000 строк, верх страницы на месте", st[-1] == D.LIMIT and s.height == 2000
      and not (d := diff_rows(s.result(), doc.copy(0, 0, 800, 2000))), (s.height, st[-3:]))

print("--- масштаб экрана и уменьшенный вид")
frames = [View(doc, 600).shot(y) for y in (0, 200, 400)]
for f in frames:
    f.setDevicePixelRatio(2.0)
s = D.Stitcher()
st = [s.add(f) for f in frames]
got = s.result()
check("масштаб 2: снимок в точках экрана, с масштабом", got.devicePixelRatio() == 2.0 and got.height() == 1000 and st[-1] == D.MOVED,
      (got.devicePixelRatio(), got.height()))
got.setDevicePixelRatio(1.0)
check("точки верны", not (d := diff_rows(got, doc.copy(0, 0, 800, 1000))), brief(d))
pv = s.preview(120, 400)
check("уменьшенный вид вписан", pv.width() <= 120 and pv.height() <= 400 and pv.height() > pv.width(), (pv.width(), pv.height()))

print("--- случайные страницы: шапки, меню, подсветка, прокрутка туда и обратно")
wrong, total, lost = [], 0, 0
for seed in range(1, 13):
    rnd = random.Random(seed)
    doc2 = page(rnd.choice((700, 900, 1300)), rnd.randrange(3000, 5000), seed=seed)
    H = rnd.choice((500, 600, 800))
    v = View(doc2, H, head=rnd.choice((0, 50, 90)), foot=rnd.choice((0, 0, 60)), side=rnd.choice((0, 0, 150)),
             button=rnd.random() < 0.3, hover=rnd.choice((None, H // 2)))
    y0 = y = rnd.choice((0, 0, rnd.randrange(0, 1500)))
    s = D.Stitcher()
    s.add(v.shot(y))
    for i in range(20):
        y = min(doc2.height() - H, max(0, y + rnd.randrange(5, H // 3) * (1 if rnd.random() < 0.85 else -1)))
        state = s.add(v.shot(y))
        total += 1
        if state == D.LOST or (state == D.SAME and s.pos + y0 != y):
            lost, y = lost + 1, s.pos + y0
        elif s.pos + y0 != y:
            wrong.append((seed, i, s.pos + y0, y))
            break
check("ни один кадр не встал на чужое место", not wrong, wrong or f"кадров {total}, не распознано {lost}")
check("не распознано мало", lost <= total // 20, lost)

print("--- клетки, видео на месте, негодный первый кадр, непринятый кадр")
sample = D.Cells(page(900, 600, seed=21), D.block_edges(900))
keys = [k for row in sample.rows for k in row]
drawn = [k for k in keys if k > 255]
check("клетка с рисунком не путается с ровной и не отрицательна", drawn and min(keys) >= 0 and min(drawn) >= 1 << 64, (len(drawn), len(keys)))
s = D.Stitcher()
doc3 = page(900, 4000, seed=22)
v = View(doc3, 600)
s.add(v.shot(0))
s.add(v.shot(120))


def places(st):
    return sum(len(at) for column in st._where for at in column.values())


was_places = places(s)
for i in range(100):     # на месте крутится видео: каждый кадр новый рисунок
    f = v.shot(120)
    p = QPainter(f)
    r3 = random.Random(1000 + i)
    for _ in range(40):
        p.fillRect(r3.randrange(200, 640), r3.randrange(300, 440), 24, 12, QColor.fromHsv(r3.randrange(360), 200, 200))
    p.end()
    s.add(f)
check("сто кадров видео на месте: указатель клеток не растёт", places(s) <= was_places * 1.3, (was_places, places(s)))
check("и ни одной строки в нём дважды", all(len(at) == len(set(at)) for column in s._where for at in column.values()))
check("после видео прокрутка узнаётся", s.add(v.shot(260)) == D.MOVED and s.pos == 260, s.pos)
s = D.Stitcher()
s.add(page(900, 600, seed=77))      # в первый кадр попало чужое окно, которое сразу исчезло
states = [s.add(v.shot(y)) for y in range(0, 1200, 60)]
check("заново: снимок просит вернуться к началу", s.start_missed)
for y in range(1080, -1, -60):
    s.add(v.shot(y))
check("прокрутили вверх: начало добавилось", s.height == 1740 and not diff_rows(s.result(), doc3.copy(0, 0, 900, 1740)), (s.height, s.top))
check("пока человек поднимается, просьба остаётся: где начало, знает он", s.start_missed)
for _ in range(D.REST_SAME - 1):
    s.add(v.shot(0))
still = s.start_missed
s.add(v.shot(0))
check("остановился наверху: просьба ушла", still and not s.start_missed)
s = D.Stitcher()
s.add(page(900, 600, seed=77))
for y in list(range(300, 900, 60)) + list(range(780, 180, -60)):
    s.add(v.shot(y))
check("начало добавилось частью: просьба на месте", s.start_missed and s.top < 0, s.top)
s.add(v.shot(300))
check("человек пошёл дальше вниз: просьба ушла", not s.start_missed)
s = D.Stitcher()
s.add(page(900, 600, seed=77))
for y in list(range(0, 900, 60)) + [840] * 20:
    s.add(v.shot(y))
check("остановился внизу, вверх не поднимался: просьба остаётся", s.start_missed)
s = D.Stitcher()
s.add(page(900, 600, seed=77))
states = [s.add(v.shot(y)) for y in range(0, 1200, 60)]
check("негодный первый кадр: склейка началась заново", states[:D.UNSURE_LOST - 1] == [D.LOST] * (D.UNSURE_LOST - 1)
      and states[D.UNSURE_LOST - 1] == D.FIRST and D.LOST not in states[D.UNSURE_LOST:], states)
y0 = 60 * (D.UNSURE_LOST - 1)
check("и снимок только из страницы", not diff_rows(s.result(), doc3.copy(0, y0, 900, s.height)), s.height)
s = D.Stitcher()
note = v.shot(0)
p = QPainter(note)
p.fillRect(300, 10, 300, 60, QColor("#222222"))     # уведомление сверху попало в первый и второй кадр
p.end()
s.add(note)
check("чужое в двух кадрах подряд первый кадр не подтверждает", s.add(QImage(note)) == D.SAME and not s._sure)
s.add(v.shot(0))
check("уведомление погасло до прокрутки: в снимке его нет", not diff_rows(s.result(), doc3.copy(0, 0, 900, 600)))
states = [s.add(page(900, 600, seed=90 + i)) for i in range(D.UNSURE_LOST + 1)]
check("область стояла спокойно: потерянному кадру ждут возврата дольше", set(states) == {D.LOST} and not s.start_missed)
check("вернулись: съёмка с начала продолжается", s.add(v.shot(60)) == D.MOVED and s.height == 660, s.height)
s = D.Stitcher()
s.add(v.shot(0))
s.add(v.shot(60))
states = [s.add(page(900, 600, seed=80 + i)) for i in range(D.UNSURE_LOST + 3)]
check("верный первый кадр посторонним окном не сбрасывается", set(states) == {D.LOST} and s.height == 660, (states, s.height))
check("окно ушло: съёмка идёт дальше", s.add(v.shot(120)) == D.MOVED and s.height == 720, s.height)
v = View(doc3, 600, head=200, foot=200)     # видно только двести строк между шапкой и подвалом
s = D.Stitcher()
for y in (0, 60, 120, 180):
    s.add(v.shot(y))


def state_of(st):
    return (st.pos, st.top, st.bottom, st.head, st.foot, st.frames, dict(st._spots), list(st._recent), set(st._dirty))


kept_state = state_of(s)
answer = s._place(v.shot(500), D.Cells(v.shot(500), s._edges), 320)
check("между кадрами дыра под шапкой: кадр не принят и следов не оставил", answer == D.LOST and state_of(s) == kept_state,
      (answer, s.head, s.foot))
check("вернулись: съёмка идёт дальше", s.add(v.shot(240)) == D.MOVED and s.pos == 240, s.pos)

print("--- скорость")
big = page(1400, 9000, seed=3)
v = View(big, 1000, head=60)
shots = [v.shot(y) for y in range(0, 8000, 250)]
s = D.Stitcher()
t0 = time.perf_counter()
for f in shots:
    s.add(f)
ms = (time.perf_counter() - t0) * 1000 / len(shots)
check("кадр 1400x1000 укладывается в 120 мс", ms < 120, f"{ms:.0f} мс")
check("снимок собран", s.height == 1000 + 7750, s.height)

print("\nИТОГ:", "ВСЁ ХОРОШО" if not bad else f"ОШИБОК: {bad}")
sys.exit(1 if bad else 0)
