"""Live check of 1.37 on a real Windows desktop (preview only): a page in a window of its own, real wheel, real capture.
The long screenshot must equal the page; in the history a real pointer enlarges a screenshot and one click opens it."""
import ctypes, os, sys, tempfile, time
out = os.path.abspath(sys.argv[1]); os.makedirs(out, exist_ok=True)
tag = os.environ.get("QT_SCALE_FACTOR", "1")
os.environ["QT_QPA_PLATFORM"] = "windows"
tmp = tempfile.mkdtemp(prefix="clipsd-live-")
os.environ["LOCALAPPDATA"] = os.environ["APPDATA"] = tmp
from PyQt6.QtCore import QPoint, QRect, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget
app = QApplication(["clipsd"]); app.setQuitOnLastWindowClosed(False)
from clipshot import app as appmod, dlinnyy_ui, grab, i18n
i18n.set_language("ru")
user32 = ctypes.windll.user32
bad = []
def check(ok, text):
    print(("OK   " if ok else "FAIL ") + f"[x{tag}] " + text, flush=True)
    if not ok: bad.append(text)
def wait(cond, ms=8000):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        if cond(): return True
        QTest.qWait(20)
    return bool(cond())
def shot(name):
    QGuiApplication.primaryScreen().grabWindow(0).save(os.path.join(out, f"{name}-x{tag}.png"))
scr = QGuiApplication.primaryScreen(); dpr = scr.devicePixelRatio()
print("screen", scr.geometry(), "dpr", dpr, "platform", app.platformName(), "area_unavailable", repr(grab.area_unavailable()), flush=True)
def cursor(p):
    user32.SetCursorPos(round(p.x() * dpr), round(p.y() * dpr)); QTest.qWait(30)
def wheel(notches):
    user32.mouse_event(0x0800, 0, 0, ctypes.c_uint32(int(notches * 120)).value, 0)
def click():
    user32.mouse_event(0x0002, 0, 0, 0, 0); QTest.qWait(40); user32.mouse_event(0x0004, 0, 0, 0, 0)

W_, H_, TALL = 420, 260, 1900
page = QImage(round(W_ * dpr), round(TALL * dpr), QImage.Format.Format_RGB32); page.setDevicePixelRatio(dpr); page.fill(QColor("#ffffff"))
p = QPainter(page); f = QFont("Segoe UI"); f.setPixelSize(15); p.setFont(f)
words = "плёнка монтаж датчик площадь мощность ковёр стяжка плитка кабель комната пол термостат".split()
for i in range(TALL // 26):
    p.setPen(QColor(30, 30, 30)); p.drawText(14, 20 + i * 26, f"{i + 1}. {words[(i * 5) % 12]} {words[(i * 7 + 3) % 12]} {(i * 7919) % 1000}")
    if i % 9 == 4: p.fillRect(300, 6 + i * 26, 60 + (i * 13) % 40, 16, QColor.fromHsv((i * 47) % 360, 120, 220))
p.end()
class Page(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint); self.y = 0; self.wheels = 0; self.setFixedSize(W_, H_)
    def wheelEvent(self, e):
        self.wheels += 1; self.y = max(0, min(TALL - H_, self.y - e.angleDelta().y() * 60 // 120)); self.update()
    def paintEvent(self, _e):
        q = QPainter(self); q.drawImage(QPoint(0, -self.y), page)
w = Page(); w.move(40, 30); w.show(); w.raise_(); w.activateWindow(); QTest.qWait(500)
res = []
ls = dlinnyy_ui.LongShot(QRect(w.pos(), w.size()), False, "alt+w")
ls.done.connect(lambda im, area: res.append(("done", im, area))); ls.stopped.connect(lambda r: res.append(("stopped", r)))
cursor(w.pos() + QPoint(120, 120)); ls.start()
check(wait(lambda: ls.frame is not None and ls.stitcher.frames), "съёмка началась")
shot("dlinnyy-nachalo")
for i in range(80):
    if w.y >= TALL - H_ or res: break
    wheel(-1); QTest.qWait(170)
    if i == 6: shot("dlinnyy-idet")
check(w.wheels > 3 and w.y == TALL - H_, f"колесо доходит до страницы сквозь рамку: {w.wheels} щелчков, прокручено {w.y}")
QTest.qWait(500); shot("dlinnyy-konec"); state = ls.panel._state if ls.panel else None
ls.finish(); check(bool(res) and res[0][0] == "done", f"снимок готов ({res[0][0] if res else 'нет'}, {state})")
if res and res[0][0] == "done":
    im = res[0][1].convertToFormat(QImage.Format.Format_RGB32); im.save(os.path.join(out, f"dlinnyy-itog-x{tag}.png"))
    check(im.width() == page.width() and im.height() == page.height(), f"размер {im.width()}x{im.height()}, страница {page.width()}x{page.height()}")
    rows = min(im.height(), page.height()); a = im.constBits().asarray(im.sizeInBytes()); b = page.constBits().asarray(page.sizeInBytes()); n = im.width() * 4
    diff = [y for y in range(rows) if bytes(a[y * im.bytesPerLine():y * im.bytesPerLine() + n]) != bytes(b[y * page.bytesPerLine():y * page.bytesPerLine() + n])] if im.width() == page.width() else ["ширина"]
    check(not diff, f"снимок равен странице точка в точку (других строк {len(diff)}: {diff[:5]})")
w.close()

shots = os.path.join(tmp, "Скриншоты"); os.makedirs(shots)
for i in range(9):
    im = QImage(900, 560, QImage.Format.Format_RGB32); im.fill(QColor.fromHsv(i * 40, 40, 245)); q = QPainter(im); f.setPixelSize(30); q.setFont(f)
    for k in range(9): q.drawText(40, 70 + k * 52, f"Снимок {i + 1}: {words[(i + k * 5) % 12]} {words[(i * 3 + k) % 12]}")
    q.end(); path = os.path.join(shots, f"Screenshot_2026-12-2{i // 4}_1{i}-00-00.png"); im.save(path); os.utime(path, (time.time() - i * 50000,) * 2)
a = appmod.Clipshot(app)
a.config.update(auto_save_dir=shots, theme_chosen=True, tour_done=True, novoe_enabled=False, language="ru", ocr_enabled=False)
i18n.set_language("ru")
win = a.open_history(); win.showNormal(); win.setGeometry(20, 40, min(960, scr.availableGeometry().width() - 40), scr.availableGeometry().height() - 60); win.raise_(); win.activateWindow()
check(wait(lambda: win.model.rowCount() == 9 and win.thumbs.cache), f"история: снимков {win.model.rowCount()}")
QTest.qWait(700); shot("istoriya")
r = win.view.visualRect(win.model.index(1, 0)); at = win.view.viewport().mapToGlobal(r.center())
cursor(at + QPoint(-25, -10)); cursor(at)
check(wait(lambda: win.peek.isVisible(), 4000), "под мышью снимок увеличился"); QTest.qWait(500); shot("istoriya-pod-myshyu")
click()
check(wait(lambda: len(a.editors) == 1, 6000), "один щелчок открыл редактор"); QTest.qWait(1200); shot("istoriya-redaktor")
print("ИТОГ:", "ВСЁ ХОРОШО" if not bad else f"ОШИБОК {len(bad)}", flush=True)
os._exit(1 if bad else 0)
