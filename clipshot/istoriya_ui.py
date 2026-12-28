# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later. Распространяется по лицензии GNU GPL v3 или более поздней,
# без каких-либо гарантий; полный текст: файл LICENSE или <https://www.gnu.org/licenses/gpl-3.0.html>.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Окно «История снимков» (1.37): все снимки папки автосохранения по дням, новые сверху.

Снимок под мышью становится немного крупнее (istoriya_prosmotr.py), щелчок или Enter открывает его в редакторе
(с правимыми пометками, если они сохранены: istoriya.py), пробел показывает крупно. Ctrl+C копирует, Del убирает в корзину,
снимок можно вытащить мышью в другую программу. Поиск по дате и имени файла; по словам на снимках, если человек включил
чтение текста (идёт на этом компьютере, без интернета). При поиске под снимком видно, что именно нашлось.

Окно обычное, с системным заголовком: его тянут за край и разворачивают. Картинки читаются в двух фоновых потоках,
сначала те, что сейчас на экране; в памяти держится не больше THUMBS_MAX уменьшенных копий."""
import os
import time
from collections import OrderedDict

from PyQt6.QtCore import (QAbstractListModel, QBuffer, QByteArray, QDate, QEvent, QFile, QFileSystemWatcher, QIODevice,
                          QItemSelection, QItemSelectionModel, QLocale,
                          QMimeData, QModelIndex, QObject, QPointF, QRect, QRectF, QRunnable, QSize, Qt, QThreadPool, QTimer,
                          QUrl, pyqtSignal)
from PyQt6.QtGui import (QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QImage, QImageReader, QKeySequence, QPainter,
                         QPainterPath, QPen, QPixmap, QPolygonF, QShortcut)
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QHBoxLayout, QLabel, QLineEdit, QListView, QMenu,
                             QPushButton, QSizePolicy, QStackedLayout, QStyle, QStyledItemDelegate, QVBoxLayout,
                             QWidget)

from . import hidpi, i18n, icons, istoriya, pochta, themes
from .dialogs import PALETTES
from .i18n import tr
from .istoriya_prosmotr import Finds, Look, Peek, SecondClick, lines

TILE_MIN_W = 212          # плитка не уже; ширина ряда делится на плитки поровну
THUMB_RATIO = 0.62        # высота картинки к ширине плитки
CAPTION_H = 34
PHRASE_LINE = 18          # при поиске под временем две строки: что нашлось на снимке
HEAD_H = 44
GAP = 8
THUMBS_MAX = 320
RESCAN_MS = 400           # папка изменилась: список обновляется после паузы
SEARCH_MS = 180
HOVER_MS = 250            # снимок под мышью увеличивается после паузы; уже увеличен соседний: сразу

KIND_ROLE = Qt.ItemDataRole.UserRole + 1    # "head" | "shot"
ENTRY_ROLE = Qt.ItemDataRole.UserRole + 2


def locale() -> QLocale:
    lang = i18n.current()
    return QLocale(i18n._QT_LOCALES.get(lang, lang))


def day_title(date, today=None) -> str:
    """«Сегодня», «Вчера» или дата словами на языке интерфейса."""
    today = today or QDate.currentDate()
    day = QDate(date.year, date.month, date.day)
    if day == today:
        return tr("istoriya.today")
    if day == today.addDays(-1):
        return tr("istoriya.yesterday")
    text = locale().toString(day, QLocale.FormatType.LongFormat)
    return text[:1].upper() + text[1:]


def size_text(size: int) -> str:
    return locale().formattedDataSize(size, 1 if size >= 1024 * 1024 else 0,
                                      QLocale.DataSizeFormat.DataSizeTraditionalFormat).replace(" ", "\u00a0")


def style(dark: bool) -> str:
    c = PALETTES[bool(dark)]
    t = themes
    return f"""
QWidget#history {{ background: {c['card']}; }}
QWidget#historyFoot {{ background: {'#1d2023' if dark else '#f3f4f6'}; border-top: 1px solid {c['edge']}; }}
QLabel {{ color: {c['text']}; background: transparent; font-size: 14px; }}
QLabel#muted {{ color: {c['muted']}; font-size: 13px; }}
QLabel#emptyTitle {{ font-size: 17px; font-weight: bold; }}
QLineEdit {{ min-height: 20px; padding: 7px 10px; border: 1px solid {c['line']}; border-radius: 8px; font-size: 14px;
            background: {c['field']}; color: {c['text']}; }}
QLineEdit:focus {{ border: 2px solid {c['accent']}; padding: 6px 9px; }}
QCheckBox {{ color: {c['text']}; font-size: 14px; spacing: 8px; }}
QListView {{ background: {c['card']}; border: none; outline: none; }}
QPushButton {{ min-height: 20px; background: {c['card']}; color: {c['text']}; font-size: 14px; padding: 7px 14px;
              border: 1px solid {c['line']}; border-radius: 6px; }}
QPushButton:hover {{ background: {c['soft']}; }}
QPushButton:focus {{ border: 2px solid {c['accent']}; padding: 6px 13px; }}
QPushButton:disabled {{ color: {'#6f767f' if dark else '#8a93a0'}; border-color: {c['edge']}; background: transparent; }}
QPushButton#danger {{ color: {c['danger']}; }}
QPushButton#danger:disabled {{ color: {'#6f767f' if dark else '#8a93a0'}; }}
QPushButton#main {{ background: {t.GREEN}; color: #ffffff; font-weight: bold; border: 1px solid {t.GREEN_BORDER}; }}
QPushButton#main:hover {{ background: {t.GREEN_HOVER}; }}
QPushButton#main:pressed {{ background: {t.GREEN_PRESSED}; }}
QPushButton#main:disabled {{ background: {'#2f3338' if dark else '#eceff3'}; color: {'#7d8691' if dark else '#7a828d'};
                            border-color: {c['edge']}; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 3px 2px 3px 0; border: none; }}
QScrollBar::handle:vertical {{ background: {c['handle']}; border-radius: 4px; min-height: 36px; }}
QScrollBar::handle:vertical:hover {{ background: {c['handle_hover']}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; border: none; background: none; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0 3px 2px 3px; border: none; }}
QScrollBar::handle:horizontal {{ background: {c['handle']}; border-radius: 4px; min-width: 36px; }}
QScrollBar::handle:horizontal:hover {{ background: {c['handle_hover']}; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; border: none; background: none; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
QAbstractScrollArea::corner {{ background: transparent; border: none; }}
QWidget#look {{ background: {c['card']}; }}
QPushButton#flat {{ border: none; padding: 0; }}
QPushButton#flat:hover {{ background: {c['soft']}; }}
QPushButton#flat:disabled {{ background: transparent; }}
"""


class Check(QCheckBox):
    """Галочка, которую видно в обеих темах (рамка не ниже 3:1): у стиля Fusion на тёмном окне она почти сливается."""

    BOX = 18

    def __init__(self, text, dark):
        super().__init__(text)
        self.dark = dark
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self):
        fm = self.fontMetrics()
        return QSize(self.BOX + 8 + fm.horizontalAdvance(self.text()) + 4, max(self.BOX + 6, fm.height() + 6))

    minimumSizeHint = sizeHint

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _event):
        c = PALETTES[self.dark]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(1.5, (self.height() - self.BOX) / 2 + 0.5, self.BOX - 2, self.BOX - 2)
        on = self.isChecked()
        p.setPen(QPen(QColor(c["accent"] if on or self.hasFocus() else c["muted"]), 2 if self.hasFocus() else 1.4))
        p.setBrush(QColor(c["accent"] if on else c["field"]))
        p.drawRoundedRect(box, 4, 4)
        if on:
            p.setPen(QPen(QColor("#ffffff"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPolyline(QPolygonF([QPointF(box.x() + 4, box.y() + 8.4), QPointF(box.x() + 7, box.y() + 11.4),
                                      QPointF(box.x() + 12.2, box.y() + 5)]))
        p.setPen(QColor(c["text"]))
        p.drawText(self.rect().adjusted(self.BOX + 8, 0, 0, 0),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())


# --- уменьшенные картинки -----------------------------------------------------------------------------------------

class _Job(QRunnable):
    def __init__(self, wanted, send, key, path, box):
        super().__init__()
        self.wanted, self.send, self.key, self.path, self.box = wanted, send, key, path, box

    def run(self):
        image = read_thumb(self.path, self.box) if self.key in self.wanted else None
        self.send(self.key, image)


def read_thumb(path: str, box: QSize):
    """Картинка, вписанная в box (физические пиксели), не крупнее исходной."""
    try:
        with open(path, "rb") as f:   # байты сразу в память: в Windows открытый файл нельзя ни обновить, ни удалить
            data = QByteArray(f.read())
    except OSError:
        return None
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and (size.width() > box.width() or size.height() > box.height()):
        if bytes(reader.format()) == b"jpeg":   # JPEG сразу уменьшенным: в разы быстрее
            reader.setScaledSize(size.scaled(box, Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        return None
    if image.width() > box.width() or image.height() > box.height():
        image = image.scaled(box, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return image


class Thumbs(QObject):
    """Уменьшенные картинки: память ограничена, читаются в фоне, последние запрошенные (то, что на экране) первыми."""
    changed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cache = OrderedDict()
        self.wanted = {}
        self.closed = False
        self.turn = 0
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.send = pochta.to(self._got)

    def get(self, entry, box: QSize):
        key = (entry.path, entry.mtime_ns, box.width())
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        if key not in self.wanted:
            self.wanted[key] = True
            self.turn += 1
            self.pool.start(_Job(self.wanted, self.send, key, entry.path, box), self.turn)
        return None

    def _got(self, key, image):
        if self.wanted.pop(key, None) is None or self.closed:
            return
        self.cache[key] = QPixmap.fromImage(image) if image is not None else QPixmap()
        while len(self.cache) > THUMBS_MAX:
            self.cache.popitem(last=False)
        self.changed.emit(key[0])

    def forget_queue(self):
        """Прокрутили дальше: то, что ушло с экрана и ещё не читалось, не читать."""
        self.pool.clear()
        self.wanted.clear()

    def close(self):
        self.closed = True
        self.forget_queue()


# --- список -------------------------------------------------------------------------------------------------------

class ShotsModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []      # ("head", заголовок, сколько) или ("shot", Entry)
        self.found = None   # что нашлось на снимке: диктор читает это вместе со временем
        self.row_of = {}

    def fill(self, entries):
        self.beginResetModel()
        rows, counts, day = [], {}, None
        for entry in entries:
            counts[entry.when.date()] = counts.get(entry.when.date(), 0) + 1
        for entry in entries:
            if entry.when.date() != day:
                day = entry.when.date()
                rows.append(("head", day_title(day), counts[day]))
            rows.append(("shot", entry))
        self.rows = rows
        self.row_of = {row[1].path: i for i, row in enumerate(rows) if row[0] == "shot"}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role == KIND_ROLE:
            return row[0]
        if row[0] == "head":
            if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
                return row[1]
            return None
        entry = row[1]
        if role == ENTRY_ROLE:
            return entry
        if role == Qt.ItemDataRole.DisplayRole:
            return time_text(entry)
        if role == Qt.ItemDataRole.AccessibleTextRole:
            text = moment_text(entry)
            text = f"{text}, {tr('istoriya.editable')}" if entry.editable else text
            found = self.found(entry).text() if self.found is not None else ""
            return f"{text}. {found}" if found else text
        return None

    def flags(self, index):
        if index.isValid() and self.rows[index.row()][0] == "shot":
            return (Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled
                    | Qt.ItemFlag.ItemNeverHasChildren)
        return Qt.ItemFlag.NoItemFlags

    def supportedDragActions(self):
        return Qt.DropAction.CopyAction

    def mimeTypes(self):
        return ["text/uri-list"]

    def mimeData(self, indexes):
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(self.rows[i.row()][1].path) for i in indexes
                      if self.rows[i.row()][0] == "shot"])
        return mime


def time_text(entry) -> str:
    from PyQt6.QtCore import QTime
    return locale().toString(QTime(entry.when.hour, entry.when.minute), QLocale.FormatType.ShortFormat)


def moment_text(entry) -> str:
    return f"{day_title(entry.when.date())}, {time_text(entry)}"


class ShotDelegate(QStyledItemDelegate):
    def __init__(self, view, thumbs, finds, dark):
        super().__init__(view)
        self.view, self.thumbs, self.finds = view, thumbs, finds
        self.set_dark(dark)

    def set_dark(self, dark):
        c = PALETTES[bool(dark)]
        self.text, self.muted = QColor(c["text"]), QColor(c["muted"])
        self.accent, self.edge = QColor(c["accent"]), QColor(c["edge"])
        self.stage_color = QColor("#1d2023" if dark else "#eceff3")
        self.soft, self.card = QColor(c["soft"]), QColor(c["card"])
        self.chosen = QColor(self.accent)
        self.chosen.setAlpha(66 if dark else 36)
        self.badge_bg = QColor("#1d3b2a" if dark else "#e3f3ea")
        self.badge_text = QColor("#7fdca4" if dark else "#126b38")
        self.found_bg = QColor("#6b5619" if dark else "#ffe58a")
        self.found_text = QColor("#f5e3b0" if dark else "#1f2328")

    def tile_width(self) -> int:
        """Ширина плитки: ряд заполнен целиком, без пустой полосы справа."""
        room = max(TILE_MIN_W, self.view.viewport().width() - 2)
        return room // max(1, room // TILE_MIN_W)

    def sizeHint(self, option, index):
        if index.data(KIND_ROLE) == "head":
            return QSize(max(1, self.view.viewport().width() - 2), HEAD_H)
        w = self.tile_width()
        return QSize(w, round((w - 2 * GAP) * THUMB_RATIO) + self.caption() + 2 * GAP)

    def stage(self, tile) -> QRectF:
        """Место картинки на плитке."""
        return tile.adjusted(GAP + 2, GAP + 2, -GAP - 2, -self.caption() - GAP / 2)

    def caption(self) -> int:
        """Высота подписи: при поиске в ней ещё и то, что нашлось."""
        return CAPTION_H + (2 * PHRASE_LINE if self.finds.query else 0)

    def thumb_box(self) -> QSize:
        """Размер уменьшенной картинки в физических пикселях; шаг 40, чтобы мелкая смена ширины окна не перечитывала всё."""
        ratio = self.view.devicePixelRatioF() or 1.0
        w = self.tile_width() - 2 * GAP
        w = (int(w * ratio) + 39) // 40 * 40
        return QSize(w, round(w * THUMB_RATIO))

    def _font(self, base, px, bold=False) -> QFont:
        font = QFont(base)
        font.setPixelSize(px)
        font.setBold(bold)
        return font

    def paint(self, p, option, index):
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        if index.data(KIND_ROLE) == "head":
            self._paint_head(p, option, index)
        else:
            self._paint_shot(p, option, index)
        p.restore()

    def _paint_head(self, p, option, index):
        _kind, title, count = index.model().rows[index.row()]
        rect = option.rect.adjusted(GAP, 12, -GAP, 0)
        font = self._font(option.font, 15, True)
        p.setFont(font)
        p.setPen(self.text)
        p.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, title)
        x = rect.x() + QFontMetrics(font).horizontalAdvance(title) + 10
        p.setFont(self._font(option.font, 13))
        p.setPen(self.muted)
        p.drawText(QRect(x, rect.y(), max(0, rect.right() - x), rect.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, i18n.number(count))

    def _paint_shot(self, p, option, index):
        entry = index.data(ENTRY_ROLE)
        tile = QRectF(option.rect).adjusted(GAP / 2, GAP / 2, -GAP / 2, -GAP / 2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        focused = bool(option.state & QStyle.StateFlag.State_HasFocus) and self.view.hasFocus()
        if selected or hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self.chosen if selected else self.soft)
            p.drawRoundedRect(tile, 8, 8)
        if selected or focused:
            p.setPen(QPen(self.accent, 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(tile.adjusted(1, 1, -1, -1), 7, 7)
        stage = self.stage(QRectF(option.rect))
        clip = QPainterPath()
        clip.addRoundedRect(stage, 5, 5)
        p.fillPath(clip, self.stage_color)
        pixmap = self.thumbs.get(entry, self.thumb_box())
        if pixmap is not None and not pixmap.isNull():
            size = pixmap.size().toSizeF()
            ratio = self.view.devicePixelRatioF() or 1.0
            size /= ratio
            if size.width() > stage.width() or size.height() > stage.height():
                size.scale(stage.size(), Qt.AspectRatioMode.KeepAspectRatio)
            spot = QRectF(stage.center().x() - size.width() / 2, stage.center().y() - size.height() / 2,
                          size.width(), size.height())
            p.save()
            p.setClipPath(clip)
            p.drawPixmap(spot, pixmap, QRectF(pixmap.rect()))
            p.restore()
        p.setPen(QPen(self.edge, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(clip)
        self.paint_caption(p, option.font, stage, entry)

    def paint_caption(self, p, base, stage, entry):
        """Подпись под картинкой: время, «правки», при поиске найденное."""
        line = QRectF(stage.x(), stage.bottom() + 4, stage.width(), CAPTION_H - 10)
        time_ = time_text(entry)
        p.setFont(self._font(base, 13))
        p.setPen(self.text)
        p.drawText(line, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, time_)
        if entry.editable:
            font = self._font(base, 12)
            fm = QFontMetrics(font)
            room = line.width() - p.fontMetrics().horizontalAdvance(time_) - 12
            text = fm.elidedText(tr("istoriya.editable"), Qt.TextElideMode.ElideRight, int(max(0, room - 14)))
            w = fm.horizontalAdvance(text) + 14
            chip = QRectF(line.right() - w, line.center().y() - 10, w, 20)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self.badge_bg)
            p.drawRoundedRect(chip, 5, 5)
            p.setFont(font)
            p.setPen(self.badge_text)
            p.drawText(chip, Qt.AlignmentFlag.AlignCenter, text)
        if self.finds.query:
            self._paint_found(p, base, QRectF(line.x(), line.bottom(), line.width(), 2 * PHRASE_LINE), entry)

    def _paint_found(self, p, base, place, entry):
        """Две строки слов со снимка, найденное жирным на жёлтом."""
        plain, bold = self._font(base, 12), self._font(base, 12, True)
        rows = lines(self.finds.of(entry).words, place.width(), QFontMetrics(plain), QFontMetrics(bold))
        for n, row in enumerate(rows):
            for x, w, word, hit in row:
                spot = QRectF(place.x() + x, place.y() + n * PHRASE_LINE, w, PHRASE_LINE)
                if hit:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(self.found_bg)
                    p.drawRoundedRect(spot.adjusted(-1.5, 1, 1.5, -1), 3, 3)
                p.setFont(bold if hit else plain)
                p.setPen(self.found_text if hit else self.muted)
                p.drawText(spot, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextDontClip, word)


class ShotsView(QListView):
    typed = pyqtSignal(str)      # человек начал набирать в списке: буква уходит в поиск

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(False)
        self.setSpacing(0)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setSelectionRectVisible(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)   # ширина не скачет, пока список растёт
        self.setMouseTracking(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.verticalScrollBar().setSingleStep(48)

    def keyboardSearch(self, text):
        if text.strip():
            self.typed.emit(text)

    def moveCursor(self, action, modifiers):
        """Стрелки перешагивают строки с датами: выбрать их нельзя."""
        index = super().moveCursor(action, modifiers)
        model = self.model()
        if index.isValid() and index.data(KIND_ROLE) == "head":
            up = action in (QAbstractItemView.CursorAction.MoveUp, QAbstractItemView.CursorAction.MoveLeft,
                            QAbstractItemView.CursorAction.MovePrevious, QAbstractItemView.CursorAction.MovePageUp)
            row = index.row() + (-1 if up else 1)
            if not 0 <= row < model.rowCount():
                return self.currentIndex() if self.currentIndex().isValid() else model.index(index.row() + 1, 0)
            index = model.index(row, 0)
        return index

    def startDrag(self, actions):
        from PyQt6.QtGui import QDrag
        indexes = [i for i in self.selectedIndexes() if i.data(KIND_ROLE) == "shot"]
        if not indexes:
            return
        drag = QDrag(self)
        drag.setMimeData(self.model().mimeData(indexes))
        delegate = self.itemDelegate()
        pixmap = delegate.thumbs.get(indexes[0].data(ENTRY_ROLE), delegate.thumb_box())
        if pixmap is not None and not pixmap.isNull():
            drag.setPixmap(pixmap.scaled(QSize(160, 110), Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation))
        drag.exec(Qt.DropAction.CopyAction)


# --- окно ---------------------------------------------------------------------------------------------------------

class HistoryWindow(QWidget):
    closed = pyqtSignal()

    def __init__(self, ctx, parent=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.ctx = ctx
        self.setObjectName("history")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(tr("istoriya.title"))
        if getattr(ctx, "icon", None) is not None:
            self.setWindowIcon(ctx.icon)
        self.dark = themes.tokens(ctx.config)["dark"]
        self.setStyleSheet(style(self.dark))
        self.entries, self.shown, self.index = [], [], {}
        self.folder = ""
        self.reading = ctx.reading
        self._text_seen = 0.0     # когда поиск в последний раз обновлён по ходу чтения
        self.thumbs = Thumbs(self)
        self.finds = Finds(lambda entry: self._fields(entry)[1:-1] + (entry.name,))
        self.menu = None
        self._at = self._under = None    # где мышь над списком и путь снимка под ней
        self._auto = None           # путь снимка, который выделила сама программа (_choose_afresh)
        self._skip_release = self._filling = False
        self._build()
        self.reading.moved.connect(self._text_moved)
        self.reading.stopped.connect(self._text_stopped)
        self.watcher = QFileSystemWatcher(self)
        self._rescan = QTimer(self, singleShot=True, interval=RESCAN_MS)
        self._rescan.timeout.connect(lambda: self._mouse_busy(self._rescan) or self.reload())
        self.watcher.directoryChanged.connect(lambda _p: self._rescan.start())
        self._fresh_timer = QTimer(self, singleShot=True, interval=100)   # прочитанные слова ждут, пока отпустят мышь
        self._fresh_timer.timeout.connect(self._text_fresh)
        self._search_timer = QTimer(self, singleShot=True, interval=SEARCH_MS)
        self._search_timer.timeout.connect(lambda: self._mouse_busy(self._search_timer) or self.apply_filter())
        self.search.textChanged.connect(lambda _t: (self.look.close_look(), self._search_timer.start()))
        self.reload(retry=True)

    # --- устройство окна -------------------------------------------------------------

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(16, 14, 16, 10)
        top.setSpacing(12)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(200)
        self.search.installEventFilter(self)
        self._search_label()
        top.addWidget(self.search, 1)
        self.text_box = Check(tr("istoriya.by_text"), self.dark)
        self.text_box.setToolTip(tr("istoriya.by_text_tip"))
        self.text_box.setChecked(istoriya.text_enabled(self.ctx.config))
        self.text_box.setVisible(bool(self.ctx.config.get("ocr_enabled", True)))
        self.text_box.toggled.connect(self._text_toggled)
        top.addWidget(self.text_box)
        self.folder_button = QPushButton(tr("istoriya.folder"))
        self.folder_button.setIcon(icons.icon("folder", PALETTES[self.dark]["text"]))
        self.folder_button.setToolTip(tr("istoriya.folder_tip"))
        self.folder_button.clicked.connect(self.ctx.open_folder)
        top.addWidget(self.folder_button)
        outer.addLayout(top)

        self.view = ShotsView()
        self.view.setAccessibleName(tr("istoriya.title"))
        self.model = ShotsModel(self)
        self.model.found = self.finds.of
        self.view.setModel(self.model)
        self.delegate = ShotDelegate(self.view, self.thumbs, self.finds, self.dark)
        self.view.setItemDelegate(self.delegate)
        self.thumbs.changed.connect(self._thumb_ready)
        self.view.clicked.connect(self._clicked)
        self.view.selectionModel().selectionChanged.connect(lambda *_: (self._sync(), self._look_soon()))
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(lambda pos: self._menu(pos))
        self.view.verticalScrollBar().valueChanged.connect(self._scrolled)
        self.view.typed.connect(self._typed)
        holder = QWidget()
        side = QHBoxLayout(holder)
        side.setContentsMargins(12, 0, 0, 0)
        side.addWidget(self.view)
        self.look = Look(holder, self.dark)
        self.look.step.connect(self._look_step)
        self.look.back.connect(self.look.close_look)
        self.look.pick.connect(self._picked)
        self.look.lost.connect(self._gone)
        self.look.menu.connect(self._menu_at)
        self._look_timer = QTimer(self, singleShot=True, interval=0)   # выбор меняется в несколько шагов: показать последний
        self._look_timer.timeout.connect(self._look_follow)
        self.peek = Peek(self.view, self.delegate)
        self._hover_timer = QTimer(self, singleShot=True)
        self._hover_timer.timeout.connect(self._peek_on)
        for watched in (holder, self.view, self.view.viewport()):
            watched.installEventFilter(self)
        self.empty = QWidget()
        box = QVBoxLayout(self.empty)
        box.setContentsMargins(40, 40, 40, 60)
        box.setSpacing(8)
        box.addStretch(1)
        self.empty_title = QLabel()
        self.empty_title.setObjectName("emptyTitle")
        self.empty_text = QLabel()
        self.empty_text.setObjectName("muted")
        for label in (self.empty_title, self.empty_text):
            label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            label.setWordWrap(True)
            box.addWidget(label)
        self.empty_button = QPushButton()
        self.empty_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.empty_button.clicked.connect(self._empty_action)
        box.addSpacing(6)
        box.addWidget(self.empty_button, 0, Qt.AlignmentFlag.AlignHCenter)
        box.addStretch(2)
        self.pages = QStackedLayout()
        self.pages.addWidget(holder)
        self.pages.addWidget(self.empty)
        outer.addLayout(self.pages, 1)

        foot = QWidget()
        foot.setObjectName("historyFoot")
        foot.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        row = QHBoxLayout(foot)
        row.setContentsMargins(16, 10, 16, 10)
        row.setSpacing(8)
        self.status = QLabel()
        self.status.setObjectName("muted")
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status.setMinimumWidth(0)
        self.status.setWordWrap(True)
        row.addWidget(self.status, 1)
        self.foot = row
        self.delete_button = self._button(row, tr("istoriya.delete"), self.delete_selected, "danger",
                                          tr("istoriya.delete_tip"))
        self.reveal_button = self._button(row, tr("istoriya.reveal"), self.reveal_selected, "", tr("istoriya.reveal_tip"))
        self.pin_button = self._button(row, tr("istoriya.pin"), self.pin_selected, "", tr("istoriya.pin_tip"))
        self.copy_button = self._button(row, tr("istoriya.copy"), self.copy_selected, "", tr("istoriya.copy_tip"))
        self.open_button = self._button(row, tr("istoriya.open"), self.open_selected, "main", tr("istoriya.open_tip"))
        outer.addWidget(foot)

        for keys, slot in ((("Ctrl+F",), self._focus_search), (("F5",), self.reload), (("Escape",), self._escape)):
            for key in keys:
                QShortcut(QKeySequence(key), self, activated=slot)
        for keys, slot in ((("Return", "Enter"), self.open_selected), (("Delete",), self.delete_selected),
                           ((QKeySequence.StandardKey.Copy,), self.copy_selected)):
            for key in keys:   # только в списке: в поле поиска Delete и Ctrl+C работают с текстом
                QShortcut(QKeySequence(key), self.view, activated=slot,
                          context=Qt.ShortcutContext.WidgetShortcut)
        self.setTabOrder(self.search, self.text_box)
        self.setTabOrder(self.text_box, self.folder_button)
        self.setTabOrder(self.folder_button, self.view)

    def _search_label(self):
        text = tr("istoriya.search_text" if istoriya.text_enabled(self.ctx.config) else "istoriya.search")
        self.search.setPlaceholderText(text)
        self.search.setAccessibleName(text)

    def _button(self, row, text, slot, name, tip):
        button = QPushButton(text)
        if name:
            button.setObjectName(name)
        button.setToolTip(i18n.keys(tip))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda _c=False: slot())
        row.addWidget(button)
        return button

    # --- показ -----------------------------------------------------------------------

    def open_centered(self):
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        saved = self.ctx.config.get("history_size")
        w, h = (saved if isinstance(saved, list) and len(saved) == 2
                and all(isinstance(v, int) and v > 0 for v in saved) else (1120, 760))
        self.setMinimumSize(self.minimum(area))
        self.resize(max(self.minimumWidth(), min(w, area.width() - 40)), max(self.minimumHeight(), min(h, area.height() - 60)))
        self.move(area.center().x() - self.width() // 2, area.center().y() - self.height() // 2)
        self.show()
        self.raise_()
        self.activateWindow()
        self.view.setFocus()

    STATUS_W = 150   # строке «808 снимков · 254 МБ» нужно столько, иначе она прячется

    def _foot_need(self, buttons) -> int:
        margins = self.foot.contentsMargins()
        return (sum(b.sizeHint().width() for b in buttons) + self.foot.spacing() * len(buttons)
                + margins.left() + margins.right())

    def _fit_foot(self):
        """Узкое окно, длинный язык: «Показать в папке», «Закрепить» и строка слева по очереди прячутся (в меню правой
        кнопки они есть всегда), но подписи кнопок никогда не обрезаются."""
        always = [self.delete_button, self.copy_button, self.open_button]
        for extra, status in (([self.reveal_button, self.pin_button], True), ([self.pin_button], True), ([], True),
                              ([], False)):
            if self._foot_need(always + extra) + (self.STATUS_W if status else 0) <= self.width():
                break
        self.reveal_button.setVisible(self.reveal_button in extra)
        self.pin_button.setVisible(self.pin_button in extra)
        self.status.setVisible(status)
        self.status.setMinimumHeight(2 * self.status.fontMetrics().lineSpacing())   # от второй строки окно не вздрагивает

    def minimum(self, area) -> QSize:
        """Кнопки внизу не сжимаются меньше подписи на любом языке, но окно не шире экрана."""
        self.ensurePolished()
        need = self._foot_need([self.delete_button, self.copy_button, self.open_button])
        top = sum(w.sizeHint().width() for w in (self.folder_button, self.text_box) if w.isVisibleTo(self))
        need = max(560, need, top + self.search.minimumWidth() + 32 + 24)
        return QSize(min(need, area.width() - 20), min(420, area.height() - 40))

    def showEvent(self, event):
        super().showEvent(event)
        if not self.view.currentIndex().isValid():
            self._select_first()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._peek_off()
        self._fit_foot()
        self.view.scheduleDelayedItemsLayout()

    def refresh_theme(self):
        self.dark = themes.tokens(self.ctx.config)["dark"]
        self.setStyleSheet(style(self.dark))
        self.folder_button.setIcon(icons.icon("folder", PALETTES[self.dark]["text"]))
        self.delegate.set_dark(self.dark)
        self.look.set_dark(self.dark)
        self.text_box.dark = self.dark
        self.text_box.update()
        self.view.viewport().update()

    def settings_changed(self):
        """Настройки применены: оформление, папка снимков, «Искать по тексту» могли смениться."""
        self.refresh_theme()
        on = istoriya.text_enabled(self.ctx.config)
        self.text_box.blockSignals(True)
        self.text_box.setChecked(on)
        self.text_box.blockSignals(False)
        self.text_box.setVisible(bool(self.ctx.config.get("ocr_enabled", True)))
        self._search_label()
        self.reload(retry=True)

    # --- список ----------------------------------------------------------------------

    def reload(self, retry=False):
        folder = istoriya.shots_folder(self.ctx.config)
        if folder != self.folder:
            self.folder = folder
        self._watch(folder)
        self.entries = istoriya.scan(folder)
        self.index = istoriya.load_text() if istoriya.text_enabled(self.ctx.config) else {}
        self.reading.wake(self.entries, retry)   # новый снимок при открытом окне: его слова тоже ищутся
        self.apply_filter()

    def _watch(self, folder):
        """Следить за папкой снимков, а пока её нет (первый снимок ещё впереди), за ближайшей существующей над ней."""
        place = os.path.abspath(folder)
        while not os.path.isdir(place) and os.path.dirname(place) != place:
            place = os.path.dirname(place)
        old = [p for p in self.watcher.directories() if p != place]
        if old:
            self.watcher.removePaths(old)
        if place not in self.watcher.directories():
            self.watcher.addPath(place)

    def _fields(self, entry):
        when = entry.when
        day = QDate(when.year, when.month, when.day)
        loc = locale()
        return (entry.name, day_title(when.date()), loc.toString(day, QLocale.FormatType.LongFormat),
                loc.toString(day, QLocale.FormatType.ShortFormat), f"{when:%d.%m.%Y %H:%M}", time_text(entry),
                istoriya.text_of(entry, self.index))

    def apply_filter(self, reading=False):
        """reading: прочитаны ещё слова. Список тот же, и он не перестраивается: щелчок в эту минуту не пропадает."""
        query = self.search.text().strip()
        if reading and query == self.finds.query:
            was, shown = [istoriya.mark(e) for e in self.shown], self._find(query)
            if was == [istoriya.mark(e) for e in shown]:
                self.finds.ask(query, self.index)
                self.view.viewport().update()
                self._peek_again()
                self._sync_empty(query)
                self._sync()
                self._look_soon()
                return
        keep = {e.path for e in self.selected()}
        current = self.view.currentIndex().data(ENTRY_ROLE) if self.view.currentIndex().isValid() else None
        scroll = self.view.verticalScrollBar().value()
        self.shown = self._find(query)
        self.finds.ask(query, self.index)
        self._filling = True   # список вернётся на то же место: это не прокрутка
        self.model.fill(self.shown)
        select = self.view.selectionModel()
        chosen, first, last = QItemSelection(), None, None
        for row in sorted(self.model.row_of[p] for p in keep if p in self.model.row_of) + [None]:
            if row is None or last is None or row != last + 1:   # подряд идущие одним куском, и всё за один раз:
                if first is not None:                            # иначе тысяча выбранных это тысяча пересчётов окна
                    chosen.select(self.model.index(first, 0), self.model.index(last, 0))
                first = row
            last = row
        if not chosen.isEmpty():
            select.select(chosen, QItemSelectionModel.SelectionFlag.Select)
        if current is not None and current.path in self.model.row_of:
            select.setCurrentIndex(self.model.index(self.model.row_of[current.path], 0),
                                   QItemSelectionModel.SelectionFlag.NoUpdate)
            self.view.verticalScrollBar().setValue(scroll)
        elif self.shown:
            self._select_first()
        self._filling = False
        self._peek_again()
        self._sync_empty(query)
        self._sync()
        self._look_soon()

    def _find(self, query) -> list:
        return [e for e in self.entries if istoriya.matches(query, *self._fields(e))] if query else self.entries

    def _select_first(self):
        if self.model.rowCount() > 1:
            self._select_row(1)

    def _select_row(self, row):
        self._auto = self.model.rows[row][1].path
        self.view.selectionModel().setCurrentIndex(self.model.index(row, 0),
                                                   QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def _choose_afresh(self):
        """Щелчок с Ctrl. Снимок, выделенный самой программой (первый в списке, только что открытый, соседний с удалённым),
        к выбору человека не прибавляется: иначе «Удалить» убрало бы и его."""
        if [e.path for e in self.selected()] == [self._auto]:
            self.view.clearSelection()
        self._auto = None

    @staticmethod
    def _mouse_busy(timer) -> bool:
        """Кнопку мыши держат: новый список потерял бы щелчок. Обновить его чуть позже."""
        if QGuiApplication.mouseButtons():
            timer.start()
            return True
        return False

    def _sync_empty(self, query):
        self.pages.setCurrentIndex(0 if self.shown else 1)
        if self.shown:
            return
        self._empty_do = None
        if query:
            title, text = tr("istoriya.none_found"), ""
            if self.reading.progress is not None:   # слова прочитаны ещё не везде: «нет» говорить рано
                done, total = (i18n.number(n) for n in self.reading.progress)
                title, text = tr("istoriya.none_yet"), tr("istoriya.none_yet_text", done=done, total=total)
            elif not istoriya.text_enabled(self.ctx.config) and self.text_box.isVisibleTo(self):
                text = tr("istoriya.none_found_text")
            button, self._empty_do = tr("istoriya.clear_search"), self.search.clear
        elif not self.ctx.config.get("auto_save", True):
            title, text = tr("istoriya.off_title"), tr("istoriya.off_text")
            button, self._empty_do = tr("istoriya.off_button"), lambda: self.ctx.open_settings()
        else:
            title, text = tr("istoriya.empty_title"), tr("istoriya.empty_text")
            button = ""
        self.empty_title.setText(title)
        self.empty_text.setText(text)
        self.empty_text.setVisible(bool(text))
        self.empty_button.setText(button)
        self.empty_button.setVisible(bool(button))

    def _empty_action(self):
        if self._empty_do is not None:
            self._empty_do()

    def selected(self) -> list:
        rows = sorted(i.row() for i in self.view.selectedIndexes() if i.data(KIND_ROLE) == "shot")
        return [self.model.rows[r][1] for r in rows]

    def _sync(self):
        """Кнопки и строка внизу по выбору."""
        chosen = len(self.selected())
        for button in (self.open_button, self.pin_button, self.reveal_button):
            button.setEnabled(chosen == 1)
        for button in (self.copy_button, self.delete_button):
            button.setEnabled(chosen > 0)
        if self.reading.progress is not None:
            text = tr("istoriya.reading", **dict(zip(("done", "total"), map(i18n.number, self.reading.progress))))
        elif chosen > 1:
            text = tr("istoriya.chosen", n=chosen, count=i18n.number(chosen))
        elif self.peek.entry is not None:   # строка про снимок под мышью и подсказка, каждая в одну строку
            shot = self.peek.entry
            fm, room, size = self.status.fontMetrics(), self.status.width() - 4, f" · {size_text(shot.size)}"
            name = fm.elidedText(shot.name, Qt.TextElideMode.ElideMiddle, max(0, room - fm.horizontalAdvance(size)))
            tip = tr("istoriya.editable_tip" if shot.editable else "istoriya.tile_tip")
            text = f"{name}{size}\n{fm.elidedText(tip, Qt.TextElideMode.ElideRight, max(0, room))}"
        else:
            n = len(self.shown)
            text = tr("istoriya.count", n=n, count=i18n.number(n), size=size_text(sum(e.size for e in self.shown)))
        self.status.setText(text)

    def _thumb_ready(self, path):
        row = self.model.row_of.get(path)
        if row is not None:
            self.view.update(self.model.index(row, 0))

    # --- действия ----------------------------------------------------------------------

    def _single(self):
        chosen = self.selected()
        return chosen[0] if len(chosen) == 1 else None

    def open_selected(self):
        entry = self._single()
        return None if entry is None else self._open(entry)

    def _open(self, entry):
        self._peek_off()
        editor = self.ctx.open_from_history(entry.path)
        if editor is None:
            self._gone(entry)
        return editor

    def _image(self, entry) -> QImage:
        image = QImage(entry.path)
        if not image.isNull():
            image.setDevicePixelRatio(istoriya.ratio_from_density(image))
        return image

    def _gone(self, _entry):
        from . import ocr
        self.look.close_look()
        ocr.toast(self, tr("istoriya.gone"), mark=False)
        self.reload()

    def copy_selected(self):
        """Один снимок: картинкой, как «Скопировать» в редакторе. Несколько: файлами (вставятся в письмо, в папку)."""
        from . import ocr
        chosen = self.selected()
        if not chosen:
            return
        if len(chosen) == 1:
            image = self._image(chosen[0])
            if image.isNull():
                self._gone(chosen[0])
                return
            self.ctx.copy_image(image)
            ocr.toast(self, tr("istoriya.copied"))
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(e.path) for e in chosen])
        QGuiApplication.clipboard().setMimeData(mime)
        ocr.toast(self, tr("istoriya.copied_files", n=len(chosen), count=i18n.number(len(chosen))))

    def pin_selected(self):
        entry = self._single()
        if entry is None:
            return
        image = self._image(entry)
        if image.isNull():
            self._gone(entry)
            return
        self.ctx.pin_image(image)

    def reveal_selected(self):
        entry = self._single()
        if entry is not None:
            from .sysenv import show_in_folder
            show_in_folder(entry.path)

    def delete_selected(self):
        """В корзину системы: вернуть можно оттуда. Запись правок и слова для поиска убираются сразу."""
        from . import ocr
        chosen = self.selected()
        if not chosen:
            return
        row = self.model.row_of.get(chosen[0].path, 1)
        removed = []
        for entry in chosen:
            if to_trash(entry.path):
                self.ctx.forget_shot_file(entry.path)
                istoriya.drop(entry.path)
                removed.append(entry.path)
        istoriya.forget_text(*removed)
        gone = len(removed)
        self.reload()
        if self.model.rowCount() > 1:   # выбор остаётся рядом с удалённым
            row = min(row, self.model.rowCount() - 1)
            if self.model.rows[row][0] == "head":
                row += 1 if row + 1 < self.model.rowCount() else -1
            self._select_row(row)
        if not self.look.isHidden():   # удалён снимок, на который смотрели: дальше виден соседний
            self.look_on()
        if gone == len(chosen):
            ocr.toast(self, tr("istoriya.deleted", n=gone, count=i18n.number(gone)))
        else:
            ocr.toast(self, tr("istoriya.delete_failed"), 3500, mark=False)

    def _clicked(self, index):
        """Щелчок без Ctrl и Shift (с ними выбирают несколько) открывает снимок."""
        if index.data(KIND_ROLE) == "shot" and not QGuiApplication.keyboardModifiers() & (
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            self._auto = index.data(ENTRY_ROLE).path
            self._picked(index.data(ENTRY_ROLE))

    def _picked(self, entry=None):
        """Открыть щелчком: второй щелчок по привычке в редактор не попадёт."""
        place = QPointF(QCursor.pos())
        editor = self.open_selected() if entry is None else self._open(entry)
        if editor is not None and editor.windowHandle() is not None:
            SecondClick(editor.windowHandle(), place)

    # --- снимок под мышью -----------------------------------------------------------------

    def _hover(self, at):
        """Мышь над списком в месте at (None: ушла)."""
        index = QModelIndex() if at is None else self.view.indexAt(at)
        entry = index.data(ENTRY_ROLE) if index.isValid() else None
        was, self._at = self._under, at
        self._under = None if entry is None else entry.path
        self.view.viewport().setCursor(Qt.CursorShape.ArrowCursor if entry is None else Qt.CursorShape.PointingHandCursor)
        if entry is None:
            self._peek_off()
        elif self._under != was:
            if self.peek.entry is None:
                self._hover_timer.start(HOVER_MS)
            else:   # без паузы: щелчок достанется этому снимку, его и должно быть видно
                self._peek_on()

    def _peek_on(self):
        """Увеличить снимок, над которым мышь."""
        if self._at is None or QGuiApplication.mouseButtons() or not self.look.isHidden():
            return
        index = self.view.indexAt(self._at)
        entry = index.data(ENTRY_ROLE) if index.isValid() else None
        if entry is None:
            self._peek_off()
            return
        self._under = entry.path
        self.peek.open(entry, self.finds.of(entry), self.view.visualRect(index),
                       self.view.selectionModel().isSelected(index))
        self._sync()

    def _peek_off(self):
        self._hover_timer.stop()
        self._under = None   # мышь шевельнётся на том же снимке: он увеличится снова
        if self.peek.entry is not None:
            self.peek.off()
            self._sync()

    def _peek_again(self):
        """Список изменился: увеличенный снимок остаётся, только если он всё ещё под мышью."""
        if self.peek.entry is None:
            return
        index = self.view.indexAt(self._at)
        entry = index.data(ENTRY_ROLE) if index.isValid() else None
        if entry is not None and istoriya.mark(entry) == istoriya.mark(self.peek.entry):
            self._peek_on()
        else:
            self._peek_off()

    def _scrolled(self, _value):
        self.thumbs.forget_queue()
        if self._filling:
            return
        self._peek_off()
        if self._at is not None:   # остановятся: увеличить то, что окажется под мышью
            self._hover_timer.start(HOVER_MS)

    # --- снимок крупно -------------------------------------------------------------------

    def look_on(self):
        """Показать выбранный снимок крупно; он уже показан, обновить (слова на нём могли прочитаться только что)."""
        entry = self._single()
        if entry is None:
            self.look.close_look()
            return
        self._peek_off()
        row = self.model.row_of[entry.path]
        self.look.open(entry, self.finds.of(entry), moment_text(entry), row == 1, row == len(self.model.rows) - 1)

    def _look_soon(self):
        if not self.look.isHidden():
            self._look_timer.start()

    def _look_follow(self):
        if self.look.isHidden():
            return
        if self.look.entry.path not in self.model.row_of:   # удалён в проводнике или больше не подходит под поиск
            self.look.close_look()
        else:
            self.look_on()

    def _look_step(self, way):
        entry = self._single()
        if entry is None:
            return
        row = self.model.row_of[entry.path] + way
        while 0 < row < len(self.model.rows) and self.model.rows[row][0] == "head":
            row += way
        if 0 < row < len(self.model.rows):
            self.view.selectionModel().setCurrentIndex(self.model.index(row, 0),
                                                       QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def _menu(self, pos):
        index = self.view.indexAt(pos)
        if index.isValid() and index.data(KIND_ROLE) == "shot":
            self._menu_at(self.view.viewport().mapToGlobal(pos))

    def _menu_at(self, place):
        from .menus import style_menu
        single = self._single() is not None
        if self.menu is not None:
            self.menu.deleteLater()
        menu = QMenu(self)
        style_menu(menu, self.ctx.config)
        look = ((tr("istoriya.look"), tr("keys.space"), self.look_on) if self.look.isHidden() else
                (tr("istoriya.look_back"), "Esc", self.look.close_look))
        for text, key, slot, on in ((tr("istoriya.open"), "Enter", self.open_selected, single),
                                    (*look, single),
                                    (tr("istoriya.copy"), "Ctrl+C", self.copy_selected, True),
                                    (tr("istoriya.pin"), "", self.pin_selected, single),
                                    (tr("istoriya.reveal"), "", self.reveal_selected, single),
                                    (None, "", None, True),
                                    (tr("istoriya.delete"), "Del", self.delete_selected, True)):
            if text is None:
                menu.addSeparator()
                continue
            action = menu.addAction(text + (("\t" + i18n.keys(key)) if key else ""))
            action.setEnabled(on)
            action.triggered.connect(lambda _c=False, s=slot: s())
        self.menu = menu
        menu.popup(place)

    # --- клавиатура ---------------------------------------------------------------------

    def _focus_search(self):
        self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search.selectAll()

    def _typed(self, text):
        self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search.setText(self.search.text() + text)

    def _escape(self):
        if not self.look.isHidden():
            self.look.close_look()
        elif self.search.text():
            self.search.clear()
            self.view.setFocus()
        else:
            self.close()

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj is self.search:
            if kind == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._search_timer.stop()
                self.apply_filter()
                if self.shown:
                    self._select_first() if not self.selected() else None
                    self.view.setFocus(Qt.FocusReason.OtherFocusReason)
                return True
        elif kind == QEvent.Type.KeyPress and obj is self.view:
            self._hover(None)   # выбирают клавишами: увеличенный снимок закрывал бы соседние, пока мышь не шевельнётся
            if event.key() == Qt.Key.Key_Space and not event.modifiers():
                self.look_on() if self.look.isHidden() else self.look.close_look()
                return True
            if not self.look.isHidden() and self.look.key(event):
                return True
        elif kind == QEvent.Type.Resize and obj is self.look.parentWidget():
            self.look.setGeometry(obj.rect())
        elif obj is self.view.viewport():
            if kind == QEvent.Type.MouseMove and not event.buttons():
                self._hover(event.position().toPoint())
            elif kind == QEvent.Type.Leave:
                self._hover(None)
            elif kind == QEvent.Type.MouseButtonPress:
                self._peek_off()
                self._skip_release = False
                if event.button() == Qt.MouseButton.LeftButton and event.modifiers() == Qt.KeyboardModifier.ControlModifier:
                    self._choose_afresh()
            elif kind == QEvent.Type.MouseButtonDblClick:   # всё сделал первый щелчок: открыл, выбрал или закрыл просмотр
                self._skip_release = True
                return True
            elif kind == QEvent.Type.MouseButtonRelease and self._skip_release:
                self._skip_release = False
                return True
        return super().eventFilter(obj, event)

    def toast_anchor(self):
        return self.view.geometry().translated(self.view.parentWidget().pos())

    # --- поиск по тексту ------------------------------------------------------------------

    def _text_toggled(self, on):
        if on:
            from . import ocr
            help_ = ocr.engine_help(self.ctx.config.get("ocr_langs"))
            if help_ is not None and not ocr.engine_name():
                from .dialogs import MessageCard
                self.text_box.blockSignals(True)
                self.text_box.setChecked(False)
                self.text_box.blockSignals(False)
                MessageCard(self, tr("istoriya.no_ocr_title"), tr("istoriya.no_ocr_text"), "info").exec()
                return
        self.ctx.config["history_text"] = bool(on)
        self.ctx.save_config()
        self._search_label()
        if on:
            self.reading.wake(self.entries, retry=True)
        else:
            self.reading.stop()
            istoriya.drop_text()
            self.index = {}
            self.apply_filter()

    def _text_moved(self):
        """Чтение продвинулось: найденное появляется само, но список не чаще раза в секунду."""
        if self.search.text().strip() and time.monotonic() - self._text_seen >= 1.0:
            self._text_fresh()
        self._sync()

    def _text_stopped(self, reason):
        self._text_fresh()
        self._sync()
        if reason:
            from . import ocr
            ocr.toast(self, reason, 4000, mark=False)

    def _text_fresh(self):
        if self._mouse_busy(self._fresh_timer):
            return
        self._fresh_timer.stop()
        self._text_seen = time.monotonic()
        self.index = istoriya.load_text() if istoriya.text_enabled(self.ctx.config) else {}
        if self.search.text().strip():
            self.apply_filter(reading=True)

    def closeEvent(self, event):
        if self.thumbs.closed:   # закрывают второй раз: всё уже убрано
            super().closeEvent(event)
            return
        if not self.isMaximized():
            self.ctx.config["history_size"] = [self.width(), self.height()]
            self.ctx.save_config()
        self._fresh_timer.stop()
        self.reading.moved.disconnect(self._text_moved)   # чтение идёт и без окна
        self.reading.stopped.disconnect(self._text_stopped)
        self.thumbs.close()
        self._peek_off()
        self.look.close_look()
        self.closed.emit()
        super().closeEvent(event)


def to_trash(path) -> bool:
    if not os.path.exists(path):
        return True
    for left in range(hidpi.REPLACE_TRIES - 1, -1, -1):   # Windows: файл могут читать в эту минуту
        result = QFile.moveToTrash(path)
        if result[0] if isinstance(result, tuple) else result:
            return True
        if left:
            time.sleep(hidpi.REPLACE_PAUSE)
    return False
