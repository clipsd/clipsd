# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Приём с телефона: старая вкладка после перезапуска программы (1.36.4, остаток находки В7 разбора кода 30.11.2026).

Внутри одного запуска старые коды программа помнит (telefon_staraya_stranica_test). После перезапуска (обновление,
выход и запуск) прежние коды ей неизвестны: старая вкладка на телефоне раз в 3 с спрашивает /<старый код>/alive со
своим ключом, и через 20 запросов новый приём закрывался с «Кто-то в сети подбирает код», хотя новый телефон уже
подключён и шлёт фото.

Проверяется (сервер только на 127.0.0.1, свободный порт, «перезапуск»: список выданных кодов очищен, как в новом
процессе):
1. 30 запросов старой вкладки (alive и photo с её ключом): первый считается одной попыткой, остальные получают 410
   (страница сама показывает «закрыто» и перестаёт спрашивать), новый приём не закрыт, фото нового телефона принято;
2. подбор разными кодами, даже с заголовком ключа, по-прежнему закрывает приём после 20 попыток;
3. один и тот же код без ключа (перезагрузка страницы, перебор адреса) считается каждый раз, как раньше.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/telefon_perezapusk_test.py
"""
import tmpclean  # noqa: F401
import http.client
import io
import json
import os
import re
import secrets
import socket
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QBuffer, QIODevice  # noqa: E402
from PyQt6.QtGui import QColor, QImage  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])
from clipshot import phone, phone_ui  # noqa: E402

failures, checks = [], [0]


def check(cond, msg):
    checks[0] += 1
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def req(rx, method, path, headers=None, body=b""):
    c = http.client.HTTPConnection("127.0.0.1", rx.port, timeout=5)
    c.putrequest(method, path, skip_host=True)
    c.putheader("Host", rx.authority)
    for k, v in (headers or {}).items():
        c.putheader(k, v)
    if method == "POST":
        c.putheader("Content-Length", str(len(body)))
        c.putheader("Origin", f"http://{rx.authority}")
    c.endheaders()
    if body:
        c.send(body)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, data


def page_key(page):
    return json.loads(re.search(rb'id="cfg">(.*?)</script>', page).group(1))["key"]


def jpeg():
    img = QImage(64, 48, QImage.Format.Format_RGB32)
    img.fill(QColor("#4a7"))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "JPEG", 80)
    return bytes(buf.data())


def guess():
    return "".join(secrets.choice(phone.TOKEN_ALPHABET) for _ in range(phone.TOKEN_LEN))


# --- 1. старая вкладка прошлого запуска -----------------------------------------------------------------------------
port = free_port()
a = phone.Receiver("127.0.0.1", texts=phone_ui.page_texts(), ports=(port,))
a.start()
st, page = req(a, "GET", f"/{a.token}")
old_token, old_key = a.token, page_key(page)
a.stop()
with phone._issued_lock:
    phone._issued.clear()            # перезапуск программы: коды прошлого запуска новому процессу неизвестны
ev, photos = [], []
b = phone.Receiver("127.0.0.1", texts=phone_ui.page_texts(), ports=(port,),
                   on_event=lambda k, d: (ev.append((k, d)), k == "photo" and photos.append(d)))
b.start()
check(b.port == port, "новый приём на том же порту")
st, page = req(b, "GET", f"/{b.token}")
new_key = page_key(page)
check(st == 200 and b.state == phone.PAIRED, f"новый телефон подключён ({st}, {b.state})")
codes = []
for i in range(30):
    if i % 5 == 4:
        st, _ = req(b, "POST", f"/{old_token}/photo", {"X-ClipSD-Key": old_key}, b"\xff\xd8fictional")
    else:
        st, _ = req(b, "GET", f"/{old_token}/alive", {"X-ClipSD-Key": old_key})
    codes.append(st)
check(codes[0] == 404 and set(codes[1:]) == {410}, f"старая вкладка: первый ответ 404, дальше 410 (закрыто): {codes[:6]}…")
check(b.state == phone.PAIRED and b.bad == 1, f"новый приём не закрыт, попытка посчитана одна: {b.state}, {b.reason!r}, "
      f"bad={b.bad}")
st, data = req(b, "POST", f"/{b.token}/photo", {"X-ClipSD-Key": new_key, "Content-Type": "image/jpeg",
                                               "X-ClipSD-Photo": secrets.token_hex(8)}, jpeg())
check(st == 200, f"фото нового телефона принято после опросов старой вкладки ({st} {data[:60]!r})")
check(not [k for k, _ in ev if k == "closed"], f"окно не получало «закрыто»: {[k for k, _ in ev]}")
b.stop()

# --- 2. подбор разными кодами с заголовком ключа ----------------------------------------------------------------------
c = phone.Receiver("127.0.0.1", texts=phone_ui.page_texts(), ports=(free_port(),))
c.start()
fake = secrets.token_urlsafe(phone.KEY_BYTES)
for _ in range(phone.MAX_BAD):
    req(c, "GET", f"/{guess()}/alive", {"X-ClipSD-Key": fake})
check(c.state == phone.CLOSED and c.reason == "locked", f"20 разных кодов с ключом: приём закрыт как подбор ({c.state}, "
      f"{c.reason})")
c.stop()

# --- 3. один код без ключа ------------------------------------------------------------------------------------------
d = phone.Receiver("127.0.0.1", texts=phone_ui.page_texts(), ports=(free_port(),))
d.start()
same = guess()
for _ in range(phone.MAX_BAD):
    req(d, "GET", f"/{same}")
check(d.state == phone.CLOSED and d.reason == "locked", f"один код без ключа 20 раз: подбор, как раньше ({d.state}, "
      f"{d.reason})")
d.stop()

print("ИТОГ: " + ("все проверки пройдены" if not failures else f"провалов: {len(failures)}") + f" ({checks[0]} проверок)")
sys.exit(1 if failures else 0)
