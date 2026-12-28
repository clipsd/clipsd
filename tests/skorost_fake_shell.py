# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Поддельный GNOME Shell с дополнением ClipSD разных версий для tests/skorost137_test.py (не тест сам по себе).

Работает только на частной шине проверки (dbus-run-session теста). Запускается системным python3 с PyGObject и
GdkPixbuf. FAKE_VERSION: 2 (только Grab), 3 (ещё ListWindows, GrabWindow), 4 (ещё Freeze, GrabFrozen, Release,
GrabArea, ListMonitors), 0 (имя занято, дополнения нет). FAKE_DESK: PNG всего стола. FAKE_MONITORS: JSON мониторов.
FAKE_LOG: журнал вызовов. FAKE_PLAN: JSON-файл, читается при каждом куске: {"tile_ms": пауза на кусок,
"cut": сколько следующих кусков записать наполовину, "refuse": на сколько следующих ответить false,
"freeze_ms": пауза Freeze, "freeze_bad": 1, если вместо кадра ответить пустым}. Куски идут по одному, срочный вперёд очереди, как у настоящего дополнения."""
import json
import os

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gio, GLib  # noqa: E402

version = int(os.environ.get("FAKE_VERSION", "4"))
desk = GdkPixbuf.Pixbuf.new_from_file(os.environ["FAKE_DESK"])
monitors = json.loads(os.environ["FAKE_MONITORS"])
plan_path = os.environ["FAKE_PLAN"]
log = open(os.environ["FAKE_LOG"], "a", buffering=1, encoding="utf-8")
used = {"cut": 0, "refuse": 0}
state = {"id": None, "n": 0, "busy": False}
queue = []

M = '<method name="{}">{}</method>'
OUT_B = '<arg type="b" direction="out" name="ok"/>'
OUT_S = '<arg type="s" direction="out" name="json"/>'


def args(sig):
    return "".join(f'<arg type="{c}" direction="in" name="a{i}"/>' for i, c in enumerate(sig))


METHODS = [M.format("OpenScreencast", ""), M.format("Grab", args("s") + OUT_B)]
if version >= 3:
    METHODS += [M.format("ListWindows", OUT_S), M.format("GrabWindow", args("ss") + OUT_B)]
if version >= 4:
    METHODS += [M.format("ListMonitors", OUT_S), M.format("Freeze", OUT_S), M.format("GrabFrozen", args("siiiibs") + OUT_B),
                M.format("Release", args("s")), M.format("GrabArea", args("iiiis") + OUT_B)]
XML = f'<node><interface name="org.gnome.Shell.Extensions.ClipSD">{"".join(METHODS)}</interface></node>'


def plan(key):
    try:
        with open(plan_path, encoding="utf-8") as f:
            return json.load(f).get(key, 0)
    except (OSError, ValueError):
        return 0


def note(text):
    log.write(text + "\n")


def cut_out(rect, path):
    """Кусок стола в новый файл; по плану недописанный."""
    ok, data = desk.new_subpixbuf(*rect).save_to_bufferv("png", [], [])
    if used["cut"] < plan("cut"):
        used["cut"] += 1
        data = data[:len(data) // 2]
        note("недописан")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def next_tile():
    if state["busy"] or not queue:
        return
    state["busy"] = True
    rect, path, inv = queue.pop(0)

    def finish():
        state["busy"] = False
        ok = used["refuse"] >= plan("refuse")
        if ok:
            cut_out(rect, path)
            note(f"готов {rect}")
        else:
            used["refuse"] += 1
        inv.return_value(GLib.Variant("(b)", (ok,)))
        next_tile()
        return False
    GLib.timeout_add(plan("tile_ms") or 1, finish)


def drop():
    state["id"] = None
    for _rect, _path, inv in queue:
        inv.return_value(GLib.Variant("(b)", (False,)))
    queue.clear()


def on_call(_conn, _sender, _path, _iface, method, params, inv):
    a = params.unpack()
    note(f"{method} {json.dumps(a[:-1] if method.startswith('Grab') else a, ensure_ascii=False)}")
    if method == "Freeze":
        def frozen():
            drop()
            if plan("freeze_bad"):
                inv.return_value(GLib.Variant("(s)", ("",)))
                return False
            state["n"] += 1
            state["id"] = f"k{state['n']}"
            inv.return_value(GLib.Variant("(s)", (json.dumps({
                "version": version, "id": state["id"], "width": desk.get_width(), "height": desk.get_height(),
                "parallel": 1}),)))
            return False
        GLib.timeout_add(plan("freeze_ms") or 1, frozen)
    elif method == "GrabFrozen":
        frame, x, y, w, h, urgent, path = a
        if frame != state["id"]:
            inv.return_value(GLib.Variant("(b)", (False,)))
            return
        queue.insert(0, ([x, y, w, h], path, inv)) if urgent else queue.append(([x, y, w, h], path, inv))
        next_tile()
    elif method == "Release":
        if a[0] == state["id"]:
            drop()
        inv.return_value(None)
    elif method == "GrabArea":
        def area():
            cut_out(a[:4], a[4])
            inv.return_value(GLib.Variant("(b)", (True,)))
            return False
        GLib.timeout_add(plan("tile_ms") or 1, area)
    elif method == "Grab":
        cut_out([0, 0, desk.get_width(), desk.get_height()], a[0])
        inv.return_value(GLib.Variant("(b)", (True,)))
    elif method in ("ListMonitors", "ListWindows"):
        data = {"monitors": monitors}
        if method == "ListWindows":
            data["windows"] = []
        if version >= 4:
            data["version"] = version
        inv.return_value(GLib.Variant("(s)", (json.dumps(data),)))
    else:
        inv.return_value(None)


def on_bus(conn, _name):
    if version:
        info = Gio.DBusNodeInfo.new_for_xml(XML)
        conn.register_object("/org/gnome/Shell/Extensions/ClipSD", info.interfaces[0], on_call, None, None)


Gio.bus_own_name(Gio.BusType.SESSION, "org.gnome.Shell", Gio.BusNameOwnerFlags.NONE, on_bus,
                 lambda *_a: print("READY", flush=True), None)
GLib.MainLoop().run()
