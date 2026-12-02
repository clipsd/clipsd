# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Разбор удобства 30.11.2026: ясные мелочи интерфейса.

1. Знакомство, шаг «Язык · Language»: название каждого языка видно целиком («Українська», «Português» обрезались
   в карточке шириной 400); остальные шаги прежней ширины.
2. Редактор, нижняя строка: подпись размера «900 × 520 px» не вытесняется подписями кнопок (в тёмном оформлении
   и на немецком от неё оставалось «900»).
3. «Ознакомление»: «Готово» и «Отложить ▾» одной высоты.
4. «Почта принята»: текст называет настоящие кнопки окна настроек («ОК», «Применить»), а не «Сохранить».
5. Ошибка сохранения в редакторе говорит, что снимок не потерян и что сделать; на всех 12 языках.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/obzor_ux_test.py
"""
import tmpclean  # noqa: F401  (временные папки этого теста убираются при его выходе)
import json
import os
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(here)
sys.path.insert(0, ROOT)
tmp = tempfile.mkdtemp(prefix="clipsd-obzorux-")
for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
    os.environ[name] = os.path.join(tmp, name)
_cfg = os.path.join(tmp, "screen.json")
with open(_cfg, "w", encoding="utf-8") as _f:
    json.dump({"screens": [{"name": "demo", "x": 0, "y": 0, "width": 1600, "height": 1000,
                            "logicalDpi": 96, "logicalBaseDpi": 96}]}, _f)
os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=" + _cfg
os.environ.pop("CLIPSD_LANG", None)

from PyQt6.QtCore import QPoint  # noqa: E402
from PyQt6.QtGui import QFont, QFontMetrics  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
app.setQuitOnLastWindowClosed(False)
from clipshot import app as appmod, i18n, themes  # noqa: E402
from clipshot.editor import EditorWindow  # noqa: E402
from clipshot.i18n import tr  # noqa: E402

failures = []


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def settle(n=6):
    for _ in range(n):
        app.processEvents()
        QTest.qWait(15)


class Ctx:
    def __init__(self, theme):
        self.config = dict(appmod.DEFAULTS, tour_done=True, theme_chosen=True, ui_theme=theme)
        self.icon = appmod.make_icon()

    def copy_image(self, image):
        pass

    def notify(self, text):
        pass

    def save_config(self):
        pass


def editor(theme):
    ctx = Ctx(theme)
    themes.apply_app(app, ctx.config)
    ed = EditorWindow(appmod.demo_image(), ctx, QPoint(20, 20))
    ed.present()
    settle(10)
    return ed


def close(ed):
    ed.canvas.modified, ed.exported = False, True
    ed.close()
    settle()


# --- 1 и 2: знакомство и нижняя строка -------------------------------------------------------------------------
for lang in ("ru", "de", "zh"):
    i18n.set_language(lang)
    for theme in ("standard", "pro"):
        ed = editor(theme)
        name = f"{lang}, {'светлое' if theme == 'standard' else 'тёмное'}"
        for width in (ed.width(), 1000, 1200):
            ed.resize(width, ed.height())
            settle(6)
            info = ed.info
            need = info.fontMetrics().horizontalAdvance(info.text())
            check(info.isVisible() and info.width() >= need,
                  f"{name}, окно {width}: подпись размера целиком «{info.text()}» ({info.width()} из {need})")
        ed.start_tour(language=True)
        settle(8)
        tour = ed.tour
        cut = []
        for code, button in tour.lang_buttons.items():
            font = QFont(button.font())
            font.setBold(True)
            text_w = QFontMetrics(font).horizontalAdvance(button.text())
            if button.width() < text_w + button.iconSize().width() + 8:
                cut.append(f"{button.text()} ({button.width()} < {text_w + button.iconSize().width() + 8})")
        check(not cut, f"{name}: шаг языка, названия языков не обрезаны {cut or ''}")
        lang_w = tour.card.width()
        tour.forward()
        settle(4)
        check(tour.card.width() == 400 and lang_w >= 400, f"{name}: шаг языка {lang_w}, следующий шаг прежние 400 ({tour.card.width()})")
        tour.finish()
        close(ed)

# --- 3: «Ознакомление» -------------------------------------------------------------------------------------------
i18n.set_language("ru")
from clipshot import oznakomlenie  # noqa: E402

a = appmod.Clipshot(app)
a.notify = lambda *_x: None
a.config.update(dict(language="ru", tour_done=True, theme_chosen=True))
a.save_config = lambda: None
for theme in ("standard", "pro"):
    a.config["ui_theme"] = theme
    themes.apply_app(app, a.config)
    win = oznakomlenie.open_window(a)
    settle(10)
    check(abs(win.done_button.height() - win.snooze_button.height()) <= 1,
          f"«Ознакомление» ({theme}): «Готово» {win.done_button.height()} и «Отложить» {win.snooze_button.height()} одной высоты")
    win.close()
    settle()

# --- 4 и 5: тексты на 12 языках -----------------------------------------------------------------------------------
for lang in i18n.LANGUAGES:
    i18n.set_language(lang)
    text = tr("settings.email_ok")
    check(tr("settings.ok") in text and tr("settings.apply") in text,
          f"{lang}: «Почта принята» называет кнопки «{tr('settings.ok')}» и «{tr('settings.apply')}»")
    err = tr("editor.save_error", path="/x/a.png")
    check("/x/a.png" in err and len(err.split("\n\n")) == 2 and len(err.split("\n\n")[1]) > 40,
          f"{lang}: ошибка сохранения с советом, что сделать")
    check("—" not in err and "—" not in text and "/x/a.png" in tr("app.save_failed", path="/x/a.png"),
          f"{lang}: новые строки без длинных тире, путь подставляется")

print("ИТОГ: " + ("все проверки пройдены" if not failures else f"провалов: {len(failures)}"))
from clipshot.exitutil import quick_exit  # noqa: E402
quick_exit(1 if failures else 0)
