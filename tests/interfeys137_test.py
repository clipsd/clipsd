# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""1.37, улучшения интерфейса: название «С телефона», один крестик на «весь экран», одна плитка «Перевести» с меню,
подписи узких плиток, настройки (образцы цветов, «значок у часов», зелёная «ОК», списки и прокрутка), русская
раскладка только при кириллице, свой значок PDF, «пикс.».

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/interfeys137_test.py
"""
import tmpclean  # noqa: F401  (временные папки этого теста убираются при его выходе)
import os
import sys
import tempfile
import json

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
os.environ.pop("CLIPSD_LANG", None)
_cfg = os.path.join(tempfile.mkdtemp(prefix="clipsd-i137-"), "screen.json")
with open(_cfg, "w", encoding="utf-8") as _f:
    json.dump({"screens": [{"name": "demo", "x": 0, "y": 0, "width": 1600, "height": 1000,
                            "logicalDpi": 96, "logicalBaseDpi": 96}]}, _f)
os.chdir(os.path.dirname(_cfg))
os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=" + os.path.basename(_cfg)
from PyQt6.QtCore import QPoint, QRect, Qt, QTimer
from PyQt6.QtGui import QColor, QFontMetrics, QPixmap
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

app = QApplication(sys.argv)
from clipshot import app as appmod, i18n, layouts
from clipshot.selector import RegionSelector

failures = []


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


def settle(n=3):
    for _ in range(n):
        app.processEvents()
        QTest.qWait(10)


class Ctx:
    def __init__(self):
        self.config = dict(appmod.DEFAULTS, tour_done=True, theme_chosen=True)


def selector(width=1280, full=False):
    pm = QPixmap(width, 720)
    pm.fill(QColor("#4a78b0"))
    sel = RegionSelector(pm, QRect(0, 0, width, 720),
                         last_rect=None if full else QRect(width // 2 - 150, 90, 300, 200), full_screen=full)
    ctx = Ctx()
    sel.tr_cfg, sel.tr_save, sel.lang_ctx = ctx.config, lambda: None, ctx
    sel.show_zoom = False
    sel.resize(width, 720)
    sel.show()
    settle()
    return sel


def rects(sel):
    return {k: r for k, _t, _s, r in sel._bar_layout()[0]}


# --- перевод одной плиткой, подписи узких плиток ---------------------------------------------------------------
for lang in i18n.LANGUAGE_NAMES:
    i18n.set_language(lang)
    for key in ("phone.menu", "phone.insert_menu", "phone.title", "phone.page_card_title"):
        check(i18n.tr(key) == i18n.tr("phone.tile_title"), f"{lang}: {key} = «С телефона»")
    check(i18n.tr("selector.btn_translate_pick") in i18n.tr("seltour.s6_text"), f"{lang}: знакомство называет второй способ")
    sel = selector()
    r = rects(sel)
    check("translate" in r and "translate_pick" not in r, f"{lang}: плитка перевода одна")
    lv = sel.bar_level
    fm = QFontMetrics(sel._bar_fonts(lv)[0])
    for key, text in (("pin", i18n.tr("zakrepit.tile_title")), ("form", i18n.tr("selector.short_form"))):
        room = r[key].width() - (sel.BAR_FORM_ARROW if key == "form" else 0)
        check(r[key].width() > sel.ICON_TILES[key] and fm.horizontalAdvance(text) <= room - 4,
              f"{lang}: «{text}» подписана и не обрезана ({r[key].width()})")
    for key in ("phone", "translate"):
        title = i18n.tr("phone.tile_title" if key == "phone" else "selector.btn_translate_tile")
        width = r[key].width() - (sel.BAR_TR_ARROW if key == "translate" else 0)
        check(len(sel._wrap(fm, title, width - 12)) == 1, f"{lang}: «{title}» в одну строку, значок не прижат к верху")
    tile = r["translate"]
    arrow = QPoint(tile.right() - 6, tile.center().y())
    check(sel._button_at(tile.center()) == "translate" and sel._button_at(arrow) == "translate_menu",
          f"{lang}: щелчок по плитке переводит, по стрелке меню")
    check(fm.horizontalAdvance(i18n.tr("selector.btn_translate_tile")) <= tile.width() - sel.BAR_TR_ARROW - 4,
          f"{lang}: «Перевести» помещается")
    sel.close()

i18n.set_language("ru")
sel = selector(480)
r = rects(sel)
check(not sel.bar_level["text"] and r["pin"].width() and not sel._tile_fixed, "узкий вид: плитки только значками")
sel.close()

seen = []


def look(choose=None):
    def run():
        menu = sel._translate_menu_open
        if menu is None:
            seen.append(None)
            return
        seen.append([a.text() for a in menu.actions()] + [menu.accessibleName()])
        if choose is not None:
            menu.actions()[choose].trigger()
        menu.close()
    QTimer.singleShot(150, run)


calls = []
for how, send in (
        ("стрелка", lambda s, t: QTest.mouseClick(s, Qt.MouseButton.LeftButton, pos=QPoint(t.right() - 6, t.center().y()))),
        ("правая кнопка", lambda s, t: QTest.mousePress(s, Qt.MouseButton.RightButton, pos=t.center())),
        ("клавиша меню", lambda s, t: QTest.keyClick(s, Qt.Key.Key_Menu)),
        ("Shift+F10", lambda s, t: QTest.keyClick(s, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier))):
    sel = selector()
    sel.start_translate = lambda: calls.append("frame")
    sel.start_translate_pick = lambda: calls.append("pick")
    seen.clear()
    calls.clear()
    look(1)
    send(sel, rects(sel)["translate"])
    settle(30)
    check(seen == [["Перевести выделенное\tCtrl+L", "Выделить и перевести\tCtrl+P", "Перевести"]] and calls == ["pick"],
          f"{how}: меню с обоими способами, выбран второй {seen} {calls}")
    check(sel.isVisible(), f"{how}: окно выделения не закрылось")
    sel.close()
sel = selector()
sel.start_translate = lambda: calls.append("frame")
sel.start_translate_pick = lambda: calls.append("pick")
calls.clear()
QTest.mouseClick(sel, Qt.MouseButton.LeftButton, pos=rects(sel)["translate"].center())
QTest.keyClick(sel, Qt.Key.Key_L, Qt.KeyboardModifier.ControlModifier)
QTest.keyClick(sel, Qt.Key.Key_P, Qt.KeyboardModifier.ControlModifier)
check(calls == ["frame", "frame", "pick"], f"щелчок, Ctrl+L, Ctrl+P: {calls}")
sel.close()

# --- весь экран: один крестик ----------------------------------------------------------------------------------
sel = selector(full=True)
check(sel._corner_rects() == [] and not sel.bar_close_rect.isEmpty(), "«весь экран»: один крестик, на панели")
sel.close()
sel = selector()
check(len(sel._corner_rects()) == 1 and sel.kept.contains(sel._corner_rects()[0]), "в рамке выделения крестик остался")
sel.close()

# --- русская раскладка: только при кириллице --------------------------------------------------------------------
check(layouts.parse_gnome_sources("[('xkb', 'us'), ('xkb', 'ru')]") is True, "GNOME: us+ru")
check(layouts.parse_gnome_sources("[('xkb', 'de'), ('ibus', 'libpinyin')]") is False, "GNOME: de и пиньинь")
check(layouts.parse_gnome_sources("@a(ss) []") is None and layouts.parse_gnome_sources("") is None, "GNOME: пусто")
check(layouts.parse_gnome_sources("[('xkb', 'us+rus')]") is True and layouts.parse_gnome_sources("[('xkb', 'rs+latin')]") is False,
      "GNOME: варианты")
check(layouts.parse_setxkbmap("rules: evdev\nlayout:     us,ua\nvariant:    ,\n") is True, "X11: us,ua")
check(layouts.parse_setxkbmap("layout:     de\n") is False and layouts.parse_setxkbmap("") is None, "X11: de и пусто")
check(layouts.parse_kxkbrc("[Layout]\nLayoutList=us,bg\nUse=true\n") is True, "KDE: us,bg")
check(layouts.parse_kxkbrc("[Layout]\nLayoutList=us,ru\nUse=false\n") is None and layouts.parse_kxkbrc("[Other]\n") is None,
      "KDE: выключено или нет раздела")
check(layouts.windows_handles_cyrillic([0x04090409, 0x04190419]) is True, "Windows: английская и русская")
check(layouts.windows_handles_cyrillic([0x04070407, 0x08040804]) is False, "Windows: немецкая и китайская")
check(layouts.windows_handles_cyrillic([0x04190409]) is True and layouts.windows_handles_cyrillic([]) is None,
      "Windows: русская раскладка при английском языке ввода; пусто")

from clipshot.settings import SettingsDialog   # noqa: E402

real = layouts.has_cyrillic
for lang, answer, shown in (("de", False, False), ("de", True, True), ("de", None, True), ("zh", False, False),
                            ("ru", False, True), ("uk", False, True), ("bg", False, True)):
    i18n.set_language(lang)
    layouts.has_cyrillic = lambda wait=0, a=answer: a
    dlg = SettingsDialog(dict(appmod.DEFAULTS, language=lang, hotkey_both_layouts=True))
    from PyQt6.QtWidgets import QLabel   # noqa: E402
    texts = " ".join(w.text() for w in dlg.findChildren(QLabel) if not dlg.both_layouts.isAncestorOf(w))
    check((not dlg.both_layouts.isHidden()) == shown and ("Alt+Ц" in texts) == shown,
          f"{lang}, кириллица {answer}: галочка и пример {'есть' if shown else 'скрыты'}")
    check(dlg.values()["hotkey_both_layouts"] is True, f"{lang}: значение настройки не меняется")
    dlg.deleteLater()
layouts.has_cyrillic = real
import time   # noqa: E402
real_detect = layouts.detect
layouts.detect = lambda: time.sleep(1.5) or True
layouts._known = None
started = time.monotonic()
check(layouts.has_cyrillic(0.2) is None and time.monotonic() - started < 0.8, "медленный ответ не задерживает окно")
layouts.detect = real_detect

# --- настройки: образцы цветов, «значок у часов», зелёная «ОК» ---------------------------------------------------
i18n.set_language("ru")
dlg = SettingsDialog(dict(appmod.DEFAULTS, language="ru"))
for key, button in dlg.colors.items():
    code = button.property("color").upper()
    check(not button.text() and code in button.toolTip() and code in button.accessibleName()
          and button.accessibleName() != code, f"{key}: образец без кода, код в подсказке и имени")
    check(button.focusPolicy() != Qt.FocusPolicy.NoFocus, f"{key}: образец доступен с клавиатуры")
for lang in i18n.LANGUAGE_NAMES:
    i18n.set_language(lang)
    joined = " ".join(i18n.tr(k) for k in ("settings.sec_tray", "settings.autostart"))
    check(not any(w in joined.lower() for w in ("трее", "треї", "tray", "bandeja", "zasobnik", "tepsi", "托盘",
                                                  "infobereich", "notification", "notifica", "системната")),
          f"{lang}: «значок у часов» без слова «трей»: {joined}")

# --- мелкое: значок PDF, «пикс.», списки и прокрутка --------------------------------------------------------------
from clipshot import icons, oznakomlenie, themes   # noqa: E402
from clipshot.settings import Combo, settings_style   # noqa: E402
from PyQt6.QtWidgets import QComboBox   # noqa: E402

a_img, b_img = (icons.icon(n).pixmap(48, 48).toImage() for n in ("print", "pdf"))
check(a_img != b_img and not icons.icon("pdf").isNull(), "у «Сохранить в PDF» свой значок, не принтер")
check(oznakomlenie.BY_ID["pdf"][2] == "pdf" and oznakomlenie.BY_ID["pechat"][2] == "print", "«Ознакомление»: значки разные")
for lang, unit in (("ru", "пикс."), ("uk", "пікс."), ("bg", "пикс."), ("en", "px"), ("de", "px")):
    i18n.set_language(lang)
    check(i18n.tr("common.px") == unit, f"{lang}: единица «{unit}»")
i18n.set_language("ru")
check("px" not in i18n.tr("forma.round_custom", r=5), "ru: в радиусе скругления нет «px»")
for theme in ("standard", "pro"):
    qss = settings_style(themes.tokens({"ui_theme": theme}))
    check("QScrollBar::handle:vertical" in qss and "QComboBox QAbstractItemView" in qss, f"{theme}: стиль списка и прокрутки")
    dlg = SettingsDialog(dict(appmod.DEFAULTS, language="ru", ui_theme=theme))
    dlg.show()
    settle()
    boxes = dlg.findChildren(QComboBox)
    check(boxes and all(isinstance(b, Combo) for b in boxes), f"{theme}: все списки настроек своего вида")
    box = dlg.tray_click
    box.showPopup()
    settle(5)
    view = box.view()
    img = view.viewport().grab().toImage()
    row = view.visualRect(box.model().index(1, 0))
    bg = img.pixelColor(row.right() - 3, row.center().y())
    ink = [img.pixelColor(x, y) for x in range(row.left() + 2, row.right() - 8) for y in range(row.top() + 4, row.bottom() - 4)]
    check(view.isVisible() and row.height() >= 30 and any(abs(c.lightness() - bg.lightness()) > 90 for c in ink),
          f"{theme}: список открывается и читается (строка {row.height()}, фон {bg.name()})")
    box.hidePopup()
    QTest.keyClick(box, Qt.Key.Key_Down)
    check(box.currentIndex() == 1, f"{theme}: список выбирается с клавиатуры")
    dlg.close()
    dlg.deleteLater()

# --- размер снимка внизу редактора: целиком, без единиц или никак, но не обрезанное число («640 × 30» вместо «640 × 300»)
from PyQt6.QtGui import QImage  # noqa: E402
from clipshot.editor import EditorWindow, InfoLabel  # noqa: E402

lab = InfoLabel()
full = "640 × 300 пикс."
lab.setText(full)
fm = QFontMetrics(lab.font())
bad, seen = [], set()
for w in range(1, fm.horizontalAdvance(full) + 20):
    lab.resize(w, 20)
    settle(1) if w % 40 == 0 else None
    lab._fit()
    seen.add(lab.shown())
    if lab.shown() not in (full, "640 × 300", "640×300", "") or fm.horizontalAdvance(lab.shown()) > max(w, 0):
        bad.append((w, lab.shown()))
check(not bad and {full, "640 × 300", "640×300", ""} <= seen, f"размер снимка: целиком, без единиц или пусто {bad[:3]}")
check(lab.text() == full and lab.toolTip() == "", "размер снимка: полный текст на месте, подсказка только когда не поместился")
lab.resize(30, 20)
lab._fit()
check(lab.toolTip() == full, "размер снимка не поместился: он во всплывающей подсказке")
lab.setText("Выделено: прямоугольник")
lab.resize(fm.horizontalAdvance("Выделено: прям"), 20)
lab._fit()
check(lab.shown().endswith("…") and lab.shown().startswith("Выд"), f"длинный текст кончается многоточием: {lab.shown()!r}")
ctx = appmod.Clipshot(app)
ctx.config.update(dict(appmod.DEFAULTS, auto_save=False, language="ru", tour_done=True, theme_chosen=True, novoe_enabled=False))
im = QImage(640, 300, QImage.Format.Format_RGB32)
im.fill(QColor("#ffffff"))
ed = EditorWindow(im, ctx)
ed.show()
settle(60)
shown = ed.info.shown()
check(shown in (full, "640 × 300", "640×300", "") and ed.info.text() == full, f"маленький снимок в редакторе: внизу {shown!r}")
ed.exported = True
ed.close()

if failures:
    print(f"ИТОГ: провалено {len(failures)}")
    sys.exit(1)
print("ИТОГ: все проверки пройдены")
