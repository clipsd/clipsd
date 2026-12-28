# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""1.37: каждый метод, который класс зовёт через self, на самом деле есть.

Поводом стала пропажа _show_ext_card: функцию удалили вместе с соседним кодом, вызовы остались, кнопки «Обновить» и
«Заменить» дополнение GNOME молча не работали с 1.36.0 по 1.36.4. Тесты подставляли свою функцию и пропажи не видели.

Проверка без запуска программы: разбор исходников, вызовы self.имя(...) сверяются с настоящим классом (с его
родителями) и с полями, которые класс присваивает сам себе."""
import ast
import importlib
import inspect
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FAILS = []


def check(ok, text):
    print(("ok   " if ok else "FAIL ") + text)
    if not ok:
        FAILS.append(text)


from PyQt6.QtWidgets import QApplication  # noqa: E402
qapp = QApplication(sys.argv[:1])

SKIP = {"__main__"}
classes = calls = 0
lost = []
trees = {p.stem: ast.parse(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "clipshot").glob("*.py"))}
# поля, которые кто-то присваивает снаружи (selector.lang_ctx = ..., window.on_pending = ...)
outside = {t.attr for tree in trees.values() for n in ast.walk(tree) if isinstance(n, (ast.Assign, ast.AnnAssign))
           for t in (n.targets if isinstance(n, ast.Assign) else [n.target]) for t in ast.walk(t)
           if isinstance(t, ast.Attribute) and isinstance(t.ctx, ast.Store)}
for name, tree in trees.items():
    if name in SKIP:
        continue
    try:
        module = importlib.import_module(f"clipshot.{name}")
    except Exception as exc:   # noqa: BLE001 - модуль другой системы (Windows)
        print(f"     {name}: не загружается здесь ({type(exc).__name__}), пропущен")
        continue
    mixed = [c for m in list(sys.modules.values()) if getattr(m, "__name__", "").startswith("clipshot.")
             for c in vars(m).values() if inspect.isclass(c)]
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        cls = getattr(module, node.name, None)
        if not inspect.isclass(cls):
            continue
        classes += 1
        users = [c for c in mixed if c is not cls and issubclass(c, cls)]   # примесь зовёт методы класса, куда её вмешали
        for call in ast.walk(node):
            f = getattr(call, "func", None) if isinstance(call, ast.Call) else None
            if not (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "self"):
                continue
            calls += 1
            if hasattr(cls, f.attr) or f.attr in outside or any(hasattr(c, f.attr) for c in users):
                continue
            lost.append(f"{name}.py:{call.lineno} {node.name}.{f.attr}")
check(classes > 100 and calls > 3000, f"разобрано классов {classes}, вызовов через self {calls}")
check(not lost, "все методы на месте" if not lost else "нет методов: " + "; ".join(lost[:20]))

from clipshot import app, dialogs  # noqa: E402
seen = []


def fake_exec(self):
    seen.append(self)
    self.choice = "primary"
    return 1


real = dialogs.MessageCard.exec
dialogs.MessageCard.exec = fake_exec
try:
    got = app.Clipshot._show_ext_card(object(), "Заголовок", "Текст", "info", secondary="Не сейчас", primary="Заменить")
finally:
    dialogs.MessageCard.exec = real
check(got == "primary" and len(seen) == 1, "карточка дополнения открывается настоящая и отвечает, какая кнопка нажата")

print("ВСЁ ХОРОШО" if not FAILS else f"ИТОГ: ошибок {len(FAILS)}")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
