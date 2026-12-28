#!/bin/bash
# Живая проверка длинного снимка (1.37) в отдельной безэкранной сессии GNOME Shell: настоящее дополнение ClipSD, окно
# GTK с длинным текстом, мышь обводит область, колесо крутит, Alt+W начинает и заканчивает. Готовый снимок сверяется с
# тем, что показывало окно. Сессия человека не трогается (как tools/skorost_vlozhennaya_proverka.sh).
#
#   [MON="1920x1080 1280x1024"] [SCALE=2] bash tools/dlinnyy_vlozhennaya_proverka.sh [папка-для-проверки]
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"
T="${1:-$HOME/.cache/clipsd-work/dlinnyy/$(date +%H%M%S)}"
PY="${PY:-$HOME/.cache/clipsd-work/r130/venv/bin/python}"
MON="${MON:-1920x1080}"
mkdir -p "$T"/{home/.local/bin,cfg,cache,data/gnome-shell/extensions,run,out}
chmod 700 "$T/run"
EXT="$T/data/gnome-shell/extensions"
cp -r "$HERE/packaging/gnome-extension/clipsd@clipsd.github.io" "$EXT/"
glib-compile-schemas "$EXT/clipsd@clipsd.github.io/schemas"
mkdir -p "$EXT/dlinnyy-test@local"
cat > "$EXT/dlinnyy-test@local/metadata.json" <<'J'
{"uuid": "dlinnyy-test@local", "name": "dlinnyy test", "description": "test helper", "shell-version": ["45", "46", "47", "48", "49", "50"]}
J
cat > "$EXT/dlinnyy-test@local/extension.js" <<'J'
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
const IFACE = `<node><interface name="local.DlinnyyTest">
  <method name="Env"><arg type="s" direction="in" name="k"/><arg type="s" direction="out" name="v"/></method>
  <method name="Key"><arg type="i" direction="in" name="code"/><arg type="b" direction="in" name="down"/></method>
  <method name="Move"><arg type="d" direction="in" name="x"/><arg type="d" direction="in" name="y"/></method>
  <method name="Button"><arg type="b" direction="in" name="down"/></method>
  <method name="Wheel"><arg type="b" direction="in" name="down"/></method>
  <method name="Frame"><arg type="s" direction="in" name="title"/><arg type="s" direction="out" name="rect"/></method>
  <method name="Focus"><arg type="s" direction="out" name="title"/></method>
  <method name="HideOverview"/>
</interface></node>`;
export default class DlinnyyTest extends Extension {
    enable() {
        this._dbus = Gio.DBusExportedObject.wrapJSObject(IFACE, this);
        this._dbus.export(Gio.DBus.session, '/local/DlinnyyTest');
        const seat = Clutter.get_default_backend().get_default_seat();
        this._kbd = seat.create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
        this._mouse = seat.create_virtual_device(Clutter.InputDeviceType.POINTER_DEVICE);
    }
    disable() {
        this._dbus?.unexport();
        this._dbus = this._kbd = this._mouse = null;
    }
    Env(k) {
        return GLib.getenv(k) ?? '';
    }
    Key(code, down) {
        this._kbd.notify_key(GLib.get_monotonic_time(), code, down ? Clutter.KeyState.PRESSED : Clutter.KeyState.RELEASED);
    }
    Move(x, y) {
        this._mouse.notify_absolute_motion(GLib.get_monotonic_time(), x, y);
    }
    Button(down) {
        this._mouse.notify_button(GLib.get_monotonic_time(), Clutter.BUTTON_PRIMARY,
            down ? Clutter.ButtonState.PRESSED : Clutter.ButtonState.RELEASED);
    }
    Wheel(down) {
        this._mouse.notify_discrete_scroll(GLib.get_monotonic_time(),
            down ? Clutter.ScrollDirection.DOWN : Clutter.ScrollDirection.UP, Clutter.ScrollSource.WHEEL);
    }
    Frame(title) {
        for (const a of global.get_window_actors()) {
            if (a.meta_window.get_title() === title) {
                const r = a.meta_window.get_frame_rect();
                return JSON.stringify([r.x, r.y, r.width, r.height]);
            }
        }
        return '';
    }
    Focus() {
        return global.display.focus_window?.get_title() ?? '';
    }
    HideOverview() {
        Main.overview.hide();
    }
}
J
cat > "$T/okno.py" <<'J'
import random, sys
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk
random.seed(7)
words = "лампа стол окно дорога река берег письмо чашка мост поле ветер книга полка утро вечер карта парус сахар".split()
app = Gtk.Application(application_id="local.dlinnyy.okno")
def activate(a):
    text = Gtk.TextView(editable=False, cursor_visible=False, left_margin=30, top_margin=20)
    text.get_buffer().set_text("\n".join(" ".join(random.choice(words) for _ in range(random.randint(2, 11))) for _ in range(500)))
    scroll = Gtk.ScrolledWindow(child=text, overlay_scrolling=False)
    def moved(adj):
        with open(sys.argv[1], "w") as f:
            f.write(str(adj.get_value()))
    scroll.get_vadjustment().connect("value-changed", moved)
    w = Gtk.ApplicationWindow(application=a, title="Страница", child=scroll)
    w.set_default_size(int(sys.argv[2]), int(sys.argv[3]))
    w.present()
app.connect("activate", activate)
app.run([])
J
MONITORS=""
for m in $MON; do MONITORS="$MONITORS --virtual-monitor $m"; done
cat > "$T/session.sh" <<J
#!/bin/bash
set -u
cd "$T"
gsettings set org.gnome.shell disable-user-extensions false
gsettings set org.gnome.shell enabled-extensions "['clipsd@clipsd.github.io', 'dlinnyy-test@local']"
gsettings set org.gnome.shell welcome-dialog-last-shown-version '999'
gsettings set org.gnome.mutter center-new-windows true
gsettings --schemadir "$EXT/clipsd@clipsd.github.io/schemas" set org.gnome.shell.extensions.clipsd region-hotkey "['<Alt>0x19']"
gnome-shell --headless --wayland $MONITORS --wayland-display=wayland-dlinnyy > "$T/out/shell.log" 2>&1 &
SHELL_PID=\$!
call() { gdbus call --session --dest org.gnome.Shell --object-path /local/DlinnyyTest --method local.DlinnyyTest."\$@"; }
for i in \$(seq 1 60); do call Env HOME > /dev/null 2>&1 && break; sleep 0.5; done
call HideOverview > /dev/null
export DISPLAY="\$(call Env DISPLAY | tr -d "(),'")" XAUTHORITY="\$(call Env XAUTHORITY | tr -d "(),'")"
WAYLAND_DISPLAY=wayland-dlinnyy GDK_BACKEND=wayland GSK_RENDERER=cairo /usr/bin/python3 -I "$T/okno.py" "$T/out/adj.txt" \
  ${WIN:-1100 760} > "$T/out/okno.log" 2>&1 &
WINDOW=\$!
sleep 2
XDG_CURRENT_DESKTOP=GNOME XDG_SESSION_TYPE=wayland WAYLAND_DISPLAY=wayland-dlinnyy QT_QPA_PLATFORM=xcb CLIPSD_LANG=ru \
  QT_SCALE_FACTOR=1 "$PY" -B "$HERE/tools/dlinnyy_vlozhennaya_proverka.py" "$T" > "$T/out/itog.txt" 2>&1
echo "код \$?" >> "$T/out/itog.txt"
kill \$WINDOW \$SHELL_PID 2>/dev/null
wait \$SHELL_PID 2>/dev/null
J
chmod +x "$T/session.sh"
env -i PATH=/usr/bin:/bin HOME="$T/home" XDG_CONFIG_HOME="$T/cfg" XDG_CACHE_HOME="$T/cache" XDG_DATA_HOME="$T/data" \
    XDG_RUNTIME_DIR="$T/run" LANG=C.UTF-8 timeout 300 dbus-run-session -- "$T/session.sh" > "$T/out/bus.log" 2>&1
echo "== итог: $T/out"
cat "$T/out/itog.txt"
grep -A3 "JS ERROR\|Extension clipsd" "$T/out/shell.log" | grep -v "File exists\|JS ERROR: Gio.IOErrorEnum: Error opening file" | head -20
