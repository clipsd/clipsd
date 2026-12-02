# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Приём с телефона: старая страница и «Показать новый код» (1.36.4, В7 и Н9 разбора кода 30.11.2026).

Что было:
- приём открыли заново на том же порту (окно закрыли и открыли, сеть пропала на одну проверку, «Повторить»), а старая
  вкладка на телефоне раз в 3 с спрашивает /<старый код>/alive. Каждый такой запрос считался подбором кода: через
  20 запросов (минута) новый приём закрывался с «Кто-то в сети подбирает код», даже если новый телефон уже подключён;
- «Показать новый код» переносил в новый приём хвосты старого: «фото 3 не открылось» уходило новому телефону, а
  отложенное «закрыто» старого приёма прятало свежий код.

Проверяется (сервер только на 127.0.0.1, свободный порт):
1. приём A, его страница, A закрыт, приём B на том же порту: 25 запросов старой страницы (alive и photo) получают 410
   (страница сама показывает «закрыто» и перестаёт спрашивать), B не закрыт и не считает их подбором;
2. настоящий подбор (код, которого программа не выдавала) по-прежнему закрывает приём после 20 попыток;
3. renew(): первый /alive нового телефона без чужого «фото не открылось», отложенного «закрыто» нет.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/telefon_staraya_stranica_test.py
"""
import tmpclean  # noqa: F401
import http.client
import json
import os
import re
import secrets
import socket
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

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


# --- 1. старая страница -----------------------------------------------------------------------------------------------
port = free_port()
ev = []
a = phone.Receiver("127.0.0.1", texts=phone_ui.page_texts(), ports=(port,))
a.start()
st, page = req(a, "GET", f"/{a.token}")
old_token, old_key = a.token, page_key(page)
a.stop()
b = phone.Receiver("127.0.0.1", texts=phone_ui.page_texts(), ports=(port,), on_event=lambda k, d: ev.append((k, d)))
b.start()
check(b.port == port, "новый приём на том же порту")
st, page = req(b, "GET", f"/{b.token}")
check(st == 200 and b.state == phone.PAIRED, f"новый телефон подключён ({st}, {b.state})")
codes = set()
for i in range(phone.MAX_BAD + 5):
    if i % 5 == 4:
        st, _ = req(b, "POST", f"/{old_token}/photo", {"X-ClipSD-Key": old_key}, b"\xff\xd8fictional")
    else:
        st, _ = req(b, "GET", f"/{old_token}/alive", {"X-ClipSD-Key": old_key})
    codes.add(st)
check(codes == {410}, f"старая страница получает 410 (закрыто): {sorted(codes)}")
check(b.state == phone.PAIRED and b.bad == 0, f"новый приём не закрыт и не считает подбор: {b.state}, {b.reason!r}, "
      f"bad={b.bad}")
check(not [k for k, _ in ev if k in ("bad", "closed")], f"окно не получало «подбор» или «закрыто»: {[k for k, _ in ev]}")
b.stop()

# --- 2. настоящий подбор ----------------------------------------------------------------------------------------------
c = phone.Receiver("127.0.0.1", texts=phone_ui.page_texts(), ports=(free_port(),))
c.start()
guess = "".join(secrets.choice(phone.TOKEN_ALPHABET) for _ in range(phone.TOKEN_LEN))   # программа его не выдавала
for _ in range(phone.MAX_BAD):
    req(c, "GET", f"/{guess}/alive")
check(c.state == phone.CLOSED and c.reason == "locked", f"чужой код 20 раз: приём закрыт как подбор ({c.state}, {c.reason})")
c.stop()

# --- 3. renew() -------------------------------------------------------------------------------------------------------
rx = phone.Receiver("127.0.0.1", texts=phone_ui.page_texts(), ports=(free_port(),))
rx.start()
rx.reject("", 3)                     # фото 3 старого кода не открылось, а страница уже ушла
with rx._lock:
    rx._busy = 1                     # фото ещё открывается ...
rx._close("limit")                   # ... когда предел фото закрыл приём: «закрыто» ждёт его
rx.renew()                           # «Показать новый код»
st, page = req(rx, "GET", f"/{rx.token}")
st, data = req(rx, "GET", f"/{rx.token}/alive", {"X-ClipSD-Key": page_key(page)})
info = json.loads(data or b"{}")
check(st == 200 and info.get("failed") == [], f"новый телефон не получает чужое «фото не открылось»: {st} {info}")
with rx._lock:
    rx._busy = 0
    pending = rx._closed_pending
check(pending == "" and rx.state == phone.PAIRED, f"отложенного «закрыто» старого приёма нет: {pending!r}, {rx.state}")
rx.stop()

print("ИТОГ: " + ("все проверки пройдены" if not failures else f"провалов: {len(failures)}") + f" ({checks[0]} проверок)")
sys.exit(1 if failures else 0)
