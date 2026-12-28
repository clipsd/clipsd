# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later. Распространяется по лицензии GNU GPL v3 или более поздней,
# без каких-либо гарантий; полный текст: файл LICENSE или <https://www.gnu.org/licenses/gpl-3.0.html>.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""«Длинный снимок» (1.37): склейка кадров одной области, пока человек прокручивает страницу или переписку.

Здесь только расчёт, без окон: Stitcher.add(кадр) говорит, что с кадром стало, result() отдаёт готовый снимок. Окно с
рамкой и кнопками: dlinnyy_ui.py.

Как это работает. Кадр делится на столбцы (BLOCK), в каждой строке каждого столбца точки сворачиваются в одно число.
Одинаковые числа в кадре и в уже склеенном снимке говорят, на сколько строк сдвинулось содержимое: голосуют только
клетки, которые изменились с прошлого кадра, поэтому неподвижная шапка сайта, строка ввода внизу и боковое меню сдвиг не
сбивают. Кадр ищется во всём склеенном снимке, а не только рядом с прошлым кадром: можно прокрутить назад и продолжить.
Точного совпадения нет (дробный масштаб экрана, содержимое сдвинулось на долю точки): сдвиг ищется приблизительно, по
яркости.

Шапка и подвал, которые стоят на месте, попадают в снимок один раз: шапка сверху, подвал снизу. Картинка на странице
догрузилась, пока её строки ещё видны: в снимок попадает догруженная."""

from operator import sub

from PyQt6.QtCore import QPoint, QRect, QSize, Qt
from PyQt6.QtGui import QImage, QPainter

FIRST = "first"      # первый кадр
SAME = "same"        # прокрутки не было
MOVED = "moved"      # кадр встал на место, снимок мог вырасти
LOST = "lost"        # общего с уже снятым не нашлось: прокрутили слишком быстро или открылась другая страница
LIMIT = "limit"      # снимок дорос до предела, дальше не растёт

MAX_HEIGHT = 30000            # точек: больше QPainter рисует ненадёжно (предел 32767), и JPEG больше 65535 не бывает
MAX_PIXELS = 60_000_000       # вся картинка: 240 МБ памяти
CHUNK = 1024                  # снимок хранится полосами этой высоты
BLOCK = 100                   # ширина столбца, точек
SCROLLBAR = 20                # столько точек (логических) справа не участвуют в поиске сдвига: там полоса прокрутки
MIN_VOTES = 8                 # столько совпавших клеток нужно, чтобы поверить сдвигу
MIN_SHARE = 0.35              # и такая их доля среди изменившихся (на странице может играть видео)
EDGE_ZONE = 0.45              # шапка и подвал не больше этой доли высоты
EDGE_NEAR = 48                # они начинаются не дальше этого от края (логических точек), и таких же пустот внутри нет:
                              # иначе это подсветка под мышью или кнопка посреди страницы
FRESH_FROM = 0.2              # эту долю кадра со стороны, куда строки уходят, в снимок заново не рисуем
OVER_KEEP = 6                 # столько кадров подряд место под мышью считается закрытым, даже если этого не видно
OVER_GAP = 24                 # строки между двумя неподвижными строками ближе этого тоже считаются закрытыми
FUZZY_COLS = 8
FUZZY_LIMIT = 6.0             # средняя разница яркости (0-255), при которой приблизительный сдвиг ещё считается верным
FUZZY_SHARE = 0.35            # и такая доля от пестроты самих строк

REST_SAME = 8                 # столько одинаковых кадров подряд: человек остановился
CALM_LOST = 15                # а если область до того стояла спокойно, первый кадр, скорее, верный: ждём возврата дольше
UNSURE_LOST = 5               # первый кадр ни разу не подтвердился и столько следующих к нему не подошли: он был негодным
                              # (в кадр попало исчезающее окно), склейка начинается с текущего

HASH_MASK = (1 << 64) - 1
_FLAT = [bytes([v]) * 256 for v in range(256)]


class Cells:
    """Строки кадра, свёрнутые в числа: rows[y][столбец]. 0-255: клетка одного цвета (по ней сдвиг не угадать)."""

    __slots__ = ("rows", "height")

    def __init__(self, image: QImage, edges):
        gray = image if image.format() == QImage.Format.Format_Grayscale8 \
            else image.convertToFormat(QImage.Format.Format_Grayscale8)
        bits = gray.constBits()
        bits.setsize(gray.sizeInBytes())
        data, step = bytes(bits), gray.bytesPerLine()
        flat = _FLAT
        self.height = gray.height()
        self.rows = rows = []
        for y in range(self.height):
            base, row = y * step, []
            for a, b in edges:
                cell = data[base + a:base + b]
                v = cell[0]
                # hash бывает отрицательным: без маски половина клеток с рисунком получила бы число меньше 256
                row.append(v if cell == flat[v][:b - a] else (hash(cell) & HASH_MASK) | 1 << 64)
            rows.append(row)


def block_edges(width: int, dpr: float = 1.0) -> list:
    """Столбцы [(начало, конец)] без полосы прокрутки справа."""
    usable = width - round(SCROLLBAR * dpr) if width > round(120 * dpr) else width
    n = max(1, min(16, round(usable / BLOCK)))
    size = min(256, usable // n)
    return [(i * size, (i + 1) * size) for i in range(n)]


def _profile(image: QImage) -> tuple:
    """Кадр 8 точек в ширину: яркость строк, полная и вчетверо ниже, для приблизительного сдвига."""
    small = image.convertToFormat(QImage.Format.Format_Grayscale8).scaled(
        FUZZY_COLS, image.height(), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    coarse = small.scaled(FUZZY_COLS, max(1, image.height() // 4), Qt.AspectRatioMode.IgnoreAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)

    def raw(img):
        bits = img.constBits()
        bits.setsize(img.sizeInBytes())
        data, step = bytes(bits), img.bytesPerLine()
        return b"".join(data[y * step:y * step + FUZZY_COLS] for y in range(img.height()))
    return raw(small), raw(coarse)


def _difference(prev: bytes, cur: bytes, dy: int, top: int, bottom: int) -> float:
    """Средняя разница яркости, если содержимое ушло вверх на dy строк. Сравниваются строки кадра top..bottom."""
    a, b = max(top, top - dy), min(bottom, bottom - dy)
    if b - a < 1:
        return 1e9
    c = FUZZY_COLS
    x, y = prev[(a + dy) * c:(b + dy) * c], cur[a * c:b * c]
    return sum(map(abs, map(sub, x, y))) / len(y)


def fuzzy_shift(prev: tuple, cur: tuple, height: int, head: int = 0, foot: int = 0):
    """Сдвиг между двумя соседними кадрами по яркости строк или None. Сначала грубо (каждая четвёртая строка), потом
    точно рядом с лучшим. Верим, только когда разница мала сама по себе и заметно меньше, чем без сдвига и чем у
    другого, далёкого сдвига."""
    h4, top4, bot4 = height // 4, -(-head // 4), (height - foot) // 4
    least = max(6, (bot4 - top4) // 5)      # общих строк должно быть не меньше пятой части
    scores = {dy: _difference(prev[1], cur[1], dy, top4, bot4)
              for dy in range(-(bot4 - top4 - least), bot4 - top4 - least + 1)} if h4 else {}
    if not scores:
        return None
    rough = min(scores, key=scores.get)
    rival = min((s for dy, s in scores.items() if abs(dy - rough) > 3), default=1e9)
    if rough == 0 or scores[rough] > FUZZY_LIMIT or scores[rough] > 0.6 * rival:
        return None
    fine = {dy: _difference(prev[0], cur[0], dy, head, height - foot) for dy in range(rough * 4 - 5, rough * 4 + 6)}
    best = min(fine, key=fine.get)
    a, b = max(head, head - best), min(height - foot, height - foot - best)
    seen = cur[0][a * FUZZY_COLS:b * FUZZY_COLS]
    contrast = 0.0
    for c in range(FUZZY_COLS):      # насколько пёстрые общие строки: на пустом месте совпадёт любой сдвиг
        column = seen[c::FUZZY_COLS]
        mean = sum(column) / max(1, len(column))
        contrast += sum(abs(v - mean) for v in column) / max(1, len(column)) / FUZZY_COLS
    return best if best and fine[best] <= min(FUZZY_LIMIT, FUZZY_SHARE * contrast) else None


class Stitcher:
    """Склейка. Координаты: строка «документа», первый кадр начинается со строки 0, вверх от него строки
    отрицательные. Все размеры в точках кадра."""

    def __init__(self, max_height: int = MAX_HEIGHT, max_pixels: int = MAX_PIXELS):
        self.max_height, self.max_pixels = max_height, max_pixels
        self.size = QSize()
        self.dpr = 1.0
        self.top = self.bottom = 0     # границы склеенного
        self.pos = 0                   # где стоит последний принятый кадр
        self.head = self.foot = 0      # неподвижные шапка и подвал, строк
        self.frames = 0                # принятых кадров с прокруткой
        self.full = False              # дошли до предела
        self._chunks = {}              # {номер полосы: QImage}
        self._rows = {}                # {строка документа: клетки}
        self._where = []               # на каждый столбец {клетка: [строки документа]}
        self._edges = []
        self._prev = None              # (клетки, кадр) последнего принятого кадра
        self._prev_profile = None
        self._top_at = self._bottom_at = 0   # положение кадров, которые дали верхний и нижний край
        self._down = True              # последнее направление прокрутки
        self._spots = {}               # {строка кадра: сколько ещё кадров считать её закрытой}
        self._hint = 0                 # сколько клеток совпало точно у лучшего из отвергнутых сдвигов
        self._recent = []              # где стояли последние кадры
        self._exact = self._rough = 0  # сколько раз сдвиг найден точно и сколько раз приблизительно
        self._from = {}                # {строка снимка: где стоял кадр, из которого она взята}
        self._dirty = set()            # строки снимка, где лежит чужое: подсветка под мышью, кнопка поверх страницы
        self._sure = False             # был кадр с прокруткой, который подошёл к первому
        self._calm = False             # область стояла без прокрутки
        self._lost = 0                 # потерянных кадров подряд, пока первый не подтверждён
        self._again = False            # склейка началась заново, начало страницы могло не попасть (start_missed)
        self._rest = 0                 # одинаковых кадров подряд, пока ждём возврата к началу

    # --- приём кадров -------------------------------------------------------------------------------------------

    @property
    def height(self) -> int:
        return self.bottom - self.top

    def add(self, image: QImage) -> str:
        """Кадр той же области. Ответ: FIRST, SAME, MOVED, LOST или LIMIT."""
        if image is None or image.isNull():
            return LOST
        if self._prev is None:
            return self._start(image)
        state = self._add(image)
        if state == SAME:       # чужое окно могло быть в обоих кадрах: первый кадр это не подтверждает
            self._calm, self._lost = True, 0
        elif state != LOST:
            self._sure = True
        elif not self._sure:
            self._lost += 1
            if self._lost >= (CALM_LOST if self._calm else UNSURE_LOST):
                self.__init__(self.max_height, self.max_pixels)
                self._again = True
                return self._start(image)
        if self._again and self.frames:
            self._rest = self._rest + 1 if state == SAME else 0
            back = self.top < 0 and self._down      # поднялись, начало добавилось, и человек пошёл дальше вниз
            if back or (self._rest >= REST_SAME and not self._down and self.pos == self.top):
                self._again = False
        return state

    @property
    def start_missed(self) -> bool:
        """Склейка началась не с того места, где человек начал: если он прокрутил слишком резко в самом начале, верха
        страницы в снимке нет. Прокрутит вверх, снимок дорастёт и туда. Где начало, знает только человек: просьба
        остаётся, пока он не остановится наверху или не пойдёт снова вниз."""
        return self._again

    def _add(self, image: QImage) -> str:
        if image.size() != self.size:
            return LOST   # сменился масштаб или экран: такой кадр не склеить
        if self.full:
            return LIMIT
        cells = Cells(image, self._edges)
        prev = self._prev[0].rows
        changed = [(y, b, key) for y, (now, was) in enumerate(zip(cells.rows, prev)) if now != was
                   for b, key in enumerate(now) if key != was[b]]
        if not changed:
            return SAME
        dy = self._find(cells, changed)
        if dy is None:
            if len(changed) < max(12, len(cells.rows) * len(self._edges) // 50):
                if not self.frames:   # или погасла подсказка, попавшая в первый кадр
                    self._refresh(image, cells)
                return SAME   # мигает курсор ввода, крутится значок загрузки
            dy = 0 if self._in_place(cells) else self._find_fuzzy(image)
            if dy is None:
                return LOST
            self._rough += dy != 0
        elif dy:
            self._exact += 1
        if dy == 0:
            self._refresh(image, cells)   # прокрутки нет, на месте что-то догрузилось
            return SAME
        return self._place(image, cells, dy)

    def _start(self, image: QImage) -> str:
        self.size, self.dpr = image.size(), image.devicePixelRatio() or 1.0
        limit = min(self.max_height, self.max_pixels // max(1, image.width()))
        self._limit = max(limit, image.height())
        self._edges = block_edges(image.width(), self.dpr)
        self._where = [{} for _ in self._edges]
        cells = Cells(image, self._edges)
        self.bottom = image.height()
        self._draw(image, cells, 0, 0, image.height())
        self._prev = (cells, image)
        return FIRST

    def _find(self, cells: Cells, changed):
        """Сдвиг относительно прошлого кадра по точному совпадению клеток. 0: прокрутки нет, но часть картинки
        изменилась на месте. None: непонятно."""
        votes, rows, dirty = {}, self._rows, self._dirty
        self._hint = 0
        bottom = self.bottom - self.foot      # ниже в снимке лежит подвал последнего кадра, а не страница
        head, foot = self.head, self.size.height() - self.foot
        changed = [c for c in changed if head <= c[0] < foot and c[0] not in self._spots]
        for y, b, key in changed:
            if key < 256:
                continue
            places = self._where[b].get(key)
            if places is None or len(places) > 30:   # такая клетка везде (линейка таблицы): о месте не говорит
                continue
            for at in places:
                votes[at - y] = votes.get(at - y, 0) + 1.0 / len(places)
        if not votes:
            return None
        best, best_rank = None, -1.0
        for at in sorted(sorted(votes, key=votes.get, reverse=True)[:12], key=lambda at: abs(at - self.pos)):
            good = bad = 0
            for y, b, key in changed:
                row = rows.get(at + y)
                if row is None or at + y >= bottom or at + y in dirty:
                    continue
                if row[b] == key:
                    good += key > 255
                elif key > 255:   # на пустом месте появилась картинка: почти не довод против
                    bad += 1 if row[b] > 255 else 0.2
                elif row[b] > 255:
                    bad += 0.7
            self._hint = max(self._hint, good)
            if good < MIN_VOTES or good < MIN_SHARE * (good + bad):
                continue
            # важна доля совпавшего, а не количество: в таблице с похожими строками сдвиг на строку совпадает почти весь,
            # а верный совпадает весь. При равных берётся ближайший к прошлому кадру.
            rank = (good - MIN_VOTES / 2) / (good + bad + 1)
            if rank > best_rank + 0.01:
                best, best_rank = at, rank
        return None if best is None else best - self.pos

    def _in_place(self, cells: Cells) -> bool:
        """Прокрутки не было, а изменилось многое: догрузилась большая картинка. Верим, когда в середине кадра большинство
        столбцов (не одно боковое меню) в основном осталось как было."""
        h = len(cells.rows)
        still = seen = 0
        for b in range(len(self._edges)):
            same = total = 0
            for now, was in zip(cells.rows[int(h * 0.2):int(h * 0.8)], self._prev[0].rows[int(h * 0.2):int(h * 0.8)]):
                if was[b] > 255:
                    total += 1
                    same += now[b] == was[b]
            if total > 5:
                seen += 1
                still += same * 2 >= total
        return seen > 0 and still * 2 > seen

    def _find_fuzzy(self, image: QImage):
        if self._hint >= MIN_VOTES or (self._exact > 1 and self._exact > 3 * self._rough):
            return None   # страница сдвигается на целые точки: раз точно не совпало, приблизительно будет выдумкой
        if self._prev_profile is None:
            self._prev_profile = _profile(self._prev[1])
        return fuzzy_shift(self._prev_profile, _profile(image), image.height(), self.head, self.foot)

    # --- неподвижные шапка и подвал -----------------------------------------------------------------------------

    def _still(self, now, was, dy: int):
        """(шапка, подвал, {строки, где поверх страницы что-то стоит}) по двум кадрам: клетки, которые остались на
        месте, хотя содержимое уехало на dy."""
        h, n = len(now), len(self._edges)
        still = [[] for _ in range(n)]     # строки неподвижных клеток каждого столбца
        moved = [0] * n                    # сколько клеток столбца в середине кадра уехали, как положено
        mid_a, mid_b = int(h * 0.3), int(h * 0.7)
        for y in range(h):
            here, before = now[y], was[y]
            down = was[y + dy] if 0 <= y + dy < h else None      # здесь сейчас должно быть это
            up = now[y - dy] if 0 <= y - dy < h else None        # а прежнее содержимое должно быть там
            for b in range(n):
                key = here[b]
                if down is not None and key == down[b]:
                    if mid_a <= y < mid_b and key > 255:
                        moved[b] += 1
                elif key == before[b] and (down is not None or up is not None) and (up is None or up[b] != key):
                    still[b].append(y)
        head, foot, over = 0, 0, set()
        for b in range(n):
            mid = sum(1 for y in still[b] if mid_a <= y < mid_b)
            if mid > moved[b] and mid > (mid_b - mid_a) // 5:
                continue   # боковое меню: стоит на месте во всю высоту
            over.update(still[b])
            head = max(head, self._edge(still[b], h))
            foot = max(foot, self._edge([h - 1 - y for y in reversed(still[b])], h))
        spots, last = set(), None
        for y in sorted(over):    # между неподвижными клетками подсветки бывают строки, где под ней поехал текст
            spots.update(range(last + 1 if last is not None and y - last < OVER_GAP else y - 3, y + 4))
            last = y
        over = {y for y in spots if 0 <= y < h}
        return self._keep(self.head, head, now[:self.head], was[:self.head]), \
            self._keep(self.foot, foot, now[h - self.foot:], was[h - self.foot:]), over

    def _edge(self, still: list, h: int) -> int:
        """Высота того, что стоит у края кадра. still: строки неподвижных клеток по порядку, считая от этого края."""
        near, last, seen = round(EDGE_NEAR * self.dpr), 0, 0
        for y in still:
            if y - last > near or y >= h * EDGE_ZONE:
                break
            last, seen = y, seen + 1
        return last + 1 if seen > 3 else 0

    @staticmethod
    def _keep(known: int, found: int, now, was) -> int:
        """Шапка, найденная раньше, остаётся, пока её строки не меняются: по одной паре кадров её видно не всегда."""
        if known <= found:
            return found
        same = sum(1 for a, b in zip(now, was) if a == b)
        return known if same >= 0.9 * known else found

    # --- рисование в снимок -------------------------------------------------------------------------------------

    def _place(self, image: QImage, cells: Cells, dy: int) -> str:
        h = self.size.height()
        now, was = cells.rows, self._prev[0].rows
        at = self.pos + dy
        head, foot, over = self._still(now, was, dy)
        # между кадрами остались строки, которые закрывала шапка или подвал: кадр не принят, и следов от него нет
        if (at + h > self.bottom and self._bottom_at + h - foot - at < head) or \
                (at + h <= self.bottom and at < self.top and self._top_at + head - at > h - foot):
            return LOST
        self._spots = {y: n - 1 for y, n in self._spots.items() if n > 1} | dict.fromkeys(over, OVER_KEEP)
        over = self._spots.keys()
        self._recent = self._recent[1 - OVER_KEEP:] + [self.pos]
        for spot in self._recent:      # подсветку видно не с первого кадра: и на прошлых местах строки сомнительны
            self._dirty.update(spot + y for y in over if self._from.get(spot + y) == spot)
        if at + h > self.bottom:
            start = self._bottom_at + h - foot      # отсюда рисуем новое: подвал прошлого кадра закрывается
            end = min(at + h, self.top + self._limit)
            if end < at + h:
                self.full = True
            if end > start:
                self._draw(image, cells, at, start - at, end - at)
                self.bottom, self._bottom_at = max(self.bottom, end), at
        elif at < self.top:
            stop = self._top_at + head
            begin = max(at, self.bottom - self._limit)
            if begin > at:
                self.full = True
            if stop > begin:
                self._draw(image, cells, at, begin - at, stop - at)
                self.top, self._top_at = min(self.top, begin), at
        self.pos, self.head, self.foot, self._down = at, head, foot, dy > 0
        self.frames += 1
        self._refresh(image, cells, over)
        return LIMIT if self.full else MOVED

    def _refresh(self, image: QImage, cells: Cells, over=frozenset()) -> None:
        """Строки, которые ещё видны, рисуются заново: картинки на странице догружаются не сразу. Только у того края,
        где снимок растёт, и не там, где строки уже уходят: шапка сайта может выехать на них в любой момент. Строки, на
        которых раньше лежало чужое (_dirty), обновляются везде. До первой прокрутки кадр обновляется целиком: в первом
        могло быть уведомление. over: строки кадра, где чужое лежит сейчас."""
        h, at = self.size.height(), self.pos
        if not self.frames:
            a, b = 0, h
        elif self._down and at == self._bottom_at:
            a, b = max(self.head, round(h * FRESH_FROM)), h - self.foot
        elif not self._down and at == self._top_at:
            a, b = self.head, min(h - self.foot, round(h * (1 - FRESH_FROM)))
        else:
            a = b = 0
        rows, first, dirty = self._rows, None, self._dirty
        for y in range(self.head, h - self.foot + 1):
            fresh = y < h - self.foot and y not in over and self.top <= at + y < self.bottom \
                and (a <= y < b or at + y in dirty) and rows.get(at + y) != cells.rows[y]
            if fresh and first is None:
                first = y
            elif not fresh and first is not None:
                self._draw(image, cells, at, first, y)
                first = None
        self._prev, self._prev_profile = (cells, image), None

    def _draw(self, image: QImage, cells: Cells, at: int, a: int, b: int) -> None:
        """Строки кадра a..b в снимок, кадр стоит на строке документа at."""
        width = self.size.width()
        for n in range((at + a) // CHUNK, (at + b - 1) // CHUNK + 1):
            chunk = self._chunks.get(n)
            if chunk is None:
                chunk = self._chunks[n] = QImage(width, CHUNK, QImage.Format.Format_RGB32)
                chunk.fill(Qt.GlobalColor.white)
            y0, y1 = max(at + a, n * CHUNK), min(at + b, (n + 1) * CHUNK)
            painter = QPainter(chunk)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.drawImage(QPoint(0, y0 - n * CHUNK), _plain(image), QRect(0, y0 - at, width, y1 - y0))
            painter.end()
        rows, where = self._rows, self._where
        for y in range(a, b):
            old, new = rows.get(at + y), cells.rows[y]
            self._from[at + y] = at
            (self._dirty.add if y in self._spots else self._dirty.discard)(at + y)
            rows[at + y] = new
            for i, key in enumerate(new):
                if old is not None and old[i] != key and old[i] > 255:   # прежней клетки здесь больше нет: под видео на
                    gone = where[i].get(old[i])                         # странице указатель иначе рос бы без конца
                    if gone and at + y in gone:
                        gone.remove(at + y)
                        if not gone:
                            del where[i][old[i]]
                if key < 256 or (old is not None and old[i] == key):
                    continue
                places = where[i].setdefault(key, [])
                if len(places) < 40 and at + y not in places:
                    places.append(at + y)

    # --- готовый снимок -----------------------------------------------------------------------------------------

    def _paint(self, painter: QPainter, scale: float = 1.0) -> None:
        width = self.size.width()
        for n in sorted(self._chunks):
            y0, y1 = max(self.top, n * CHUNK), min(self.bottom, (n + 1) * CHUNK)
            if y1 <= y0:
                continue
            part = QRect(0, y0 - n * CHUNK, width, y1 - y0)
            if scale == 1.0:
                painter.drawImage(QPoint(0, y0 - self.top), self._chunks[n], part)
            else:
                a, b = round((y0 - self.top) * scale), round((y1 - self.top) * scale)
                painter.drawImage(QRect(0, a, round(width * scale), max(1, b - a)), self._chunks[n], part)

    def result(self) -> QImage:
        """Готовый снимок в точках экрана (devicePixelRatio как у кадров)."""
        if self._prev is None:
            return QImage()
        out = QImage(self.size.width(), self.height, QImage.Format.Format_RGB32)
        if out.isNull():
            return out
        painter = QPainter(out)
        self._paint(painter)
        painter.end()
        out.setDevicePixelRatio(self.dpr)
        return out

    def preview(self, width: int, height: int, grown: bool = False) -> QImage:
        """Уменьшенный снимок не больше width x height точек: весь или (grown) по ширине, только растущий край."""
        if self._prev is None:
            return QImage()
        w = self.size.width()
        scale = min(1.0, width / w) if grown else min(1.0, width / w, height / self.height)
        tall = min(self.height, round(height / scale)) if grown else self.height
        out = QImage(max(1, round(w * scale)), max(1, round(tall * scale)), QImage.Format.Format_RGB32)
        out.fill(Qt.GlobalColor.white)
        painter = QPainter(out)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self._down:
            painter.translate(0, round((tall - self.height) * scale))
        self._paint(painter, scale)
        painter.end()
        return out


def _plain(image: QImage) -> QImage:
    """Тот же кадр с масштабом 1: drawImage считает в точках картинки."""
    if image.devicePixelRatio() == 1.0:
        return image
    copy = QImage(image)
    copy.setDevicePixelRatio(1.0)
    return copy
