// ClipSD: горячие клавиши. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко). SPDX-License-Identifier: GPL-3.0-or-later
// Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
//
// Обычное сочетание GNOME хранит одну клавишу, и Alt+W при русской раскладке не срабатывает, если раскладку
// переключает не GNOME (Alt+Shift через xkb). Два отдельных сочетания на одну клавишу перебивают друг друга.
// Поэтому ClipSD пишет сюда сочетание кодом физической клавиши («<Alt>0x19» = клавиша W), оно не зависит от раскладки.
import GdkPixbuf from 'gi://GdkPixbuf';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import System from 'system';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const VERSION = 4;   // то же число в metadata.json: программа по нему видит, что дополнение старое (windows.py)
// Клавиша: ключ настроек, команда в сокет работающей программы (clipshot/ipc.py), параметр запуска программы
const KEYS = [['region-hotkey', 'region', '--region'], ['full-hotkey', 'full', '--full']];
const SOCKET = 'clipsd.sock';   // ipc.py, SOCKET_NAME: канал установленной программы в XDG_RUNTIME_DIR
const FRAME_TTL = 30;           // с: столько живёт кадр Freeze, если программа не отпустила его сама (Release)
const MAX_TILES = 256;          // кусков кадра в очереди, больше отказ
const MAX_AREAS = 4;            // областей GrabArea в работе одновременно: дальше отказ, а не гора картинок в памяти
const SWEEP_BYTES = 128 << 20;  // отпущенных кадров и окон накопилось столько: их память освобождается сразу (_sweepLater)
const SWEEP_WAIT = 2;           // с: и не раньше, чем через столько, чтобы не мешать выделению области
const SCREENCAST = 1;   // UIMode.SCREENCAST в ui/screenshot.js (GNOME 44+)
const WINDOW_TYPES = [Meta.WindowType.NORMAL, Meta.WindowType.DIALOG, Meta.WindowType.MODAL_DIALOG];

// Окно, которое ClipSD показывает в списке и может снять: обычное окно текущего рабочего стола (как Alt+Tab).
function listable(w, ws) {
    return !w.is_override_redirect() && !w.skip_taskbar && WINDOW_TYPES.includes(w.get_window_type()) &&
        w.located_on_workspace(ws);
}

// Сколько кусков кадра сжимать разом. С gdk-pixbuf 2.43 PNG в Shell пишет glycin, и все записи идут строго по одной
// (замер 28.12.2026, GNOME 50.1: восемь кусков разом не быстрее одного целого). Там в работе держатся два: один
// сжимается, второй готов сразу за ним, а срочный кусок не ждёт длинной очереди. Прежний gdk-pixbuf сжимает каждый
// кусок в своём потоке.
function parallelJobs() {
    if (GdkPixbuf.PIXBUF_MAJOR > 2 || GdkPixbuf.PIXBUF_MINOR >= 43)
        return 2;
    return Math.min(8, Math.max(2, GLib.get_num_processors()));
}

// Команда в сокет работающей программы, как ipc.send(): байты команды без перевода строки, ответа нет, соединение
// закрывается. Всё асинхронно, Shell не ждёт. done(true): команда ушла; done(false): сокета нет, никто не слушает или
// запись не удалась, то есть программа ничего не получила, и её можно запустить без риска второго срабатывания.
function sendCommand(path, text, done) {
    const client = new Gio.SocketClient({timeout: 1, enable_proxy: false});
    client.connect_async(Gio.UnixSocketAddress.new(path), null, (_c, res) => {
        let conn;
        try {
            conn = client.connect_finish(res);
        } catch (e) {
            done(false);   // программа не запущена: обычное дело, в журнал не пишется
            return;
        }
        const bytes = new GLib.Bytes(new TextEncoder().encode(text));
        conn.get_output_stream().write_bytes_async(bytes, GLib.PRIORITY_DEFAULT, null, (out, r) => {
            let ok = false;
            try {
                ok = out.write_bytes_finish(r) === bytes.get_size();
            } catch (e) {
                logError(e, 'ClipSD: команда не передана в сокет');
            }
            conn.close_async(GLib.PRIORITY_DEFAULT, null, (c, r2) => {
                try {
                    c.close_finish(r2);
                } catch (e) {
                    // соединение уже закрыто программой
                }
            });
            done(ok);
        });
    });
}

// Файл снимка только новый (create: O_CREAT|O_EXCL, права 0600): существующий файл не перезаписывается, по ссылке
// запись не идёт (O_EXCL на ссылке даёт «файл есть»). write(stream) возвращает обещание. Не вышло: свой недописанный
// файл убирается. Ответ true, только когда файл записан и закрыт.
async function writeNew(path, what, write) {
    const file = Gio.File.new_for_path(path);
    let stream;
    try {
        stream = file.create(Gio.FileCreateFlags.PRIVATE, null);
    } catch (e) {
        logError(e, `ClipSD: файл снимка не создан (${what})`);
        return false;
    }
    try {
        await write(stream);
        stream.close(null);
        return true;
    } catch (e) {
        logError(e, `ClipSD: снимок не сделан (${what})`);
    }
    try {
        stream.close(null);
    } catch (e) {
        // поток уже закрыт
    }
    try {
        file.delete(null);
    } catch (e) {
        // файла уже нет
    }
    return false;
}

function monitorList() {
    return Main.layoutManager.monitors.map(m => ({
        index: m.index, x: m.x, y: m.y, w: m.width, h: m.height, scale: global.display.get_monitor_scale(m.index),
    }));
}

// ClipSD вызывает OpenScreencast по кнопке «Запись видео»: открывается встроенная запись экрана GNOME
const IFACE = `<node>
  <interface name="org.gnome.Shell.Extensions.ClipSD">
    <method name="OpenScreencast"/>
    <method name="Grab">
      <arg type="s" direction="in" name="path"/>
      <arg type="b" direction="out" name="ok"/>
    </method>
    <method name="ListWindows">
      <arg type="s" direction="out" name="json"/>
    </method>
    <method name="GrabWindow">
      <arg type="s" direction="in" name="id"/>
      <arg type="s" direction="in" name="path"/>
      <arg type="b" direction="out" name="ok"/>
    </method>
    <method name="ListMonitors">
      <arg type="s" direction="out" name="json"/>
    </method>
    <method name="Freeze">
      <arg type="s" direction="out" name="json"/>
    </method>
    <method name="GrabFrozen">
      <arg type="s" direction="in" name="id"/>
      <arg type="i" direction="in" name="x"/>
      <arg type="i" direction="in" name="y"/>
      <arg type="i" direction="in" name="w"/>
      <arg type="i" direction="in" name="h"/>
      <arg type="b" direction="in" name="urgent"/>
      <arg type="s" direction="in" name="path"/>
      <arg type="b" direction="out" name="ok"/>
    </method>
    <method name="Release">
      <arg type="s" direction="in" name="id"/>
    </method>
    <method name="GrabArea">
      <arg type="i" direction="in" name="x"/>
      <arg type="i" direction="in" name="y"/>
      <arg type="i" direction="in" name="w"/>
      <arg type="i" direction="in" name="h"/>
      <arg type="s" direction="in" name="path"/>
      <arg type="b" direction="out" name="ok"/>
    </method>
  </interface>
</node>`;

export default class ClipSDHotkeys extends Extension {
    enable() {
        this._settings = this.getSettings();
        this._frame = null;   // кадр Freeze: {id, texture, width, height, timer, watch}
        this._frames = 0;
        this._waste = 0;      // байт в отпущенных кадрах, память которых ещё не освобождена
        this._sweep = 0;      // таймер _sweepLater
        // Своя на каждое включение: записи, начатые до выключения (GNOME выключает дополнения при каждой блокировке
        // экрана), заканчиваются в прежней и новых счётчиков не портят. null: дополнение выключено.
        // tiles: куски кадра, ждущие очереди {texture, rect, path, done}; active: кусков в работе; areas: областей
        this._work = {tiles: [], active: 0, areas: 0};
        for (const [key, command, flag] of KEYS) {
            Main.wm.addKeybinding(key, this._settings, Meta.KeyBindingFlags.IGNORE_AUTOREPEAT,
                Shell.ActionMode.NORMAL | Shell.ActionMode.OVERVIEW | Shell.ActionMode.POPUP,
                () => this._run(command, flag));
        }
        this._dbus = Gio.DBusExportedObject.wrapJSObject(IFACE, this);
        this._dbus.export(Gio.DBus.session, '/org/gnome/Shell/Extensions/ClipSD');
    }

    OpenScreencast() {
        Main.screenshotUI.open(SCREENCAST).catch(e => logError(e, 'ClipSD: запись экрана не открылась'));
    }

    // GNOME 50 больше не пускает org.gnome.Screenshot к org.gnome.Shell.Screenshot, а портал без фокуса
    // не показывает запрос доступа. Снимок всего стола делает само расширение (оно внутри Shell) в PNG-файл.
    // С версии 4 программа зовёт Freeze и GrabFrozen, а Grab остаётся для прежних версий программы и как запасной путь.
    // Файл только новый, по ссылке метод не идёт (writeNew), как и у остальных методов (проверка 1.33).
    GrabAsync([path], invocation) {
        writeNew(path, 'стол', stream => new Shell.Screenshot().screenshot(false, stream))
            .then(ok => invocation.return_value(new GLib.Variant('(b)', [ok])));
    }

    // Снимок стола с версии 4 (1.37). Почти всё время Grab занимает сжатие PNG всего стола. Freeze копирует готовый
    // кадр в видеопамяти (единицы миллисекунд, один момент времени на все мониторы) и сразу отвечает, а программа
    // просит его кусками: GrabFrozen сжимает только указанный кусок, срочный (urgent) встаёт в начало очереди. Очередь
    // живёт здесь, а не в программе: занятое окно программы не тормозит сжатие. Сырые пиксели Shell дополнению не
    // отдаёт: Cogl.Texture.get_data и Stage.paint_to_buffer пишут в копию массива, которую GJS тут же выбрасывает,
    // поэтому остаётся PNG от Shell.Screenshot.
    // Кадр один на всех: новый Freeze заменяет прежний, id не даёт смешать куски разных кадров.
    // x, y, w, h у GrabFrozen в точках кадра (width, height ответа). Масштаб кадра как у Grab: наибольший среди мониторов.
    FreezeAsync(_params, invocation) {
        const work = this._work, owner = invocation.get_sender();
        new Shell.Screenshot().screenshot_stage_to_content().then(([content]) => {
            if (work !== this._work) {   // экран заблокировали, пока кадр копировался: дополнение выключено
                invocation.return_value(new GLib.Variant('(s)', ['{}']));
                return;
            }
            const texture = content.get_texture();
            this._dropFrame();
            const id = `${GLib.get_monotonic_time()}-${++this._frames}`;
            const width = texture.get_width(), height = texture.get_height();
            const timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, FRAME_TTL, () => {
                if (this._frame?.id === id)
                    this._forgetFrame();   // куски, которые уже в очереди, держат кадр сами
                return GLib.SOURCE_REMOVE;
            });
            // программа упала или её закрыли: остальные куски никому не нужны, их файлы убрать было бы некому
            const watch = Gio.bus_watch_name_on_connection(Gio.DBus.session, owner, Gio.BusNameWatcherFlags.NONE, null,
                () => this.Release(id));
            this._frame = {id, texture, width, height, timer, watch};
            const answer = {version: VERSION, id, width, height, parallel: parallelJobs()};
            invocation.return_value(new GLib.Variant('(s)', [JSON.stringify(answer)]));
        }).catch(e => {
            logError(e, 'ClipSD: кадр стола не получен');
            invocation.return_value(new GLib.Variant('(s)', ['{}']));
        });
    }

    GrabFrozenAsync([id, x, y, w, h, urgent, path], invocation) {
        const done = ok => invocation.return_value(new GLib.Variant('(b)', [ok]));
        const f = this._frame, tiles = this._work?.tiles;
        if (f?.id !== id || x < 0 || y < 0 || w < 1 || h < 1 || x + w > f.width || y + h > f.height ||
            tiles.length >= MAX_TILES) {
            done(false);
            return;
        }
        const tile = {texture: f.texture, rect: [x, y, w, h], path, done};
        if (urgent)
            tiles.unshift(tile);
        else
            tiles.push(tile);
        this._nextTile(this._work);
    }

    _nextTile(work) {
        while (work.tiles.length && work.active < parallelJobs()) {
            const {texture, rect, path, done} = work.tiles.shift();
            work.active++;
            writeNew(path, 'кусок кадра', stream => Shell.Screenshot.composite_to_stream(
                texture, ...rect, 1, null, 0, 0, 1, stream)).then(ok => {
                work.active--;
                done(ok);
                this._nextTile(work);
            });
        }
    }

    // Программа получила всё, что хотела (или человек закрыл выделение): видеопамять кадра свободна, куски, до которых
    // очередь не дошла, не сжимаются
    Release(id) {
        if (this._frame?.id === id)
            this._dropFrame();
    }

    _dropFrame() {
        if (this._frame) {
            GLib.source_remove(this._frame.timer);
            this._forgetFrame();
        }
        for (const tile of this._work.tiles.splice(0))
            tile.done(false);
    }

    _forgetFrame() {
        Gio.bus_unwatch_name(this._frame.watch);
        const pixels = this._frame.width * this._frame.height;
        this._frame = null;
        this._spent(pixels);
    }

    _spent(pixels) {
        this._waste += pixels * 4;
        if (this._waste >= SWEEP_BYTES)
            this._sweepLater();
    }

    // Отпущенный кадр держит память видеокарты, пока сборщик мусора не дойдёт до его обёртки, а о видеокарте он не знает:
    // за 40 снимков стола 6000x1440 подряд копилось до 1,4 ГБ (замер 28.12.2026). Сборка идёт около 20 мс.
    _sweepLater() {
        if (this._sweep)
            return;
        this._sweep = GLib.timeout_add_seconds(GLib.PRIORITY_LOW, SWEEP_WAIT, () => {
            this._sweep = this._waste = 0;
            System.gc();
            return GLib.SOURCE_REMOVE;
        });
    }

    // Область стола прямо сейчас (для длинного снимка: программа зовёт метод раз за разом), в точках стола, без
    // вспышки и звука. Область целиком на мониторе с меньшим масштабом снимается в его масштабе.
    GrabAreaAsync([x, y, w, h, path], invocation) {
        const done = ok => invocation.return_value(new GLib.Variant('(b)', [ok]));
        const work = this._work;
        const onMonitor = Main.layoutManager.monitors.some(m =>
            x < m.x + m.width && x + w > m.x && y < m.y + m.height && y + h > m.y);
        if (x < 0 || y < 0 || w < 1 || h < 1 || x + w > global.stage.width || y + h > global.stage.height ||
            !onMonitor || work.areas >= MAX_AREAS) {
            done(false);
            return;
        }
        work.areas++;
        writeNew(path, 'область', stream => new Shell.Screenshot().screenshot_area(x, y, w, h, stream)).then(ok => {
            work.areas--;
            done(ok);
        });
    }

    // Мониторы стола и версия дополнения: программа переводит область экрана в точки стола
    ListMonitors() {
        return JSON.stringify({version: VERSION, monitors: monitorList()});
    }

    // «Снимок окна» (1.33): окна текущего рабочего стола снизу вверх по наложению, видимая рамка без тени
    // (get_frame_rect), монитор, свёрнуто ли. Названия окон уходят только в ClipSD по запросу, дополнение их нигде
    // не хранит. Под Wayland этот список есть только у самого Shell.
    ListWindows() {
        const ws = global.workspace_manager.get_active_workspace();
        const focus = global.display.get_focus_window();
        const tracker = Shell.WindowTracker.get_default();
        const all = global.get_window_actors().map(a => a.meta_window);
        const windows = global.display.sort_windows_by_stacking(all)
            .filter(w => listable(w, ws))
            .map((w, z) => {
                const r = w.get_frame_rect();
                const app = tracker.get_window_app(w);
                return {
                    id: String(w.get_id()), title: w.get_title() ?? '', app: app?.get_name() ?? (w.get_wm_class() ?? ''),
                    icon: app?.get_icon()?.to_string() ?? '', pid: w.get_pid(),
                    x: r.x, y: r.y, w: r.width, h: r.height, monitor: w.get_monitor(),
                    minimized: w.minimized, focused: w === focus, z,
                };
            });
        return JSON.stringify({version: VERSION, windows, monitors: monitorList()});
    }

    // Содержимое одного окна в PNG, даже если окно закрыто другими: окно рисуется отдельно (paint_to_content),
    // как это делает окно снимков самого GNOME (ui/screenshot.js). Обрезается по видимой рамке, без тени.
    // Отдаётся только окно, которое сейчас вернул бы ListWindows: текущий рабочий стол, обычное окно, не свёрнутое
    // (проверка 1.33, В4: раньше по номеру отдавалось и окно с другого рабочего стола). Свёрнутое не отдаётся: его
    // актёр скрыт, вместо окна получается чёрный прямоугольник (tools/okno_vlozhennaya_proverka.sh).
    // Файл только новый (create, права 0600): существующий файл и ссылку на чужой файл метод не перезаписывает.
    GrabWindowAsync([id, path], invocation) {
        const done = ok => invocation.return_value(new GLib.Variant('(b)', [ok]));
        const ws = global.workspace_manager.get_active_workspace();
        const actor = global.get_window_actors().find(a => String(a.meta_window.get_id()) === id);
        const w = actor?.meta_window;
        if (!w || w.minimized || !listable(w, ws)) {
            done(false);
            return;
        }
        const texture = actor.paint_to_content(null)?.get_texture();
        if (!texture) {
            done(false);
            return;
        }
        this._spent(texture.get_width() * texture.get_height());
        const frame = w.get_frame_rect(), buffer = w.get_buffer_rect();
        const k = actor.get_resource_scale();
        writeNew(path, 'окно', stream => Shell.Screenshot.composite_to_stream(texture,
            Math.round((frame.x - buffer.x) * k), Math.round((frame.y - buffer.y) * k),
            Math.round(frame.width * k), Math.round(frame.height * k), k,
            null, 0, 0, 1, stream)).then(done);
    }

    // Программа работает: команда уходит прямо в её сокет, доли миллисекунды вместо запуска упакованной программы
    // (0,4-1,2 с), который делал то же самое. Сокета нет или отказ: прежний запуск программы. Своя команда в
    // настройках дополнения (рабочая копия разработчика): у неё другой канал, поэтому только запуск.
    _run(command, flag) {
        const own = `${GLib.get_home_dir()}/.local/bin/clipsd`;
        const cmd = this._settings.get_string('command') || own;
        const runtime = GLib.getenv('XDG_RUNTIME_DIR');
        if (cmd !== own || !runtime) {
            this._spawn(cmd, flag);
            return;
        }
        sendCommand(GLib.build_filenamev([runtime, SOCKET]), command, sent => {
            if (!sent)
                this._spawn(cmd, flag);
        });
    }

    _spawn(cmd, flag) {
        try {
            GLib.spawn_async(null, [cmd, flag], null, GLib.SpawnFlags.SEARCH_PATH, null);
        } catch (e) {
            logError(e, 'ClipSD: не удалось запустить снимок');
        }
    }

    disable() {
        this._dbus?.unexport();
        this._dbus = null;
        this._dropFrame();
        this._work = null;
        if (this._sweep)
            GLib.source_remove(this._sweep);
        this._sweep = 0;
        for (const [key] of KEYS)
            Main.wm.removeKeybinding(key);
        this._settings = null;
    }
}
