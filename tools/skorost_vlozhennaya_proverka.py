# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Часть проверки tools/skorost_vlozhennaya_proverka.sh внутри безэкранной сессии GNOME Shell: методы дополнения
версии 4 и классы clipshot.grab настоящим QtDBus. Запускается только оттуда."""
import json
import os
import socket
import statistics
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PyQt6.QtCore import QRect, QTimer  # noqa: E402
from PyQt6.QtDBus import QDBusConnection, QDBusMessage  # noqa: E402
from PyQt6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)
from clipshot import grab  # noqa: E402

T, REPEATS = Path(sys.argv[1]), int(sys.argv[2])
RUN, OUT = Path(os.environ["XDG_RUNTIME_DIR"]), T / "out"
SCHEMA = ["--schemadir", str(T / "data/gnome-shell/extensions/clipsd@clipsd.github.io/schemas")]
bus = QDBusConnection.sessionBus()
failures = []


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def wait(cond, seconds=25):
    end = time.monotonic() + seconds
    while not cond() and time.monotonic() < end:
        app.processEvents()
        QTest.qWait(2)
    return cond()


def call(method, *args):
    reply = bus.call(grab._ext_message(method, *args))
    return reply.arguments()[0] if reply.arguments() else reply.errorName()


def helper(method, *args):
    subprocess.run(["gdbus", "call", "--session", "--dest", "org.gnome.Shell", "--object-path", "/local/SkorostTest",
                    "--method", f"local.SkorostTest.{method}", *map(str, args)], stdout=subprocess.DEVNULL, check=True)


def desktop(old=False, want=None, after=0):
    """(снимок стола, мс до готового QPixmap, мс до сигнала frozen). old: прежним методом Grab. want: область, которую
    человек выделил через after мс."""
    got, t0 = {}, time.perf_counter()
    g = grab.DesktopGrabber()
    ms = lambda: (time.perf_counter() - t0) * 1000   # noqa: E731
    g.ready.connect(lambda pm: got.update(pm=pm, ms=ms()))
    g.failed.connect(lambda text: got.update(pm=None, ms=ms()))
    g.frozen.connect(lambda: got.update(frozen=ms()))
    if old:
        g._freeze = g._ext
    if want is not None and not after:
        g.want(want)
    g.start()
    if after:
        QTimer.singleShot(after, lambda: None if "ms" in got else g.want(want))
    wait(lambda: "ms" in got)
    g.deleteLater()
    return got.get("pm"), got.get("ms", -1), got.get("frozen", -1)


def area(rect):
    got = {}
    g = grab.AreaGrabber(rect)
    g.ready.connect(lambda im: got.update(im=im))
    g.failed.connect(lambda why: got.update(im=why))
    g.grab()
    wait(lambda: "im" in got)
    g.stop()
    return got.get("im"), g.last_ms


def flat(image: QImage) -> QImage:
    """На чёрном: в PNG от Shell места мимо мониторов прозрачные, а тень окна, вылезшая туда, полупрозрачная."""
    out = QImage(image.size(), QImage.Format.Format_RGB32)
    out.fill(0xFF000000)
    painter = QPainter(out)
    painter.drawImage(out.rect(), image, image.rect())
    painter.end()
    return out


def same(a: QImage, b: QImage) -> bool:
    return a.size() == b.size() and flat(a) == flat(b)


def difference(a: QImage, b: QImage) -> str:
    """Где картинки расходятся (клетки 32x32): часы в панели или настоящая ошибка."""
    if a.size() != b.size():
        return f"размеры {a.size()} и {b.size()}"
    box = QRect()
    for y in range(0, a.height(), 32):
        if not same(a.copy(0, y, a.width(), 32), b.copy(0, y, a.width(), 32)):
            for x in range(0, a.width(), 32):
                if not same(a.copy(x, y, 32, 32), b.copy(x, y, 32, 32)):
                    box = box.united(QRect(x, y, 32, 32))
    return f"расходятся в {box.getRect()}"


def middle(values):
    return round(statistics.median(values))


# --- правила файлов -----------------------------------------------------------------------------------------------
frame = json.loads(call("Freeze"))
print("Freeze:", {k: v for k, v in frame.items() if k != "id"}, "| ListMonitors:", call("ListMonitors"))
victim, link, exists, new = OUT / "victim.txt", OUT / "link.png", OUT / "exists.png", OUT / "new.png"
victim.write_text("VICTIM")
link.symlink_to(victim)
exists.write_text("OLD")
for method, head in (("GrabFrozen", (frame["id"], 10, 10, 200, 100, False)), ("GrabArea", (10, 10, 200, 100)), ("Grab", ())):
    check(call(method, *head, str(link)) is False and victim.read_text() == "VICTIM", f"{method}: по ссылке не пишет")
    check(call(method, *head, str(exists)) is False and exists.read_text() == "OLD", f"{method}: существующий файл цел")
    ok = call(method, *head, str(new))
    size = QImage(str(new)).size()
    check(ok is True and new.stat().st_mode & 0o777 == 0o600 and (size.width() == 200 or method == "Grab"),
          f"{method}: новый файл, права 0600, {size.width()}x{size.height()}")
    new.unlink()
w, h = frame["width"], frame["height"]
check(call("GrabFrozen", "чужой", 0, 0, 10, 10, False, str(new)) is False, "GrabFrozen: чужой кадр не отдаётся")
check(call("GrabFrozen", frame["id"], w - 5, 0, 10, 10, False, str(new)) is False and not new.exists(), "GrabFrozen: за краем отказ")
check(call("GrabArea", -1, 0, 10, 10, str(new)) is False and call("GrabArea", w - 5, 0, 10, 10, str(new)) is False
      and not new.exists(), "GrabArea: за краем отказ")
call("Release", frame["id"])
check(call("GrabFrozen", frame["id"], 0, 0, 10, 10, False, str(new)) is False, "после Release кадра нет")


# --- одинаковый результат -----------------------------------------------------------------------------------------
def equal_results(label):
    screens = [s.geometry() for s in QGuiApplication.screens()]
    print(f"{label}: экраны Qt", [g.getRect() for g in screens], "| мониторы Shell",
          [(m["x"], m["y"], m["w"], m["h"], m["scale"]) for m in json.loads(call("ListMonitors"))["monitors"]])
    for _ in range(4):   # часы в панели могли смениться между двумя снимками
        a, b = desktop(old=True)[0], desktop()[0]
        if same(a.toImage(), b.toImage()):
            break
        print("   повтор:", difference(a.toImage(), b.toImage()), "| два Grab подряд:",
              difference(desktop(old=True)[0].toImage(), desktop(old=True)[0].toImage()))
        QTest.qWait(1000)
    check(a.size() == b.size() and a.devicePixelRatio() == b.devicePixelRatio() and same(a.toImage(), b.toImage()),
          f"{label}: кадр из кусков точно равен снимку целиком ({b.width()}x{b.height()}, масштаб {b.devicePixelRatio():.3f})")
    union, k = grab.virtual_geometry(), a.devicePixelRatio()
    for i, g in enumerate(sorted(screens, key=lambda g: g.x())):
        # кратно 4: при масштабе 2 нечётные края AreaGrabber округляет до целой точки стола Shell
        rect = QRect(*(v & ~3 for v in (g.x() + g.width() // 3, g.y() + g.height() // 3, g.width() // 4, g.height() // 4)))
        part = desktop(want=rect)[0]
        phys = QRect(round((rect.x() - union.x()) * k), round((rect.y() - union.y()) * k), round(rect.width() * k),
                     round(rect.height() * k))
        check(part.size() == a.size() and same(part.copy(phys).toImage(), a.copy(phys).toImage()),
              f"{label}: want на мониторе {i + 1}: область та же, что в полном снимке")
        im, _ms = area(rect)
        ok = isinstance(im, QImage)
        ref = a.copy(phys).toImage().scaled(im.size()) if ok else QImage()
        near = ok and all(abs(im.pixelColor(x, y).lightness() - ref.pixelColor(x, y).lightness()) < 40
                          for x in range(4, im.width() - 4, 37) for y in range(4, im.height() - 4, 37))
        check(near and im.deviceIndependentSize().toSize() == rect.size(),
              f"{label}: AreaGrabber на мониторе {i + 1}: {im.width()}x{im.height() if ok else im}, "
              f"масштаб {im.devicePixelRatio():.3f}, то же место" if ok else f"{label}: AreaGrabber: {im}")
        if ok and im.width() == phys.width():
            check(same(im, a.copy(phys).toImage()), f"{label}: AreaGrabber на мониторе {i + 1}: пиксели те же")


equal_results("масштаб 1")

# --- замер, попеременно -------------------------------------------------------------------------------------------
region = QRect(900, 400, 800, 600)
old_ms, new_ms, frozen_ms, want_ms, wait_old, wait_new, area_ms = [], [], [], [], [], [], []
desktop(), desktop(old=True)
for _ in range(REPEATS):
    old_ms.append(desktop(old=True)[1])
    _pm, ms, fr = desktop()
    new_ms.append(ms)
    frozen_ms.append(fr)
    want_ms.append(desktop(want=region)[1])
    wait_old.append(max(0, old_ms[-1] - 1000))
    wait_new.append(max(0, desktop(want=region, after=1000)[1] - 1000))
    area_ms.append(area(region)[1])
print(f"ЗАМЕР, медиана из {REPEATS}, мс до готового QPixmap (нагрузка {os.getloadavg()[0]:.0f}): Grab {middle(old_ms)}; "
      f"новый путь, весь стол {middle(new_ms)}; кадр взят {middle(frozen_ms)}; область 800x600 из кадра {middle(want_ms)}; "
      f"ожидание, если область выделена за 1 с: было {middle(wait_old)}, стало {middle(wait_new)}; "
      f"AreaGrabber 800x600 {middle(area_ms)}")
for name, values in (("Grab", old_ms), ("весь стол", new_ms), ("frozen", frozen_ms), ("область", want_ms),
                     ("ожидание было", wait_old), ("ожидание стало", wait_new), ("AreaGrabber", area_ms)):
    print(f"   {name}:", " ".join(str(round(v)) for v in values))

# --- Alt+W --------------------------------------------------------------------------------------------------------
LAUNCH, SOCK = OUT / "launch.txt", RUN / "clipsd.sock"


def alt_w():
    before = LAUNCH.read_text().splitlines() if LAUNCH.exists() else []
    for code, down in ((56, "true"), (17, "true"), (17, "false"), (56, "false")):
        helper("Key", code, down)
    time.sleep(1.5)
    after = LAUNCH.read_text().splitlines() if LAUNCH.exists() else []
    return [line.rsplit("/", 1)[-1] for line in after[len(before):]]


def listen():
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(SOCK))
    server.listen()
    server.settimeout(0.2)
    return server


def received(server):
    out = []
    try:
        while True:
            conn, _ = server.accept()
            conn.settimeout(1)
            data = b""
            while chunk := conn.recv(100):
                data += chunk
            out.append(data.decode())
    except socket.timeout:
        return out


alt_w()
check(alt_w() == ["clipsd --region"], "Alt+W, сокета нет: программа запущена один раз")
server = listen()
check(alt_w() == [] and received(server) == ["region"], "Alt+W, программа слушает: одна команда region в сокет, запуска нет")
server.close()   # файл сокета остался, никто не слушает: соединение отклонено
check(SOCK.exists() and alt_w() == ["clipsd --region"], "Alt+W, сокет мёртвый: программа запущена один раз")
SOCK.unlink()
server = listen()
subprocess.run(["gsettings", *SCHEMA, "set", "org.gnome.shell.extensions.clipsd", "command", str(T / "home/svoya-komanda")], check=True)
check(alt_w() == ["svoya-komanda --region"] and received(server) == [], "Alt+W, своя команда в настройках: только запуск")

PROG = os.environ.get("PROG")   # собранная программа: прежний путь (дополнение запускает её) и новый попеременно
if PROG:
    def press_ms():
        """От нажатия Alt+W до команды region в сокете."""
        bus.call(key_message(56, True))
        t0 = time.perf_counter()
        bus.call(key_message(17, True))
        server.settimeout(10)
        conn, _ = server.accept()
        conn.recv(100)
        ms = (time.perf_counter() - t0) * 1000
        conn.close()
        bus.call(key_message(17, False))
        bus.call(key_message(56, False))
        time.sleep(0.5)
        return ms

    def key_message(code, down):
        msg = QDBusMessage.createMethodCall("org.gnome.Shell", "/local/SkorostTest", "local.SkorostTest", "Key")
        msg.setArguments([code, down])
        return msg
    was, now = [], []
    for _ in range(REPEATS + 1):
        for value, out in ((PROG, was), ("", now)):
            subprocess.run(["gsettings", *SCHEMA, "set", "org.gnome.shell.extensions.clipsd", "command", value], check=True)
            time.sleep(0.3)
            out.append(press_ms())
    print(f"ЗАМЕР Alt+W, медиана из {REPEATS}, мс до команды в сокете: через запуск программы {middle(was[1:])}; "
          f"прямо {statistics.median(now[1:]):.1f}")
    print("   запуск:", " ".join(str(round(v)) for v in was[1:]), "| прямо:", " ".join(f"{v:.1f}" for v in now[1:]))
server.close()
SOCK.unlink()

# --- программа упала посреди снимка; дополнение выключили и включили посреди снимка (так GNOME делает при блокировке) ---
CRASH = """
import json, os, sys
from gi.repository import Gio, GLib
bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
to = ('org.gnome.Shell', '/org/gnome/Shell/Extensions/ClipSD', 'org.gnome.Shell.Extensions.ClipSD')
f = json.loads(bus.call_sync(*to, 'Freeze', None, None, 0, -1, None).unpack()[0])
for i in range(12):
    path = os.path.join(sys.argv[1], f'clipshot-1-{i}-0000000{i:x}.png')
    bus.call(*to, 'GrabFrozen', GLib.Variant('(siiiibs)', (f['id'], 0, 0, f['width'], f['height'], False, path)), None, 0, -1, None, None)
bus.flush_sync(None)
bus.call_sync(*to, 'ListMonitors', None, None, 0, -1, None)
print(f['parallel'], flush=True)
os._exit(1)
"""


def shots():
    return sorted(p for p in RUN.iterdir() if p.name.startswith("clipshot-"))


dead = subprocess.run(["/usr/bin/python3", "-I", "-c", CRASH, str(RUN)], capture_output=True, text=True)
parallel = int(dead.stdout.strip() or 0)
QTest.qWait(500)
pm = desktop()[0]
QTest.qWait(6000)
check(parallel > 0 and pm is not None and len(shots()) <= parallel, f"программа упала с 12 кусками в очереди: остальные отменены, "
      f"дописаны только начатые ({len(shots())} из 12, разом {parallel}), следующий снимок есть {dead.stderr[-200:]}")
for path in shots():
    path.unlink()
UUID = "clipsd@clipsd.github.io"
for delay in (0, 30, 120, 400):
    got = []
    g = grab.DesktopGrabber()
    g.ready.connect(lambda _pm: got.append("ready"))
    g.failed.connect(lambda _text: got.append("failed"))
    g.start()
    QTest.qWait(delay)
    subprocess.run(["gnome-extensions", "disable", UUID], check=True)
    subprocess.run(["gnome-extensions", "enable", UUID], check=True)
    wait(lambda: bool(got), 40)
    g.deleteLater()
    pm, _ms, frozen = desktop()
    check(len(got) == 1 and pm is not None and frozen >= 0, f"дополнение перезапущено через {delay} мс после начала: ответ один ({got}), "
          "следующий снимок новым путём")
for path in shots():
    path.unlink()

# --- память Shell -----------------------------------------------------------------------------------------------------
shell_pid = QDBusConnection.sessionBus().interface().servicePid("org.gnome.Shell").value()


def rss() -> int:
    text = Path(f"/proc/{shell_pid}/status").read_text()
    return int(next(ln for ln in text.splitlines() if ln.startswith("VmRSS")).split()[1]) // 1024


def vram() -> int:
    """МБ видеокарты NVIDIA у проверяемого Shell; -1: узнать нечем."""
    try:
        rows = subprocess.run(["nvidia-smi", "pmon", "-s", "m", "-c", "1"], capture_output=True, text=True, timeout=20).stdout
        return sum(int(r.split()[3]) for r in rows.splitlines() if r.split()[1:2] == [str(shell_pid)])
    except (OSError, ValueError, subprocess.SubprocessError):
        return -1


def memory(name, step, count, every, pause, spare):
    """step() count раз; каждые every раз замер. Память сверх начальной не больше spare МБ."""
    subprocess.run(["gdbus", "call", "--session", "--dest", "org.gnome.Shell", "--object-path", "/local/SkorostTest",
                    "--method", "local.SkorostTest.Gc"], check=True, capture_output=True)
    QTest.qWait(500)
    ram, card = [rss()], [vram()]
    for i in range(1, count + 1):
        step()
        QTest.qWait(pause)
        if i % every == 0:
            ram.append(rss())
            card.append(vram())
    QTest.qWait(5000)
    ram.append(rss())
    card.append(vram())
    print(f"ПАМЯТЬ gnome-shell, МБ, {name}, {count} раз, замер каждые {every} и через 5 с: оперативная {ram}; видеокарты {card}")
    check(max(ram) - ram[0] < spare and max(card) - card[0] < spare, f"{name}: память Shell не растёт больше чем на {spare} МБ")


def freeze_once():
    frame = json.loads(call("Freeze"))
    call("Release", frame["id"])


memory("кадр стола 6000x1440, 33 МБ", freeze_once, 40, 5, 600, 450)
piece = grab.AreaGrabber(QRect(100, 100, 1400, 1200))
answers = []
piece.ready.connect(lambda _im: answers.append(1))
piece.failed.connect(answers.append)


def area_once():
    n = len(answers)
    piece.grab()
    wait(lambda: len(answers) > n)


memory("область 1400x1200, длинный снимок", area_once, 120, 20, 10, 450)
piece.stop()
check(set(answers) == {1}, f"все кадры области пришли: {len(answers)}")
gc = [subprocess.run(["gdbus", "call", "--session", "--dest", "org.gnome.Shell", "--object-path", "/local/SkorostTest", "--method",
                      "local.SkorostTest.Gc"], capture_output=True, text=True).stdout.strip("()\n,") for _ in range(3)]
print("ЗАМЕР уборка памяти Shell, мс:", gc)

# --- разные масштабы ----------------------------------------------------------------------------------------------
SCALE = """
import sys
from gi.repository import Gio, GLib
p = Gio.DBusProxy.new_for_bus_sync(Gio.BusType.SESSION, 0, None, 'org.gnome.Mutter.DisplayConfig',
                                   '/org/gnome/Mutter/DisplayConfig', 'org.gnome.Mutter.DisplayConfig', None)
serial, monitors, logical, props = p.call_sync('GetCurrentState', None, 0, -1, None).unpack()
x, out = 0, []
for (spec, modes, _mp), scale in zip(monitors, map(float, sys.argv[1:])):
    mode = next(m for m in modes if m[6].get('is-current'))
    real = min(mode[5], key=lambda s: abs(s - scale))
    out.append((x, 0, real, 0, x == 0, [(spec[0], mode[0], {})]))
    x += round(mode[1] / real)
p.call_sync('ApplyMonitorsConfig', GLib.Variant('(uua(iiduba(ssa{sv}))a{sv})', (serial, 1, out, {})), 0, -1, None)
print([o[2] for o in out])
"""
for scales in (("2", "1", "1"), ("1.5", "1", "1.25")):
    done = subprocess.run(["/usr/bin/python3", "-I", "-c", SCALE, *scales], capture_output=True, text=True)
    if done.returncode:
        print("масштаб", scales, "не ставится:", done.stderr.strip().splitlines()[-1:])
        continue
    QTest.qWait(2500)
    equal_results("масштабы " + done.stdout.strip())

left = [p.name for p in RUN.iterdir() if p.name.startswith("clipshot-")]
check(not left, f"файлов снимков в личной папке не осталось {left}")
print("ИТОГ:", "ошибок нет" if not failures else f"не прошло {len(failures)}: {failures}")
sys.exit(bool(failures))
