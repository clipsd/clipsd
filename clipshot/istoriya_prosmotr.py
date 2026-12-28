# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later. Распространяется по лицензии GNU GPL v3 или более поздней,
# без каких-либо гарантий; полный текст: файл LICENSE или <https://www.gnu.org/licenses/gpl-3.0.html>.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""«История снимков» (1.37): что нашлось и где. Finds собирает фразу, которая стоит под найденным снимком, и рамки
найденных слов на нём; Peek немного увеличивает снимок под мышью, Look (пробел) показывает его крупно поверх списка.
Найденное на обоих обведено.

Look фокус не берёт: он остаётся в списке, поэтому Enter, Del, Ctrl+C и кнопки внизу действуют на показанный снимок,
а стрелки листают. Картинка читается и уменьшается в фоновом потоке."""
import math
from pathlib import Path

from PyQt6.QtCore import (QEvent, QObject, QPoint, QPointF, QRect, QRectF, QRunnable, QSize, QSizeF, Qt, QThreadPool,
                          QTimer, pyqtSignal)
from PyQt6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QAbstractScrollArea, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from . import icons, istoriya, pochta, slova
from .dialogs import PALETTES
from .i18n import tr

LEAD_WORDS, LEAD_CHARS = 3, 16   # сколько слов показать перед найденным, чтобы был виден смысл
TAIL_WORDS = 12                  # и после последнего найденного: лишнее обрежет ширина плитки
PAD = 12                         # поле вокруг снимка
GROW = 2.0                       # мелкий снимок увеличивается не больше
TALL = 2.0                       # выше ширины во столько раз: показывается по ширине, с верхнего края
MARK_LINE, MARK_FILL = "#e09a00", QColor(255, 210, 63, 80)
PEEK = 1.5                       # во сколько раз картинка под мышью больше, чем в списке: соседние снимки ещё видны
PEEK_MIN = 1.1                   # окно такое низкое, что крупнее почти не станет: не показывать
SHADE = 14                       # поле под тень вокруг увеличенного снимка


# --- что нашлось --------------------------------------------------------------------------------------------------

class Find:
    """Найденное на одном снимке. words: [(слово, найдено ли)] для строки под снимком, None вместо слова: пропуск.
    marks: рамки найденных слов в пикселях снимка. spot: место, которое показать первым."""
    __slots__ = ("words", "marks", "spot")

    def __init__(self, words=(), marks=(), spot=None):
        self.words, self.marks, self.spot = list(words), list(marks), spot

    def text(self) -> str:
        out = ""
        for word, _hit in self.words:
            word = "…" if word is None else word
            out += word if not out or slova.tight(out, word) else " " + word
        return out


def phrase(words, hits, pieces) -> list:
    """Куски снимка с найденными словами и немного слов вокруг."""
    out, shown = [], -1
    for n, (first, last) in enumerate(pieces):
        start, chars = first, 0
        while start - 1 > shown and first - start < LEAD_WORDS and chars + len(words[start - 1]) < LEAD_CHARS:
            start -= 1
            chars += len(words[start]) + 1
        end = min(len(words) - 1, last + TAIL_WORDS) if n == len(pieces) - 1 else max(last, min(last + 1, pieces[n + 1][0] - 1))
        start = max(start, shown + 1)
        if start > shown + 1:
            out.append((None, False))
        out += [(words[i], i in hits) for i in range(start, end + 1)
                if i in hits or any(c.isalnum() for c in words[i])]   # одинокие чёрточки и точки распознавания не нужны
        shown = max(shown, end)
    if shown < len(words) - 1:
        out.append((None, False))
    return out


def _joined(boxes) -> list:
    """Рамки соседних слов одной строки одной рамкой."""
    out = []
    for x, y, w, h in boxes:
        box = QRectF(x, y, w, h)
        if out and abs(out[-1].center().y() - box.center().y()) < h / 2 and -h < box.x() - out[-1].right() < h:
            out[-1] = out[-1].united(box)
        else:
            out.append(box)
    return out


class Finds:
    """Находки по нынешнему запросу; считаются, когда снимок показывают. fields(снимок): то, что ищется кроме слов."""

    def __init__(self, fields):
        self.fields = fields
        self.query, self.index, self.ready = "", {}, {}

    def ask(self, query, index):
        self.query, self.index, self.ready = query, index, {}

    def of(self, entry) -> Find:
        if not self.query:
            return Find()
        if entry.path not in self.ready:
            self.ready[entry.path] = self._find(entry)
        return self.ready[entry.path]

    def _find(self, entry) -> Find:
        words = istoriya.text_of(entry, self.index).split()
        hits, pieces = slova.found(self.query, words)
        if pieces:
            boxes = istoriya.boxes_of(entry, self.index)
            marks, spot = [], None
            if boxes:
                marks = _joined(boxes[n] for n in sorted(hits))
                first = max(pieces, key=lambda piece: len(hits.intersection(range(piece[0], piece[1] + 1))))
                for x, y, w, h in boxes[first[0]:first[1] + 1]:
                    spot = QRectF(x, y, w, h) if spot is None else spot.united(QRectF(x, y, w, h))
            return Find(phrase(words, hits, pieces), marks, spot)
        for text in self.fields(entry):   # нашлась дата или имя файла
            words = text.split()
            hits, pieces = slova.found(self.query, words)
            if pieces:
                return Find([(word, n in hits) for n, word in enumerate(words)])
        return Find()


def lines(words, width, plain, bold, most=2) -> list:
    """Слова по строкам не шире width: [[(x, ширина, слово, найдено ли)]]. Не поместилось: в конце «…»."""
    out, x = [[]], 0
    space, dots = plain.horizontalAdvance(" "), plain.horizontalAdvance("…")
    for word, hit in words:
        fm = bold if hit else plain
        word = "…" if word is None else word
        w = fm.horizontalAdvance(word)
        if out[-1] and slova.tight(out[-1][-1][2], word):
            x -= space
        if w > width:
            word = fm.elidedText(word, Qt.TextElideMode.ElideMiddle, int(width))
            w = fm.horizontalAdvance(word)
        if x + w > width:
            if len(out) == most:
                line = out[-1]
                while line and line[-1][0] + line[-1][1] + space + dots > width and not (line[-1][3] and len(line) == 1):
                    line.pop()
                x = line[-1][0] + line[-1][1] + space if line else 0
                if (not line or line[-1][2] != "…") and x + dots <= width:
                    line.append((x, dots, "…", False))
                return out
            out.append([])
            x = 0
        out[-1].append((x, w, word, hit))
        x += w + space
    return out


# --- снимок под мышью ---------------------------------------------------------------------------------------------

class _Cut(QRunnable):
    """Прочитать снимок и приготовить то, что видно в месте box (точки окна)."""

    def __init__(self, send, turn, path, box, spot, dpr):
        super().__init__()
        self.send, self.turn, self.path, self.box, self.spot, self.dpr = send, turn, path, box, spot, dpr

    def run(self):
        try:
            image = QImage.fromData(Path(self.path).read_bytes())
        except OSError:
            image = QImage()
        if image.isNull():
            return   # остаётся картинка из списка; что снимка больше нет, скажет щелчок
        piece, zoom = cut_for(image, self.box, self.spot)
        k = zoom * self.dpr
        self.send(self.turn, piece, (image if piece == image.rect() else image.copy(piece)).scaled(
            max(1, round(piece.width() * k)), max(1, round(piece.height() * k)),
            Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation))


def cut_for(image, box, spot) -> tuple:
    """Какая часть снимка видна в месте box и сколько точек окна на его пиксель. Снимок виден целиком, а высокий
    по ширине: найденное место в середине, без поиска верхний край."""
    real = 1.0 / istoriya.ratio_from_density(image)
    w, h = image.width(), image.height()
    if h <= w * TALL:
        return image.rect(), min(box.width() / w, box.height() / h, real * GROW)
    zoom = min(box.width() / w, real)
    seen = min(h, max(1, round(box.height() / zoom)))
    top = 0 if spot is None else round(spot.center().y() - seen / 2)
    return QRect(0, max(0, min(top, h - seen)), w, seen), zoom


class Peek(QWidget):
    """Снимок под мышью чуть крупнее, поверх соседних. Мышь проходит сквозь него: соседний снимок начинается там же, где
    и без него, щелчок и колесо достаются списку. delegate рисует подпись, как у плитки."""

    def __init__(self, view, delegate):
        super().__init__(view.viewport())
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.view, self.delegate = view, delegate
        self.entry, self.find, self.chosen = None, Find(), False
        self.piece = self.picture = None     # видимая часть снимка в его пикселях и она же, готовая к показу
        self.stage = QRectF()
        self.turn = 0
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.send = pochta.to(self._ready)
        self.hide()

    def open(self, entry, find, tile, chosen):
        """Показать снимок плитки tile (место в списке). Тот же снимок ещё раз: меняются место, отметки и рамка выбора."""
        small, room = self.delegate.stage(QRectF(tile)), self.view.viewport().size()
        more = QSizeF(tile.width() - small.width(), tile.height() - small.height())   # поля и подпись не растут
        grow = min(PEEK, (room.width() - more.width()) / small.width(), (room.height() - more.height()) / small.height())
        if grow < PEEK_MIN:
            self.off()
            return
        w, h = round(small.width() * grow + more.width()), round(small.height() * grow + more.height())
        x = max(0, min(tile.center().x() - w // 2, room.width() - w))
        y = max(0, min(tile.center().y() - h // 2, room.height() - h))
        same = self.entry is not None and istoriya.mark(entry) == istoriya.mark(self.entry)
        box, spot = self.stage.size(), self.find.spot
        self.entry, self.find, self.chosen = entry, find, chosen
        self.setGeometry(x - SHADE, y - SHADE, w + 2 * SHADE, h + 2 * SHADE)
        self.stage = self.delegate.stage(self.card())
        if not same or self.stage.size() != box or find.spot != spot:
            self.turn += 1
            self.pool.clear()
            if not same:
                self.piece = self.picture = None
            self.pool.start(_Cut(self.send, self.turn, entry.path, self.stage.size(), find.spot,
                                 self.devicePixelRatioF() or 1.0))
        self.show()
        self.raise_()
        self.update()

    def card(self) -> QRectF:
        return QRectF(self.rect()).adjusted(SHADE, SHADE, -SHADE, -SHADE)

    def off(self):
        self.turn += 1
        self.pool.clear()
        self.entry = self.piece = self.picture = None
        self.find = Find()
        self.hide()

    def _ready(self, turn, piece, picture):
        if turn == self.turn:
            self.piece, self.picture = piece, picture
            self.update()

    def _spot(self, size) -> QRectF:
        """Картинка посередине своего места."""
        at = self.stage.center()
        return QRectF(at.x() - size.width() / 2, at.y() - size.height() / 2, size.width(), size.height())

    def marks(self) -> list:
        """Рамки найденного в точках этого окошка."""
        if self.picture is None:
            return []
        place = self._spot(QSizeF(self.picture.size()) / (self.devicePixelRatioF() or 1.0))
        k, ky = place.width() / self.piece.width(), place.height() / self.piece.height()
        return [QRectF(place.x() + (box.x() - self.piece.x()) * k, place.y() + (box.y() - self.piece.y()) * ky,
                       box.width() * k, box.height() * ky) for box in self.find.marks]

    def paintEvent(self, _event):
        if self.entry is None:
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        card, look = self.card(), self.delegate
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 5))
        for n in range(SHADE - 4, 0, -1):   # тень: чем ближе к карточке, тем гуще
            p.drawRoundedRect(card.adjusted(-n, -n + 4, n, n + 4), 8 + n, 8 + n)
        p.setBrush(look.card)
        p.drawRoundedRect(card, 8, 8)
        p.setPen(QPen(look.accent, 2) if self.chosen else QPen(look.edge, 1))
        p.setBrush(look.chosen if self.chosen else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(card.adjusted(1, 1, -1, -1), 7, 7)
        clip = QPainterPath()
        clip.addRoundedRect(self.stage, 5, 5)
        p.fillPath(clip, look.stage_color)
        p.save()
        p.setClipPath(clip)
        if self.picture is not None:
            p.drawImage(self._spot(QSizeF(self.picture.size()) / (self.devicePixelRatioF() or 1.0)), self.picture)
        else:   # большая картинка ещё читается: пока та же, что в списке
            thumb = look.thumbs.get(self.entry, look.thumb_box())
            if thumb is not None and not thumb.isNull() and thumb.height() <= thumb.width() * TALL:   # высокий снимок
                # покажется по ширине: узкая полоска перед этим только мигнула бы
                size = QSizeF(thumb.size())
                size.scale(self.stage.size(), Qt.AspectRatioMode.KeepAspectRatio)
                p.drawPixmap(self._spot(size), thumb, QRectF(thumb.rect()))
        p.setPen(QPen(QColor(MARK_LINE), 1.5))
        p.setBrush(MARK_FILL)
        for box in self.marks():
            p.drawRoundedRect(box.adjusted(-2, -2, 2, 2), 2, 2)
        p.restore()
        p.setPen(QPen(look.edge, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(clip)
        look.paint_caption(p, self.font(), self.stage, self.entry)


class SecondClick(QObject):
    """По привычке щёлкают дважды, а снимок открылся уже от первого щелчка. Второй попал бы в редактор и поставил там
    пометку: здесь он гасится (отпускание без нажатия Qt дальше не отдаёт). window: окно редактора (QWindow), place: где
    щёлкнули."""

    NEAR = 10

    def __init__(self, window, place):
        super().__init__(window)
        self.place = place
        window.installEventFilter(self)
        timer = QTimer(self, singleShot=True)
        timer.timeout.connect(self.deleteLater)
        timer.start(QGuiApplication.styleHints().mouseDoubleClickInterval())

    def eventFilter(self, _window, event):
        return (event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick)
                and event.button() == Qt.MouseButton.LeftButton
                and (event.globalPosition() - self.place).manhattanLength() <= self.NEAR)


# --- снимок крупно ------------------------------------------------------------------------------------------------

class _Job(QRunnable):
    """Прочитать снимок (или взять прочитанный) и приготовить его в нужном размере."""

    def __init__(self, send, turn, path, image, zoom, dpr):
        super().__init__()
        self.send, self.turn, self.path, self.image, self.zoom, self.dpr = send, turn, path, image, zoom, dpr

    def run(self):
        image, zoom, small = self.image, 1.0, None
        if image is None:
            try:
                image = QImage.fromData(Path(self.path).read_bytes())
            except OSError:
                image = QImage()
        if not image.isNull():
            zoom = self.zoom(image)
            k = zoom * self.dpr
            if k < 0.999:
                small = image.scaled(max(1, round(image.width() * k)), max(1, round(image.height() * k)),
                                     Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.send(self.turn, image, zoom, small)


class Canvas(QAbstractScrollArea):
    """Снимок с прокруткой колесом и мышью. Щелчок без движения: clicked."""
    clicked = pyqtSignal()

    def __init__(self, parent, dark):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.image = self.small = None
        self.zoom, self.marks = 1.0, []
        self._from = None      # где нажали кнопку и куда была прокрутка
        self._moved = False
        self.verticalScrollBar().setSingleStep(48)
        self.horizontalScrollBar().setSingleStep(48)
        self.set_dark(dark)

    def set_dark(self, dark):
        self.stage = QColor("#1d2023" if dark else "#eceff3")
        self.edge = QColor(PALETTES[bool(dark)]["edge"])
        self.viewport().update()

    def put(self, image, zoom, small):
        self.image, self.zoom, self.small = image, zoom, small
        self._bars()
        self.viewport().update()

    def extent(self) -> QSizeF:
        """Размер снимка на экране."""
        if self.image is None:
            return QSizeF()
        if self.small is not None:
            return QSizeF(self.small.size()) / (self.devicePixelRatioF() or 1.0)
        return QSizeF(self.image.size()) * self.zoom

    def origin(self) -> QPointF:
        size, room = self.extent(), self.viewport().size()
        ratio = self.devicePixelRatioF() or 1.0
        # на целый пиксель экрана: при масштабе 125 % снимок, сдвинутый на долю пикселя, виден размытым
        at = [round(((space - need) / 2 if need + 2 * PAD <= space else PAD - bar.value()) * ratio) / ratio
              for need, space, bar in ((size.width(), room.width(), self.horizontalScrollBar()),
                                       (size.height(), room.height(), self.verticalScrollBar()))]
        return QPointF(*at)

    def _bars(self):
        size, room = self.extent(), self.viewport().size()
        for bar, need, space in ((self.horizontalScrollBar(), size.width(), room.width()),
                                 (self.verticalScrollBar(), size.height(), room.height())):
            bar.setPageStep(space)
            bar.setRange(0, max(0, math.ceil(need + 2 * PAD - space)) if size.width() else 0)
        self._cursor()

    def scrolls(self) -> bool:
        return self.horizontalScrollBar().maximum() > 0 or self.verticalScrollBar().maximum() > 0

    def _cursor(self):
        self.viewport().setCursor(Qt.CursorShape.OpenHandCursor if self.scrolls() else Qt.CursorShape.PointingHandCursor)

    def on_screen(self, box) -> QRectF:
        """Рамка из пикселей снимка в точки окна."""
        size, at = self.extent(), self.origin()
        kx, ky = size.width() / self.image.width(), size.height() / self.image.height()
        return QRectF(at.x() + box.x() * kx, at.y() + box.y() * ky, box.width() * kx, box.height() * ky)

    def go_to(self, box):
        """Прокрутить к месту снимка: оно в середине окна. Без места: левый верхний угол."""
        for bar in (self.horizontalScrollBar(), self.verticalScrollBar()):
            bar.setValue(0)
        if box is not None and self.image is not None:
            spot, room = self.on_screen(box), self.viewport().size()
            self.horizontalScrollBar().setValue(round(spot.center().x() - room.width() / 2) if spot.right() > room.width() - PAD else 0)
            self.verticalScrollBar().setValue(round(spot.center().y() - room.height() / 2))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._bars()

    def paintEvent(self, _event):
        p = QPainter(self.viewport())
        p.fillRect(self.viewport().rect(), self.stage)
        if self.image is None:
            return
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        spot = QRectF(self.origin(), self.extent())
        source = self.image if self.small is None else self.small
        p.drawImage(spot, source, QRectF(source.rect()))
        p.setPen(QPen(self.edge, 1))
        p.drawRect(spot.adjusted(-0.5, -0.5, 0.5, 0.5))
        p.setPen(QPen(QColor(MARK_LINE), 2))
        p.setBrush(MARK_FILL)
        for box in self.marks:
            p.drawRoundedRect(self.on_screen(box).adjusted(-3, -3, 3, 3), 3, 3)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._from = event.globalPosition(), self.horizontalScrollBar().value(), self.verticalScrollBar().value()
            self._moved = False

    def mouseMoveEvent(self, event):
        if self._from is None:
            return
        way = event.globalPosition() - self._from[0]
        if not self._moved and way.manhattanLength() < QGuiApplication.styleHints().startDragDistance():
            return
        self._moved = True
        if self.scrolls():
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            self.horizontalScrollBar().setValue(round(self._from[1] - way.x()))
            self.verticalScrollBar().setValue(round(self._from[2] - way.y()))

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self._from is None:
            return
        self._from = None
        self._cursor()
        if not self._moved and self.viewport().rect().contains(event.position().toPoint()):
            self.clicked.emit()


class Look(QWidget):
    """Снимок крупно поверх списка: полоса со временем, «назад», «вперёд» и крестиком, под ней сам снимок."""
    step = pyqtSignal(int)
    back = pyqtSignal()          # вернуться к списку
    pick = pyqtSignal()          # щелчок по снимку: открыть его
    lost = pyqtSignal(object)    # снимок не прочитался
    menu = pyqtSignal(QPoint)

    def __init__(self, parent, dark):
        super().__init__(parent)
        self.setObjectName("look")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.entry, self.find, self.title = None, Find(), ""
        self.shown = None        # чья картинка сейчас на экране (istoriya.mark): у нового снимка она ещё читается
        self.turn = 0
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.send = pochta.to(self._ready)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        row = QHBoxLayout()
        row.setContentsMargins(12, 0, 12, 8)
        row.setSpacing(4)
        self.prev = self._button(row, "left", tr("istoriya.look_prev") + " (←)", lambda: self.step.emit(-1))
        self.next = self._button(row, "right", tr("istoriya.look_next") + " (→)", lambda: self.step.emit(1))
        self.label = QLabel()
        self.label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addSpacing(6)
        row.addWidget(self.label, 1)
        self.cross = self._button(row, "cross", tr("istoriya.look_back") + " (Esc)", lambda: self.back.emit())
        outer.addLayout(row)
        self.canvas = Canvas(self, dark)
        self.canvas.clicked.connect(self.pick)
        self.canvas.viewport().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.canvas.viewport().customContextMenuRequested.connect(
            lambda pos: self.menu.emit(self.canvas.viewport().mapToGlobal(pos)))
        outer.addWidget(self.canvas, 1)
        self._fit = QTimer(self, singleShot=True, interval=80)   # окно тянут за край: пересчёт после паузы
        self._fit.timeout.connect(lambda: self._start(self.canvas.image if self._here() else None))
        self._blank = QTimer(self, singleShot=True, interval=150)   # большой снимок читается долго: прежний под новым
        self._blank.timeout.connect(lambda: self.canvas.put(None, 1.0, None))   # временем человек принял бы за новый
        self.set_dark(dark)
        self.hide()

    def _button(self, row, name, tip, slot):
        button = QPushButton()
        button.setObjectName("flat")
        button.setProperty("sign", name)
        button.setFixedSize(34, 30)
        button.setIconSize(QSize(20, 20))
        button.setToolTip(tip)
        button.setAccessibleName(tip)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)   # фокус остаётся в списке, у каждой кнопки есть клавиша
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda _c=False: slot())
        row.addWidget(button)
        return button

    def set_dark(self, dark):
        for button in (self.prev, self.next, self.cross):
            button.setIcon(icons.icon(button.property("sign"), PALETTES[bool(dark)]["text"]))
        self.canvas.set_dark(dark)

    def open(self, entry, find, title, first, last):
        """Показать снимок. Тот же снимок ещё раз (список обновился): меняются только отметки, место остаётся."""
        self.prev.setEnabled(not first)
        self.next.setEnabled(not last)
        same = self.entry is not None and istoriya.mark(entry) == istoriya.mark(self.entry)
        self.entry, self.find = entry, find
        if same and not self.isHidden():
            if self._here():
                self.canvas.marks = find.marks
                self._name()
                self.canvas.viewport().update()
            return
        self.title = title
        self._name()
        if self._here():   # вперёд и сразу назад: этот снимок ещё на экране, с диска он заново не читается
            self._blank.stop()
            self.canvas.marks = find.marks
            self.canvas.viewport().update()
            self._start(self.canvas.image)
            return
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.layout().activate()   # место снимка на экране нужно знать уже сейчас
        self.canvas.marks = []     # прежний снимок виден, пока читается новый: чужих отметок на нём быть не должно
        self._start(None)

    def _here(self) -> bool:
        """На экране уже картинка нынешнего снимка."""
        return self.entry is not None and self.canvas.image is not None and self.shown == istoriya.mark(self.entry)

    def _name(self):
        image = self.canvas.image if self._here() else None
        self.label.setText(self.title + (f"  ·  {image.width()} × {image.height()}" if image is not None else ""))
        self.canvas.setAccessibleName(" ".join((self.label.text(), self.find.text())))

    def close_look(self):
        """Просмотр закрыт: снимок в памяти не держится."""
        self.turn += 1
        self.pool.clear()
        self._fit.stop()
        self._blank.stop()
        self.entry = self.shown = None
        self.find = Find()
        self.hide()
        self.canvas.marks = []
        self.canvas.put(None, 1.0, None)

    def _start(self, image):
        if self.entry is None:
            return
        self.turn += 1
        self.pool.clear()
        room, bar = self.canvas.maximumViewportSize(), self.canvas.verticalScrollBar().sizeHint().width()
        found = bool(self.find.marks)
        if image is None:
            self._blank.start()
        self.pool.start(_Job(self.send, self.turn, self.entry.path, image,
                             lambda im: zoom_for(im, room, bar, found), self.canvas.devicePixelRatioF() or 1.0))

    def _ready(self, turn, image, zoom, small):
        if turn != self.turn or self.entry is None:
            return
        self._blank.stop()
        if image.isNull():
            self.lost.emit(self.entry)
            return
        fresh = not self._here()
        self.shown = istoriya.mark(self.entry)
        keep = [(bar, bar.value() / bar.maximum()) for bar in (self.canvas.horizontalScrollBar(), self.canvas.verticalScrollBar())
                if bar.maximum()]
        self.canvas.marks = self.find.marks
        self.canvas.put(image, zoom, small)
        if fresh:
            self._name()
            self.canvas.go_to(self.find.spot)
        else:   # то же место снимка в окне другого размера
            for bar, share in keep:
                bar.setValue(round(share * bar.maximum()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.entry is not None:
            self._fit.start()

    def event(self, event):
        if event.type() == QEvent.Type.DevicePixelRatioChange and self.entry is not None:   # окно на другом экране
            self._fit.start()
        return super().event(event)

    def key(self, event) -> bool:
        """Клавиши списка, пока он закрыт просмотром. True: разобрались здесь."""
        if event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            return False
        key, bar = event.key(), self.canvas.verticalScrollBar()
        up, down = key in (Qt.Key.Key_Up, Qt.Key.Key_PageUp), key in (Qt.Key.Key_Down, Qt.Key.Key_PageDown)
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right) or ((up or down) and not bar.maximum()):
            self.step.emit(-1 if up or key == Qt.Key.Key_Left else 1)
        elif up or down:
            way = bar.pageStep() * 9 // 10 if key in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown) else 60
            bar.setValue(bar.value() + (way if down else -way))
        elif key in (Qt.Key.Key_Home, Qt.Key.Key_End):
            bar.setValue(0 if key == Qt.Key.Key_Home else bar.maximum())
        else:
            return False
        return True


def zoom_for(image, room, bar, found) -> float:
    """Во сколько раз показать: точек окна на пиксель снимка. Целиком, если так можно прочитать; найденное в крупном
    снимке показывается в том размере, в каком было на экране, высокий снимок по ширине."""
    real = 1.0 / istoriya.ratio_from_density(image)
    w, h = image.width() * real, image.height() * real
    whole = min((room.width() - 2 * PAD) / w, (room.height() - 2 * PAD) / h)
    if whole >= 1.0:
        return real * min(whole, GROW)
    if found and whole < 0.8:
        return real
    if h > w * TALL:
        return real * min(1.0, max(whole, (room.width() - 2 * PAD - bar) / w))
    return real * max(whole, 0.01)
