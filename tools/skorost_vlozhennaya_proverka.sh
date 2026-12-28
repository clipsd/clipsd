#!/bin/bash
# Проверка и замер дополнения ClipSD версии 4 (1.37: замороженный кадр кусками, снимок области, клавиша прямо в сокет) в
# отдельной безэкранной сессии GNOME Shell с тремя мониторами. Сессия человека не трогается: своя шина D-Bus, свои
# HOME, XDG_*, dconf и папка дополнений, root не нужен (как tools/okno_vlozhennaya_proverka.sh).
#
#   bash tools/skorost_vlozhennaya_proverka.sh [папка-для-проверки] [повторов замера, по умолчанию 10]
#
# Проверяет: права и правила файлов, чужой кадр, края; кадр из кусков равен снимку целиком, и при разных масштабах
# мониторов; AreaGrabber; Alt+W: сокет слушают, сокета нет, сокет мёртвый, своя команда. Замер: прежний Grab и новый
# путь попеременно (PROG=<собранная программа clipsd>: ещё и путь клавиши до сокета); на столе три окна с текстом.
# Числа ближе к настоящим, если в WALL дать картинку 6000x1440.
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"
T="${1:-$HOME/.cache/clipsd-work/skorost/$(date +%H%M%S)}"
N="${2:-10}"
PY="${PY:-$HOME/.cache/clipsd-work/r130/venv/bin/python}"
WALL="${WALL:-/usr/share/backgrounds/warty-final-ubuntu.png}"
mkdir -p "$T"/{home/.local/bin,cfg,cache,data/gnome-shell/extensions,run,out}
chmod 700 "$T/run"
EXT="$T/data/gnome-shell/extensions"
cp -r "$HERE/packaging/gnome-extension/clipsd@clipsd.github.io" "$EXT/"
glib-compile-schemas "$EXT/clipsd@clipsd.github.io/schemas"
mkdir -p "$EXT/skorost-test@local"
cat > "$EXT/skorost-test@local/metadata.json" <<'J'
{"uuid": "skorost-test@local", "name": "skorost test", "description": "test helper", "shell-version": ["45", "46", "47", "48", "49", "50"]}
J
cat > "$EXT/skorost-test@local/extension.js" <<'J'
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import System from 'system';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
const IFACE = `<node><interface name="local.SkorostTest">
  <method name="Env"><arg type="s" direction="in" name="k"/><arg type="s" direction="out" name="v"/></method>
  <method name="Key"><arg type="i" direction="in" name="code"/><arg type="b" direction="in" name="down"/></method>
  <method name="HideOverview"/>
  <method name="Gc"><arg type="d" direction="out" name="ms"/></method>
</interface></node>`;
export default class SkorostTest extends Extension {
    enable() {
        this._dbus = Gio.DBusExportedObject.wrapJSObject(IFACE, this);
        this._dbus.export(Gio.DBus.session, '/local/SkorostTest');
        this._kbd = Clutter.get_default_backend().get_default_seat()
            .create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
    }
    disable() {
        this._dbus?.unexport();
        this._dbus = this._kbd = null;
    }
    Env(k) {
        return GLib.getenv(k) ?? '';
    }
    Key(code, down) {
        this._kbd.notify_key(GLib.get_monotonic_time(), code, down ? Clutter.KeyState.PRESSED : Clutter.KeyState.RELEASED);
    }
    Gc() {
        const t = GLib.get_monotonic_time();
        System.gc();
        return (GLib.get_monotonic_time() - t) / 1000;
    }
    HideOverview() {
        Main.overview.hide();
    }
}
J
# запуск программы дополнением: вместо ClipSD строка в журнал
printf '#!/bin/bash\necho "$0 $*" >> "%s/out/launch.txt"\n' "$T" > "$T/home/.local/bin/clipsd"
cp "$T/home/.local/bin/clipsd" "$T/home/svoya-komanda"
chmod +x "$T/home/.local/bin/clipsd" "$T/home/svoya-komanda"
cat > "$T/okno.py" <<'J'
import random, sys
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk
random.seed(sys.argv[1])
words = "снимок экрана область монитор договор отчёт table window price order total sum 1250 3480 value note error".split()
app = Gtk.Application(application_id="local.skorost.okno" + sys.argv[1])
def activate(a):
    text = Gtk.TextView(monospace=True, editable=False, cursor_visible=False)
    text.get_buffer().set_text("\n".join(" ".join(random.choice(words) for _ in range(random.randint(3, 22))) for _ in range(120)))
    w = Gtk.ApplicationWindow(application=a, title="skorost " + sys.argv[1], child=Gtk.ScrolledWindow(child=text))
    w.set_default_size(1500, 1000)
    w.present()
app.connect("activate", activate)
app.run([])
J
cat > "$T/session.sh" <<J
#!/bin/bash
set -u
cd "$T"
gsettings set org.gnome.shell disable-user-extensions false
gsettings set org.gnome.shell enabled-extensions "['clipsd@clipsd.github.io', 'skorost-test@local']"
gsettings set org.gnome.shell welcome-dialog-last-shown-version '999'
gsettings set org.gnome.desktop.interface enable-animations false
gsettings set org.gnome.desktop.background picture-uri "file://$WALL"
gsettings set org.gnome.desktop.background picture-options spanned
gsettings --schemadir "$EXT/clipsd@clipsd.github.io/schemas" set org.gnome.shell.extensions.clipsd region-hotkey "['<Alt>0x19']"
gnome-shell --headless --wayland --virtual-monitor 2560x1440 --virtual-monitor 1720x1440 --virtual-monitor 1720x1440 \
  --wayland-display=wayland-skorost > "$T/out/shell.log" 2>&1 &
SHELL_PID=\$!
call() { gdbus call --session --dest org.gnome.Shell --object-path /local/SkorostTest --method local.SkorostTest."\$@"; }
for i in \$(seq 1 60); do call Env HOME > /dev/null 2>&1 && break; sleep 0.5; done
call HideOverview > /dev/null
export DISPLAY="\$(call Env DISPLAY | tr -d "(),'")" XAUTHORITY="\$(call Env XAUTHORITY | tr -d "(),'")"
WINDOWS=""
for k in 1 2 3; do
  WAYLAND_DISPLAY=wayland-skorost GDK_BACKEND=wayland GSK_RENDERER=cairo /usr/bin/python3 -I "$T/okno.py" \$k > /dev/null 2>&1 &
  WINDOWS="\$WINDOWS \$!"
  sleep 1
done
sleep 1
PROG="${PROG:-}" XDG_CURRENT_DESKTOP=GNOME XDG_SESSION_TYPE=wayland WAYLAND_DISPLAY=wayland-skorost QT_QPA_PLATFORM=xcb CLIPSD_LANG=ru \
  "$PY" -B "$HERE/tools/skorost_vlozhennaya_proverka.py" "$T" "$N" > "$T/out/itog.txt" 2>&1
echo "код \$?" >> "$T/out/itog.txt"
kill \$WINDOWS \$SHELL_PID 2>/dev/null
wait \$SHELL_PID 2>/dev/null
J
chmod +x "$T/session.sh"
env -i PATH=/usr/bin:/bin HOME="$T/home" XDG_CONFIG_HOME="$T/cfg" XDG_CACHE_HOME="$T/cache" XDG_DATA_HOME="$T/data" \
    XDG_RUNTIME_DIR="$T/run" LANG=C.UTF-8 timeout 500 dbus-run-session -- "$T/session.sh" > "$T/out/bus.log" 2>&1
echo "== итог: $T/out"
cat "$T/out/itog.txt"
grep -A3 "JS ERROR\|Extension clipsd" "$T/out/shell.log" | grep -v "File exists\|JS ERROR: Gio.IOErrorEnum: Error opening file" | head -20
