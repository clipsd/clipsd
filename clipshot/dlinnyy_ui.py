# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later. Распространяется по лицензии GNU GPL v3 или более поздней,
# без каких-либо гарантий; полный текст: файл LICENSE или <https://www.gnu.org/licenses/gpl-3.0.html>.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""«Длинный снимок» (1.37): человек прокручивает страницу, программа снимает выделенную область и склеивает кадры.

LongShot ведёт один такой снимок: рамка вокруг области (мышь проходит сквозь неё), рядом панель с уменьшенным видом,
высотой и кнопками «Отмена» и «Готово». Прокрутка идёт в чужом окне, поэтому панель не забирает ввод: колесо, пробел и
Page Down работают в странице как обычно. С клавиатуры снимок завершает то же сочетание, что начинает новый (Alt+W).

Рамка и панель стоят снаружи области, иначе попали бы в кадр. Места снаружи нет (выделен весь экран): область снизу
укорачивается под панель. Потери нет, эти строки поднимутся при прокрутке."""

import time

from PyQt6 import sip
from PyQt6.QtCore import QObject, QPoint, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QRegion
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from . import dialogs, dlinnyy, i18n
from .i18n import tr

FRAME_COLOR = QColor("#00aeff")
FRAME_GAP, FRAME_WIDTH = 2, 4      # рамка снаружи области: просвет и толщина
PANEL_GAP = 12                     # от рамки до панели
SHADOW = 10                        # поле под тень вокруг карточки панели
MIN_SIDE = 80                      # меньше этого область не прокрутить
MIN_HEIGHT = 160                   # и столько должно остаться, если область укорачивается под панель
STEP_MS = 90                       # от запроса кадра до следующего запроса: чаще склейке не нужно
REST_MS = 10                       # но столько программе и системе остаётся всегда, даже если кадр шёл долго
IDLE_MS = 350                      # и пауза, когда давно не прокручивают
IDLE_AFTER = 60                    # столько одинаковых кадров подряд: человек остановился
FORGOTTEN_S = 600                  # десять минут ничего нового: про съёмку забыли, снятое открывается в редакторе
FAILS_MAX = 12                     # столько неудач подряд: снимать не получается
THUMB = QSize(104, 104)


def supported() -> bool:
    """Умеет ли этот рабочий стол снимать область раз за разом. Старое дополнение GNOME не помеха: его предложат
    обновить (app.start_long_shot)."""
    from . import grab
    check = getattr(grab, "area_unavailable", None)
    if QGuiApplication.platformName().startswith("wayland"):   # человек сам включил окна Wayland (QT_QPA_PLATFORM):
        return False                                           # рамку и панель не поставить снаружи области
    return check is not None and not check()


def _flags():
    """Окно без рамки поверх всех, которое не забирает ввод и стоит точно там, где поставили. ToolTip: на Linux такое
    окно не проходит через оконный менеджер (он сдвинул бы рамку внутрь рабочей области)."""
    return Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint


class Frame(QWidget):
    """Рамка вокруг области. Мышь и колесо проходят сквозь неё. Внутри окна вырез (setMask): без композитора прозрачное
    окно на X11 чёрное, и чёрным вышел бы весь снимок."""

    gone = pyqtSignal()      # окно закрыл не LongShot, а выход из программы

    def __init__(self, rect: QRect):
        super().__init__(None, _flags() | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setObjectName("longFrame")
        self.lost = False
        m = FRAME_GAP + FRAME_WIDTH
        self.setGeometry(rect.adjusted(-m, -m, m, m))
        w = FRAME_WIDTH
        self.setMask(QRegion(self.rect()).subtracted(QRegion(self.rect().adjusted(w, w, -w, -w))))

    def closeEvent(self, event):
        super().closeEvent(event)
        self.gone.emit()

    def set_lost(self, lost: bool) -> None:
        if lost != self.lost:
            self.lost = lost
            self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        color = QColor("#f59e0b") if self.lost else FRAME_COLOR
        w = FRAME_WIDTH / 2
        p.setPen(QPen(color, FRAME_WIDTH, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin))
        p.drawRect(QRectF(self.rect()).adjusted(w, w, -w, -w))
        p.end()


class Thumb(QWidget):
    """Уменьшенный вид: растущий край снимка, чтобы было видно, что уже снято."""

    def __init__(self, dark: bool):
        super().__init__()
        self.image = QImage()
        self.edge = QColor(dialogs.PALETTES[dark]["edge"])
        self.ground = QColor(dialogs.PALETTES[dark]["note_bg"])
        self.setFixedSize(THUMB)

    def set_image(self, image: QImage) -> None:
        self.image = image
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        p.fillPath(path, self.ground)
        if not self.image.isNull():
            p.save()
            p.setClipPath(path)
            size = QSize(self.image.width(), self.image.height()) / (self.devicePixelRatioF() or 1.0)
            p.drawImage(QRect((self.width() - size.width()) // 2, (self.height() - size.height()) // 2, size.width(),
                              size.height()), self.image)
            p.restore()
        p.setPen(QPen(self.edge, 1))
        p.drawPath(path)
        p.end()


class Panel(QWidget):
    """Карточка рядом с областью: вид, что делать, сколько снято, «Отмена» и зелёная «Готово»."""

    finish = pyqtSignal()
    cancel = pyqtSignal()
    gone = pyqtSignal()      # окно закрыл не LongShot, а выход из программы

    def __init__(self, dark: bool, hotkey: str = ""):
        super().__init__(None, _flags())
        self.dark = bool(dark)
        self.setObjectName("longPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(tr("dlinnyy.title"))
        colors = dialogs.PALETTES[self.dark]
        self.setStyleSheet(dialogs.style(self.dark) + f"""
QLabel#longTitle {{ font-size: 16px; font-weight: bold; }}
QLabel#longText {{ color: {colors['muted']}; font-size: 13px; }}
QLabel#longText[lost="true"] {{ color: {colors['warn_text']}; background: {colors['warn_bg']};
    border: 1px solid {colors['warn_edge']}; border-radius: 6px; }}
""")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(SHADOW, SHADOW, SHADOW, SHADOW)
        self.card = QFrame()
        self.card.setObjectName("clipCard")
        outer.addWidget(self.card)
        row = QHBoxLayout(self.card)
        row.setContentsMargins(12, 12, 14, 12)
        row.setSpacing(14)
        self.thumb = Thumb(self.dark)
        self.thumb.setAccessibleName(tr("dlinnyy.thumb_name"))
        row.addWidget(self.thumb, 0, Qt.AlignmentFlag.AlignVCenter)
        column = QVBoxLayout()
        column.setSpacing(4)
        row.addLayout(column, 1)
        self.title = QLabel(tr("dlinnyy.title"))
        self.title.setObjectName("longTitle")
        self.text = QLabel()
        self.text.setObjectName("longText")
        self.text.setWordWrap(True)
        self.text.setMinimumWidth(300)
        self.text.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        column.addWidget(self.title)
        column.addWidget(self.text)
        column.addStretch(1)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.size_label = QLabel()
        self.size_label.setObjectName("clipHint")
        buttons.addWidget(self.size_label)
        buttons.addStretch(1)
        self.cancel_button = QPushButton(tr("dlinnyy.cancel"))
        self.cancel_button.setObjectName("clipSecondary")
        self.done_button = QPushButton(tr("dlinnyy.done"))
        self.done_button.setObjectName("clipPrimary")
        for b, signal in ((self.cancel_button, self.cancel), (self.done_button, self.finish)):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)    # ввод остаётся у страницы, которую прокручивают
            b.clicked.connect(signal)
            buttons.addWidget(b)
        if hotkey:
            self.done_button.setToolTip(f"{tr('dlinnyy.done')} ({i18n.keys(hotkey)})")
        column.addLayout(buttons)
        self._state = None
        self.set_state("start", 0)
        # самый длинный из текстов заранее: панель не меняет размер, пока снимают
        texts = [tr("dlinnyy.hint", keys=i18n.keys(hotkey)) if hotkey else tr("dlinnyy.hint_nokeys"),
                 tr("dlinnyy.lost"), tr("dlinnyy.limit"), tr("dlinnyy.start_missed")]
        self._hint = texts[0]
        for label in (self.text, self.size_label):
            label.ensurePolished()     # размер шрифта из таблицы стилей, иначе ширина считается по чужому
        fm = self.text.fontMetrics()
        width = max(300, min(420, max(fm.horizontalAdvance(t) for t in texts) // 2 + 40))
        self.text.setFixedWidth(width)
        self.text.setMinimumHeight(max(fm.boundingRect(QRect(0, 0, width - 18, 1000), int(Qt.TextFlag.TextWordWrap), t)
                                       .height() for t in texts) + 10)
        self.set_state("start", 0)
        self.size_label.setMinimumWidth(self.size_label.fontMetrics().horizontalAdvance(
            tr("dlinnyy.height", height=i18n.number(dlinnyy.MAX_HEIGHT))) + 2)   # и число растёт без сдвига кнопок
        self.adjustSize()

    def closeEvent(self, event):
        super().closeEvent(event)
        self.gone.emit()

    def set_state(self, state: str, height: int) -> None:
        """state: start, moved, start_missed, lost, limit. height: высота снимка в точках."""
        self.size_label.setText(tr("dlinnyy.height", height=i18n.number(height)) if height else "")
        if state == self._state:
            return
        self._state = state
        lost = state in ("lost", "limit", "start_missed")
        self.text.setText(tr(f"dlinnyy.{state}") if lost else getattr(self, "_hint", ""))
        self.text.setProperty("lost", "true" if lost else "false")
        self.text.setContentsMargins(*((8, 4, 8, 4) if lost else (0, 0, 0, 0)))   # поля плашки
        self.text.style().unpolish(self.text)
        self.text.style().polish(self.text)
        self.text.setAccessibleDescription(self.text.text())

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        card = QRectF(self.card.geometry())
        for i in range(SHADOW, 0, -2):       # мягкая тень вниз
            p.setBrush(QColor(0, 0, 0, 7))
            p.drawRoundedRect(card.adjusted(-i, -i + 3, i, i), 14 + i, 14 + i)
        p.end()


def place(area: QRect, panel: QSize, avail: QRect) -> tuple:
    """(область, где стоит панель). Панель снаружи рамки: под ней, над ней, справа, слева. Места нет: область снизу
    укорачивается. Не помогает и это (экран очень низкий): None вместо места."""
    m = FRAME_GAP + FRAME_WIDTH + PANEL_GAP - SHADOW     # поле под тень уже есть внутри панели
    w, h = panel.width(), panel.height()

    def clamp(x, y):
        return QPoint(max(avail.left(), min(x, avail.right() - w + 1)), max(avail.top(), min(y, avail.bottom() - h + 1)))
    cx, cy = area.center().x() - w // 2, area.center().y() - h // 2
    if area.bottom() + 1 + m + h <= avail.bottom() + 1:
        return area, clamp(cx, area.bottom() + 1 + m)
    if area.top() - m - h >= avail.top():
        return area, clamp(cx, area.top() - m - h)
    if area.right() + 1 + m + w <= avail.right() + 1:
        return area, clamp(area.right() + 1 + m, cy)
    if area.left() - m - w >= avail.left():
        return area, clamp(area.left() - m - w, cy)
    cut = QRect(area)
    cut.setBottom(avail.bottom() - h - m)
    if cut.height() < MIN_HEIGHT:
        return area, None
    return cut, clamp(cx, cut.bottom() + 1 + m)


class LongShot(QObject):
    """Один длинный снимок. done(картинка, область) или stopped(причина): "" отменил человек, иначе AREA_... из grab.py
    "small" (область слишком мала) или "memory" (снимок не поместился в память). Ровно один сигнал, после него объект удаляется сам."""

    done = pyqtSignal(QImage, QRect)
    stopped = pyqtSignal(str)

    def __init__(self, area: QRect, dark: bool, hotkey: str = "", grabber=None, parent=None):
        super().__init__(parent)
        self.area = QRect(area)
        self.dark, self.hotkey = dark, hotkey
        self._make = grabber
        self.grabber = self.frame = self.panel = None
        self.stitcher = dlinnyy.Stitcher()
        self.fails = self.idle = 0
        self.asked = 0.0            # когда попросили текущий кадр
        self.grew = time.monotonic()   # когда снимок вырос в последний раз
        self.closed = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._ask)

    def start(self) -> None:
        if self.closed:      # отменили раньше, чем начали
            return
        screen = QGuiApplication.screenAt(self.area.center()) or QGuiApplication.primaryScreen()
        self.area = self.area.intersected(screen.geometry())
        if min(self.area.width(), self.area.height()) < MIN_SIDE:
            QTimer.singleShot(0, lambda: self._stop("small"))
            return
        self.panel = Panel(self.dark, self.hotkey)
        self.area, at = place(self.area, self.panel.sizeHint(), screen.availableGeometry())
        if at is None:
            QTimer.singleShot(0, lambda: self._stop("small"))
            return
        self.panel.finish.connect(self.finish)
        self.panel.cancel.connect(self.cancel)
        self.panel.gone.connect(self._window_gone)
        self.panel.move(at)
        make = self._make
        if make is None:
            from .grab import AreaGrabber as make
        self.grabber = make(self.area, self)
        self.grabber.prepared.connect(self._prepared)
        self.grabber.ready.connect(self._shot)
        self.grabber.failed.connect(self._failed)
        self.grabber.prepare()

    def _prepared(self, reason: str) -> None:
        if self.closed:
            return
        if reason:
            self._stop(reason)
            return
        self.frame = Frame(self.area)
        self.frame.gone.connect(self._window_gone)
        self.frame.show()
        self.panel.show()
        self._ask()

    def _ask(self) -> None:
        if self.closed:
            return
        self.asked = time.monotonic()
        if not self.grabber.grab():
            self._timer.start(STEP_MS)

    def _shot(self, image: QImage) -> None:
        if self.closed:
            return
        self.fails = 0
        try:
            state = self.stitcher.add(image)
        except Exception as exc:   # noqa: BLE001 - съёмка не должна встать молча: снятое открывается в редакторе
            print(f"Длинный снимок: кадр не склеен ({type(exc).__name__}: {exc})", flush=True)
            self.finish()
            return
        self.idle = self.idle + 1 if state == dlinnyy.SAME else 0
        if state in (dlinnyy.FIRST, dlinnyy.MOVED):
            self.grew = self.asked
        elif self.asked - self.grew > FORGOTTEN_S:
            self.finish()
            return
        if state in (dlinnyy.FIRST, dlinnyy.MOVED, dlinnyy.LIMIT) or self.panel._state == "start":
            ratio = self.panel.devicePixelRatioF()
            self.panel.thumb.set_image(self.stitcher.preview(round(THUMB.width() * ratio), round(THUMB.height() * ratio),
                                                             grown=True))
        shown = {dlinnyy.LOST: "lost", dlinnyy.LIMIT: "limit"}.get(
            state, "start_missed" if self.stitcher.start_missed else "moved")
        self.panel.set_state(shown, self.stitcher.height)
        self.frame.set_lost(shown == "lost")
        if state == dlinnyy.LIMIT:      # выросло до предела: снимать дальше незачем, ждём «Готово»
            self._timer.start(round(FORGOTTEN_S * 1000))   # не дождались: следующий кадр увидит, что про съёмку забыли
        else:
            spent = round((time.monotonic() - self.asked) * 1000)
            self._timer.start(IDLE_MS if self.idle > IDLE_AFTER else max(REST_MS, STEP_MS - spent))

    def _failed(self, reason: str) -> None:
        if self.closed:
            return
        self.fails += 1
        if self.fails >= FAILS_MAX:
            if self.stitcher.frames:    # уже снятое не пропадает
                self.finish()
            else:
                self._stop(reason)
            return
        self._timer.start(STEP_MS * 2)

    def finish(self) -> None:
        """«Готово»: снимок собирается и уходит в программу."""
        if self.closed:
            return
        image = self.stitcher.result()
        if image.isNull():      # ещё нет ни одного кадра или снимок не поместился в память
            self._stop("" if self.stitcher.size.isEmpty() else "memory")
            return
        self._close()
        self.done.emit(image, self.area)
        self.deleteLater()

    def cancel(self) -> None:
        self._stop("")

    def drop(self) -> None:
        """Программа выходит: окна убираются сразу, сигналов нет."""
        if not self.closed:
            self._close()
            self.deleteLater()

    def _window_gone(self) -> None:
        """Рамку или панель закрыл выход из программы («Выход» в меню значка закрывает все окна). Съёмка отменяется, а
        редактор, спрятанный на время съёмки, возвращается: Qt спросит и его о несохранённом."""
        self._stop("")

    def _stop(self, reason: str) -> None:
        if self.closed:
            return
        self._close()
        self.stopped.emit(reason)
        self.deleteLater()

    def _close(self) -> None:
        self.closed = True
        self._timer.stop()
        if self.grabber is not None:
            self.grabber.stop()
        for window in (self.frame, self.panel):
            if window is not None and not sip.isdeleted(window):
                window.close()
        self.frame = self.panel = None
