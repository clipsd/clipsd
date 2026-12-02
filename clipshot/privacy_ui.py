# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later. Распространяется по лицензии GNU GPL v3 или более поздней,
# без каких-либо гарантий; полный текст: файл LICENSE или <https://www.gnu.org/licenses/gpl-3.0.html>.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""«Скрыть личные данные» (1.36): закрытие найденного размытием и панель «Найдено: N».

Сеанс (PrivacySession) держит найденное и размытия на холсте: одно действие «Отменить» убирает всё. У каждого
значения свой режим (закрыто целиком, последние 4, начало и конец, только домен и т. д., открыто целиком);
«Открыть кусок» и «Скрыть кусок» режут и добавляют размытие по прямоугольнику, нарисованному мышью. Панель
(PrivacyPanel) показывает значения только замаскированными. Ничего не отправляется и не пишется в журналы.
"""
from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea, QSizePolicy,
                             QToolButton, QVBoxLayout, QWidget)

from . import privacy
from .i18n import tr
from .shapes import BLUR, Shape

PANEL_W = 408   # 30.11.2026: названия строк документа («Номер на документе», «Машиночитаемая строка») обрезались
ROW_BUTTON_W = 168   # 1.36.4: быстрая кнопка со значком и стрелка меню рядом
TOGGLE_W = 20      # стрелка раскрытия группы мест документа
MORE_W = 22        # 1.36.4: маленькая стрелка меню режимов рядом с быстрой кнопкой «скрыто/открыто»
QUICK_W = ROW_BUTTON_W - MORE_W - 2   # быстрая кнопка: одно нажатие скрывает или открывает
ICON = 14          # значок глаза на быстрой кнопке
LIST_MIN_H = 96    # список панели не ниже этого: две-три строки видны всегда
QUICK_TEXT_W = QUICK_W - ICON - 22   # место надписи на быстрой кнопке (поля, значок, промежуток)
ICON_COLOR = {"c": "#5f6875"}   # цвет линий значка, задаётся палитрой панели (restyle)


def eye_icon(open_: bool, color: str = None, size: int = ICON) -> QIcon:
    """Значок глаза, нарисованный кодом (тройной запас пикселей): открытый глаз «открыто», перечёркнутый «скрыто»."""
    scale = 3
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(scale, scale)
    pen = QPen(QColor(color or ICON_COLOR["c"]), 1.4)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    s, c = float(size), size / 2.0
    eye = QPainterPath()
    eye.moveTo(1.0, c)
    eye.quadTo(c, c - s * 0.42, s - 1.0, c)
    eye.quadTo(c, c + s * 0.42, 1.0, c)
    p.drawPath(eye)
    p.drawEllipse(QPointF(c, c), s * 0.16, s * 0.16)
    if not open_:
        p.drawLine(QPointF(2.0, s - 2.0), QPointF(s - 2.0, 2.0))
    p.end()
    pm.setDevicePixelRatio(scale)
    return QIcon(pm)


def quick_target(modes: list, customs: list) -> str:
    """Что сделает одно нажатие быстрой кнопки: всё открыто -> скрыть («full»), иначе (скрыто целиком, частично,
    по-разному у группы) -> «open». Скрытое по-разному у группы открывается целиком: одно нажатие = одно действие."""
    return "full" if all(m == "open" and not c for m, c in zip(modes, customs)) else "open"


def _mode_buttons(row, cfg, fill_menu, quick):
    """Быстрая кнопка (значок глаза и состояние, одно нажатие: скрыть/открыть) и маленькая стрелка меню режимов."""
    button = QToolButton()
    button.setObjectName("privacyMode")
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    button.setIconSize(QSize(ICON, ICON))
    button.setFixedWidth(QUICK_W)
    button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    button.clicked.connect(quick)
    more = QToolButton()
    more.setObjectName("privacyMore")
    more.setText("▾")
    more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    more.setFixedWidth(MORE_W)
    more.setToolTip(tr("privacy.more_tip"))
    more.setAccessibleName(tr("privacy.more_tip"))
    more.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    keep = more.sizePolicy()
    keep.setRetainSizeWhenHidden(True)   # у строк без частичных режимов стрелки нет, кнопки стоят ровно
    more.setSizePolicy(keep)
    menu = QMenu(more)
    if cfg is not None:
        from .menus import style_menu
        style_menu(menu, cfg)   # меню в оформлении программы (светлом или тёмном)
    menu.aboutToShow.connect(fill_menu)
    more.setMenu(menu)
    box = QHBoxLayout()
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(2)
    box.addWidget(button)
    box.addWidget(more)
    row.addLayout(box)
    return button, more, menu


def _show_state(button, short: str, hidden: bool, tip_key: str):
    button.setIcon(eye_icon(not hidden))
    button.setText(button.fontMetrics().elidedText(short, Qt.TextElideMode.ElideRight, QUICK_TEXT_W))
    button.setToolTip(tr(tip_key))
GROUP_INDENT = 6 + TOGGLE_W - 4   # название строки документа вровень с названием группы
KIND_KEYS = {privacy.CARD: "privacy.kind_card", privacy.HOLDER: "privacy.kind_holder", privacy.IBAN: "privacy.kind_iban", privacy.PHONE: "privacy.kind_phone",
             privacy.EMAIL: "privacy.kind_email", privacy.LINK: "privacy.kind_link",
             privacy.DOC: "privacy.kind_doc"}   # 1.36.4: данные документа (водительское, паспорт, ID-карта)


MODE_KEYS = {"full": "privacy.mode_full", "last4": "privacy.mode_last4", "first_last": "privacy.mode_first_last",
             "open": "privacy.mode_open", "domain": "privacy.mode_domain", "name": "privacy.mode_name",
             "country_last4": "privacy.mode_country_last4", "host": "privacy.mode_host"}
SHORT_KEYS = {"full": "privacy.short_full", "last4": "privacy.short_last4", "first_last": "privacy.short_first_last",
              "open": "privacy.short_open", "domain": "privacy.short_domain", "name": "privacy.short_name",
              "country_last4": "privacy.short_country_last4", "host": "privacy.short_host", "custom": "privacy.short_custom",
              "mixed": "privacy.short_mixed"}   # mixed: у группы мест документа часть скрыта, часть открыта
TOOL_KEYS = {"open": ("privacy.tool_open", "privacy.tool_open_tip"), "hide": ("privacy.tool_hide", "privacy.tool_hide_tip")}   # ключи каталога, tr() при показе

# 1.36.4 (шаг 4 плана): названия строк документа словами человека, а не служебные метки («PASSPORT ***», «4b. ***»).
# Вид поля: Finding.field (по подписи поля, номер доступа к чипу, дата паспорта), иначе по метке (номер поля
# европейского удостоверения, метки правил устройства документа)
TAG_FIELDS = {"1.": "surname", "2.": "given", "1./2.": "name", "name": "name", "3.": "birth", "4a.": "date_issue",
              "4b.": "date_expiry", "4.": "date", "4c.": "issuer", "4d.": "number_personal", "5.": "number",
              "8.": "address", "DATE": "date", "№": "number_any", "PASSPORT": "passport"}
DOC_FIELD_KEYS = {"name": "privacy.doc_name", "surname": "privacy.doc_surname", "given": "privacy.doc_given",
                  "birth": "privacy.doc_birth", "date_birth": "privacy.doc_date_birth",
                  "date_issue": "privacy.doc_date_issue", "date_expiry": "privacy.doc_date_expiry",
                  "date": "privacy.doc_date", "issuer": "privacy.doc_issuer", "number": "privacy.doc_number",
                  "number_personal": "privacy.doc_number_personal", "number_any": "privacy.doc_number_any",
                  "can": "privacy.doc_can", "place": "privacy.doc_place_birth", "place_birth": "privacy.doc_place_birth",
                  "address": "privacy.doc_address", "passport": "privacy.doc_passport",
                  # шаг 3: номера и реквизиты, найденные по контрольным суммам и подписям полей (privacy.RULE_FIELDS)
                  "company_id": "privacy.doc_company_id", "company_name": "privacy.doc_company_name", "amount": "privacy.doc_amount", "account": "privacy.doc_account",
                  "bank_code": "privacy.doc_bank_code", "dept_code": "privacy.doc_dept_code"}


def doc_title_key(f) -> str:
    """Ключ каталога названия строки находки документа («Дата рождения», «Номер доступа к чипу», «Подпись»)."""
    label = getattr(f, "label", "")
    if label:
        return label
    what = getattr(f, "field", "") or TAG_FIELDS.get(getattr(f, "tag", ""), "")
    return DOC_FIELD_KEYS.get(what, "privacy.kind_doc")


def level_of(f) -> str:
    """Уровень находки (privacy.level): «Скрыто», «Скрыто, проверьте», «Предположение, не скрыто»."""
    return privacy.level(f)


def mode_title(kind: str, mode: str) -> str:
    """Название режима в меню строки («Показать последние 4»)."""
    if mode == "first_last" and kind == privacy.PHONE:
        return tr("privacy.mode_first_last_phone")
    return tr(MODE_KEYS[mode])


def mode_short(kind: str, mode: str) -> str:
    """Короткое название режима для кнопки в строке."""
    return tr(SHORT_KEYS[mode])


class PrivacySession:
    """Найденное на одном снимке и его размытия на холсте. Слова и рамки в точках холста (canvas.words)."""

    def __init__(self, canvas, words, findings, source=None):
        self.canvas = canvas
        self.words = list(words)
        # 1.36.3: картинка, по которой меряются границы символов: снимок вместе со вставленными картинками (слова фото,
        # вставленного поверх снимка, мерились бы по снимку под ним); None: сам снимок
        self.source = source
        self.findings = list(findings)
        # «Похоже на IBAN» без подписи счёта рядом: не закрыто само; рядом с подписью (IBAN, Сметка, Account): закрыто (В3)
        self.modes = ["full" if getattr(f, "hide_by_default", not getattr(f, "maybe", False)) else "open" for f in self.findings]
        self.custom = [False] * len(self.findings)   # размытие этого значения правили мышью («Открыть кусок»)
        self.shapes = {}    # номер находки -> её размытия на холсте
        self.extra = []     # размытия, добавленные «Скрыть кусок»
        self._boxes = {}
        self.on_change = None   # вызывается после каждого изменения закрытого (редактор обновляет автосохранение)

    def _changed(self):
        if self.on_change is not None:
            self.on_change()

    # --- рамки -------------------------------------------------------------------------------------

    def _bounds(self) -> QRectF:
        ratio = self.canvas.base.devicePixelRatio() or 1.0
        return QRectF(0, 0, self.canvas.base.width() / ratio, self.canvas.base.height() / ratio)

    def boxes(self, wi: int):
        """Границы символов слова, измеренные по картинке (или None: тогда доли ширины с запасом)."""
        if wi not in self._boxes:
            w = self.words[wi]
            try:
                self._boxes[wi] = privacy.char_boxes(self.source if self.source is not None else self.canvas.base,
                                                     w.rect, w.text)
            except Exception:   # noqa: BLE001 — измерение только уточняет границы, без него работают доли ширины
                self._boxes[wi] = None
        return self._boxes[wi]

    def rects_for(self, i: int, mode: str = None) -> list:
        bounds = self._bounds()
        mode = mode or self.modes[i]
        return [r.intersected(bounds) for r in self.findings[i].rects(self.words, mode, self.boxes)
                if r.intersected(bounds).width() >= 2]

    def _make(self, rect: QRectF, like: Shape = None) -> Shape:
        color = like.color if like is not None else self.canvas.color
        size = like.size if like is not None else self.canvas.pen_size
        shape = Shape(BLUR, color, size, rect.topLeft())
        shape.points = [QPointF(rect.topLeft()), QPointF(rect.bottomRight())]
        shape.solid = True   # сплошная заливка: пикселизацию подбором можно прочитать
        return shape

    # --- действия ----------------------------------------------------------------------------------

    def apply(self):
        """Закрыть всё найденное одним шагом «Отменить»."""
        self.canvas.commit_text()
        self.canvas.push_undo()
        for i in range(len(self.findings)):
            self._show(i)
        self.canvas.select(None)
        self.canvas.update()
        self._changed()

    def _show(self, i: int):
        self._hide(i)
        shapes = [self._make(r) for r in self.rects_for(i)]
        self.canvas.shapes.extend(shapes)
        self.shapes[i] = shapes
        self.custom[i] = False

    def _hide(self, i: int):
        for s in self.shapes.pop(i, []):
            if s in self.canvas.shapes:
                self.canvas.shapes.remove(s)

    def alive(self) -> bool:
        """Размытия сеанса ещё на холсте (отмена и повтор пересоздают объекты: сеанс тогда закончен)."""
        mine = [s for v in self.shapes.values() for s in v] + self.extra
        return bool(mine) and any(s in self.canvas.shapes for s in mine)

    def set_mode(self, i: int, mode: str):
        if mode not in self.findings[i].modes():
            return
        self.modes[i] = mode
        self._show(i)
        self._touch()

    def set_all(self, mode: str):
        """«Скрыть всё» (full) и «Открыть всё» (open): и найденное, и добавленные вручную куски."""
        for i in range(len(self.findings)):
            self.modes[i] = mode
            self._show(i)
        for s in self.extra:
            if s in self.canvas.shapes:
                self.canvas.shapes.remove(s)
        if mode == "full":
            self.canvas.shapes.extend(self.extra)
        self._touch()

    def mode_label(self, i: int) -> str:
        return "custom" if self.custom[i] else self.modes[i]

    def rect_union(self, i: int) -> list:
        return [QRectF(s.rect()) for s in self.shapes.get(i, [])]

    def finding_at(self, pt: QPointF) -> int:
        """Номер значения, чьё размытие под точкой (или -1)."""
        for i, shapes in self.shapes.items():
            if any(s.rect().contains(pt) for s in shapes):
                return i
        return -1

    def place_at(self, pt: QPointF) -> int:
        """1.36.4: номер значения под точкой, закрытого (по заливке) или открытого (по его месту целиком): открытое
        место тоже наводится, чтобы закрыть его обратно кнопкой у места или двойным щелчком (или -1)."""
        i = self.finding_at(pt)
        if i >= 0:
            return i
        for i in range(len(self.findings)):
            if i not in self.shapes or not self.shapes[i]:
                if any(r.contains(pt) for r in self.rects_for(i, "full")):
                    return i
        return -1

    def place_rects(self, i: int) -> list:
        """Рамки места на снимке: закрытое по заливке, открытое по месту целиком (рамка мигания и наведения)."""
        return self.rect_union(i) or self.rects_for(i, "full")

    # --- куски -------------------------------------------------------------------------------------

    def cut(self, rect: QRectF, mode: str) -> bool:
        """«Открыть кусок»: размытие разрезается, внутри рамки открыто, остальное осталось; «Скрыть кусок»: поверх
        рамки добавляется размытие (и по нераспознанному месту: это обычное размытие). Одним шагом «Отменить»."""
        rect = rect.normalized().intersected(self._bounds())
        if rect.width() < 3 or rect.height() < 3:
            return False
        if mode == "hide":
            self.canvas.commit_text()
            self.canvas.push_undo()
            shape = self._make(rect)
            self.canvas.shapes.append(shape)
            self.extra.append(shape)
            self._touch(push=False)
            return True
        hit = [s for s in self.canvas.shapes if s.kind == BLUR and s.rect().intersects(rect)]
        if not hit:
            return False
        self.canvas.commit_text()
        self.canvas.push_undo()
        for s in hit:
            pieces = [self._make(r, s) for r in _minus(QRectF(s.rect()), rect)]
            at = self.canvas.shapes.index(s)
            self.canvas.shapes[at:at + 1] = pieces
            for i, lst in self.shapes.items():
                if s in lst:
                    lst[lst.index(s):lst.index(s) + 1] = pieces
                    self.custom[i] = True
            if s in self.extra:
                self.extra[self.extra.index(s):self.extra.index(s) + 1] = pieces
        self._touch(push=False)
        return True

    def _touch(self, push=False):
        self.canvas.select(None)
        self.canvas.modified = True
        self.canvas.update()
        self.canvas.changed.emit()
        self._changed()


def _minus(r: QRectF, cut: QRectF) -> list:
    """Прямоугольник без вырезанной части: до четырёх остатков (сверху, снизу, слева, справа)."""
    c = r.intersected(cut)
    if c.isEmpty():
        return [r]
    out = []
    if c.top() > r.top():
        out.append(QRectF(r.left(), r.top(), r.width(), c.top() - r.top()))
    if c.bottom() < r.bottom():
        out.append(QRectF(r.left(), c.bottom(), r.width(), r.bottom() - c.bottom()))
    if c.left() > r.left():
        out.append(QRectF(r.left(), c.top(), c.left() - r.left(), c.height()))
    if c.right() < r.right():
        out.append(QRectF(c.right(), c.top(), r.right() - c.right(), c.height()))
    return [x for x in out if x.width() >= 1 and x.height() >= 1]


def already_hidden(canvas, rects) -> bool:
    """Все рамки уже закрыты сплошной заливкой «Скрыть личные данные» (повторное нажатие не накладывает её второй раз).
    Обычное «Размытие» человека не считается: пикселизацию можно подобрать, такой номер закрашивается заново."""
    blurs = [s.rect() for s in canvas.shapes if s.kind == BLUR and getattr(s, "solid", False)]
    return bool(rects) and all(any(b.contains(r) for b in blurs) for r in rects)


class ElideLabel(QLabel):
    """Надпись в одну строку, обрезанная многоточием по своей ширине (полный текст в подсказке строки)."""

    def __init__(self, name: str):
        super().__init__()
        self.setObjectName(name)
        self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.full = ""

    def set_full(self, text: str):
        self.full = text
        self._elide()

    def _elide(self):
        w = self.width() if self.width() > 40 else 10 ** 4   # ещё не уложена: целиком, обрежется при укладке
        self.setText(self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideRight, w))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()


def _text_column(row, value_name="privacyValue"):
    """Колонка строки: название или маска сверху, мелкая пометка (уровень, число мест) под ней."""
    col = QVBoxLayout()
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(0)
    label = ElideLabel(value_name)
    note = ElideLabel("privacyLevel")
    note.setVisible(False)
    col.addWidget(label)
    col.addWidget(note)
    row.addLayout(col, 1)
    return label, note


class PrivacyRow(QFrame):
    """Строка списка: замаскированное значение (у документа название поля), пометка уровня и выбор «что оставить
    открытым» (меню ▾ в строке)."""

    hovered = pyqtSignal(int, bool)
    chosen = pyqtSignal(int, str)

    def __init__(self, index: int, finding, mode: str, custom: bool, cfg=None, guess_section: bool = False):
        super().__init__()
        self.index, self.finding = index, finding
        self.level = level_of(finding)
        self.guess_section = guess_section   # строка в разделе «Предположения»: под значением вид находки
        self.group = None   # PrivacyGroup, если строка внутри свёрнутой группы мест документа
        self.place_no = 0   # номер места в группе: строка называется «Место 2» (название поля уже у группы)
        self.setObjectName("privacyRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setProperty("sel", False)
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 3, 4, 3)
        row.setSpacing(6)
        self.label, self.note = _text_column(row)
        # 1.36.4 (владелец 30.11.2026: «быструю кнопку открыть-закрыть, не через меню»): одно нажатие скрывает или
        # открывает, частичные режимы в меню маленькой стрелки рядом
        self.button, self.more, self.menu = _mode_buttons(row, cfg, self._fill_menu, self._quick)
        self.more.setVisible(len(finding.modes()) > 2)
        self.set_state(mode, custom)

    def set_state(self, mode: str, custom: bool = False):
        self.mode, self.custom = mode, custom
        if self.finding.kind == privacy.DOC:
            # 1.36.4 (шаг 4): название поля словами («Дата рождения»), значение документа в панель не попадает
            text = tr(doc_title_key(self.finding))
            if self.group is not None:
                text = tr("privacy.group_place", n=self.place_no)
        else:
            text = self.finding.preview("full" if custom else mode)
        self._full_text = text
        shown, tip = text, text
        if getattr(self.finding, "maybe", False):   # сумма IBAN не сошлась: подсказка вместо тишины, закрыть можно в меню
            shown = tr("privacy.maybe_short") + " " + text
            hint = ("privacy.maybe_iban_label" if getattr(self.finding, "near_label", False)
                    else "privacy.maybe_iban_shape" if getattr(self.finding, "shaped", False) else "privacy.maybe_iban")
            tip = tr(hint) + "\n" + text
        elif self.finding.kind == privacy.HOLDER:
            tip = tr("privacy.holder_check") + "\n" + text
        self.label.set_full(shown)
        self.label.setToolTip(tip)
        note = self.level_note()
        self.note.set_full(note)
        self.note.setToolTip(tip)
        self.note.setVisible(bool(note))
        name = "custom" if custom else mode
        short = tr(SHORT_KEYS[name])
        hidden = quick_target([mode], [custom]) == "open"
        _show_state(self.button, short, hidden, "privacy.quick_open_tip" if hidden else "privacy.quick_hide_tip")
        self.button.setAccessibleName(", ".join(x for x in (tr(KIND_KEYS[self.finding.kind]) + ": " + text, note, short,
                                                            self.button.toolTip()) if x))

    def _quick(self):
        self.chosen.emit(self.index, quick_target([self.mode], [self.custom]))

    def level_note(self) -> str:
        """Мелкая пометка под значением: «Скрыто, проверьте» у вероятного (пока закрыто, иначе «Проверьте»), вид
        находки у предположения (раздел «Предположения» уже говорит, что оно не скрыто само)."""
        if self.level == privacy.CHECK:
            return tr("privacy.level_check" if self.mode != "open" or self.custom else "privacy.level_check_open")
        if self.level == privacy.GUESS or self.guess_section:
            return tr(KIND_KEYS[self.finding.kind])
        return ""

    def _fill_menu(self):
        self.menu.clear()
        for mode in self.finding.modes():
            act = self.menu.addAction(mode_title(self.finding.kind, mode))
            act.setCheckable(True)
            act.setChecked(mode == self.mode and not self.custom)
            act.triggered.connect(lambda _c=False, m=mode: self.chosen.emit(self.index, m))

    def enterEvent(self, event):
        self.hovered.emit(self.index, True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hovered.emit(self.index, False)
        super().leaveEvent(event)

    def set_selected(self, on: bool):
        self.setProperty("sel", bool(on))
        self.style().unpolish(self)
        self.style().polish(self)


class PrivacyGroup(QFrame):
    """Свёрнутые одинаковые по смыслу места одного документа («Данные паспорта», 12 мест на снимке): строка с
    раскрытием, общий выбор «скрыть/открыть» для всех мест; под ней строки мест (видны, когда группа раскрыта)."""

    hovered = pyqtSignal(object, bool)   # номера находок группы, мышь над строкой группы
    chosen = pyqtSignal(object, str)     # номера находок группы, режим для всех

    def __init__(self, indices: list, title: str, modes: tuple, cfg=None):
        super().__init__()
        self.indices, self.title_text, self.modes = list(indices), title, tuple(modes)
        self.rows = []
        self.opened = False
        self.setObjectName("privacyRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setProperty("sel", False)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 3, 4, 3)
        row.setSpacing(2)
        self.toggle = QToolButton()
        self.toggle.setObjectName("privacyToggle")
        self.toggle.setAutoRaise(True)
        self.toggle.setFixedWidth(TOGGLE_W)
        self.toggle.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.toggle.clicked.connect(lambda: self.set_open(not self.opened))
        row.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignTop)
        self.label, self.note = _text_column(row)
        self.label.set_full(title)
        self.note.set_full(tr("privacy.group_places", n=len(self.indices)))
        self.note.setVisible(True)
        self.label.setToolTip(title)
        self.button, self.more, self.menu = _mode_buttons(row, cfg, self._fill_menu, self._quick)
        self.more.setVisible(len(self.modes) > 2)
        self._states = ([], [])
        self.box = QWidget()   # строки мест, с отступом под строкой группы
        self.box_layout = QVBoxLayout(self.box)
        self.box_layout.setContentsMargins(GROUP_INDENT, 0, 0, 0)
        self.box_layout.setSpacing(2)
        self.box.setVisible(False)
        self._mode = "full"
        self.set_open(False)

    def add_row(self, row: "PrivacyRow"):
        row.group = self
        self.rows.append(row)
        row.place_no = len(self.rows)
        row.set_state(row.mode, row.custom)
        self.box_layout.addWidget(row)

    def set_open(self, on: bool):
        self.opened = bool(on)
        self.box.setVisible(self.opened)
        self.toggle.setText("▾" if self.opened else "▸")
        name = tr("privacy.group_close" if self.opened else "privacy.group_open")
        self.toggle.setToolTip(name)
        self.toggle.setAccessibleName(name + ": " + self.title_text)

    def set_state(self, modes: list, customs: list):
        """Надпись кнопки по режимам мест: все скрыты, все открыты или по-разному."""
        if all(m == "full" and not c for m, c in zip(modes, customs)):
            name = "full"
        elif all(m == "open" and not c for m, c in zip(modes, customs)):
            name = "open"
        else:
            name = "mixed"
        self._mode = name
        self._states = (list(modes), list(customs))
        short = tr(SHORT_KEYS.get(name, "privacy.short_mixed"))
        hidden = quick_target(modes, customs) == "open"
        _show_state(self.button, short, hidden, "privacy.quick_open_group_tip" if hidden else "privacy.quick_hide_group_tip")
        self.button.setAccessibleName(f"{self.title_text}, {self.note.full}: {short}, {self.button.toolTip()}")

    def _quick(self):
        self.chosen.emit(self.indices, quick_target(*self._states))

    def _fill_menu(self):
        self.menu.clear()
        for mode in self.modes:
            act = self.menu.addAction(mode_title(privacy.DOC, mode))
            act.setCheckable(True)
            act.setChecked(mode == self._mode)
            act.triggered.connect(lambda _c=False, m=mode: self.chosen.emit(self.indices, m))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.set_open(not self.opened)
        super().mousePressEvent(event)

    def enterEvent(self, event):
        self.hovered.emit(self.indices, True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hovered.emit(self.indices, False)
        super().leaveEvent(event)


def _set_prop(w, name: str, on: bool):
    if bool(w.property(name)) != bool(on):
        w.setProperty(name, bool(on))
        w.style().unpolish(w)
        w.style().polish(w)


def document_regions(words, findings) -> dict:
    """Номер документа для каждой находки документа (по областям privacy.document_areas, перекрывающиеся области
    одного документа слиты): {номер находки: номер документа}. Один документ на снимке: у всех 0."""
    try:
        areas = [QRectF(a) for _k, a in privacy.document_areas(words)]
    except Exception:   # noqa: BLE001 - деление по документам только для списка, без него один общий
        areas = []
    regions = []
    for a in areas:
        hit = [r for r in regions if r.intersects(a)]
        for r in hit:
            regions.remove(r)
            a = a.united(r)
        regions.append(a)
    out = {}
    for i, f in enumerate(findings):
        if f.kind != privacy.DOC:
            continue
        boxes = privacy.place_boxes(f, words)
        c = boxes[0].center() if boxes else None
        out[i] = next((k for k, r in enumerate(regions) if c is not None and r.contains(c)), len(regions))
    used = list(dict.fromkeys(out[i] for i in sorted(out)))   # номера по порядку списка: «Документ 1» первый в списке
    return {i: used.index(k) for i, k in out.items()}


class PrivacyPanel(QFrame):
    """Панель справа от снимка: «Найдено: N», значения по типам (замаскированные) с выбором режима, кнопки."""

    closed = pyqtSignal()
    manual_requested = pyqtSignal()
    hovered = pyqtSignal(int, bool)      # наведение на строку: подсветить место на снимке
    hovered_group = pyqtSignal(object, bool)   # 1.36.4: наведение на группу мест документа: подсветить все её места
    switched = pyqtSignal(object)   # 1.36.4: места скрыты или открыты (кнопкой, меню, группой): рамка мигает
    tool_changed = pyqtSignal(str)       # "", "open" или "hide": «Открыть кусок» / «Скрыть кусок»
    visibility_changed = pyqtSignal(bool)   # 1.36.1: панель показана или убрана: окно редактора растёт вбок, снимок не сжимается

    def showEvent(self, event):
        super().showEvent(event)
        self.visibility_changed.emit(True)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.visibility_changed.emit(False)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("privacyPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedWidth(PANEL_W)
        self.session = None
        self.rows = []
        self.groups = []
        self.tool_buttons = {}
        self.setAccessibleName(tr("privacy.title"))
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 10, 12)
        root.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.title = QLabel()
        self.title.setObjectName("privacyTitle")
        self.title.setWordWrap(True)
        head.addWidget(self.title, 1)
        self.close_button = QToolButton()
        self.close_button.setObjectName("privacyClose")
        self.close_button.setText("✕")
        self.close_button.setToolTip(tr("privacy.close_tip"))
        self.close_button.setAccessibleName(tr("privacy.close_tip"))
        self.close_button.setAutoRaise(True)
        self.close_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.close_button.clicked.connect(self.close_panel)
        head.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(head)
        self.summary = QLabel()   # 1.36.4: «Скрыто: 31 из 32», когда что-то открыто (предположение не закрыто само)
        self.summary.setObjectName("privacyHint")
        self.summary.setWordWrap(True)
        self.summary.setVisible(False)
        root.addWidget(self.summary)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(2)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.body)
        self.scroll.viewport().setAutoFillBackground(False)
        self.body.setAutoFillBackground(False)
        # 1.36.4 (разбор интерфейса 30.11.2026: последняя строка уходила под нижние кнопки): список не сжимается
        # меньше двух строк, внизу запас, прокрутка доходит до конца, кнопки стоят отдельно под списком
        self.scroll.setMinimumHeight(LIST_MIN_H)
        self.body_layout.setContentsMargins(0, 0, 0, 6)
        root.addWidget(self.scroll, 1)
        self.buttons = QVBoxLayout()
        self.buttons.setSpacing(6)
        root.addLayout(self.buttons)
        self.note = QLabel(tr("privacy.note"))
        self.note.setObjectName("privacyNote")
        self.note.setWordWrap(True)
        root.addWidget(self.note)
        self.setVisible(False)

    # --- содержимое -----------------------------------------------------------------------------------

    def _clear(self):
        for lay in (self.body_layout, self.buttons):
            while lay.count():
                item = lay.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.setParent(None)
                    w.deleteLater()
                elif item.layout() is not None:
                    inner = item.layout()
                    while inner.count():
                        sub = inner.takeAt(0)
                        if sub.widget() is not None:
                            sub.widget().setParent(None)
                            sub.widget().deleteLater()
        self.rows = []
        self.groups = []
        self.tool_buttons = {}
        self.summary.setVisible(False)
        self.set_tool("")

    def show_empty(self, text: str = None):
        """Ничего не найдено: короткая подсказка и совет выделить вручную."""
        self.session = None
        self._clear()
        self.title.setText(text or tr("privacy.none"))
        hint = QLabel(tr("privacy.none_hint"))
        hint.setObjectName("privacyHint")
        hint.setWordWrap(True)
        self.body_layout.addWidget(hint)
        self.body_layout.addStretch(1)
        manual = QPushButton(tr("privacy.manual"))
        manual.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        manual.clicked.connect(self.manual_requested.emit)
        self.buttons.addWidget(manual)
        self.manual_button = manual
        self.note.setVisible(True)
        self.setVisible(True)

    def show_session(self, session: PrivacySession):
        self.session = session
        self._clear()
        self.title.setText(tr("privacy.found", n=len(session.findings)))
        levels = [level_of(f) for f in session.findings]
        for kind in privacy.KINDS:   # «Скрыто» и «Скрыто, проверьте» по видам
            idx = [i for i, f in enumerate(session.findings) if f.kind == kind and levels[i] != privacy.GUESS]
            if not idx:
                continue
            self._head(tr(KIND_KEYS[kind]) + " · " + str(len(idx)))
            if kind == privacy.DOC:
                self._doc_section(idx)
            else:
                for i in idx:
                    self.body_layout.addWidget(self._row(i))
        guesses = [i for i, lv in enumerate(levels) if lv == privacy.GUESS]
        if guesses:   # 1.36.4: «Предположение, не скрыто» отдельным разделом внизу
            self._head(tr("privacy.level_guess_head") + " · " + str(len(guesses)))
            hint = QLabel(tr("privacy.level_guess_hint"))
            hint.setObjectName("privacyHint")
            hint.setWordWrap(True)
            self.body_layout.addWidget(hint)
            for i in guesses:
                self.body_layout.addWidget(self._row(i, guess_section=True))
        self._update_summary()
        self.body_layout.addStretch(1)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        for key, (name_key, tip) in TOOL_KEYS.items():
            b = QPushButton(tr(name_key))
            b.setCheckable(True)
            b.setObjectName("privacyTool")
            b.setToolTip(tr(tip))
            b.setAccessibleName(tr(name_key))
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _c=False, k=key: self.set_tool("" if self.tool == k else k, emit=True))
            tools.addWidget(b, 1)
            self.tool_buttons[key] = b
        self.buttons.addLayout(tools)
        self.band_hint = QLabel()   # 1.36.1: что делать, пока выбран «Открыть/Скрыть кусок»
        self.band_hint.setObjectName("privacyHint")
        self.band_hint.setWordWrap(True)
        self.band_hint.hide()
        self.buttons.addWidget(self.band_hint)
        row = QHBoxLayout()
        row.setSpacing(6)
        open_all = QPushButton(tr("privacy.open_all"))
        hide_all = QPushButton(tr("privacy.hide_all"))
        open_all.clicked.connect(lambda: self._set_all("open"))
        hide_all.clicked.connect(lambda: self._set_all("full"))
        self.open_all_button, self.hide_all_button = open_all, hide_all
        for b in (open_all, hide_all):
            b.setMinimumWidth(0)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            row.addWidget(b, 1)
        self.buttons.addLayout(row)
        self.note.setVisible(True)
        self.setVisible(True)

    def _head(self, text: str, name: str = "privacyKind"):
        head = QLabel(text)
        head.setObjectName(name)
        head.setWordWrap(True)
        self.body_layout.addWidget(head)
        return head

    def _row(self, i: int, guess_section: bool = False) -> PrivacyRow:
        s = self.session
        row = PrivacyRow(i, s.findings[i], s.modes[i], s.custom[i], self.cfg, guess_section)
        row.chosen.connect(self._chosen)
        row.hovered.connect(self.hovered.emit)
        self.rows.append(row)
        return row

    def _doc_section(self, idx: list):
        """1.36.4 (шаг 4): места документа с одним названием («Данные паспорта», «Дата») одной свёрнутой группой на
        документ; одно место: обычная строка. Несколько документов на снимке: подзаголовок «Документ N»."""
        s = self.session
        region = document_regions(s.words, s.findings)
        docs = sorted({region.get(i, 0) for i in idx})
        for d in docs:
            mine = [i for i in idx if region.get(i, 0) == d]
            if len(docs) > 1:
                self._head(tr("privacy.doc_n", n=d + 1) + " · " + str(len(mine)), "privacyDocHead")
            order, by_title = [], {}
            for i in mine:
                key = (doc_title_key(s.findings[i]), level_of(s.findings[i]))
                if key not in by_title:
                    by_title[key] = []
                    order.append(key)
                by_title[key].append(i)
            for key in order:
                members = by_title[key]
                if len(members) == 1:   # название вровень с названиями групп (после стрелки раскрытия)
                    row = self._row(members[0])
                    row.layout().setContentsMargins(GROUP_INDENT, 3, 4, 3)
                    self.body_layout.addWidget(row)
                    continue
                modes = tuple(m for m in s.findings[members[0]].modes()
                              if all(m in s.findings[j].modes() for j in members))
                group = PrivacyGroup(members, tr(key[0]), modes, self.cfg)
                group.chosen.connect(self._chosen_many)
                group.hovered.connect(self.hovered_group.emit)
                for j in members:
                    group.add_row(self._row(j))
                group.set_state([s.modes[j] for j in members], [s.custom[j] for j in members])
                self.body_layout.addWidget(group)
                self.body_layout.addWidget(group.box)
                self.groups.append(group)

    def _update_summary(self):
        s = self.session
        if s is None:
            self.summary.setVisible(False)
            return
        n = len(s.findings)
        hidden = sum(1 for i in range(n) if s.modes[i] != "open" or s.custom[i])
        self.summary.setText(tr("privacy.summary", hidden=hidden, n=n))
        self.summary.setVisible(hidden < n)

    # --- действия -------------------------------------------------------------------------------------

    tool = ""
    cfg = None   # настройки редактора: оформление меню строк

    def set_tool(self, tool: str, emit: bool = False):
        self.tool = tool
        for k, b in self.tool_buttons.items():
            b.setChecked(k == tool)
        hint = getattr(self, "band_hint", None)
        if hint is not None:
            hint.setText({"open": tr("privacy.band_hint_open"), "hide": tr("privacy.band_hint_hide")}.get(tool, ""))
            hint.setVisible(tool in TOOL_KEYS)
        if emit:
            self.tool_changed.emit(tool)

    def _chosen(self, i: int, mode: str):
        if self.session is None:
            return
        self.session.set_mode(i, mode)
        self.refresh_rows()
        self.switched.emit([i])

    def _chosen_many(self, indices, mode: str):
        if self.session is None:
            return
        for i in indices:
            self.session.set_mode(i, mode)
        self.refresh_rows()
        self.switched.emit(list(indices))

    def quick(self, indices) -> str:
        """Одно нажатие «скрыть/открыть» для мест (кнопка у места на снимке, двойной щелчок): что сделано."""
        s = self.session
        if s is None or not indices:
            return ""
        mode = quick_target([s.modes[i] for i in indices], [s.custom[i] for i in indices])
        self._chosen_many(indices, mode)
        return mode

    def _set_all(self, mode: str):
        if self.session is None:
            return
        self.session.set_all(mode)
        self.refresh_rows()

    def refresh_rows(self):
        """Строки показывают текущие режимы сеанса (после выбора, «Открыть всё» или куска)."""
        if self.session is None:
            return
        s = self.session
        for row in self.rows:
            row.set_state(s.modes[row.index], s.custom[row.index])
        for g in self.groups:
            g.set_state([s.modes[j] for j in g.indices], [s.custom[j] for j in g.indices])
        self._update_summary()

    def select_row(self, i: int):
        """Щелчок по размытому месту на снимке: строка выделена и прокручена в видимую часть списка; строка в свёрнутой
        группе: группа раскрывается."""
        for g in self.groups:
            if i in g.indices and not g.opened:
                g.set_open(True)
        if self.groups:
            QApplication.processEvents()   # раскрытая группа уложена: прокрутка к строке по её настоящему месту
        for row in self.rows:
            row.set_selected(row.index == i)
            if row.index == i:
                self.scroll.ensureWidgetVisible(row, 0, 24)

    def hover_row(self, i: int):
        """Мышь над закрытым местом на снимке: строка подсвечена и прокручена в видимую часть списка (-1: ни одна).
        Строка в свёрнутой группе: подсвечена строка группы (группа не раскрывается от одного наведения)."""
        target = None
        for g in self.groups:
            on = i in g.indices and not g.opened
            _set_prop(g, "hot", on)
            if on:
                target = g
        for row in self.rows:
            on = row.index == i
            _set_prop(row, "hot", on)
            if on and target is None:
                target = row
        if target is not None:
            self.scroll.ensureWidgetVisible(target, 0, 24)

    def selected_index(self) -> int:
        return next((r.index for r in self.rows if r.property("sel")), -1)

    def close_panel(self):
        self.session = None
        self.set_tool("")
        self.setVisible(False)
        self.tool_changed.emit("")
        self.closed.emit()

    def restyle(self, P: dict):
        """Цвета из палитры редактора (светлая и тёмная тема)."""
        ICON_COLOR["c"] = P["t2"]
        self.setStyleSheet(f"""
#privacyPanel {{ background: {P['panel']}; border-left: 1px solid {P['sep']}; }}
#privacyPanel QLabel {{ color: {P['t']}; background: transparent; }}
#privacyPanel QLabel#privacyTitle {{ font-size: 15px; font-weight: 600; }}
#privacyPanel QLabel#privacyKind {{ color: {P['t2']}; font-size: 12px; font-weight: 600; padding: 8px 0 2px 0; }}
#privacyPanel QLabel#privacyDocHead {{ color: {P['t2']}; font-size: 12px; padding: 4px 0 0 6px; }}
#privacyPanel QLabel#privacyLevel {{ color: {P['t2']}; font-size: 11px; }}
#privacyPanel QToolButton#privacyToggle {{ color: {P['t2']}; border: none; border-radius: 4px; padding: 0;
    background: transparent; font-size: 12px; }}
#privacyPanel QToolButton#privacyToggle:hover {{ background: {P['hover']}; }}
#privacyPanel QLabel#privacyHint, #privacyPanel QLabel#privacyNote {{ color: {P['t2']}; font-size: 12px; }}
#privacyPanel QLabel#privacyValue {{ font-size: 13px; }}
#privacyPanel QFrame#privacyRow {{ background: transparent; border-radius: 6px; }}
#privacyPanel QFrame#privacyRow[sel="true"] {{ background: {P['accs']}; }}
#privacyPanel QFrame#privacyRow[hot="true"] {{ background: {P['accs']}; }}
#privacyPanel QToolButton#privacyMode {{ color: {P['t']}; background: {P['s2']}; border: 1px solid {P['sep']};
    border-radius: 6px; padding: 3px 8px; font-size: 12px; text-align: left; }}
#privacyPanel QToolButton#privacyMode:hover {{ background: {P['s3']}; }}
#privacyPanel QToolButton#privacyMode::menu-indicator {{ image: none; width: 0px; }}
#privacyPanel QToolButton#privacyMore {{ color: {P['t2']}; background: {P['s2']}; border: 1px solid {P['sep']};
    border-radius: 6px; padding: 3px 0; font-size: 11px; }}
#privacyPanel QToolButton#privacyMore:hover {{ background: {P['s3']}; }}
#privacyPanel QToolButton#privacyMore::menu-indicator {{ image: none; width: 0px; }}
#privacyPanel QToolButton#privacyClose {{ color: {P['t2']}; border: none; border-radius: 6px; padding: 4px 6px;
    background: transparent; }}
#privacyPanel QToolButton#privacyClose:hover {{ background: {P['hover']}; }}
#privacyPanel QScrollArea, #privacyPanel QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
#privacyPanel QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
#privacyPanel QScrollBar::handle:vertical {{ background: {P['s3']}; border-radius: 4px; min-height: 28px; }}
#privacyPanel QScrollBar::add-line:vertical, #privacyPanel QScrollBar::sub-line:vertical {{ height: 0; }}
#privacyPanel QScrollBar::add-page:vertical, #privacyPanel QScrollBar::sub-page:vertical {{ background: transparent; }}
#privacyPanel QPushButton {{ padding: 0 8px; }}
#privacyPanel QPushButton:checked {{ background: {P['accs']}; border-color: {P['sep']}; }}
""")


class PlaceButton(QToolButton):
    """1.36.4 (владелец 30.11.2026: «при наведении мыши на закрытое поле мы должны иметь возможность там его открыть»):
    маленькая кнопка с глазом у края места на снимке под мышью: «Открыть» у закрытого, «Скрыть» у открытого. Дочерний
    виджет холста: в сохраняемый и копируемый снимок не попадает (снимок рисуется не с экрана); прячется с задержкой
    HIDE_MS после ухода мыши, чтобы до неё можно было дотянуться."""

    HIDE_MS = 700
    GAP = 4

    def __init__(self, canvas):
        super().__init__(canvas)
        self.setObjectName("privacyPlace")
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setIconSize(QSize(ICON, ICON))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.index = -1
        self.on_click = None
        self.clicked.connect(lambda: self.on_click(self.index) if self.on_click is not None and self.index >= 0 else None)
        self._hide = QTimer(self)
        self._hide.setSingleShot(True)
        self._hide.setInterval(self.HIDE_MS)
        self._hide.timeout.connect(self._drop)
        self.hide()

    def restyle(self, P: dict):
        self.setStyleSheet(f"""QToolButton#privacyPlace {{ color: {P['t']}; background: {P['win']}; border: 1px solid {P['sep']};
    border-radius: 6px; padding: 2px 7px 2px 5px; font-size: 12px; }}
QToolButton#privacyPlace:hover {{ background: {P['s3']}; }}""")
        self._color = P["t2"]

    def show_at(self, index: int, rects: list, hidden: bool, zoom: float, avoid: list):
        """Показать у места (рамки в точках снимка): справа, иначе слева, сверху или снизу; позиция, которая не
        закрывает соседние места (avoid) и не выходит за холст, выбирается первой."""
        self._hide.stop()
        self.index = index
        self.setIcon(eye_icon(not hidden, getattr(self, "_color", None)))
        self.setText(tr("privacy.place_open" if hidden else "privacy.place_hide"))
        self.setToolTip(tr("privacy.place_open_tip" if hidden else "privacy.place_hide_tip"))
        self.setAccessibleName(self.toolTip())
        self.adjustSize()
        if not rects:
            self.hide()
            return
        box = QRectF(rects[0])
        for r in rects[1:]:
            box = box.united(r)
        b = QRectF(box.left() * zoom, box.top() * zoom, box.width() * zoom, box.height() * zoom)
        w, h, g = self.width(), self.height(), self.GAP
        cy = b.center().y() - h / 2
        cx = b.center().x() - w / 2
        tries = [(b.right() + g, cy), (b.left() - g - w, cy), (cx, b.top() - g - h), (cx, b.bottom() + g)]
        area = QRectF(self.parentWidget().rect())
        others = [QRectF(r.left() * zoom, r.top() * zoom, r.width() * zoom, r.height() * zoom) for r in avoid]

        def score(xy):
            r = QRectF(xy[0], xy[1], w, h)
            inside = area.contains(r)
            hits = sum(1 for o in others if o.intersects(r))
            return (not inside, hits)
        x, y = min(tries, key=score)   # при равенстве первая: справа от места
        x = max(0.0, min(x, area.width() - w))
        y = max(0.0, min(y, area.height() - h))
        self.move(int(x), int(y))
        self.show()
        self.raise_()

    def hide_soon(self):
        if self.isVisible() and not self.underMouse():
            self._hide.start()

    def _drop(self):
        if not self.underMouse():
            self.hide()
            self.index = -1

    def drop_now(self):
        self._hide.stop()
        self.hide()
        self.index = -1

    def enterEvent(self, event):
        self._hide.stop()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hide.start()
        super().leaveEvent(event)
