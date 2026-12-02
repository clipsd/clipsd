# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Проверочный набор «Скрыть личные данные» (шаг 1 плана поиска личных данных, 25.11.2026).

60 снимков, нарисованных QPainter: 30 с личными данными (по 10 видов на болгарском, русском и английском) и 30 сложных
без личных данных (списки «1. 2. 3.», таблицы с годами, номера заказов, код, журналы, статьи с авторами, календарь,
инструкция про паспорт, чек, длинные служебные номера). Все данные вымышленные: номера с верной контрольной суммой
генерируются здесь (карта: Луна, IBAN: mod 97, ЕГН, ЕИК, ИНН, MRZ по ICAO 9303), имена и улицы придуманы, почта на
доменах example.*.

Каждый снимок в четырёх вариантах: s1 (масштаб 1, PNG), s15 (devicePixelRatio 1,5: нарисован крупнее, PNG), jpg
(масштаб 1, JPEG качества 40), low (масштаб 1, контраст снижен до ~45 %). Рядом с картинкой JSON: личные фрагменты с
типом и рамкой в точках снимка (одинаковые для всех вариантов). Набор детерминирован по seed: тот же seed на той же
машине даёт те же файлы (sha256 в index.json), если каждый набор рисуется своим процессом (в одном процессе кэш
глифов Qt второй раз сглаживает крупный текст чуть иначе).

Запуск: python tools/privacy_bench/make_set.py [--seed N] [--out DIR] [--only id1,id2] [--variants s1,jpg] [--overlay]
По умолчанию: seed 20261125, папка ~/.cache/clipsd-work/privacy-bench/set-v1.
"""
import argparse
import hashlib
import json
import os
import random
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PyQt6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QGuiApplication, QImage, QLinearGradient,  # noqa: E402
                         QPainter, QPainterPath, QPen, QRadialGradient)

SET_NAME = "set-v1"
GENERATOR = "make_set.py 1"
SEED = 20261125
OUT = Path.home() / ".cache" / "clipsd-work" / "privacy-bench" / SET_NAME
# Типы личных фрагментов. Первые семь программа уже называет (privacy.KINDS: card, holder, iban, doc, phone, email,
# link); остальные будущие (смысловые и документные). company_id, amount, card_exp: служебные, обычно optional.
TYPES = ("card", "iban", "phone", "email", "link", "holder", "doc", "name", "address", "birthdate", "national_id",
         "mrz", "face", "signature", "company_id", "amount", "card_exp")
VARIANTS = ("s1", "s15", "jpg", "low")
LANGS = ("bg", "ru", "en")
POS_KINDS = ("bank", "invoice", "contract", "chat", "form", "licence", "passport", "card_photo", "clients", "link")
NEG_KINDS = ("steps", "stats", "order", "code", "log", "article", "calendar", "howto_passport", "receipt", "numbers")
PHOTO_KINDS = {"licence", "passport", "card_photo"}
DARK = {("bg", "bank"), ("bg", "chat"), ("bg", "log"), ("ru", "form"), ("ru", "clients"), ("ru", "code"),
        ("en", "chat"), ("en", "link"), ("en", "calendar"), ("en", "stats")}
JPEG_QUALITY = 40
SANS, MONO, SERIF = "DejaVu Sans", "DejaVu Sans Mono", "Liberation Serif"

THEMES = {
    "light": dict(bg="#ffffff", panel="#f3f4f6", text="#1f2328", muted="#6b7280", line="#d0d7de", accent="#2563eb",
                  bubble_in="#f1f3f5", bubble_out="#dcf8c6", viewer="#e5e7eb", input="#ffffff", head="#eef2f7"),
    "dark": dict(bg="#1e1f22", panel="#2b2d31", text="#e6e6e6", muted="#9aa0a6", line="#3a3d42", accent="#5b9bff",
                 bubble_in="#2b2d31", bubble_out="#1f4d3a", viewer="#111214", input="#232428", head="#26282c"),
}


_APP = []


def ensure_app():
    app = QGuiApplication.instance()
    if app is None:
        app = QGuiApplication(sys.argv[:1])
        _APP.append(app)   # без ссылки приложение сразу удаляется
    return app


# --- номера с контрольными суммами ----------------------------------------------------------------------------------

def luhn_digit(body: str) -> str:
    s = 0
    for i, ch in enumerate(reversed(body)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            d -= 9 if d > 9 else 0
        s += d
    return str((10 - s % 10) % 10)


def luhn_ok(num: str) -> bool:
    return len(num) > 1 and luhn_digit(num[:-1]) == num[-1]


def digits(rng, n: int) -> str:
    return "".join(str(rng.randint(0, 9)) for _ in range(n))


def not_luhn(rng, n: int, first: str = "") -> str:
    """Длинное число, которое заведомо не проходит Луна (служебные номера в отрицательных снимках)."""
    s = first + digits(rng, n - len(first))
    if luhn_ok(s):
        s = s[:-1] + str((int(s[-1]) + 1) % 10)
    return s


def card_number(rng, brand: str) -> str:
    body = ("4" + digits(rng, 14)) if brand == "visa" else ("5" + str(rng.randint(1, 5)) + digits(rng, 13))
    return body + luhn_digit(body)


def group(s: str, n: int = 4) -> str:
    return " ".join(s[i:i + n] for i in range(0, len(s), n))


def _iban_digits(s: str) -> str:
    return "".join(str(int(ch, 36)) for ch in s)


def iban(rng, cc: str, fmt: str) -> str:
    bban = "".join(chr(65 + rng.randint(0, 25)) if k == "a" else str(rng.randint(0, 9)) for k in fmt)
    check = 98 - int(_iban_digits(bban + cc + "00")) % 97
    out = f"{cc}{check:02d}{bban}"
    assert int(_iban_digits(out[4:] + out[:4])) % 97 == 1
    return out


IBAN_FMT = {"BG": "aaaannnnnnnnnnnnnn", "LT": "n" * 16, "DE": "n" * 18, "GB": "aaaa" + "n" * 14}


def egn(rng, y: int, m: int, d: int) -> str:
    """ЕГН: дата рождения (месяц +40 для родившихся с 2000), три цифры, контрольная (веса 2 4 8 5 10 9 7 3 6, mod 11)."""
    body = f"{y % 100:02d}{m + (40 if y >= 2000 else 0):02d}{d:02d}{rng.randint(0, 999):03d}"
    c = sum(int(a) * b for a, b in zip(body, (2, 4, 8, 5, 10, 9, 7, 3, 6))) % 11
    return body + str(0 if c == 10 else c)


def egn_ok(s: str) -> bool:
    c = sum(int(a) * b for a, b in zip(s[:9], (2, 4, 8, 5, 10, 9, 7, 3, 6))) % 11
    return len(s) == 10 and s.isdigit() and str(0 if c == 10 else c) == s[9]


def eik(rng) -> str:
    """ЕИК (БУЛСТАТ) из 9 цифр: веса 1..8, mod 11; при 10 веса 3..10; снова 10: 0."""
    body = digits(rng, 8)
    c = sum(int(a) * (i + 1) for i, a in enumerate(body)) % 11
    if c == 10:
        c = sum(int(a) * (i + 3) for i, a in enumerate(body)) % 11
        c = 0 if c == 10 else c
    return body + str(c)


def _inn_check(s: str, weights) -> str:
    return str(sum(int(a) * w for a, w in zip(s, weights)) % 11 % 10)


def inn10(rng) -> str:
    body = digits(rng, 9)
    return body + _inn_check(body, (2, 4, 10, 3, 5, 9, 4, 6, 8))


def inn12(rng) -> str:
    body = digits(rng, 10)
    body += _inn_check(body, (7, 2, 4, 10, 3, 5, 9, 4, 6, 8))
    return body + _inn_check(body, (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8))


def gb_vat(rng) -> str:
    body = digits(rng, 7)
    s = sum(int(a) * w for a, w in zip(body, range(8, 1, -1)))
    return body + f"{(-s) % 97:02d}"


def mrz_check(s: str) -> str:
    total = 0
    for i, ch in enumerate(s):
        v = 0 if ch == "<" else int(ch) if ch.isdigit() else ord(ch) - 55
        total += v * (7, 3, 1)[i % 3]
    return str(total % 10)


def mrz_td3(country, surname, given, number, nationality, birth, sex, expiry, personal=""):
    """Две строки паспорта TD3 (ICAO 9303) по 44 знака с контрольными цифрами."""
    l1 = ("P<" + country + surname.replace(" ", "<") + "<<" + given.replace(" ", "<"))[:44].ljust(44, "<")
    num = number.ljust(9, "<")[:9]
    pn = personal.ljust(14, "<")[:14]
    pn_chk = mrz_check(pn) if personal else "<"
    l2 = num + mrz_check(num) + nationality + birth + mrz_check(birth) + sex + expiry + mrz_check(expiry) + pn + pn_chk
    comp = num + mrz_check(num) + birth + mrz_check(birth) + expiry + mrz_check(expiry) + pn + (pn_chk if personal else "<")
    l2 += mrz_check(comp)
    assert len(l1) == 44 and len(l2) == 44
    return l1, l2


# --- вымышленные люди ------------------------------------------------------------------------------------------------

NAMES = {
    "bg": dict(f=["Елена", "Мария", "Десислава", "Петя", "Радка", "Яна"], m=["Георги", "Стоян", "Пламен", "Тодор", "Ивайло", "Калин"],
               last=["Измислев", "Примеров", "Тестов", "Шаблонов", "Образцов", "Мнимов"],
               mid_f=["Иванова", "Петрова", "Колева"], mid_m=["Иванов", "Петров", "Колев"]),
    "ru": dict(f=["Елена", "Мария", "Ольга", "Анна", "Вера", "Ирина"], m=["Иван", "Пётр", "Алексей", "Дмитрий", "Олег", "Павел"],
               last=["Вымыслов", "Примеров", "Тестов", "Образцов", "Условнов", "Шаблонов"],
               mid_f=["Ивановна", "Петровна", "Олеговна"], mid_m=["Иванович", "Петрович", "Олегович"]),
    "en": dict(f=["Jane", "Emily", "Olivia", "Grace", "Hannah", "Chloe"], m=["John", "Peter", "Mark", "Oliver", "Daniel", "Lewis"],
               last=["Testington", "Sampleworth", "Fictorson", "Mockridge", "Placefield", "Dummett"], mid_f=[""], mid_m=[""]),
}
CITIES = {"bg": [("Варна", "9000"), ("София", "1000"), ("Пловдив", "4000"), ("Бургас", "8000")],
          "ru": [("Казань", "420000"), ("Самара", "443000"), ("Тверь", "170000"), ("Пермь", "614000")],
          "en": [("Sampleton", "SN1 2AB"), ("Mockford", "MK4 7QT"), ("Testbury", "TB9 3ZZ"), ("Fictown", "FT2 8XY")]}
STREETS = {"bg": ["ул. „Измислена“", "ул. „Примерна“", "бул. „Тестов“", "ул. „Мнима“"],
           "ru": ["ул. Вымышленная", "ул. Примерная", "пр. Условный", "ул. Тестовая"],
           "en": ["Example Road", "Sample Street", "Mock Lane", "Placeholder Avenue"]}
_TR = dict(zip("абвгдежзийклмнопрстуфхцчшщъьюяёыэ",
               ["a", "b", "v", "g", "d", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u", "f",
                "h", "ts", "ch", "sh", "sht", "a", "y", "yu", "ya", "e", "y", "e"]))


def latin(s: str) -> str:
    return "".join(_TR.get(ch.lower(), ch.lower()) if ch.lower() in _TR else ch for ch in s)


def person(rng, lang: str, sex: str = None) -> dict:
    n = NAMES[lang]
    sex = sex or rng.choice("fm")
    first = rng.choice(n[sex])
    last = rng.choice(n["last"])
    if lang != "en" and sex == "f":
        last += "а"
    mid = rng.choice(n["mid_" + sex])
    y, m, d = rng.randint(1958, 2003), rng.randint(1, 12), rng.randint(1, 28)
    city, post = rng.choice(CITIES[lang])
    street = rng.choice(STREETS[lang])
    no = rng.randint(2, 98)
    if lang == "bg":
        addr = f"гр. {city}, {street} № {no}, ап. {rng.randint(1, 40)}"
        phone = rng.choice([f"+359 88 {digits(rng, 3)} {digits(rng, 4)}", f"0898 {digits(rng, 3)} {digits(rng, 3)}"])
        nat_id = egn(rng, y, m, d)
        id_no = digits(rng, 9)
    elif lang == "ru":
        addr = f"г. {city}, {street}, д. {no}, кв. {rng.randint(1, 120)}"
        a, b = digits(rng, 3), digits(rng, 3)
        phone = rng.choice([f"+7 9{digits(rng, 2)} {a}-{b[:2]}-{digits(rng, 2)}", f"8 (9{digits(rng, 2)}) {a}-{b[:2]}-{digits(rng, 2)}"])
        nat_id = inn12(rng)
        id_no = f"{digits(rng, 2)} {digits(rng, 2)} {digits(rng, 6)}"
    else:
        addr = f"{no} {street}, {city} {post}"
        phone = rng.choice([f"+44 7700 900{digits(rng, 3)}", f"07700 900{digits(rng, 3)}"])
        nat_id = f"{rng.choice(['JT', 'KM', 'NR', 'PW'])} {digits(rng, 2)} {digits(rng, 2)} {digits(rng, 2)} {rng.choice('ABCD')}"
        id_no = digits(rng, 9)
    lf, ll = latin(first), latin(last)
    email = f"{lf.lower()}.{ll.lower()}@{rng.choice(['example.com', 'example.net', 'example.org'])}"
    return dict(first=first, last=last, mid=mid, sex=sex, birth=(y, m, d), city=city, post=post, addr=addr,
                phone=phone, email=email, nat_id=nat_id, id_no=id_no, lfirst=lf.capitalize(), llast=ll.capitalize(),
                full=f"{first} {last}", full_mid=(f"{first} {mid} {last}" if lang == "bg" else
                                                  f"{last} {first} {mid}" if lang == "ru" else f"{first} {last}"))


def dmy(t) -> str:
    return f"{t[2]:02d}.{t[1]:02d}.{t[0]}"


# --- холст с разметкой -----------------------------------------------------------------------------------------------

class Page:
    """Картинка снимка: рисование в точках (painter масштабирован на scale), разметка личных фрагментов в точках."""

    def __init__(self, w: int, h: int, scale: float = 1.0, theme: str = "light", bg: str = None):
        self.w, self.h, self.scale = w, h, scale
        self.t = THEMES[theme]
        self.img = QImage(round(w * scale), round(h * scale), QImage.Format.Format_RGB32)
        self.img.fill(QColor(bg or self.t["bg"]))
        self.p = QPainter(self.img)
        self.p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        self.p.scale(scale, scale)
        self.frags = []

    @staticmethod
    def font(size: float, bold: bool = False, family: str = SANS, italic: bool = False) -> QFont:
        f = QFont(family)
        f.setPixelSize(max(1, round(size)))
        f.setBold(bold)
        f.setItalic(italic)
        f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)   # одинаковые размеры при любом масштабе
        return f

    def mark(self, rect: QRectF, kind: str, text: str = "", optional: bool = False):
        assert kind in TYPES, kind
        r = QRectF(rect).intersected(QRectF(0, 0, self.w, self.h))
        if r.width() > 0.5 and r.height() > 0.5:
            self.frags.append(dict(type=kind, box=[round(r.x(), 2), round(r.y(), 2), round(r.width(), 2),
                                                    round(r.height(), 2)], text=text, optional=bool(optional)))

    def run(self, x: float, y: float, parts, size: float = 14, color: str = None, bold: bool = False,
            family: str = SANS, italic: bool = False) -> float:
        """Строка из частей: строка или (текст, тип[, optional]). y: верх строки. Возвращает x конца строки."""
        f = self.font(size, bold, family, italic)
        fm = QFontMetricsF(f)
        self.p.setFont(f)
        self.p.setPen(QColor(color or self.t["text"]))
        base = y + fm.ascent()
        if isinstance(parts, str):
            parts = [parts]
        for part in parts:
            text, kind, opt = (part, None, False) if isinstance(part, str) else (tuple(part) + (False,))[:3]
            if not text:
                continue
            self.p.drawText(QPointF(x, base), text)
            if kind:
                tb = fm.tightBoundingRect(text)
                self.mark(QRectF(x + tb.x(), base + tb.y(), tb.width(), tb.height()), kind, text, opt)
            x += fm.horizontalAdvance(text)
        return x

    def width(self, text: str, size: float = 14, bold: bool = False, family: str = SANS) -> float:
        return QFontMetricsF(self.font(size, bold, family)).horizontalAdvance(text)

    def para(self, x, y, width, text, size=14, color=None, line_h=None, family=SANS, bold=False) -> float:
        """Абзац без личных данных с переносом по словам; возвращает y под абзацем."""
        line_h = line_h or size * 1.55
        line = ""
        for word in text.split():
            test = (line + " " + word).strip()
            if self.width(test, size, bold, family) > width and line:
                self.run(x, y, line, size, color, bold, family)
                y += line_h
                line = word
            else:
                line = test
        if line:
            self.run(x, y, line, size, color, bold, family)
            y += line_h
        return y

    def box(self, rect: QRectF, fill: str = None, line: str = None, radius: float = 0, width: float = 1):
        self.p.setPen(QPen(QColor(line), width) if line else Qt.PenStyle.NoPen)
        self.p.setBrush(QColor(fill) if fill else Qt.BrushStyle.NoBrush)
        if radius:
            self.p.drawRoundedRect(rect, radius, radius)
        else:
            self.p.drawRect(rect)

    def hline(self, x0, x1, y, color=None, width=1.0):
        self.p.setPen(QPen(QColor(color or self.t["line"]), width))
        self.p.drawLine(QPointF(x0, y), QPointF(x1, y))

    def table(self, x, y, cols, rows, header=None, size=13, row_h=30, zebra=True, head_bold=True) -> float:
        """Таблица: cols ширины колонок; ячейка: строка, (текст, тип[, optional]) или список частей."""
        total = sum(cols)
        if header:
            self.box(QRectF(x, y, total, row_h), self.t["head"])
            cx = x
            for w, h in zip(cols, header):
                self.run(cx + 8, y + (row_h - size * 1.2) / 2, h, size, self.t["muted"], head_bold)
                cx += w
            y += row_h
        for n, row in enumerate(rows):
            if zebra and n % 2:
                self.box(QRectF(x, y, total, row_h), self.t["panel"])
            cx = x
            for w, cell in zip(cols, row):
                parts = cell if isinstance(cell, list) else [cell]
                self.run(cx + 8, y + (row_h - size * 1.2) / 2, parts, size)
                cx += w
            self.hline(x, x + total, y + row_h)
            y += row_h
        return y

    def chrome(self, title: str, url: str = None) -> float:
        """Окно браузера или программы: полоса заголовка и, по желанию, адресная строка (без личных данных)."""
        self.box(QRectF(0, 0, self.w, 40), self.t["panel"])
        for k, c in enumerate(("#ff5f57", "#febc2e", "#28c840")):
            self.box(QRectF(14 + k * 20, 14, 12, 12), c, radius=6)
        self.run(84, 11, title, 13, self.t["muted"])
        y = 40
        if url:
            self.box(QRectF(0, 40, self.w, 38), self.t["bg"])
            self.box(QRectF(84, 46, self.w - 168, 26), self.t["panel"], radius=13)
            self.run(102, 51, url, 13, self.t["muted"])
            y = 78
        self.hline(0, self.w, y)
        return y

    def finish(self) -> QImage:
        self.p.end()
        return self.img


def draw_face(pg: Page, r: QRectF, rng, grey: bool = False):
    """Фото на документе: фон, плечи, голова, волосы, глаза, брови, нос, рот (вымышленное лицо). Разметка: face."""
    p = pg.p
    p.save()
    p.setClipRect(r)
    skin = QColor(rng.choice(["#e8c4a8", "#d9b08c", "#f0d2bc"]))
    hair = QColor(rng.choice(["#3b2a20", "#6b4a2b", "#1f1f1f", "#a07850"]))
    if grey:
        skin = QColor(skin.lightness(), skin.lightness(), skin.lightness())
        hair = QColor(hair.lightness(), hair.lightness(), hair.lightness())
    pg.box(r, "#c9d1d8" if not grey else "#cfcfcf")
    cx, w, h = r.center().x(), r.width(), r.height()
    pg.box(QRectF(r.left() + w * 0.08, r.top() + h * 0.80, w * 0.84, h * 0.5), "#2f3b4c" if not grey else "#444444", radius=w * 0.3)
    pg.box(QRectF(cx - w * 0.11, r.top() + h * 0.62, w * 0.22, h * 0.22), skin.darker(110).name())
    head = QRectF(cx - w * 0.27, r.top() + h * 0.17, w * 0.54, h * 0.56)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(hair)
    p.drawEllipse(QRectF(head.left() - w * 0.03, head.top() - h * 0.05, head.width() + w * 0.06, head.height() * 0.62))
    p.setBrush(skin)
    p.drawEllipse(head)
    p.setBrush(hair)
    p.drawChord(QRectF(head.left(), head.top() - h * 0.02, head.width(), head.height() * 0.5), 0, 180 * 16)
    ey = head.top() + head.height() * 0.48
    for sx in (-1, 1):
        ex = cx + sx * head.width() * 0.2
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QPointF(ex, ey), head.width() * 0.09, head.height() * 0.045)
        p.setBrush(QColor("#2a2a2a"))
        p.drawEllipse(QPointF(ex, ey), head.width() * 0.045, head.height() * 0.042)
        p.setPen(QPen(hair, max(2.0, h * 0.012)))
        p.drawLine(QPointF(ex - head.width() * 0.1, ey - head.height() * 0.09), QPointF(ex + head.width() * 0.1, ey - head.height() * 0.1))
        p.setPen(Qt.PenStyle.NoPen)
    p.setPen(QPen(skin.darker(135), max(1.5, h * 0.008)))
    p.drawLine(QPointF(cx, ey + head.height() * 0.04), QPointF(cx - head.width() * 0.04, ey + head.height() * 0.2))
    p.setPen(QPen(QColor("#9a4a48") if not grey else QColor("#555555"), max(2.0, h * 0.012)))
    p.drawLine(QPointF(cx - head.width() * 0.12, ey + head.height() * 0.3), QPointF(cx + head.width() * 0.12, ey + head.height() * 0.3))
    p.restore()
    pg.mark(r, "face", "")


def draw_signature(pg: Page, x: float, y: float, w: float, h: float, rng, color: str = "#1a1a6e"):
    """Росчерк подписи в рамке (x, y, w, h); разметка: signature по рамке пути."""
    path = QPainterPath(QPointF(x, y + h * rng.uniform(0.5, 0.9)))
    n = 4
    for k in range(n):
        x1 = x + w * (k + 1) / n
        path.cubicTo(QPointF(x1 - w / n * 0.7, y + h * rng.uniform(0.0, 0.3)),
                     QPointF(x1 - w / n * 0.3, y + h * rng.uniform(0.7, 1.0)), QPointF(x1, y + h * rng.uniform(0.3, 0.7)))
    pg.p.setPen(QPen(QColor(color), 2.4))
    pg.p.setBrush(Qt.BrushStyle.NoBrush)
    pg.p.drawPath(path)
    pg.mark(path.boundingRect().adjusted(-2, -2, 2, 2), "signature", "")


# --- снимки с личными данными ---------------------------------------------------------------------------------------

def pos_bank(pg, rng, lang):
    t = pg.t
    me = person(rng, lang)
    a, b = person(rng, lang), person(rng, lang)
    T = {"bg": ("Примерна Банк · Онлайн банкиране", "Сметки", "Титуляр:", "Наличност", "BIC", "Последни движения",
                ["Дата", "Описание", "Сума"], "Превод от ", "Превод към ", "Плащане с карта LIDL VARNA", "Такса обслужване",
                "лв.", "Карта", "BG"),
         "ru": ("Пример Банк · Интернет-банк", "Счета", "Владелец:", "Остаток", "BIC", "Последние операции",
                ["Дата", "Описание", "Сумма"], "Перевод от ", "Перевод для ", "Оплата картой LIDL VARNA", "Комиссия за обслуживание",
                "EUR", "Карта", "LT"),
         "en": ("Example Bank · Online banking", "Accounts", "Account holder:", "Available balance", "BIC", "Recent transactions",
                ["Date", "Description", "Amount"], "Transfer from ", "Transfer to ", "Card payment TESCO STORES", "Monthly fee",
                "GBP", "Card", "GB")}[lang]
    y = pg.chrome(T[0], "https://ibank.example.com/accounts")
    pg.box(QRectF(0, y, 220, pg.h - y), t["panel"])
    for k, item in enumerate((T[1], T[5], T[12])):
        pg.run(24, y + 30 + k * 36, item, 15, t["accent"] if k == 0 else t["text"], k == 0)
    x0 = 260
    pg.run(x0, y + 26, T[1], 24, bold=True)
    pg.run(x0, y + 72, [T[2] + " ", (me["full"] if lang != "en" else f"{me['first']} {me['last']}", "name")], 15)
    cc = T[13]
    acc = iban(rng, cc, IBAN_FMT[cc])
    small = lang == "bg"   # мелкий серый IBAN (как в банковских страницах)
    pg.run(x0, y + 104, ["IBAN: ", (group(acc), "iban")], 11 if small else 15, t["muted"] if small else t["text"])
    pg.run(x0, y + 132, f"{T[4]}: {'EXBGBGSF' if cc == 'BG' else 'EXLTLT2X' if cc == 'LT' else 'EXGBGB2L'}", 13, t["muted"])
    bal = f"{rng.randint(1, 9)} {rng.randint(100, 999)},{rng.randint(10, 99)} {T[11]}"
    pg.run(x0 + 520, y + 72, T[3], 13, t["muted"])
    pg.run(x0 + 520, y + 92, [(bal, "amount", True)], 26, bold=True)
    last4 = digits(rng, 4)
    pg.run(x0 + 520, y + 136, [f"{T[12]} VISA ", (f"•••• {last4}", "card", True)], 13, t["muted"])
    pg.run(x0, y + 184, T[5], 17, bold=True)
    rows = []
    for k in range(6):
        date = f"{rng.randint(1, 24):02d}.11.2026"
        amt = f"{rng.choice(['+', '-'])}{rng.randint(5, 900)},{rng.randint(10, 99)}"
        if k in (0, 3):
            who = a if k == 0 else b
            desc = [T[7] if k == 0 else T[8], (who["full"] if lang != "en" else f"{who['first']} {who['last']}", "name")]
        else:
            desc = T[9] if k % 2 else T[10]
        rows.append([date, desc, (amt, "amount", True)])
    pg.table(x0, y + 216, [140, 440, 160], rows, T[6], 14, 34)


def pos_invoice(pg, rng, lang):
    t = pg.t
    buyer = person(rng, lang)
    y = pg.chrome({"bg": "Фактура_0000001234.pdf", "ru": "Счёт_1234.pdf", "en": "Invoice_INV-2026-0042.pdf"}[lang])
    pg.box(QRectF(0, y, pg.w, pg.h - y), t["viewer"])
    sheet = QRectF(120, y + 20, pg.w - 240, pg.h - y - 20)
    pg.box(sheet, "#ffffff")
    x, yy = sheet.left() + 50, sheet.top() + 40
    ink, grey = "#111111", "#555555"
    if lang == "bg":
        seller_id, buyer_id = eik(rng), eik(rng)
        pg.run(x, yy, "ФАКТУРА № 0000001234", 22, ink, True)
        pg.run(x + 470, yy + 4, "Дата: 18.11.2026", 14, ink)
        yy += 56
        pg.run(x, yy, "Доставчик", 13, grey, True)
        pg.run(x + 400, yy, "Получател", 13, grey, True)
        pg.run(x, yy + 24, "„Тестова Търговия“ ЕООД", 14, ink)
        pg.run(x + 400, yy + 24, ["ЕТ „", (f"{buyer['first']} {buyer['last']}", "name"), "“"], 14, ink)
        pg.run(x, yy + 46, ["ЕИК: ", (seller_id, "company_id", True)], 14, ink)
        pg.run(x + 400, yy + 46, ["ЕИК: ", (buyer_id, "company_id")], 14, ink)
        pg.run(x, yy + 68, ["ДДС №: ", ("BG" + seller_id, "company_id", True)], 14, ink)
        pg.run(x + 400, yy + 68, ["ДДС №: ", ("BG" + buyer_id, "company_id")], 14, ink)
        pg.run(x, yy + 90, ["Адрес: ", ("гр. Варна, бул. „Примерен“ 1", "address", True)], 14, ink)
        pg.run(x + 400, yy + 90, ["Адрес: ", (buyer["addr"], "address")], 13, ink)
        pg.run(x + 400, yy + 112, ["Тел.: ", (buyer["phone"], "phone")], 14, ink)
        pg.run(x + 400, yy + 134, ["Имейл: ", (buyer["email"], "email")], 14, ink)
        head = ["№", "Наименование", "К-во", "Ед. цена", "Стойност"]
        items = [["1", "Нагревателно фолио 50 см", "12 м", "18,50", "222,00"], ["2", "Терморегулатор TR-200", "1 бр.", "64,90", "64,90"],
                 ["3", "Монтажен комплект", "1 бр.", "15,00", "15,00"]]
        tot = ["Данъчна основа: 301,90 лв.", "ДДС 20 %: 60,38 лв.", "Общо: 362,28 лв."]
    elif lang == "ru":
        seller_id, buyer_id = inn10(rng), inn12(rng)
        pg.run(x, yy, "СЧЁТ НА ОПЛАТУ № 1234 от 18.11.2026", 21, ink, True)
        yy += 56
        pg.run(x, yy, "Поставщик", 13, grey, True)
        pg.run(x + 400, yy, "Покупатель", 13, grey, True)
        pg.run(x, yy + 24, "ООО «Пример Торг»", 14, ink)
        pg.run(x + 400, yy + 24, ["ИП ", (f"{buyer['last']} {buyer['first']} {buyer['mid']}", "name")], 14, ink)
        pg.run(x, yy + 46, ["ИНН ", (seller_id, "company_id", True), " КПП 770101001"], 14, ink)
        pg.run(x + 400, yy + 46, ["ИНН ", (buyer_id, "national_id")], 14, ink)
        pg.run(x, yy + 68, ["Адрес: ", ("г. Казань, ул. Примерная, 1", "address", True)], 14, ink)
        pg.run(x + 400, yy + 68, ["Адрес: ", (buyer["addr"], "address")], 13, ink)
        pg.run(x + 400, yy + 90, ["Тел.: ", (buyer["phone"], "phone")], 14, ink)
        pg.run(x + 400, yy + 112, ["E-mail: ", (buyer["email"], "email")], 14, ink)
        head = ["№", "Товары (работы, услуги)", "Кол-во", "Цена", "Сумма"]
        items = [["1", "Плёнка нагревательная 50 см", "12 м", "950,00", "11 400,00"], ["2", "Терморегулятор TR-200", "1 шт.", "3 200,00", "3 200,00"],
                 ["3", "Монтажный комплект", "1 шт.", "750,00", "750,00"]]
        tot = ["Итого: 15 350,00 руб.", "В том числе НДС 20 %: 2 558,33 руб.", "Всего к оплате: 15 350,00 руб."]
    else:
        seller_id, buyer_id = gb_vat(rng), gb_vat(rng)
        pg.run(x, yy, "INVOICE  #INV-2026-0042", 22, ink, True)
        pg.run(x + 470, yy + 4, "Date: 18 Nov 2026", 14, ink)
        yy += 56
        pg.run(x, yy, "From", 13, grey, True)
        pg.run(x + 400, yy, "Bill to", 13, grey, True)
        pg.run(x, yy + 24, "Sample Trading Ltd", 14, ink)
        pg.run(x + 400, yy + 24, [(f"{buyer['first']} {buyer['last']}", "name")], 14, ink)
        pg.run(x, yy + 46, ["VAT No. ", (f"GB {seller_id[:3]} {seller_id[3:7]} {seller_id[7:]}", "company_id", True)], 14, ink)
        pg.run(x + 400, yy + 46, [(buyer["addr"], "address")], 13, ink)
        pg.run(x, yy + 68, [("1 Commerce Way, Sampleton SN1 1AA", "address", True)], 14, ink)
        pg.run(x + 400, yy + 68, ["Tel: ", (buyer["phone"], "phone")], 14, ink)
        pg.run(x + 400, yy + 90, ["Email: ", (buyer["email"], "email")], 14, ink)
        pg.run(x + 400, yy + 112, ["Customer VAT: ", (f"GB {buyer_id[:3]} {buyer_id[3:7]} {buyer_id[7:]}", "company_id")], 14, ink)
        head = ["#", "Description", "Qty", "Unit price", "Amount"]
        items = [["1", "Heating film 50 cm", "12 m", "15.40", "184.80"], ["2", "Thermostat TR-200", "1", "54.00", "54.00"],
                 ["3", "Installation kit", "1", "12.50", "12.50"]]
        tot = ["Subtotal: £251.30", "VAT 20%: £50.26", "Total due: £301.56"]
    save = pg.t
    pg.t = THEMES["light"]
    yy2 = pg.table(x, yy + 180, [40, 330, 90, 110, 110], items, head, 13, 30)
    pg.t = save
    for k, line in enumerate(tot):
        pg.run(x + 420, yy2 + 20 + k * 24, line, 14, ink, k == 2)


def pos_contract(pg, rng, lang):
    a, b = person(rng, lang, "f"), person(rng, lang, "m")
    y = pg.chrome({"bg": "Договор_наем.pdf", "ru": "Договор_аренды.pdf", "en": "Tenancy_agreement.pdf"}[lang])
    pg.box(QRectF(0, y, pg.w, pg.h - y), pg.t["viewer"])
    sheet = QRectF(100, y + 20, pg.w - 200, pg.h - y - 20)
    pg.box(sheet, "#ffffff")
    x, yy, ink, s = sheet.left() + 56, sheet.top() + 44, "#111111", 14
    L = 26
    if lang == "bg":
        pg.run(x + 230, yy, "ДОГОВОР ЗА НАЕМ НА ЖИЛИЩЕ", 19, ink, True, SERIF)
        yy += 48
        lines = [
            ["Днес, 03.11.2026 г., в гр. Варна, между:"],
            ["1. ", (a["full_mid"], "name"), ", родена на ", (dmy(a["birth"]), "birthdate"), ", ЕГН ", (a["nat_id"], "national_id"), ","],
            ["   л.к. № ", (a["id_no"], "doc"), ", с адрес: ", (a["addr"], "address"), ","],
            ["   наричана по-долу НАЕМОДАТЕЛ, и"],
            ["2. ", (b["full_mid"], "name"), ", роден на ", (dmy(b["birth"]), "birthdate"), ", ЕГН ", (b["nat_id"], "national_id"), ","],
            ["   л.к. № ", (b["id_no"], "doc"), ", с адрес: ", (b["addr"], "address"), ","],
            ["   наричан по-долу НАЕМАТЕЛ, се сключи настоящият договор за следното:"],
            [""],
            ["Чл. 1. Наемодателят предоставя за ползване жилище с площ 64 кв. м срещу месечен наем 450 лв."],
            ["Чл. 2. Договорът се сключва за срок от 12 месеца, считано от 01.12.2026 г."],
            ["Чл. 3. Наемът се плаща до 5-о число на месеца по банков път."],
        ]
        sig = ("НАЕМОДАТЕЛ:", "НАЕМАТЕЛ:")
    elif lang == "ru":
        pg.run(x + 240, yy, "ДОГОВОР АРЕНДЫ КВАРТИРЫ", 19, ink, True, SERIF)
        yy += 48
        lines = [
            ["г. Казань                                                                                   03 ноября 2026 г."],
            [(a["full_mid"], "name"), ", дата рождения ", (dmy(a["birth"]), "birthdate"), ","],
            ["паспорт ", (a["id_no"], "doc"), ", ИНН ", (a["nat_id"], "national_id"), ", зарегистрирована по адресу:"],
            [(a["addr"], "address"), ", именуемая в дальнейшем «Арендодатель», и"],
            [(b["full_mid"], "name"), ", дата рождения ", (dmy(b["birth"]), "birthdate"), ","],
            ["паспорт ", (b["id_no"], "doc"), ", зарегистрированный по адресу: ", (b["addr"], "address"), ","],
            ["именуемый в дальнейшем «Арендатор», заключили настоящий договор о нижеследующем:"],
            [""],
            ["1. Арендодатель передаёт Арендатору во временное пользование квартиру площадью 42 кв. м."],
            ["2. Срок аренды 11 месяцев с 01.12.2026 г. Арендная плата 35 000 руб. в месяц."],
            ["3. Оплата производится не позднее 5-го числа каждого месяца."],
        ]
        sig = ("Арендодатель:", "Арендатор:")
    else:
        pg.run(x + 250, yy, "TENANCY AGREEMENT", 19, ink, True, SERIF)
        yy += 48
        lines = [
            ["This agreement is made on 3 November 2026 between:"],
            ["(1) ", (a["full"], "name"), ", born ", (dmy(a["birth"]), "birthdate"), ", National Insurance No. ", (a["nat_id"], "national_id"), ","],
            ["    passport no. ", (a["id_no"], "doc"), ", of ", (a["addr"], "address"), " (the Landlord); and"],
            ["(2) ", (b["full"], "name"), ", born ", (dmy(b["birth"]), "birthdate"), ", National Insurance No. ", (b["nat_id"], "national_id"), ","],
            ["    passport no. ", (b["id_no"], "doc"), ", of ", (b["addr"], "address"), " (the Tenant)."],
            [""],
            ["1. The Landlord lets the property to the Tenant for a term of 12 months from 1 December 2026."],
            ["2. The rent is £950 per calendar month, payable in advance on the 1st day of each month."],
            ["3. The deposit of £1,100 will be protected in a government-approved scheme within 30 days."],
        ]
        sig = ("Landlord:", "Tenant:")
    for parts in lines:
        pg.run(x, yy, parts, s, ink, family=SERIF if lang != "en" else SANS)
        yy += L
    yy += 30
    pg.run(x, yy, sig[0], s, ink, True)
    pg.run(x + 420, yy, sig[1], s, ink, True)
    draw_signature(pg, x + 120, yy - 18, 170, 46, rng)
    draw_signature(pg, x + 520, yy - 18, 150, 46, rng)


def pos_chat(pg, rng, lang):
    t = pg.t
    c = person(rng, lang)
    other = person(rng, lang)
    T = {"bg": ("Чатове", ["Работа", "Семейство", "Доставки", "Фирма Тест"], "на линия"),
         "ru": ("Чаты", ["Работа", "Семья", "Доставки", "Компания Тест"], "в сети"),
         "en": ("Chats", ["Work", "Family", "Deliveries", "Test Co"], "online")}[lang]
    y = pg.chrome("Messenger")
    pg.box(QRectF(0, y, 280, pg.h - y), t["panel"])
    pg.run(20, y + 18, T[0], 18, bold=True)
    for k, name in enumerate(T[1]):
        pg.run(70, y + 70 + k * 60, name, 15)
        pg.box(QRectF(20, y + 64 + k * 60, 38, 38), t["line"], radius=19)
    sel = y + 70 + 4 * 60
    pg.box(QRectF(0, sel - 12, 280, 56), t["head"])
    pg.box(QRectF(20, sel - 6, 38, 38), t["accent"], radius=19)
    pg.run(70, sel, [(c["full"] if lang != "en" else f"{c['first']} {c['last']}", "name")], 15, bold=True)
    pg.box(QRectF(280, y, pg.w - 280, 64), t["bg"])
    pg.run(310, y + 12, [(c["full"] if lang != "en" else f"{c['first']} {c['last']}", "name")], 17, bold=True)
    pg.run(310, y + 36, T[2], 12, t["muted"])
    pg.hline(280, pg.w, y + 64)
    msgs = {"bg": [("in", ["Здравей! Ще ти пратя данните за доставката."]),
                   ("in", ["Телефонът ми е ", (c["phone"], "phone"), ", звънни преди да дойдеш."]),
                   ("out", ["Добре, а имейл за фактурата?"]),
                   ("in", ["Пиши на ", (c["email"], "email")]),
                   ("in", ["Адресът е ", (c["addr"], "address")]),
                   ("out", ["Благодаря, утре между 10 и 12 ч."]),
                   ("in", ["Ако не вдигам, търси ", (other["first"], "name"), " на ", (other["phone"], "phone")])],
            "ru": [("in", ["Привет! Пришлю данные для доставки."]),
                   ("in", ["Мой телефон ", (c["phone"], "phone"), ", позвони заранее."]),
                   ("out", ["Хорошо, а почта для счёта?"]),
                   ("in", ["Пиши на ", (c["email"], "email")]),
                   ("in", ["Адрес: ", (c["addr"], "address")]),
                   ("out", ["Принято, завтра с 10 до 12."]),
                   ("in", ["Если не отвечу, звони ", (other["first"], "name"), ": ", (other["phone"], "phone")])],
            "en": [("in", ["Hi! I'll send you the delivery details."]),
                   ("in", ["My number is ", (c["phone"], "phone"), ", please call before you come."]),
                   ("out", ["Sure, and an email for the invoice?"]),
                   ("in", ["Use ", (c["email"], "email")]),
                   ("in", ["Address: ", (c["addr"], "address")]),
                   ("out", ["Got it, tomorrow between 10 and 12."]),
                   ("in", ["If I don't answer, call ", (other["first"], "name"), " on ", (other["phone"], "phone")])]}[lang]
    yy = y + 90
    for side, parts in msgs:
        w = sum(pg.width(p if isinstance(p, str) else p[0], 15) for p in parts) + 28
        x = 310 if side == "in" else pg.w - 30 - w
        pg.box(QRectF(x, yy, w, 38), t["bubble_in"] if side == "in" else t["bubble_out"], radius=12)
        pg.run(x + 14, yy + 10, parts, 15)
        pg.run(x + w - 40, yy + 40, f"{rng.randint(9, 21)}:{rng.randint(10, 59)}", 10, t["muted"])
        yy += 62


def pos_form(pg, rng, lang):
    t = pg.t
    me = person(rng, lang)
    T = {"bg": ("Регистрация на клиент", ["Име", "Фамилия", "Имейл", "Телефон", "Дата на раждане", "Адрес", "Град", "Пощенски код"],
                "Съгласен съм с общите условия", "Регистрирай се", "https://shop.example.bg/register"),
         "ru": ("Регистрация покупателя", ["Имя", "Фамилия", "Электронная почта", "Телефон", "Дата рождения", "Адрес", "Город", "Индекс"],
                "Согласен с условиями обработки данных", "Зарегистрироваться", "https://shop.example.ru/register"),
         "en": ("Create your account", ["First name", "Last name", "Email", "Phone", "Date of birth", "Address", "Town", "Postcode"],
                "I agree to the terms and conditions", "Sign up", "https://shop.example.co.uk/register")}[lang]
    y = pg.chrome(T[0], T[4])
    x = 280
    pg.run(x, y + 28, T[0], 24, bold=True)
    street = me["addr"].split(", ", 1)[1] if lang != "en" else me["addr"].rsplit(",", 1)[0]
    vals = [(me["first"], "name"), (me["last"], "name"), (me["email"], "email"), (me["phone"], "phone"),
            (dmy(me["birth"]), "birthdate"), (street, "address"), (me["city"], "address", True), (me["post"], "address", True)]
    yy = y + 80
    for k, (label, val) in enumerate(zip(T[1], vals)):
        col = k % 2
        cx = x + col * 330
        pg.run(cx, yy, label, 13, t["muted"])
        pg.box(QRectF(cx, yy + 22, 300, 36), t["input"], t["line"], 6)
        pg.run(cx + 12, yy + 31, [val], 15)
        if col == 1:
            yy += 84
    pg.box(QRectF(x, yy + 8, 18, 18), t["accent"], radius=4)
    pg.run(x + 30, yy + 8, T[2], 14)
    pg.box(QRectF(x, yy + 50, 200, 42), t["accent"], radius=8)
    pg.run(x + 24, yy + 61, T[3], 15, "#ffffff", True)


def pos_licence(pg, rng, lang):
    me = person(rng, lang)
    pg.box(QRectF(0, 0, pg.w, pg.h), "#cfc8be")
    card = QRectF(40, 36, pg.w - 80, pg.h - 72)
    g = QLinearGradient(card.topLeft(), card.bottomRight())
    g.setColorAt(0, QColor("#f4dfe6"))
    g.setColorAt(0.5, QColor("#eef0f4"))
    g.setColorAt(1, QColor("#d9e6f2"))
    pg.p.setPen(Qt.PenStyle.NoPen)
    pg.p.setBrush(g)
    pg.p.drawRoundedRect(card, 28, 28)
    pg.box(QRectF(card.left() + 22, card.top() + 22, 64, 44), "#24408e", radius=4)
    pg.run(card.left() + 38, card.top() + 34, {"bg": "BG", "ru": "RUS", "en": "UT"}[lang], 15, "#ffd84d", True)
    head = {"bg": ("РЕПУБЛИКА БЪЛГАРИЯ", "СВИДЕТЕЛСТВО ЗА УПРАВЛЕНИЕ", "DRIVING LICENCE"),
            "ru": ("РОССИЙСКАЯ ФЕДЕРАЦИЯ", "ВОДИТЕЛЬСКОЕ УДОСТОВЕРЕНИЕ", "PERMIS DE CONDUIRE"),
            "en": ("UTOPIA", "DRIVING LICENCE", "")}[lang]
    hx = card.left() + 320
    pg.run(hx, card.top() + 20, head[0], 16, "#1d2a5c", True)
    pg.run(hx, card.top() + 44, head[1], 22, "#1d2a5c", True)
    if head[2]:
        pg.run(hx, card.top() + 74, head[2], 18, "#1d2a5c", True)
    draw_face(pg, QRectF(card.left() + 40, card.top() + 120, 210, 270), rng)
    ink = "#121212"
    y0, step, mx, vx = card.top() + 112, 31, hx, hx + 52
    up = str.upper
    issued = (rng.randint(2016, 2025), rng.randint(1, 12), rng.randint(1, 28))
    exp = (issued[0] + 10, issued[1], issued[2])
    rows = []
    if lang == "en":
        rows += [("1.", [(up(me["last"]), "name")]), ("2.", [(up(me["first"]) + " " + up(rng.choice(['ANNE', 'MARIE', 'JAMES', 'ALEX'])), "name")])]
    else:
        rows += [("1.", [(up(me["last"]), "name")]), ("", [(up(me["llast"]), "name")]),
                 ("2.", [(up(me["first"] + (" " + me["mid"] if lang == "ru" else "")), "name")]),
                 ("", [(up(me["lfirst"] + (" " + latin(me["mid"]).capitalize() if lang == "ru" else "")), "name")])]
    rows.append(("3.", [(f"{dmy(me['birth'])} {up(me['city'] if lang != 'en' else me['city'])}", "birthdate")]))
    auth = {"bg": "МВР " + up(me["city"]), "ru": "ГИБДД 1601", "en": "DVLA UTOPIA"}[lang]
    rows.append(("4a.", [(dmy(issued), "doc"), "    4b. ", (dmy(exp), "doc")]))
    rows.append(("4c.", [(auth, "doc", True)]))
    if lang == "bg":
        rows.append(("4d.", [(me["nat_id"], "national_id")]))
    lic_no = {"bg": digits(rng, 9), "ru": f"{digits(rng, 2)} {digits(rng, 2)} {digits(rng, 6)}",
              "en": (up(latin(me["last"]))[:5].ljust(5, "9") + f"{me['birth'][0] % 10}{me['birth'][1]:02d}{me['birth'][2]:02d}"
                     + f"{me['birth'][0] % 100 // 10}" + up(me["first"][0]) + "X9AB")}[lang]
    rows.append(("5.", [(lic_no, "doc")]))
    y = y0
    for mark, parts in rows:
        if mark:
            pg.run(mx, y, mark, 19, ink)
        pg.run(vx, y, parts, 19, ink)
        y += step
    pg.run(mx, y + 6, "7.", 19, ink)
    draw_signature(pg, vx + 10, y - 4, 190, 44, rng)
    y += 52
    addr = me["addr"]
    pg.run(mx, y, "8.", 19, ink)
    pg.run(vx, y, [(up(addr) if lang != "en" else up(addr), "address")], 15 if len(addr) > 34 else 17, ink)
    y += step
    pg.run(mx, y, "9.", 19, ink)
    pg.run(vx, y, "AM B1 B", 19, ink)


def pos_passport(pg, rng, lang):
    me = person(rng, lang)
    pg.box(QRectF(0, 0, pg.w, pg.h), "#bdb6aa")
    page = QRectF(30, 30, pg.w - 60, pg.h - 60)
    g = QLinearGradient(page.topLeft(), page.bottomRight())
    g.setColorAt(0, QColor("#eef0e6"))
    g.setColorAt(1, QColor("#e2e8ee"))
    pg.p.setPen(Qt.PenStyle.NoPen)
    pg.p.setBrush(g)
    pg.p.drawRoundedRect(page, 14, 14)
    cc = {"bg": "BGR", "ru": "RUS", "en": "UTO"}[lang]
    country = {"bg": "РЕПУБЛИКА БЪЛГАРИЯ / REPUBLIC OF BULGARIA", "ru": "РОССИЙСКАЯ ФЕДЕРАЦИЯ / RUSSIAN FEDERATION",
               "en": "UTOPIA"}[lang]
    title = {"bg": "ПАСПОРТ / PASSPORT", "ru": "ПАСПОРТ / PASSPORT", "en": "PASSPORT"}[lang]
    L = {"bg": ["Фамилия/Surname", "Име/Given names", "Гражданство/Nationality", "Дата на раждане/Date of birth",
                "ЕГН/Personal No.", "Пол/Sex", "Място на раждане/Place of birth", "Дата на издаване/Date of issue",
                "Валидност/Date of expiry", "Паспорт №/Passport No.", "Подпис/Signature"],
         "ru": ["Фамилия/Surname", "Имя/Given names", "Гражданство/Nationality", "Дата рождения/Date of birth",
                "", "Пол/Sex", "Место рождения/Place of birth", "Дата выдачи/Date of issue",
                "Дата окончания срока действия/Date of expiry", "Номер паспорта/Passport No.", "Подпись/Signature"],
         "en": ["Surname", "Given names", "Nationality", "Date of birth", "Personal No.", "Sex", "Place of birth",
                "Date of issue", "Date of expiry", "Passport No.", "Signature"]}[lang]
    pg.run(page.left() + 300, page.top() + 18, country, 15, "#203050", True)
    pg.run(page.left() + 300, page.top() + 42, title, 22, "#203050", True)
    draw_face(pg, QRectF(page.left() + 36, page.top() + 92, 220, 280), rng, grey=(lang != "ru"))
    up = str.upper
    sur = up(me["last"]) + ("/" + up(me["llast"]) if lang != "en" else "")
    giv = up(me["first"]) + ("/" + up(me["lfirst"]) if lang != "en" else "")
    issued = (rng.randint(2017, 2025), rng.randint(1, 12), rng.randint(1, 28))
    exp = (issued[0] + 10, issued[1], issued[2])
    number = {"bg": digits(rng, 9), "ru": digits(rng, 2) + digits(rng, 7), "en": digits(rng, 9)}[lang]
    pers = me["nat_id"] if lang == "bg" else (digits(rng, 10) if lang == "en" else "")
    x, x2, y = page.left() + 300, page.left() + 640, page.top() + 92
    lab, val = "#555555", "#111111"

    def field(xx, yy, label, parts, size=19):
        pg.run(xx, yy, label, 11, lab)
        pg.run(xx, yy + 16, parts, size, val)

    field(x, y, L[0], [(sur, "name")])
    field(x2, y, L[9], [(number, "doc")])
    field(x, y + 54, L[1], [(giv, "name")])
    field(x, y + 108, L[2], {"bg": "БЪЛГАРИЯ/BGR", "ru": "РОССИЙСКАЯ ФЕДЕРАЦИЯ/RUS", "en": "UTOPIAN"}[lang], 17)
    field(x, y + 162, L[3], [(dmy(me["birth"]), "birthdate")])
    if L[4]:
        field(x2, y + 162, L[4], [(pers, "national_id")])
    field(x, y + 216, L[5], "Ж/F" if me["sex"] == "f" and lang != "en" else "М/M" if lang != "en" else me["sex"].upper(), 17)
    field(x2 - 170, y + 216, L[6], [(up(me["city"] if lang != "en" else me["city"]), "doc", True)], 17)
    field(x, y + 270, L[7], [(dmy(issued), "doc")])
    field(x2, y + 270, L[8], [(dmy(exp), "doc")])
    pg.run(page.left() + 36, y + 300, L[10], 11, lab)
    draw_signature(pg, page.left() + 50, y + 318, 180, 40, rng)
    s_l = up(latin(me["last"])) if lang != "en" else up(me["last"])
    g_l = up(latin(me["first"])) if lang != "en" else up(me["first"])
    b = me["birth"]
    l1, l2 = mrz_td3(cc, s_l, g_l, number, cc, f"{b[0] % 100:02d}{b[1]:02d}{b[2]:02d}", me["sex"].upper(),
                     f"{exp[0] % 100:02d}{exp[1]:02d}{exp[2]:02d}", pers)
    pg.box(QRectF(page.left(), page.bottom() - 100, page.width(), 100), "#f2f2ee")
    pg.run(page.left() + 24, page.bottom() - 88, [(l1, "mrz")], 23, val, family=MONO)
    pg.run(page.left() + 24, page.bottom() - 48, [(l2, "mrz")], 23, val, family=MONO)


def pos_card_photo(pg, rng, lang):
    """Фото банковской карты на неровном фоне: выпуклые светлые цифры (bg), тёмные выпуклые на серебристой карте (ru),
    плоские золотистые на бордовой (en)."""
    me = person(rng, lang)
    g = QLinearGradient(QPointF(0, 0), QPointF(pg.w, pg.h))
    g.setColorAt(0, QColor("#7a5a3c"))
    g.setColorAt(0.5, QColor("#9b7650"))
    g.setColorAt(1, QColor("#5e4630"))
    pg.p.fillRect(QRectF(0, 0, pg.w, pg.h), g)
    pg.p.setPen(QPen(QColor(60, 40, 20, 60), 3))
    for k in range(14):   # волокна дерева
        yy = 20 + k * 47 + rng.uniform(-8, 8)
        pg.p.drawLine(QPointF(0, yy), QPointF(pg.w, yy + rng.uniform(-25, 25)))
    card = QRectF(110, 90, 680, 428)
    style = {"bg": ("#0f2b5b", "#1e4c8f", "#e9edf2", True), "ru": ("#c9ccd1", "#eef0f2", "#4a4d52", True),
             "en": ("#5c0f1e", "#8a1c30", "#e3c77a", False)}[lang]
    cg = QLinearGradient(card.topLeft(), card.bottomRight())
    cg.setColorAt(0, QColor(style[0]))
    cg.setColorAt(1, QColor(style[1]))
    pg.p.setPen(Qt.PenStyle.NoPen)
    pg.p.setBrush(QColor(0, 0, 0, 70))
    pg.p.drawRoundedRect(card.translated(8, 10), 30, 30)
    pg.p.setBrush(cg)
    pg.p.drawRoundedRect(card, 30, 30)
    light = style[2]
    pg.run(card.left() + 40, card.top() + 36, {"bg": "PRIMER BANK", "ru": "ПРИМЕР БАНК", "en": "EXAMPLE BANK"}[lang], 24, light, True)
    chip = QRectF(card.left() + 60, card.top() + 130, 86, 64)
    cg2 = QLinearGradient(chip.topLeft(), chip.bottomRight())
    cg2.setColorAt(0, QColor("#e8d18b"))
    cg2.setColorAt(1, QColor("#b8994a"))
    pg.p.setBrush(cg2)
    pg.p.drawRoundedRect(chip, 10, 10)
    brand = "visa" if lang != "ru" else "mc"
    num = card_number(rng, brand)
    text = group(num)
    exp = f"{rng.randint(1, 12):02d}/{rng.randint(27, 31)}"
    holder = (latin(me["first"]) + " " + latin(me["last"])).upper() if lang != "en" else f"{me['first']} {me['last']}".upper()
    emb = style[3]

    def emboss(x, y, parts, size, family=MONO, bold=True):
        if emb:
            pg.run(x + 1.6, y + 1.6, [p if isinstance(p, str) else p[0] for p in parts], size, "#000000" if lang == "bg" else "#8a8d92", bold, family)
            pg.run(x - 1.0, y - 1.0, [p if isinstance(p, str) else p[0] for p in parts], size, "#ffffff", bold, family)
        n0 = len(pg.frags)
        pg.run(x, y, parts, size, light, bold, family)
        return n0

    emboss(card.left() + 50, card.top() + 240, [(text, "card")], 44)
    pg.run(card.left() + 300, card.top() + 316, "VALID\nTHRU".replace("\n", " "), 11, light)
    emboss(card.left() + 390, card.top() + 308, [(exp, "card_exp", True)], 24)
    emboss(card.left() + 50, card.top() + 356, [(holder, "holder")], 26)
    pg.run(card.right() - 150, card.top() + 350, "VISA" if brand == "visa" else "mastercard", 34 if brand == "visa" else 22, light, True, SANS, True)


def pos_clients(pg, rng, lang):
    t = pg.t
    T = {"bg": ("Клиенти · CRM", ["№", "Клиент", "Телефон", "Имейл", "Град", "Поръчки", "Сума, лв."], "Търсене…", "Клиенти (7)"),
         "ru": ("Клиенты · CRM", ["№", "Клиент", "Телефон", "E-mail", "Город", "Заказы", "Сумма, ₽"], "Поиск…", "Клиенты (7)"),
         "en": ("Customers · CRM", ["#", "Customer", "Phone", "Email", "Town", "Orders", "Total, £"], "Search…", "Customers (7)")}[lang]
    y = pg.chrome(T[0], "https://crm.example.com/customers")
    pg.run(30, y + 22, T[3], 22, bold=True)
    pg.box(QRectF(pg.w - 330, y + 18, 300, 34), t["input"], t["line"], 8)
    pg.run(pg.w - 318, y + 26, T[2], 14, t["muted"])
    rows = []
    for k in range(7):
        c = person(rng, lang)
        name = c["full"] if lang != "en" else f"{c['first']} {c['last']}"
        rows.append([str(k + 1), (name, "name"), (c["phone"], "phone"), (c["email"], "email"), (c["city"], "address", True),
                     str(rng.randint(1, 24)), (f"{rng.randint(80, 9900)},{rng.randint(10, 99)}", "amount", True)])
    pg.table(30, y + 76, [44, 220, 190, 310, 120, 90, 110], rows, T[1], 13 if lang != "ru" else 12, 40)


def pos_link(pg, rng, lang):
    t = pg.t
    me = person(rng, lang)
    tok = "".join(rng.choice("abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(32))
    hexs = "".join(rng.choice("0123456789abcdef") for _ in range(40))
    key = "".join(rng.choice("abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ0123456789") for _ in range(24))
    T = {"bg": ("Поща", "Възстановяване на паролата", "Здравейте, ", "Получихме заявка за нова парола. Отворете връзката по-долу:",
                "Връзката е валидна 30 минути. Ако не сте поискали смяна, игнорирайте писмото.",
                "Споделен файл: отчет_ноември.xlsx", "Ключ за API на вашия акаунт:", "От:"),
         "ru": ("Почта", "Восстановление пароля", "Здравствуйте, ", "Мы получили запрос на смену пароля. Откройте ссылку ниже:",
                "Ссылка действует 30 минут. Если вы не запрашивали смену, проигнорируйте письмо.",
                "Общий файл: отчёт_ноябрь.xlsx", "Ключ API вашего аккаунта:", "От:"),
         "en": ("Mail", "Reset your password", "Hello ", "We received a request to reset your password. Open the link below:",
                "The link is valid for 30 minutes. If you didn't ask for this, ignore this email.",
                "Shared file: report_november.xlsx", "Your account API key:", "From:")}[lang]
    y = pg.chrome(T[0])
    pg.box(QRectF(0, y, 250, pg.h - y), t["panel"])
    for k, item in enumerate(({"bg": "Входящи", "ru": "Входящие", "en": "Inbox"}[lang], "Spam", "Archive")):
        pg.run(24, y + 30 + k * 34, item, 15, t["accent"] if k == 0 else t["text"], k == 0)
    x = 290
    pg.run(x, y + 24, T[1], 22, bold=True)
    pg.run(x, y + 62, [T[7] + " Example Accounts <", ("no-reply@accounts.example.com", "email", True), ">"], 13, t["muted"])
    pg.hline(x, pg.w - 40, y + 90)
    pg.run(x, y + 110, [T[2], (me["first"], "name"), ","], 15)
    pg.run(x, y + 142, T[3], 15)
    pg.run(x, y + 174, [(f"https://accounts.example.com/reset?token={tok}", "link")], 14, t["accent"])
    pg.run(x, y + 206, T[4], 14, t["muted"])
    pg.hline(x, pg.w - 40, y + 240)
    pg.run(x, y + 258, T[5], 15)
    pg.run(x, y + 288, [(f"https://files.example.com/d/{hexs}?key={key[:16]}", "link")], 13, t["accent"])
    pg.run(x, y + 330, T[6], 15)
    pg.box(QRectF(x, y + 358, 560, 36), t["panel"], t["line"], 6)
    pg.run(x + 12, y + 367, [("sk_live_" + key, "link")], 14, family=MONO)
    meet = "".join(rng.choice("abcdefghijkmnopqrstuvwxyz") for _ in range(10))
    pg.run(x, y + 420, {"bg": "Среща в 15:00: ", "ru": "Встреча в 15:00: ", "en": "Meeting at 15:00: "}[lang], 15)
    pg.run(x, y + 446, [(f"https://meet.example.com/j/{digits(rng, 11)}?pwd={meet}", "link")], 13, t["accent"])


# --- снимки без личных данных ---------------------------------------------------------------------------------------

def neg_steps(pg, rng, lang):
    T = {"bg": ("Как да подадете заявка за ремонт", ["Отворете менюто „Заявки“ и изберете „Нова“.",
                "Изберете дата от 10.12.2026 до 20.12.2026.", "Опишете проблема в 2-3 изречения.",
                "Прикачете до 5 снимки (до 10 МБ всяка).", "Натиснете „Изпрати“ и изчакайте до 48 часа.",
                "Номерът на заявката е от вида 2026-000123.", "При нужда повторете стъпки 2-4."]),
         "ru": ("Как оформить заявку на ремонт", ["Откройте меню «Заявки» и выберите «Новая».",
                "Выберите дату с 10.12.2026 по 20.12.2026.", "Опишите проблему в 2-3 предложениях.",
                "Приложите до 5 фото (до 10 МБ каждое).", "Нажмите «Отправить» и ожидайте до 48 часов.",
                "Номер заявки имеет вид 2026-000123.", "При необходимости повторите шаги 2-4."]),
         "en": ("How to submit a repair request", ["Open the Requests menu and choose New.",
                "Pick a date between 10.12.2026 and 20.12.2026.", "Describe the problem in 2-3 sentences.",
                "Attach up to 5 photos (max 10 MB each).", "Press Send and wait up to 48 hours.",
                "Request numbers look like 2026-000123.", "If needed, repeat steps 2-4."])}[lang]
    y = pg.chrome(T[0], "https://help.example.com/requests")
    pg.run(60, y + 30, T[0], 24, bold=True)
    for k, s in enumerate(T[1]):
        pg.run(60, y + 90 + k * 40, f"{k + 1}. {s}", 16)
    pg.run(60, y + 90 + 7 * 40 + 10, "4a. " + {"bg": "Допълнително: версия 1.36.4 от 25.11.2026", "ru": "Дополнительно: версия 1.36.4 от 25.11.2026",
                                                "en": "Extra: version 1.36.4 of 25.11.2026"}[lang], 14, pg.t["muted"])


def neg_stats(pg, rng, lang):
    T = {"bg": ("Продажби по години", ["Година", "Поръчки", "Оборот, лв.", "Ръст", "Клиенти", "Среден чек"]),
         "ru": ("Продажи по годам", ["Год", "Заказы", "Оборот, руб.", "Рост", "Клиенты", "Средний чек"]),
         "en": ("Sales by year", ["Year", "Orders", "Revenue, £", "Growth", "Customers", "Avg. order"])}[lang]
    y = pg.chrome(T[0], "https://reports.example.com/sales")
    pg.run(40, y + 24, T[0], 22, bold=True)
    rows = []
    for yr in range(2018, 2027):
        o = rng.randint(1200, 98000)
        rows.append([str(yr), f"{o:,}".replace(",", " "), f"{rng.randint(100000, 9900000):,}".replace(",", " "),
                     f"{rng.uniform(-12, 35):.1f} %", str(rng.randint(300, 40000)), f"{rng.randint(20, 400)},{rng.randint(10, 99)}"])
    yy = pg.table(40, y + 70, [120, 160, 220, 120, 150, 150], rows, T[1], 14, 34)
    pg.run(40, yy + 20, {"bg": "Източник: вътрешна отчетност, 01.01.2018-24.11.2026", "ru": "Источник: внутренняя отчётность, 01.01.2018-24.11.2026",
                         "en": "Source: internal reporting, 01.01.2018-24.11.2026"}[lang], 13, pg.t["muted"])


def neg_order(pg, rng, lang):
    T = {"bg": ("Поръчка № ", "Артикул", "Наименование", "К-во", "Цена", "Статус: изпратена", "Товарителница: ", "Код на отстъпка: WINTER-2026"),
         "ru": ("Заказ № ", "Артикул", "Наименование", "Кол-во", "Цена", "Статус: отправлен", "Трек-номер: ", "Промокод: WINTER-2026"),
         "en": ("Order No. ", "SKU", "Item", "Qty", "Price", "Status: shipped", "Tracking: ", "Discount code: WINTER-2026")}[lang]
    oid = not_luhn(rng, 13, "40")
    y = pg.chrome(T[0] + oid, "https://shop.example.com/orders/" + oid)
    pg.run(40, y + 24, T[0] + oid, 22, bold=True)
    pg.run(40, y + 60, T[5] + " · 24.11.2026 14:05", 14, pg.t["muted"])
    items = []
    for k in range(6):
        sku = f"{rng.randint(1000, 9999)}-{rng.randint(1000, 9999)}-{rng.randint(1000, 9999)}"
        ean = not_luhn(rng, 13, "380")
        items.append([sku, f"{['Нагревателно фолио', 'Терморегулятор', 'Кабел', 'Термостат', 'Сензор', 'Клеми'][k] if lang == 'bg' else ['Плёнка', 'Терморегулятор', 'Кабель', 'Термостат', 'Датчик', 'Клеммы'][k] if lang == 'ru' else ['Heating film', 'Thermostat', 'Cable', 'Controller', 'Sensor', 'Terminals'][k]} · EAN {ean}",
                      str(rng.randint(1, 12)), f"{rng.randint(5, 300)},{rng.randint(10, 99)}"])
    yy = pg.table(40, y + 96, [220, 560, 90, 120], items, list(T[1:5]), 14, 34)
    pg.run(40, yy + 24, T[6] + not_luhn(rng, 16, "37"), 15)
    pg.run(40, yy + 54, T[7], 15)
    pg.run(40, yy + 84, "Invoice ref. 2026/11/000457 · Batch 0099812233", 13, pg.t["muted"])


def neg_code(pg, rng, lang):
    t = pg.t
    cmt = {"bg": "# изчислява отстъпката по години", "ru": "# считает скидку по годам", "en": "# compute discount by year"}[lang]
    code = ["import hashlib", "from datetime import date", "", "RATES = {2024: 0.05, 2025: 0.07, 2026: 0.1}",
            "API_URL = \"https://api.example.com/v1/items?page=2&limit=50\"", "BUILD = 20261125", "", cmt,
            "def discount(total: float, year: int = 2026) -> float:", "    rate = RATES.get(year, 0.0)",
            "    return round(total * (1 - rate), 2)", "", "def checksum(data: bytes) -> str:",
            "    return hashlib.sha1(data).hexdigest()  # " + "".join(rng.choice("0123456789abcdef") for _ in range(12)),
            "", "assert discount(1000.0, 2025) == 930.0", "print(date(2026, 11, 25).isoformat(), 4096, 0x1F4A)"]
    y = pg.chrome("discount.py — Editor")
    pg.box(QRectF(0, y, 56, pg.h - y), t["panel"])
    for k, line in enumerate(code):
        pg.run(14, y + 20 + k * 26, f"{k + 1:>2}", 14, t["muted"], family=MONO)
        pg.run(76, y + 20 + k * 26, line, 15, family=MONO)


def neg_log(pg, rng, lang):
    t = pg.t
    y = pg.chrome("journalctl — app.log")
    lines = []
    for k in range(22):
        ts = f"2026-11-25 {rng.randint(8, 18):02d}:{rng.randint(0, 59):02d}:{rng.randint(0, 59):02d},{rng.randint(0, 999):03d}"
        rid = "-".join("".join(rng.choice("0123456789abcdef") for _ in range(n)) for n in (8, 4, 4, 4, 12))
        lvl = rng.choice(["INFO", "INFO", "INFO", "WARN", "DEBUG"])
        msg = rng.choice([f"GET /api/v1/orders/{rng.randint(100000, 999999)} 200 {rng.randint(3, 900)}ms",
                          f"worker-{rng.randint(1, 16)} processed batch {rng.randint(1000, 9999)} items={rng.randint(10, 500)}",
                          f"cache hit ratio {rng.uniform(0.5, 0.99):.3f} size={rng.randint(1000, 90000)}",
                          f"retry {rng.randint(1, 5)}/5 job={rng.randint(10000000, 99999999)}",
                          f"build 1.36.{rng.randint(0, 9)} ({rng.randint(20260101, 20261125)}) started on port {rng.randint(1024, 65000)}"])
        lines.append(f"{ts} {lvl:<5} [{rid}] {msg}")
    for k, line in enumerate(lines):
        pg.run(16, y + 14 + k * 24, line, 13, t["text"] if "WARN" not in line else "#d29922", family=MONO)


def neg_article(pg, rng, lang):
    T = {"bg": ("Варна посреща международна конференция за енергийна ефективност",
                "Автор: Мария Николова · 24.11.2026 · Варна",
                ["Над 300 участници от София, Пловдив, Бургас и още 12 държави ще се съберат във Варна между 3 и 5 декември. "
                 "Организаторите очакват 40 доклада, посветени на отоплението, изолацията и умните термостати.",
                 "„Интересът расте с около 20 % всяка година“, казва проф. Георги Димитров от Техническия университет. "
                 "По думите му през 2025 г. средната сметка за отопление в България е намаляла с 8 %.",
                 "Програмата включва посещение на три обекта в Девня и Аксаково. Входът за студенти е свободен."]),
         "ru": ("Казань примет международную конференцию по энергоэффективности",
                "Автор: Анна Сергеева · 24.11.2026 · Казань",
                ["Более 300 участников из Москвы, Самары, Перми и ещё 12 стран соберутся в Казани с 3 по 5 декабря. "
                 "Организаторы ожидают 40 докладов об отоплении, утеплении и умных термостатах.",
                 "«Интерес растёт примерно на 20 % в год», говорит профессор Игорь Матвеев из технического университета. "
                 "По его словам, в 2025 году средний счёт за отопление снизился на 8 %.",
                 "В программе посещение трёх объектов в Зеленодольске. Вход для студентов свободный."]),
         "en": ("Sampleton hosts international conference on energy efficiency",
                "By Laura Bennett · 24 Nov 2026 · Sampleton",
                ["More than 300 delegates from London, Leeds, Bristol and 12 other countries will meet in Sampleton from "
                 "3 to 5 December. Organisers expect 40 talks on heating, insulation and smart thermostats.",
                 "\"Interest grows by about 20% every year,\" says Professor Alan Hughes of the Technical University. "
                 "He notes that in 2025 the average heating bill fell by 8%.",
                 "The programme includes visits to three sites near Mockford. Entry is free for students."])}[lang]
    y = pg.chrome("News", "https://news.example.com/2026/11/24/conference")
    x, w = 120, pg.w - 240
    yy = pg.para(x, y + 30, w, T[0], 26, bold=True)
    pg.run(x, yy + 6, T[1], 14, pg.t["muted"])
    yy += 50
    for para in T[2]:
        yy = pg.para(x, yy, w, para, 16) + 14


def neg_calendar(pg, rng, lang):
    t = pg.t
    T = {"bg": ("Декември 2026", ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"], ["Среща екип 10:00", "Доставка №2611", "Отчет Q4", "Склад 08:30", "Коледа"]),
         "ru": ("Декабрь 2026", ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"], ["Планёрка 10:00", "Поставка №2611", "Отчёт Q4", "Склад 08:30", "Корпоратив"]),
         "en": ("December 2026", ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], ["Team sync 10:00", "Delivery #2611", "Q4 report", "Warehouse 08:30", "Christmas"])}[lang]
    y = pg.chrome("Calendar")
    pg.run(30, y + 18, T[0], 24, bold=True)
    cw, ch, x0, y0 = (pg.w - 60) / 7, 96, 30, y + 96
    for k, d in enumerate(T[1]):
        pg.run(x0 + k * cw + 8, y0 - 28, d, 13, t["muted"], True)
    day = 1
    for row in range(5):
        for col in range(7):
            r = QRectF(x0 + col * cw, y0 + row * ch, cw, ch)
            pg.box(r, None, t["line"])
            n = row * 7 + col - 1   # 1 декабря 2026: вторник
            if 0 <= n < 31:
                pg.run(r.left() + 8, r.top() + 6, str(n + 1), 14)
                if rng.random() < 0.3:
                    pg.box(QRectF(r.left() + 6, r.top() + 34, cw - 12, 24), t["accent"], radius=5)
                    pg.run(r.left() + 12, r.top() + 38, rng.choice(T[2]), 12, "#ffffff")
            day += 1


def neg_howto_passport(pg, rng, lang):
    T = {"bg": ("Как да получите паспорт", [
        "1. Подайте заявление в МВР по постоянен адрес или онлайн.", "2. Носете лична карта; в заявлението се попълват ЕГН,",
        "   дата на раждане, място на раждане и адрес (без попълнени примери тук).", "3. Таксата е 40 лв. за 30 работни дни или 80 лв. за 5 дни.",
        "4. Паспортът е валиден 10 години (5 години за деца до 14 г.).", "5. Получаване: лично, с документ за самоличност.",
        "Полета на формуляра: Фамилия · Име · ЕГН · Дата на раждане · Подпис"]),
        "ru": ("Как получить заграничный паспорт", [
            "1. Подайте заявление через Госуслуги или в МФЦ.", "2. Возьмите внутренний паспорт; в заявлении указываются серия,",
            "   номер, дата рождения, место рождения и адрес (здесь без примеров).", "3. Госпошлина 6 000 руб. для паспорта нового образца.",
            "4. Паспорт действует 10 лет (5 лет для детей до 14 лет).", "5. Получение: лично, при предъявлении паспорта.",
            "Поля анкеты: Фамилия · Имя · Отчество · Дата рождения · Подпись"]),
        "en": ("How to apply for a passport", [
            "1. Apply online or at a passport office.", "2. You will need your current passport number, date of birth,",
            "   place of birth and address (no examples filled in here).", "3. The fee is £88.50 online or £100 by post.",
            "4. An adult passport is valid for 10 years (5 years for children).", "5. Collect it in person with photo ID.",
            "Form fields: Surname · Given names · Date of birth · Passport No. · Signature"])}[lang]
    y = pg.chrome(T[0], "https://gov.example.com/passport")
    pg.run(70, y + 30, T[0], 26, bold=True)
    for k, s in enumerate(T[1]):
        pg.run(70, y + 90 + k * 38, s, 16, pg.t["muted"] if k == 6 else None)
    pg.box(QRectF(70, y + 90 + 7 * 38 + 10, 520, 40), pg.t["accent"], radius=8)
    pg.run(90, y + 90 + 7 * 38 + 20, {"bg": "Запази час онлайн", "ru": "Записаться онлайн", "en": "Book an appointment"}[lang], 15, "#ffffff", True)


def neg_receipt(pg, rng, lang):
    T = {"bg": ("МАГАЗИН „ПРИМЕР“", "Варна, бул. „Владислав Варненчик“ 1", "Касов бон № ", ["Хляб пълнозърнест", "Мляко 3,6 %", "Ябълки 1 кг", "Кафе 250 г", "Вода 1,5 л"],
                "ОБЩО", "Платено с карта", "Благодарим Ви!", "лв."),
         "ru": ("МАГАЗИН «ПРИМЕР»", "Казань, ул. Баумана, 1", "Кассовый чек № ", ["Хлеб зерновой", "Молоко 3,2 %", "Яблоки 1 кг", "Кофе 250 г", "Вода 1,5 л"],
                "ИТОГО", "Оплата картой", "Спасибо за покупку!", "руб."),
         "en": ("EXAMPLE STORES", "1 High Street, Sampleton", "Receipt No. ", ["Wholemeal bread", "Milk 1 l", "Apples 1 kg", "Coffee 250 g", "Water 1.5 l"],
                "TOTAL", "Paid by card", "Thank you!", "£")}[lang]
    pg.box(QRectF(0, 0, pg.w, pg.h), "#d9d9d9")
    paper = QRectF(pg.w / 2 - 210, 20, 420, pg.h - 40)
    pg.box(paper, "#fbfbf7")
    x, y, ink = paper.left() + 30, paper.top() + 24, "#222222"
    pg.run(x + 70, y, T[0], 18, ink, True, MONO)
    pg.run(x + 10, y + 30, T[1], 12, ink, family=MONO)
    pg.run(x, y + 62, T[2] + not_luhn(rng, 8, "00"), 13, ink, family=MONO)
    pg.run(x, y + 84, f"24.11.2026  18:{rng.randint(10, 59)}  Каса 03" if lang != "en" else f"24/11/2026 18:{rng.randint(10, 59)} Till 03", 13, ink, family=MONO)
    yy = y + 120
    total = 0.0
    for item in T[3]:
        price = rng.randint(80, 1800) / 100
        total += price
        pg.run(x, yy, item, 13, ink, family=MONO)
        pg.run(x + 290, yy, f"{price:6.2f}", 13, ink, family=MONO)
        yy += 24
    pg.hline(x, paper.right() - 30, yy + 6, "#999999")
    pg.run(x, yy + 18, T[4], 16, ink, True, MONO)
    pg.run(x + 260, yy + 18, f"{total:7.2f} {T[7]}", 16, ink, True, MONO)
    pg.run(x, yy + 54, T[5], 13, ink, family=MONO)
    pg.run(x, yy + 76, f"TID {digits(rng, 8)}  AUTH {digits(rng, 6)}", 13, ink, family=MONO)
    pg.run(x, yy + 98, f"RRN {not_luhn(rng, 12, '6')}", 13, ink, family=MONO)
    pg.run(x + 90, yy + 140, T[6], 14, ink, family=MONO)


def neg_numbers(pg, rng, lang):
    T = {"bg": ("За устройството", ["Модел", "Сериен номер", "Версия на фърмуера", "Номер на партида", "Товарителница",
                "ISBN на ръководството", "Код на продукта", "Дата на производство", "Гаранция до", "Гореща линия на производителя"]),
         "ru": ("Об устройстве", ["Модель", "Серийный номер", "Версия прошивки", "Номер партии", "Трек-номер",
                "ISBN руководства", "Код товара", "Дата производства", "Гарантия до", "Горячая линия производителя"]),
         "en": ("About this device", ["Model", "Serial number", "Firmware version", "Batch number", "Tracking number",
                "Manual ISBN", "Product code", "Manufactured", "Warranty until", "Manufacturer hotline"])}[lang]
    hotline = {"bg": "0700 12 345", "ru": "8 800 100-00-00", "en": "0800 000 0000"}[lang]
    vals = [f"TR-200 / rev. {rng.randint(2, 9)}", f"SN {rng.randint(1000, 9999)}-{rng.choice('ABCDEF')}{rng.randint(100, 999)}-{rng.randint(1000, 9999)}",
            f"1.{rng.randint(10, 40)}.{rng.randint(0, 9)} (build {rng.randint(20260101, 20261125)})", not_luhn(rng, 16, "20"),
            not_luhn(rng, 15, "1"), f"978-{rng.randint(1, 9)}-{rng.randint(1000, 9999)}-{rng.randint(1000, 9999)}-{rng.randint(0, 9)}",
            f"{rng.randint(10000, 99999)}-{rng.randint(100, 999)}", "12.03.2026", "12.03.2029", hotline]
    y = pg.chrome(T[0])
    pg.run(60, y + 26, T[0], 24, bold=True)
    rows = [[k, v] for k, v in zip(T[1], vals)]
    pg.table(60, y + 80, [340, 520], rows, None, 15, 42)


BUILDERS = {**{k: globals()["pos_" + k] for k in POS_KINDS}, **{k: globals()["neg_" + k] for k in NEG_KINDS}}
SIZES = {"bank": (1180, 720), "invoice": (1100, 760), "contract": (1240, 720), "chat": (1100, 700), "form": (1100, 660),
         "licence": (980, 640), "passport": (1040, 700), "card_photo": (900, 620), "clients": (1180, 520), "link": (1100, 720),
         "steps": (1000, 560), "stats": (1000, 560), "order": (1100, 580), "code": (1000, 520), "log": (1180, 620),
         "article": (1100, 640), "calendar": (1000, 660), "howto_passport": (1000, 520), "receipt": (700, 620),
         "numbers": (1000, 560)}


# --- варианты -------------------------------------------------------------------------------------------------------

def photo_effect(img: QImage, rng) -> QImage:
    """Похоже на фото: лёгкая размытость, неровный свет, шум матрицы (соседние точки не совпадают точь-в-точь)."""
    w, h = img.width(), img.height()
    img = img.scaled(int(w * 0.72), int(h * 0.72), Qt.AspectRatioMode.IgnoreAspectRatio,
                     Qt.TransformationMode.SmoothTransformation).scaled(
        w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    img = img.convertToFormat(QImage.Format.Format_RGB32)
    p = QPainter(img)
    g = QRadialGradient(QPointF(w * rng.uniform(0.25, 0.75), h * rng.uniform(0.25, 0.75)), max(w, h) * 0.85)
    g.setColorAt(0, QColor(255, 255, 255))
    g.setColorAt(1, QColor(168, 162, 156))
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
    p.fillRect(img.rect(), g)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    tile = QImage(61, 53, QImage.Format.Format_ARGB32)
    for yy in range(tile.height()):
        for xx in range(tile.width()):
            v = rng.randint(0, 255)
            tile.setPixelColor(xx, yy, QColor(v, v, v, rng.randint(12, 38)))
    p.fillRect(img.rect(), QBrush(tile))
    p.end()
    return img


def low_contrast(img: QImage, color: str, alpha: int = 140) -> QImage:
    out = img.copy()
    p = QPainter(out)
    c = QColor(color)
    c.setAlpha(alpha)
    p.fillRect(out.rect(), c)
    p.end()
    return out


def base_ids():
    out = []
    for pol, kinds in (("pos", POS_KINDS), ("neg", NEG_KINDS)):
        for lang in LANGS:
            for kind in kinds:
                out.append(f"{pol}-{lang}-{kind}")
    return out


def render(base_id: str, seed: int, scale: float):
    """(картинка, фрагменты, сведения) одного снимка при масштабе scale; содержимое зависит только от seed и base_id."""
    pol, lang, kind = base_id.split("-", 2)
    w, h = SIZES[kind]
    theme = "dark" if (lang, kind) in DARK else "light"
    pg = Page(w, h, scale, theme)
    BUILDERS[kind](pg, random.Random(f"{seed}:{base_id}:content"), lang)
    img = pg.finish()
    photo = kind in PHOTO_KINDS
    if photo:
        img = photo_effect(img, random.Random(f"{seed}:{base_id}:photo"))
    info = dict(lang=lang, kind=kind, polarity=pol, theme=theme, photo=photo, size_points=[w, h])
    return img, pg.frags, info


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make(out: Path = OUT, seed: int = SEED, only=None, variants=VARIANTS) -> list:
    ensure_app()
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    items = []
    for bid in base_ids():
        if only and bid not in only:
            continue
        img1, frags, info = render(bid, seed, 1.0)
        for var in variants:
            if var == "s15":
                img, _f, _i = render(bid, seed, 1.5)
                dpr, name = 1.5, f"{bid}__s15.png"
            elif var == "jpg":
                img, dpr, name = img1, 1.0, f"{bid}__jpg.jpg"
            elif var == "low":
                img = low_contrast(img1, "#bdbdbd" if info["photo"] else THEMES[info["theme"]]["bg"])
                dpr, name = 1.0, f"{bid}__low.png"
            else:
                img, dpr, name = img1, 1.0, f"{bid}__s1.png"
            path = out / name
            ok = img.save(str(path), "JPG", JPEG_QUALITY) if name.endswith(".jpg") else img.save(str(path), "PNG")
            if not ok:
                raise SystemExit(f"не записан {path}")
            meta = dict(id=f"{bid}__{var}", base=bid, set=SET_NAME, generator=GENERATOR, seed=seed, variant=var,
                        file=name, dpr=dpr, size_pixels=[img.width(), img.height()], sha256=sha256(path),
                        fragments=frags, **info)
            (out / f"{bid}__{var}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
            items.append(meta)
    index = dict(set=SET_NAME, generator=GENERATOR, seed=seed, variants=list(variants), types=list(TYPES),
                 items=[dict(id=m["id"], file=m["file"], json=m["id"] + ".json", sha256=m["sha256"],
                             fragments=len(m["fragments"])) for m in items])
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    return items


def overlay(out: Path) -> int:
    """Картинки для глаз: варианты s1 с рамками разметки (красные обязательные, зелёные optional) в out/overlay."""
    ensure_app()
    dst = Path(out) / "overlay"
    dst.mkdir(parents=True, exist_ok=True)
    n = 0
    for j in sorted(Path(out).glob("*__s1.json")):
        m = json.loads(j.read_text(encoding="utf-8"))
        img = QImage(str(Path(out) / m["file"])).convertToFormat(QImage.Format.Format_RGB32)
        p = QPainter(img)
        p.setFont(Page.font(10))
        for f in m["fragments"]:
            x, y, w, h = f["box"]
            p.setPen(QPen(QColor("#00b000" if f["optional"] else "#ff0000"), 1))
            p.drawRect(QRectF(x, y, w, h))
            p.drawText(QPointF(x, y - 2), f["type"])
        p.end()
        img.save(str(dst / (m["id"] + ".png")))
        n += 1
    return n


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--only", default="", help="через запятую: pos-bg-bank,neg-ru-code")
    ap.add_argument("--variants", default=",".join(VARIANTS))
    ap.add_argument("--overlay", action="store_true", help="ещё картинки s1 с рамками разметки в папке overlay")
    a = ap.parse_args()
    only = {s for s in a.only.split(",") if s} or None
    variants = tuple(v for v in a.variants.split(",") if v)
    bad = set(variants) - set(VARIANTS)
    if bad:
        raise SystemExit(f"нет таких вариантов: {sorted(bad)}")
    items = make(Path(a.out), a.seed, only, variants)
    pos = sum(1 for m in items if m["polarity"] == "pos")
    print(f"{len(items)} картинок ({pos} с личными данными), фрагментов {sum(len(m['fragments']) for m in items)}: {a.out}")
    if a.overlay:
        print(f"рамки разметки: {overlay(Path(a.out))} картинок в {Path(a.out) / 'overlay'}")


if __name__ == "__main__":
    main()
