# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later. Распространяется по лицензии GNU GPL v3 или более поздней,
# без каких-либо гарантий; полный текст: файл LICENSE или <https://www.gnu.org/licenses/gpl-3.0.html>.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Поиск личных данных в распознанном тексте снимка (1.36, «Скрыть личные данные»).

Работает на готовых словах распознавания (ocr.Word: текст, рамка, ключ строки), без сети и без записи значений
куда-либо: модуль ничего не пишет в журналы. Находит телефоны, электронную почту, номера банковских карт (проверка
Луна), IBAN (контрольная сумма), ссылки с токенами и ключами, данные удостоверений личности (1.36.4: водительское,
паспорт, ID-карта; только при признаке документа на снимке). Правило: лучше пропустить, чем закрыть лишнее, поэтому
номер без надёжного признака (плюс, ведущий 0 или 8 с нужной длиной, скобки) не считается телефоном, а число с
ошибкой Луна не считается картой. Одно значение, разбитое распознаванием на несколько слов, склеивается в общий
поток текста и находится целиком; рамки считаются по словам и по символам внутри слова.
"""
import bisect
import functools
import re
import unicodedata
from dataclasses import dataclass, field, replace

from PyQt6.QtCore import QRectF

PHONE, EMAIL, CARD, IBAN, LINK = "phone", "email", "card", "iban", "link"
HOLDER = "holder"   # 1.36.2: имя держателя под номером карты (фото карты, 24.11.2026)
DOC = "doc"   # 1.36.4: данные удостоверения личности (слова владельца 25.11.2026: «на водительском удостоверении не срабатывает»)
KINDS = (CARD, HOLDER, IBAN, DOC, PHONE, EMAIL, LINK)   # порядок в панели
LAST_DIGITS = 4                            # сколько последних цифр можно оставить открытыми
PAD = 2.0                                  # запас вокруг рамки, точки снимка

_LEN = ("AD24 AE23 AL28 AT20 AZ28 BA20 BE16 BG22 BH22 BR29 BY28 CH21 CR22 CY28 CZ24 DE22 DK18 DO28 EE20 EG29 ES24 "
        "FI18 FO18 FR27 GB22 GE22 GI23 GL18 GR27 GT28 HR21 HU28 IE22 IL23 IQ23 IS26 IT27 JO30 KW30 KZ20 LB28 LC32 "
        "LI21 LT20 LU20 LV21 MC27 MD24 ME22 MK19 MR27 MT31 MU30 NL18 NO15 PK24 PL28 PS29 PT25 QA29 RO24 RS22 SA24 "
        "SC31 SE24 SI19 SK24 SM27 TL23 TN24 TR26 UA29 VA22 VG24 XK20")
IBAN_LENGTHS = {p[:2]: int(p[2:]) for p in _LEN.split()}


MODES = {   # что можно оставить открытым у значения каждого вида (первый режим: закрыто целиком, последний: открыто целиком)
    CARD: ("full", "last4", "first_last", "open"),
    PHONE: ("full", "last4", "first_last", "open"),
    EMAIL: ("full", "domain", "name", "open"),
    IBAN: ("full", "country_last4", "open"),
    LINK: ("full", "host", "open"),
    HOLDER: ("full", "open"),
    DOC: ("full", "open"),
}


_LETTER_W = {**{ch: 0.45 for ch in "iljtf.,:;'|!()[]/ I"}, **{ch: 0.7 for ch in "r-1"}, **{ch: 1.5 for ch in "mwMW@%&"}}


# Формат хвоста IBAN после кода страны и контрольных цифр (n: цифры, a: заглавные буквы, c: цифры и буквы). Нужен, чтобы
# при исправлении ошибок распознавания знать, где должна стоять цифра, а где буква: «O» вместо нуля в номере счёта.
_BBAN = {"BG": "aaaannnnnncccccccc", "DE": "n" * 18, "FR": "n" * 10 + "c" * 11 + "nn", "ES": "n" * 20,
         "IT": "a" + "n" * 10 + "c" * 12, "PL": "n" * 24, "RO": "aaaa" + "c" * 16, "GB": "aaaa" + "n" * 14,
         "NL": "aaaa" + "n" * 10, "AT": "n" * 16, "CH": "n" * 5 + "c" * 12, "TR": "n" * 6 + "c" * 16,
         "UA": "n" * 6 + "c" * 19, "LT": "n" * 16, "LV": "aaaa" + "c" * 13, "EE": "n" * 16, "CY": "n" * 8 + "c" * 16,
         "GR": "n" * 7 + "c" * 16, "PT": "n" * 21, "HR": "n" * 17, "CZ": "n" * 20, "SK": "n" * 20, "HU": "n" * 24,
         "SI": "n" * 15, "BE": "n" * 12, "LU": "nnn" + "c" * 13, "IE": "aaaa" + "n" * 14}
_NOISE = {")": "J", "]": "J", "(": "C", "[": "C"}   # скобки на месте буквы (J, C): частая ошибка распознавания мелкого текста
_TO_DIGIT = {"O": "0", "D": "0", "Q": "0", "I": "1", "L": "1", "|": "1", "S": "5", "B": "8", "Z": "2", "G": "6"}
_TO_LETTER = {"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z", "6": "G"}
_ALT = {"O": "0", "0": "O", "D": "0", "Q": "0", "I": "1", "1": "I", "L": "1", "|": "1", "S": "5", "5": "S",
        "B": "8", "8": "B", "Z": "2", "2": "Z", "G": "6", "6": "G"}   # перепутанные пары: для «c» (цифра или буква)
_GAPS = " \u00a0\u2009\u202f\u200a\n-.\u2010\u2011\u2012\u2013·"   # что бывает между группами IBAN
IBAN_MAX_FIXES = 3


def _fits(ch: str, kind: str) -> bool:
    return ch.isdigit() if kind == "n" else ("A" <= ch <= "Z") if kind == "a" else ch.isalnum()


def _digits_of(s: str) -> str:
    return "".join(str(int(ch, 36)) for ch in s)


def _iban_mod97(s: str) -> bool:
    return int(_digits_of(s[4:] + s[:4])) % 97 == 1


def fix_iban(raw: str):
    """IBAN из строки, где распознавание могло перепутать похожие знаки (O и 0, I, l и 1, S и 5, B и 8, Z и 2, G и 6):
    (исправленный IBAN, число замен) или None. Код страны остаётся буквами, контрольные цифры цифрами, хвост по формату
    страны (если он известен); принимается только то, что проходит проверку mod 97, замен не больше IBAN_MAX_FIXES."""
    s = raw.upper()
    cc = s[:2]
    if len(s) < 5:
        return None
    cc = "".join(_TO_LETTER.get(c, c) if c.isdigit() else c for c in cc)
    want = IBAN_LENGTHS.get(cc)
    if not want or len(s) != want or not all(c.isalnum() or c in "|)(][" for c in s):
        return None
    kinds = "aann" + _BBAN.get(cc, "c" * (want - 4))
    kinds = kinds[:4] + kinds[4:][:want - 4].ljust(want - 4, "c")
    forced, optional, base = [], [], []
    for i, ch in enumerate(s):
        if i < 2:
            ch = cc[i]
        k = kinds[i]
        if _fits(ch, k):
            base.append(ch)
            if k == "c" and ch in _ALT:
                optional.append(i)
            continue
        rep = _TO_DIGIT.get(ch) if k == "n" else _TO_LETTER.get(ch) if k == "a" else None
        if rep is None and ch in _NOISE and k in "ac":
            rep = _NOISE[ch]
        if rep is None or not _fits(rep, k):
            return None
        base.append(rep)
        forced.append(i)
    if len(forced) > IBAN_MAX_FIXES:
        return None
    from itertools import combinations
    room = IBAN_MAX_FIXES - len(forced)
    for n in range(0, room + 1):
        for combo in combinations(optional, n):
            cand = list(base)
            for i in combo:
                cand[i] = _ALT[cand[i]]
            text = "".join(cand)
            if _iban_mod97(text):
                return text, len(forced) + n
    return None


def _iban_chains(text: str):
    """Цепочки знаков, из которых может состоять IBAN: [(строка без разделителей, позиции знаков в тексте)]. Группы через
    пробелы (в том числе неразрывные и тонкие), дефисы, точки и перевод строки склеиваются; метка вроде «IBAN:» или
    «IBANBG80…» остаётся внутри цепочки (разбор идёт с любой позиции)."""
    chains, cur, last_end = [], [], None
    for m in re.finditer(r"[A-Za-z0-9|)(\]\[]+", text):
        if cur and not (m.start() - last_end <= 3 and all(c in _GAPS for c in text[last_end:m.start()])):
            chains.append(cur)
            cur = []
        cur.append(m)
        last_end = m.end()
    if cur:
        chains.append(cur)
    out = []
    for runs in chains:
        chars, where = [], []
        for m in runs:
            for k, ch in enumerate(m.group(0)):
                chars.append(ch)
                where.append(m.start() + k)
        out.append(("".join(chars), where))
    return out


def _bounds(chain: str, where: list):
    """Где в цепочке начинаются и кончаются слова: (starts, ends) номеров знаков. Слово: знаки, идущие в тексте подряд."""
    starts = {k for k in range(len(where)) if k == 0 or where[k - 1] != where[k] - 1}
    ends = {k for k in range(len(where)) if k == len(where) - 1 or where[k + 1] != where[k] + 1}
    return starts, ends


def iban_candidates(text: str):
    """Все IBAN в тексте: [(начало, конец, значение, надёжно, по_форме)]. надёжно=True: контрольная сумма сошлась (может
    быть после исправления путаницы знаков); False: «Похоже на IBAN, проверьте»: код страны буквами, контрольные цифры
    цифрами, нужная длина, не меньше половины цифр, но сумма не сходится ни при каких исправлениях.
    1.36.2 (снимок владельца 24.11.2026, страница банка): значение начинается с начала слова (или сразу после метки
    «IBAN», приклеенной распознаванием) и кончается концом слова. Раньше цепочка из хвоста «EUR» и сумм «0.00 EUR» с
    соседних строк проходила как IBAN Румынии после трёх «исправлений» и съедала начало настоящего IBAN: закрыты суммы,
    конец счёта открыт. Исправленное переходит на другую строку только как перенос одного IBAN (см. ниже), «Похоже» не
    переходит. Без исправлений (код страны буквами, сумма сошлась как есть) границы не нужны.
    Найденное без исправлений главнее исправленного, исправленное главнее «Похоже»: перекрытия решаются в эту сторону.
    по_форме=True у «Похоже», которое стоит отдельным словом (или группами) ровно нужной длины: закрывается сразу."""
    cands = []
    for chain, where in _iban_chains(text):
        starts, ends = _bounds(chain, where)
        for i in range(0, len(chain) - 14):
            head = chain[i:i + 2].upper()
            cc = "".join(_TO_LETTER.get(c, c) if c.isdigit() else c for c in head)
            want = IBAN_LENGTHS.get(cc)
            if not want or i + want > len(chain):
                continue
            check = "".join(_TO_DIGIT.get(c, c) for c in chain[i + 2:i + 4].upper())
            if not check.isdigit():
                continue
            if chain[i:i + 2] != head and where[i + 2] != where[i + 1] + 1:
                continue   # «No. 4009…» (номер заказа): код страны строчными и отдельно от цифр, это не IBAN (шаг 3)
            last = i + want - 1
            glued = chain[max(0, i - 4):i].upper() == "IBAN" and i - 4 >= 0 and (i - 4) in starts
            at_start = i in starts or glued
            at_end = last in ends
            raw = chain[i:i + want]
            fixed = fix_iban(raw)
            start, end = where[i], where[last] + 1
            if fixed is not None and fixed[1] == 0 and cc == head:
                cands.append((0, start, end, fixed[0], True, False))
                continue
            if not (at_start and at_end):
                continue   # исправленное и «Похоже»: от начала до конца слова
            span = text[start:end]
            if "\n" in span:
                # перенос строки (проверка 1.36.2, находка 1): один перенос, код страны буквами, сумма сошлась после
                # исправлений, первая часть доходит до конца строки, вторая с начала следующей, перед IBAN начало
                # строки, подпись счёта или приклеенная «IBAN»
                ls = text.rfind("\n", 0, start) + 1
                before = text[ls:start].split()
                prev = text[text.rfind("\n", 0, max(0, ls - 1)) + 1:max(0, ls - 1)].split() if ls else []
                labelled = any(_label_word(t) for t in before) or any(_label_word(t) for t in prev)   # «Сметка в лева:»
                ok_wrap = (span.count("\n") == 1 and cc == head and fixed is not None
                           and (not before or labelled or glued)
                           and re.fullmatch(r"[^\n]*\S\n\S[^\n]*", span) is not None)
                if not ok_wrap:
                    continue
            if fixed is not None:
                cands.append((1, start, end, fixed[0], True, False))
                continue
            if "\n" not in text[start:end] and cc == head and chain[i + 2:i + 4].isdigit() \
                    and not ({i + 1, i + 2, i + 3} & starts) and sum(c.isdigit() for c in raw) >= want // 2:
                # «Похоже»: код страны и контрольные цифры одним словом («BG80», «DE12»), иначе даты и «No. 590…»
                cands.append((2, start, end, raw.upper(), False, True))
    taken, found = [], []
    for _prio, start, end, value, sure, shaped in sorted(cands, key=lambda c: (c[0], c[1])):
        if any(a < end and start < b for a, b in taken):
            continue
        taken.append((start, end))
        found.append((start, end, value, sure, shaped))
    found.sort()
    return found


@dataclass
class Finding:
    """Одно найденное значение. chars: [(индекс слова, номер символа)] всех символов значения (без пробелов между
    словами); value живёт только в памяти окна и в панель целиком не попадает (там masked)."""
    kind: str
    value: str
    chars: list = field(default_factory=list)
    maybe: bool = False   # 1.36.1: «Похоже на IBAN, проверьте»: сумма не сошлась, без подписи счёта рядом НЕ закрыто, человек решает
    near_label: bool = False   # «Похоже на IBAN» рядом с подписью счёта (IBAN, Сметка, Account): закрыто сразу, как обычное (В3)
    shaped: bool = False   # 1.36.2: «Похоже» отдельным словом точной длины IBAN (код страны, контрольные цифры): закрыто сразу
    # 1.36.4, документы (DOC): tag: номер поля или подпись к значению на самом документе («4a.», «Surname»), в панели
    # «4a. ***», значение не показывается; label: ключ каталога вместо значения в панели (подпись, нижние строки «<<<»);
    # area: прямоугольник закрытия в системе координат слов, когда слов нет (подпись в поле 7: картинку по словам не найти)
    tag: str = ""
    label: str = ""
    area: object = None
    # 1.36.4 (объединение проходов, PassMerge): рамки того же места, прочитанного другими проходами иначе (сдвиг, другая
    # граница слова); закрываются вместе со своими, когда значение закрыто целиком
    extra: list = field(default_factory=list)
    # 1.36.4 (шаг 4 плана): вид поля документа для названия строки в панели, когда номер поля или подпись его не
    # называют: "can" (номер доступа к чипу), "date" (дата паспорта без подписи), вид по подписи поля (_label_field)
    # 1.36.4 (шаг 3 плана): правило подписей полей и контрольных сумм, которым найдено значение (privacy_rules; ключи
    # «вид:правило» в LEVEL_RULES: id_label, id_fixed, id_strong, company, account_bik, account, label, card_fixed,
    # phone_label); по нему level() ставит уровень; "" у находок прежних правил
    rule: str = ""
    field: str = ""

    @property
    def hide_by_default(self) -> bool:
        """Закрывать ли значение сразу: всё найденное, кроме «Похоже» без подписи счёта рядом."""
        return not self.maybe or self.near_label or self.shaped

    def _glyphs(self) -> str:
        return self.value.replace(" ", "").replace("\n", "")

    @property
    def digit_chars(self) -> list:
        return [c for c, ch in zip(self.chars, self._glyphs()) if ch.isdigit()]

    def masked(self) -> str:
        if self.kind == DOC:   # 1.36.4: в панели только номер поля или подпись к нему, без значения
            return (self.tag + " " if self.tag else "") + "***"
        return mask(self.kind, self.value)

    def modes(self) -> tuple:
        """Режимы этого значения. «Только адрес сайта» у ссылки только для настоящего адреса (http, www): у ключа
        без адреса его нет, иначе ничего не закрылось бы."""
        modes = MODES[self.kind]
        if self.kind == LINK and not self._glyphs().lower().startswith(("http", "www.")):
            return ("full", "open")
        return modes

    def hidden_indices(self, mode: str) -> set:
        """Номера символов (в порядке chars), которые в этом режиме закрыты. Лишнее закрывается, а не открывается."""
        g = self._glyphs()
        n = len(self.chars)
        every = set(range(n))
        if mode == "open":
            return set()
        if mode not in self.modes() or n != len(g):
            return every
        digits = [i for i, ch in enumerate(g) if ch.isdigit()]
        if mode == "last4":
            return {i for i in every if i < digits[-4]} if len(digits) > 4 else every
        if mode == "first_last":
            if self.kind == CARD:
                return {i for i in every if digits[3] < i < digits[-4]} if len(digits) > 8 else every
            head = self.value.split(" ")[0] if self.value.startswith("+") and " " in self.value else ""
            keep_head = len(head) if len(head) <= 5 else 0
            if len(digits) <= 2 + keep_head:
                return every
            return {i for i in every if keep_head <= i < digits[-2]}
        if mode == "domain":
            return {i for i in every if i < g.index("@")}
        if mode == "name":
            return {i for i in every if i > g.index("@")}
        if mode == "country_last4":
            return {i for i in every if 2 <= i < n - 4}
        if mode == "host":
            m = re.match(r"(?:[A-Za-z][A-Za-z0-9+.-]*://)?[^/?#]+", g)
            return {i for i in every if i >= m.end()} if m and m.end() < n else every
        return every

    def preview(self, mode: str) -> str:
        """Вид строки в панели при этом режиме: закрытое звёздочками, оставленное открытым как на снимке. Для
        «закрыто» и «открыто» обычная маска (значение целиком в панель не попадает)."""
        if mode in ("full", "open", "custom") or mode not in self.modes():
            return self.masked()
        hidden = self.hidden_indices(mode)
        out, gi = [], 0
        for ch in self.value:
            if ch in " \n":
                out.append(ch)
                continue
            out.append("*" if gi in hidden else ch)
            gi += 1
        text = "".join(out)
        return text if self.kind in (CARD, PHONE) else re.sub(r"\*{4,}", "***", text)

    def rects(self, words, mode: str = "full", boxes=None) -> list:
        """Рамки закрытия (в системе координат слов) для режима. boxes(слово) -> [(x0, x1)] по символам, если их
        удалось измерить по картинке; иначе границы по долям ширины слова с запасом в сторону закрытого."""
        more = [QRectF(r) for r in self.extra] if mode == "full" else []
        if self.area is not None:   # 1.36.4: место без слов (подпись на документе)
            return [] if mode == "open" else [QRectF(self.area)] + more
        hidden = self.hidden_indices(mode)
        runs, cur = [], []
        for i, c in enumerate(self.chars):
            if i in hidden:
                cur.append(c)
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        out = []
        for run in runs:
            by_line = {}
            per_word = {}
            for wi, ci in run:
                per_word.setdefault(wi, []).append(ci)
            for wi, cis in per_word.items():
                w = words[wi]
                n = max(1, len(w.text))
                lo, hi = min(cis), max(cis) + 1
                exact = boxes(wi) if boxes else None
                if exact and len(exact) == n:
                    x0, x1 = exact[lo][0], exact[hi - 1][1]
                else:
                    # границы по картинке не измерены: берём и равные доли, и доли по ширине букв шрифта (узкие i, l,
                    # широкие m, w), обе оценки вместе и ещё запас в сторону закрытого: открытая цифра хуже лишнего размытия
                    cw = w.rect.width() / n
                    ws = [_LETTER_W.get(ch, 1.0) for ch in w.text]
                    total = sum(ws) or 1.0
                    u0, u1 = lo * cw, hi * cw
                    v0, v1 = sum(ws[:lo]) / total * w.rect.width(), sum(ws[:hi]) / total * w.rect.width()
                    x0 = w.rect.x() + min(u0, v0) - (0.3 * cw if lo > 0 else 0)
                    x1 = w.rect.x() + max(u1, v1) + (0.3 * cw if hi < n else 0)
                if lo == 0:
                    x0 = w.rect.x()
                if hi >= n:
                    x1 = w.rect.right()
                pad_l = PAD if lo == 0 else 0.0   # у границы с открытым местом запаса нет: открытое остаётся открытым
                pad_r = PAD if hi >= n else 0.0
                r = QRectF(x0 - pad_l, w.rect.y() - PAD, max(1.0, x1 - x0) + pad_l + pad_r, w.rect.height() + 2 * PAD)
                by_line[w.line] = r if w.line not in by_line else by_line[w.line].united(r)
            out.extend(by_line.values())
        return out + more


def char_boxes(image, rect: QRectF, text: str):
    """Границы символов слова по картинке: [(x0, x1)] в точках холста или None. Столбцы с чернилами собираются в
    пятна; если пятен ровно столько, сколько символов, границы идут посередине просветов между ними (точно при
    любом шрифте). Склеенные или разорванные буквы (подчёркивание, мелкий шрифт): None, дальше доли ширины."""
    ratio = image.devicePixelRatio() or 1.0
    x0, y0 = int(rect.left() * ratio), int(rect.top() * ratio)
    x1, y1 = int(rect.right() * ratio + 0.999), int(rect.bottom() * ratio + 0.999)
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(image.width(), x1), min(image.height(), y1)
    if x1 - x0 < 4 or y1 - y0 < 4 or not text:
        return None

    def lum(x, y):
        c = image.pixelColor(x, y)
        return 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    border = sorted([lum(x, y0) for x in range(x0, x1, 2)] + [lum(x, y1 - 1) for x in range(x0, x1, 2)])
    bg = border[len(border) // 2]
    ink = []
    for x in range(x0, x1):
        ink.append(any(abs(lum(x, y) - bg) > 60 for y in range(y0, y1)))
    blobs, start = [], None
    for k, has in enumerate(ink + [False]):
        if has and start is None:
            start = k
        elif not has and start is not None:
            blobs.append((start, k))
            start = None
    if len(blobs) != len(text):
        return None
    edges = [(blobs[i][1] + blobs[i + 1][0]) / 2 for i in range(len(blobs) - 1)]
    bounds = [0.0] + edges + [float(x1 - x0)]
    return [(rect.left() + bounds[i] / ratio, rect.left() + bounds[i + 1] / ratio) for i in range(len(text))]


def luhn_ok(digits: str) -> bool:
    total, flip = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if flip:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        flip = not flip
    return total % 10 == 0


def iban_ok(text: str) -> bool:
    s = text.replace(" ", "").upper()
    if len(s) < 15 or IBAN_LENGTHS.get(s[:2]) != len(s) or not s.isalnum():
        return False
    moved = s[4:] + s[:4]
    number = "".join(str(int(ch, 36)) for ch in moved)
    return int(number) % 97 == 1


def card_ok(raw: str) -> bool:
    """13-19 цифр, проверка Луна, правдоподобное начало, группы по 4 (Amex 4-6-5), не одна цифра подряд."""
    digits = re.sub(r"\D", "", raw)
    if not 13 <= len(digits) <= 19 or len(set(digits)) < 2 or not luhn_ok(digits):
        return False
    if not (digits[0] in "3456" or digits[:2] == "22" or digits[:2] == "62" or digits[:2] == "50"):
        return False
    groups = re.split(r"[ -]", raw)
    if len(groups) > 1:
        sizes = [len(g) for g in groups]
        ok_4 = sizes[:4] == [4, 4, 4, 4] and len(sizes) <= 5 and (len(sizes) == 4 or sizes[4] == 3)
        # распознавание иногда склеивает группы («4111 111111111111»): группы короче четырёх не годятся, остальное
        # решают проверка Луна и правдоподобное начало
        if not (ok_4 or sizes == [4, 6, 5] or sizes == [4, 6, 4] or (len(sizes) <= 3 and min(sizes) >= 4)):
            return False
    return True


_DATE = re.compile(r"^(?:\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{4}[./-]\d{1,2}[./-]\d{1,2})$")
_US = re.compile(r"^\(?\d{3}\)?[- .]\d{3}[- .]\d{4}$")


_GLUED_TEL = re.compile(r"(?i)(?:телефон|тел|моб|tel|mob|gsm|phone|ph)[.:]{0,2}(?=\+?\d)")


def phone_ok(raw: str) -> bool:
    """Телефон по надёжному признаку: «+» и 8-15 цифр; «00» и 10-15 цифр с разделителями; ведущий 0 (9-12 цифр с
    разделителем или 10 цифр подряд); ведущая 8 (ровно 11 цифр, разделители не обязательны); скобки (10-11 цифр);
    американский вид 555-123-4567. Даты, суммы, адреса IP и номера версий не подходят."""
    s = raw.strip()
    digits = re.sub(r"\D", "", s)
    if not s or _DATE.match(s) or re.search(r"[^\d+()\- .]", s):
        return False
    seps = re.findall(r"[ ()\-]", s)
    if s.startswith("+"):
        return 8 <= len(digits) <= 15 and not digits.startswith("0") and "(" not in s[:1] \
            and not re.search(r"\d\.\d+\.\d+", s)
    if s.startswith("00"):
        return 10 <= len(digits) <= 15 and len(seps) >= 1
    if _US.match(s):
        return True
    if "." in s and not seps:
        return False
    if s.startswith("("):
        return 10 <= len(digits) <= 11 and ")" in s
    if s.startswith("8"):
        return len(digits) == 11 and "." not in s
    if s.startswith("0"):
        if "." in s:
            return False
        return (9 <= len(digits) <= 12 and len(seps) >= 1) or (len(digits) == 10 and not seps)
    return False


_SENSITIVE = {"token", "access_token", "refresh_token", "id_token", "auth", "authorization", "key", "api_key", "apikey",
              "secret", "client_secret", "password", "passwd", "pwd", "pass", "sig", "signature", "session",
              "sessionid", "sid", "jwt", "code", "otp", "bearer", "apitoken", "x-amz-signature", "x-amz-credential"}


def link_sensitive(url: str) -> bool:
    """Ссылка с токеном или ключом: параметр token/key/secret/... со значением от 6 знаков, либо длинная случайная
    строка (смешанный регистр с цифрами от 24 знаков или шестнадцатеричная от 32) в пути."""
    base, _q, query = url.partition("?")
    query = query or (url.partition("#")[2] if "#" in url else "")
    for part in re.split(r"[&;#?]", query):
        name, eq, value = part.partition("=")
        if eq and name.lower() in _SENSITIVE and len(value) >= 6:
            return True
    for seg in re.split(r"[/?&=#]", url):
        if len(seg) >= 24 and re.fullmatch(r"[A-Za-z0-9_\-]+", seg):
            if (re.search(r"[a-z]", seg) and re.search(r"[A-Z]", seg) and re.search(r"\d", seg)) \
                    or re.fullmatch(r"[0-9a-fA-F]{32,}", seg):
                return True
    return False


_KEY_TOKENS = re.compile(
    r"(?<![\w-])(?:sk-[A-Za-z0-9_-]{20,}|(?:sk|pk|rk)[_ ](?:live|test)[_ ][A-Za-z0-9]{16,}|gh[pousr]_[A-Za-z0-9]{30,}|"
    r"AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{30,}|"
    r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,})(?![\w-])")
_URL = re.compile(r"(?<![\w@/.-])(?:https?://|www\.)[^\s<>\"']+|(?<![\w@/.-])[A-Za-z0-9.-]+\.[A-Za-z]{2,}/[^\s<>\"']*[?#][^\s<>\"']*")
_EMAIL = re.compile(r"(?<![\w.%+-])[\w.%+-]{1,64}@[\w-]+(?:\.[\w-]+)*\.[^\W\d_]{2,}(?![\w-])")
_IBAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}")
_CARD = re.compile(r"(?<![\d+\w-])\d(?:[ -]?\d){11,18}(?![\d])")
# номер карты группами по четыре, в котором распознавание могло спутать O и 0, I и 1, S и 5 (1.36.4, шаг 3)
_CARD_FIX = re.compile(r"(?<![\w+-])[2-6][0-9OoIl|Ss]{3}(?:[ -][0-9OoIl|Ss]{4}){2,3}(?:[ -][0-9OoIl|Ss]{1,4})?(?![\w-])")


def _stream(words):
    """Слова в общий текст (в строке через пробел, новая строка через перевод строки) и карта символ -> (слово, номер)."""
    text, pos = [], []
    for i, w in enumerate(words):
        if i:
            text.append(" " if words[i - 1].line == w.line else "\n")
            pos.append(None)
        for j, ch in enumerate(w.text):
            text.append(ch)
            pos.append((i, j))
    return "".join(text), pos


def _trim(s: str, start: int):
    """Лишние знаки препинания в конце (и открывающая скобка перед парой) убираются: (start, значение)."""
    while s and s[-1] in ".,;:!?)»\"'":
        if s[-1] == ")" and s.count("(") >= s.count(")"):
            break
        s = s[:-1]
    return start, s


# Подписи рядом со счётом (1.36.1): по ним ищется длинный значок справа или под подписью, когда распознавание потеряло начало
# и конец IBAN и сумму проверить нельзя. Кириллические двойники латиницы приводятся к латинице.
_LOOKALIKE = str.maketrans({"і": "i", "І": "I", "в": "b", "В": "B", "а": "a", "А": "A", "с": "c", "С": "C", "е": "e",
                            "Е": "E", "о": "o", "О": "O", "р": "p", "Р": "P", "х": "x", "Х": "X"})
IBAN_LABELS = {"iban", "ибан", "сметка", "account", "konto", "compte", "cuenta", "conto", "rachunek", "hesap",
               "рахунок", "рачун", "账户", "账号", "acct", "bban"}
_MASK = "*\u2022\u00b7\u25cf"   # звёздочки и точки: банк прячет середину номера


def _label_word(text: str) -> bool:
    t = text.lower().strip(" :.,;()[]|/\\-")
    return t in IBAN_LABELS or t.translate(_LOOKALIKE).lower() in IBAN_LABELS


def _token_chars(text: str) -> str:
    return "".join(ch for ch in text if ch.isalnum() or ch in _MASK)


def label_candidates(words) -> list:
    """Строки, похожие на IBAN, у которых начало или конец потеряны: [(первое слово, последнее слово)]. Подпись из
    IBAN_LABELS, справа на той же строке (и далеко справа: колонка таблицы) или прямо под ней: слова, из которых
    набирается значок не короче 10 знаков и не меньше четырёх цифр (допускаются группы через пробел и маски «*****»).
    1.36.4 (разбор кода В5): слова для каждой подписи отбираются по полосе y (бинарный поиск по отсортированным
    серединам и верхам рамок), а не перебором всех слов снимка: таблица из 1000 строк «Account» занимала секунды."""
    labels = [i for i, w in enumerate(words) if getattr(w, "rect", None) is not None and _label_word(w.text)]
    if not labels:
        return []
    boxed = [j for j, o in enumerate(words) if getattr(o, "rect", None) is not None]
    rects = {j: words[j].rect for j in boxed}
    cy = {j: r.center().y() for j, r in rects.items()}
    by_cy = sorted(boxed, key=lambda j: cy[j])
    cys = [cy[j] for j in by_cy]
    by_top = sorted(boxed, key=lambda j: rects[j].top())
    tops = [rects[j].top() for j in by_top]
    out = []
    for i in labels:
        w = words[i]
        h = max(6.0, w.rect.height())
        wy, wr, wb, wl = cy[i], w.rect.right(), w.rect.bottom(), w.rect.left()

        def same_line(j):
            return abs(cy[j] - wy) < 0.6 * h and rects[j].left() >= wr - 2

        def below(j):
            return wb - 2 <= rects[j].top() < wb + 2.5 * h and rects[j].right() > wl - 4 * h
        # полоса с запасом, точное условие проверяется самой функцией выбора; порядок как прежде: (строка, левый край),
        # при равенстве порядок слов (прежняя сортировка была устойчивой по номеру слова)
        bands = ((same_line, by_cy, cys, wy - 0.6 * h - 1, wy + 0.6 * h + 1),
                 (below, by_top, tops, wb - 3, wb + 2.5 * h + 1))
        for pick, order, keys, lo, hi in bands:
            near = order[bisect.bisect_left(keys, lo):bisect.bisect_right(keys, hi)]
            cand = sorted((j for j in near if j != i and pick(j)), key=lambda j: (rects[j].top() // (0.6 * h), rects[j].left(), j))
            run = []
            for j in cand:
                chars = _token_chars(words[j].text)
                if len(chars) < 2 or len(chars) != len(words[j].text.strip(".,;:")):
                    if run:
                        break
                    continue
                if run and not (abs(cy[j] - cy[run[-1]]) < 0.6 * h and rects[j].left() - rects[run[-1]].right() < 2.5 * h):
                    break
                run.append(j)
            joined = "".join(_token_chars(words[j].text) for j in run)
            if len(joined) >= 10 and sum(c.isdigit() for c in joined) >= 4:
                out.append((run[0], run[-1]))
                break
    return out


def bban_candidates(words, countries) -> list:
    """Слова-значки без начала IBAN: 12-34 знаков, четыре буквы банка и цифры, из которых получается IBAN верной длины,
    если дописать код страны (страны страницы или подсказка языка): [(слово, код страны)]. Контрольные цифры потеряны,
    сумму проверить нельзя: только «Похоже»."""
    out = []
    for i, w in enumerate(words):
        t = "".join(w.text.split())
        if not (12 <= len(t) <= 34 and t.isalnum() and t[:4].isalpha() and t[:4].isupper() and sum(c.isdigit() for c in t) >= 6):
            continue
        for cc in countries:
            want = IBAN_LENGTHS.get(cc)
            if want and len(t) + 4 == want:
                out.append((i, cc))
                break
    return out


LANG_COUNTRY = {"bg": "BG", "de": "DE", "fr": "FR", "es": "ES", "it": "IT", "pl": "PL", "pt": "PT", "tr": "TR", "uk": "UA"}


def countries_hint(lang: str = "") -> tuple:
    """Страны для достройки IBAN без начала: страна языка интерфейса и Болгария (рынок по умолчанию)."""
    return tuple(dict.fromkeys([c for c in (LANG_COUNTRY.get(lang), "BG") if c]))


# вид значения правил шага 3 (privacy_rules) в общем наборе Finding.field шага 4 (названия строк панели, privacy_ui)
RULE_FIELDS = {"birthdate": "date_birth", "issue_date": "date_issue", "doc_number": "number", "national_id":
               "number_personal", "dept_code": "dept_code", "company_id": "company_id", "account": "account",
               "bank_code": "bank_code", "issuer": "issuer", "address": "address", "name": "name"}


COLUMN_ALIGN = 0.35   # левые края слов одной колонки таблицы сходятся в пределах такой доли высоты строки
COLUMN_LINES = 5      # колонка: не меньше стольких строк начинают слово от её левого края
COLUMN_BOTH = 4       # и не меньше стольких строк имеют слова по обе стороны от границы


def table_columns(words):
    """Таблица в несколько колонок (реквизиты сторон договора, 30.11.2026): распознавание читает строку таблицы подряд
    через все колонки или отдаёт ячейки вперемешку, и подпись поля («ФИО», «Место регистрации:») оказывается рядом с
    чужим значением, а её продолжение строкой ниже отрывается. Возвращает (слова, перестановка) или None, если колонок
    нет: слова в порядке чтения по колонкам (колонка целиком сверху вниз, затем следующая), у слова ключ строки
    ("col", прежний ключ, номер колонки); перестановка[новый номер] = прежний номер слова.

    Граница колонки: левый край, от которого начинают слово не меньше COLUMN_LINES строк; на его участке высоты этот
    край не пересекает ни одно слово (допускается одна строка из десяти: объединённая ячейка), и не меньше COLUMN_BOTH
    раз на той же высоте левее стоит другое слово. В сплошном тексте такого края нет: слова соседних строк начинаются
    где попало, а левее поля страницы слов нет."""
    n = len(words)
    if n < 12:
        return None
    rects = [getattr(w, "rect", None) for w in words]
    if any(r is None for r in rects):
        return None
    hs = sorted(r.height() for r in rects)
    h = hs[len(hs) // 2] or 12.0
    tol = COLUMN_ALIGN * h
    band = 0.6 * h   # слова одной строки: центры по высоте в одной полосе

    def row(i):
        return round(rects[i].center().y() / band)
    import bisect
    by_row = {}   # полоса строки -> слова слева направо
    for i in range(n):
        by_row.setdefault(row(i), []).append(i)
    row_keys = sorted(by_row)
    row_lefts, row_min = {}, {}
    for r, ids in by_row.items():
        ids.sort(key=lambda i: rects[i].left())
        row_lefts[r] = [rects[i].left() for i in ids]
        row_min[r] = row_lefts[r][0]

    def crosses(r, x) -> bool:
        """В полосе r слово лежит поперёк края x: слова строки не перекрываются, смотрим последнее левее края."""
        k = bisect.bisect_left(row_lefts[r], x - tol) - 1
        return k >= 0 and rects[by_row[r][k]].right() > x - 0.1 * h
    starts = sorted((rects[i].left(), i) for i in range(n))
    edges = []   # (x, верх, низ)
    k = 0
    while k < len(starts):
        m = k
        while m + 1 < len(starts) and starts[m + 1][0] - starts[k][0] <= tol:
            m += 1
        group = [i for _x, i in starts[k:m + 1]]
        k = m + 1
        rows = {row(i) for i in group}
        if len(rows) < COLUMN_LINES:
            continue
        x = min(rects[i].left() for i in group)
        # левее на той же высоте есть слово (у поля страницы слева пусто): быстрый отсев по самому левому слову полос
        both = sum(1 for r in rows if any(row_min.get(q, x) <= x - 0.1 * h - 1 for q in (r - 1, r, r + 1)))
        if both < COLUMN_BOTH:
            continue
        top = min(rects[i].top() for i in group) - 0.2 * h
        bottom = max(rects[i].bottom() for i in group) + 0.2 * h
        span = row_keys[bisect.bisect_left(row_keys, min(rows)):bisect.bisect_right(row_keys, max(rows))]
        limit = len(span) // 10
        cross = 0
        for r in span:
            if crosses(r, x):
                cross += 1
                if cross > limit:
                    break   # сплошной текст: слова идут поперёк края почти в каждой строке
        if cross <= limit:
            edges.append((x, top, bottom))
    if not edges:
        return None
    top, bottom = min(e[1] for e in edges), max(e[2] for e in edges)
    region, col_of = [], {}
    for i in range(n):
        r = rects[i]
        y = r.center().y()
        if not top <= y <= bottom:
            continue
        mine = [e[0] for e in edges if e[1] <= y <= e[2]]
        if any(r.left() < x - tol and r.right() > x - 0.1 * h for x in mine):
            continue   # слово через границу (заголовок на всю ширину): остаётся на своём месте
        col_of[i] = sum(1 for x in mine if r.left() >= x - tol)
        region.append(i)
    if len({col_of[i] for i in region}) < 2:
        return None
    line_of = {}
    ordered = []
    for col in sorted({col_of[i] for i in region}):   # строки внутри колонки: по перекрытию рамок по высоте
        for r, ids in enumerate(_doc_rows(words, [i for i in region if col_of[i] == col])):
            for i in ids:
                line_of[i] = r
                ordered.append(i)
    region = ordered
    in_region = set(region)
    order, placed = [], False
    for i in range(n):
        if i in in_region:
            if not placed:
                order += region
                placed = True
        else:
            order.append(i)
    from .ocr import Word
    out = []
    for i in order:
        key = ("col", line_of[i], col_of[i]) if i in in_region else words[i].line
        out.append(Word(words[i].text, rects[i], key, getattr(words[i], "conf", None)))
    return out, order


def _own_labels(cols) -> bool:
    """Колонки таблицы самостоятельны: подписи полей есть не меньше чем в двух колонках, в каждой не меньше двух
    (реквизиты сторон: «ФИО», «дата рождения:», «паспорт:» в колонке каждой стороны). Таблица «подпись | значение»
    («Account | BG80…») по колонкам не раскладывается: подписи в ней только слева, значение справа на той же строке."""
    from .privacy_rules import Page
    page = Page(cols)
    count = {}
    for a, _b, _fields in page.labels:
        line = cols[a].line
        if isinstance(line, tuple) and len(line) == 3 and line[0] == "col":
            count[line[2]] = count.get(line[2], 0) + 1
    return sum(1 for n in count.values() if n >= 2) >= 2


def find(words, countries=(), doc_hint=None) -> list:
    """Поиск личных данных (см. _find_flat); таблица в несколько колонок сначала раскладывается по колонкам
    (table_columns), номера слов в находках возвращаются к исходным."""
    words = list(words or [])
    split = table_columns(words)
    if split is not None and not _own_labels(split[0]):
        split = None
    if split is None:
        return _find_flat(words, countries, doc_hint)
    cols, order = split
    found = _find_flat(cols, countries, doc_hint)
    for f in found:
        f.chars = [(order[wi], ci) for wi, ci in f.chars]
    return found


def _find_flat(words, countries=(), doc_hint=None) -> list:
    """Все личные данные в словах распознавания. Возвращает список Finding в порядке следования по тексту.
    countries: коды стран для достройки IBAN без начала (страна языка интерфейса); к ним добавляются страны, названные на
    самой странице (слова вида «BG80…»)."""
    words = list(words or [])
    if not words:
        return []
    text, pos = _stream(words)
    taken = [False] * len(text)
    found = []

    def add(kind, start, end):
        if end <= start or any(taken[start:end]):
            return False
        chars = [p for p in pos[start:end] if p is not None]
        if not chars:
            return False
        for i in range(start, end):
            taken[i] = True
        found.append((start, Finding(kind, text[start:end], chars)))
        return True

    for m in _KEY_TOKENS.finditer(text):
        add(LINK, m.start(), m.end())
    for m in _URL.finditer(text):
        s, v = _trim(m.group(0), m.start())
        if link_sensitive(v):
            add(LINK, s, s + len(v))
    for m in _EMAIL.finditer(text):
        add(EMAIL, m.start(), m.end())
    # слова -> диапазоны в тексте
    spans_of = {}
    for ti, pr in enumerate(pos):
        if pr is not None:
            a, b = spans_of.get(pr[0], (ti, ti))
            spans_of[pr[0]] = (min(a, ti), max(b, ti))
    from . import privacy_rules as rules
    page = rules.Page(words)
    word_taken = lambda wi: wi in spans_of and not any(taken[spans_of[wi][0]:spans_of[wi][1] + 1])   # noqa: E731

    def add_ids(labelled):
        """1.36.4 (шаг 3): личные номера и номера компаний с контрольными суммами (ЕГН, ЕИК, ИНН, СНИЛС, PESEL…)."""
        for first, last, rule, conf, near in rules.id_hits(page, word_taken, countries):
            if near != labelled:
                continue
            a, b = spans_of[first][0], spans_of[last][1] + 1
            while b > a and text[b - 1] in ".,;:)":
                b -= 1
            while a < b and text[a] in "№#(":
                a += 1
            if add(DOC, a, b):
                f = found[-1][1]
                f.tag, f.field = rule.tag, RULE_FIELDS.get(rule.field, rule.field)
                if rule.field == "account":
                    f.rule = "account_bik" if conf == rules.SURE else "account"
                elif rule.field in ("company_id", "bank_code"):
                    f.rule = "company"
                else:
                    f.rule = "id_label" if conf == rules.SURE else "id_fixed" if near else "id_strong"

    def add_fields(only):
        """1.36.4 (шаг 3): значения рядом с подписями полей на 12 языках (имя, дата рождения, адрес, номер документа,
        телефон), имена в столбце «Клиент» таблицы и после приветствия; уровень «проверьте»."""
        for fld, run, tag in rules.field_hits(page, word_taken, countries, only):
            if fld == "signature":
                a = b = len(text)
            else:
                a, b = spans_of[run[0]][0], spans_of[run[-1]][1] + 1
            while b > a and text[b - 1] in ".,;:!?)»\"'":
                if text[b - 1] in ")»" and text[a] in "(«":
                    break   # «(Шаблонов Р.Э.)», «ООО «ПРИМЕР ПЛЮС»»: скобка и кавычка закрываются вместе со значением
                b -= 1
            if fld == "signature":   # место подписи без слов: область правее «Подпись»
                found.append((a, Finding(DOC, "", [], tag=tag, label="privacy.doc_signature", area=run,
                                         field="signature", rule="label")))
                continue
            if fld == "phone":
                if add(PHONE, a, b):
                    found[-1][1].rule = "phone_label"
                continue
            if add(DOC, a, b):
                f = found[-1][1]
                f.tag, f.field, f.rule = tag, RULE_FIELDS.get(fld, fld), "label"
    # 1.36.4: данные документа раньше карт, IBAN и телефонов: номер на удостоверении («5. 0881234567») не телефон
    pieces = document_pieces(words, doc_hint)
    if pieces:   # узнанный документ: его поля ищут правила документа, подписи полей шага 3 только вне его области
        doc_areas = [a for _k, a in document_areas(words) + (list(doc_hint["areas"]) if doc_hint else [])]
        inside = {wi for wi, w in enumerate(words) if getattr(w, "rect", None) is not None
                  and any(a.contains(w.rect.center()) for a in doc_areas)}
        outside = word_taken

        def word_taken(wi, outside=outside):   # noqa: F811
            return wi not in inside and outside(wi)
    for piece in pieces:
        ranges = [(spans_of[wi][0] + c0, spans_of[wi][0] + c1) for wi, c0, c1 in piece["parts"] if wi in spans_of]
        if any(any(taken[a:b]) for a, b in ranges):
            continue
        for a, b in ranges:
            for i in range(a, b):
                taken[i] = True
        chars = [(wi, c) for wi, c0, c1 in piece["parts"] for c in range(c0, c1)]
        value = " ".join(words[wi].text[c0:c1] for wi, c0, c1 in piece["parts"])
        at = spans_of.get(piece["at"], (len(text), 0))[0]
        found.append((at, Finding(DOC, value, chars, tag=piece.get("tag", ""), label=piece.get("label", ""),
                                  area=piece.get("area"), field=piece.get("field", ""))))
    # номер с подписью рядом («ЕГН 7523169263», «паспорт 12 34 567890») сразу после полей документа: на узнанном
    # документе его поля главнее (уровень «Скрыто», названия строк по устройству документа)
    add_ids(True)
    add_fields({"doc_number", "address"})
    for start, end, value, sure, shaped in iban_candidates(text):
        if sure:
            add(IBAN, start, end)
        elif not any(taken[start:end]):
            if add(IBAN, start, end):   # не молчим: отдельная строка «Похоже на IBAN»
                found[-1][1].maybe = True
                found[-1][1].shaped = shaped   # 1.36.2: отдельное слово точной длины IBAN закрывается сразу
    label_spans = []
    for first, last in label_candidates(words):   # 1.36.1: подпись «IBAN» и рядом длинный значок: «Похоже», закрыто сразу (В3)
        if first in spans_of and last in spans_of:
            span = (spans_of[first][0], spans_of[last][1] + 1)
            label_spans.append(span)
            if add(IBAN, *span):
                found[-1][1].maybe = True
    page_cc = [m.group(1) for m in re.finditer(r"(?<![A-Za-z0-9])([A-Z]{2})\d{2}[A-Z0-9]", text) if m.group(1) in IBAN_LENGTHS]
    for i, cc in bban_candidates(words, list(dict.fromkeys(page_cc + list(countries)))):
        if i in spans_of and add(IBAN, spans_of[i][0], spans_of[i][1] + 1):
            found[-1][1].maybe = True
    for start, f in found:   # «Похоже» рядом с подписью счёта (и то, что сумма не сошлась, но стоит после «IBAN:»)
        if f.kind == IBAN and f.maybe:
            end = start + len(f.value)
            before = text[max(0, start - 40):start].split()[-2:]   # «IBAN: …», «Сметка IBAN: …» прямо перед значением
            f.near_label = any(a < end and start < b for a, b in label_spans) or any(_label_word(t) for t in before)
    # 1.36.4 (шаг 3): номера с контрольной суммой без подписи рядом (сильные: ЕГН с верной датой, PESEL, DNI…)
    add_ids(False)
    # карта с перепутанными распознаванием знаками (O и 0, I и 1, S и 5): только если после исправления сходится Лун
    for m in _CARD_FIX.finditer(text):
        raw = m.group(0)
        fixed = rules.ocr_digits(raw.replace(" ", "").replace("-", ""))
        if fixed and fixed[1]:
            groups = re.split(r"[ -]", raw)
            it = iter(fixed[0])
            cand = " ".join("".join(next(it) for _ in g) for g in groups)
            if card_ok(cand) and add(CARD, m.start(), m.end()):
                found[-1][1].rule = "card_fixed"
    for m in _CARD.finditer(text):
        raw = m.group(0)
        spans = [(g.start(), g.end()) for g in re.finditer(r"\d+", raw)]
        for k in range(len(spans), 0, -1):   # самый длинный начальный набор групп, прошедший проверку
            cand = raw[:spans[k - 1][1]]
            if re.match(r"[ -]\d{4}\b", raw[len(cand):] + text[m.end():m.end() + 6]):
                continue   # за группами идёт ещё группа из четырёх цифр: это не карта, а длинное число
            if card_ok(cand) and add(CARD, m.start(), m.start() + len(cand)):
                break
    toks = [(t.start(), t.end()) for t in re.finditer(r"\S+", text)]
    run = []
    runs = []
    for k, (a0, b0) in enumerate(toks):
        raw = text[a0:b0].rstrip(",;:")
        raw = raw[_GLUED_TEL.match(raw).end():] if _GLUED_TEL.match(raw) else raw   # «тел.89005550163» одним словом
        ok = re.fullmatch(r"\+?[\d()\-.]+", raw) and re.search(r"\d", raw)
        if ok and raw.startswith("+") and run:
            runs.append(run)
            run = []
        if ok and not (run and text[toks[run[-1]][1]:a0] != " "):
            run.append(k)
            continue
        if run:
            runs.append(run)
        run = [k] if ok else []
    if run:
        runs.append(run)
    for run in runs:
        i = 0
        while i < len(run):
            hit = None
            for j in range(min(len(run), i + 6), i, -1):
                s0, e0 = toks[run[i]][0], toks[run[j - 1]][1]
                glued = _GLUED_TEL.match(text[s0:e0])   # «тел.89005550163» одним словом: подпись приклеена к номеру
                if glued:
                    s0 += glued.end()
                cand = text[s0:e0].rstrip(".,;:-")
                if phone_ok(cand):
                    hit = (s0, s0 + len(cand), j)
                    break
            if hit and rules.phone_service(text[hit[0]:hit[1]], countries):
                # горячая линия компании (0800, 8 800, 0700: phonenumbers): не личный номер, не закрывается
                for k in range(hit[0], hit[1]):
                    taken[k] = True
                i = hit[2]
                continue
            if hit and add(PHONE, hit[0], hit[1]):
                i = hit[2]
            else:
                i += 1
    # 1.36.4 (шаг 3): значения рядом с подписями полей на 12 языках (имя, дата рождения, адрес, номер документа,
    # телефон), имена в столбце «Клиент» таблицы и после приветствия; уровень «проверьте»
    add_fields(None)
    for start, f in list(found):
        if f.kind == CARD:
            for span in _holder_spans(words, f, spans_of):
                add(HOLDER, *span)
    found.sort(key=lambda t: t[0])
    return [f for _s, f in found]


_HOLDER_WORD = re.compile(r"^[A-ZÀ-ÖØ-ÞА-ЯЁ][A-ZÀ-ÖØ-ÞА-ЯЁ.'\-]{1,}$")


def _holder_spans(words, card, spans_of) -> list:
    """Имя на карте (1.36.2): строка из 2-4 слов заглавными буквами под номером карты (до 4,5 высоты строки ниже, служебные
    строки вроде «VALID THRU 12/28» пропускаются;
    не левее номера больше чем на две высоты). Только при известных рамках слов. [(начало, конец)] в тексте или []."""
    idx = sorted({wi for wi, _ci in card.chars})
    if not idx or any(getattr(words[i], "rect", None) is None for i in idx):
        return []
    top = min(words[i].rect.top() for i in idx)
    bottom = max(words[i].rect.bottom() for i in idx)
    left = min(words[i].rect.left() for i in idx)
    right = max(words[i].rect.right() for i in idx)
    h = max(6.0, bottom - top)
    lines = {}
    for j, w in enumerate(words):
        r = getattr(w, "rect", None)
        if j in idx or r is None or not (bottom - 0.2 * h <= r.top() <= bottom + 4.5 * h):
            continue
        if r.left() < left - 2 * h or r.right() > right + 2 * h or r.height() < 0.5 * h:
            continue   # в стороне от номера или мелкая соринка (край карты на фото)
        lines.setdefault(w.line, []).append(j)
    for line in sorted(lines.values(), key=lambda js: min(words[j].rect.top() for j in js)):
        line = sorted(line, key=lambda j: words[j].rect.left())
        texts = [words[j].text.strip(",.:").upper() for j in line]
        if all(t in _CARD_SERVICE or _CARD_DATE.match(t) or not t for t in texts):
            continue   # «VALID THRU 12/28», «MASTERCARD DEBIT»: служебная строка карты, имя может быть ниже
        if 2 <= len(line) <= 4 and all(_HOLDER_WORD.match(words[j].text.strip(",")) for j in line) \
                and not any(t in _CARD_SERVICE for t in texts) \
                and all(j in spans_of for j in line) and line == list(range(line[0], line[-1] + 1)):
            return [(spans_of[line[0]][0], spans_of[line[-1]][1] + 1)]
        return []   # строка под номером не имя и не служебная: дальше не ищем
    return []


# служебные слова на картах и рядом с номером (не имя держателя); проверка 1.36.2, находка 4
_CARD_SERVICE = {"VALID", "THRU", "THROUGH", "FROM", "GOOD", "UNTIL", "EXPIRES", "EXPIRY", "EXP", "MONTH", "YEAR",
                 "MM", "YY", "MM/YY", "DEBIT", "CREDIT", "PREPAID", "GOLD", "PLATINUM", "CLASSIC", "STANDARD",
                 "INFINITE", "SIGNATURE", "WORLD", "ELITE", "BLACK", "VISA", "MASTERCARD", "MAESTRO", "ELECTRON",
                 "BUSINESS", "CORPORATE", "CARD", "HOLDER", "CARDHOLDER", "MEMBER", "SINCE", "BANK", "STATUS",
                 "ACTIVE", "BLOCKED", "CONTACTLESS", "VIRTUAL", "MIR", "UNIONPAY", "AMEX", "EXPRESS", "AMERICAN"}
_CARD_DATE = re.compile(r"^\d{1,2}[/.\-]\d{2,4}$")


def mask(kind: str, value: str) -> str:
    """Замаскированный вид для панели: целиком значение не показывается."""
    digits = re.sub(r"\D", "", value)
    if kind == CARD:
        return "**** " + digits[-4:]
    if kind == PHONE:
        head = ""
        body = value
        if value.startswith("+"):   # код страны остаётся: «+7 *** *** 12 34»
            first = value.split(" ")[0]
            if " " in value and len(first) <= 4:
                head, body = first, value[len(first):]
        total = len(re.sub(r"\D", "", body))
        seen, out = 0, []
        for ch in body:
            if ch.isdigit():
                seen += 1
                out.append(ch if seen > total - LAST_DIGITS else "*")
            else:
                out.append(ch)
        return head + "".join(out)
    if kind == EMAIL:
        local, _at, domain = value.partition("@")
        return (local[:2] if len(local) > 2 else local[:1]) + "***@" + domain
    if kind == HOLDER:
        return " ".join(part[:1] + "***" for part in value.split())
    if kind == IBAN:
        s = re.sub(r"[\s.\-\u2010-\u2013·]", "", value)
        return s[:4] + " *** " + s[-4:]
    m = re.match(r"(?:https?://)?[^/?#\s]+", value)
    if m and "." in m.group(0):
        return m.group(0) + "/***"
    return value[:4] + "***"


# --- 1.36.4: удостоверения личности ---------------------------------------------------------------------------------
# Слова владельца 25.11.2026 после пробы модуля распознавания: «очень хорошо получается распознавание… Единственное, на
# водительском удостоверении не срабатывает»: на фото болгарского удостоверения «Личных данных не найдено». Поля документа
# ищутся только при признаке документа на снимке (название документа или нижние строки «<<<»), и только рядом с ним:
# обычный снимок со списком «1. 2. 3.» и датами ничего не закрывает.

# похожие буквы кириллицы и латиницы, 0 и O, 1 и I: распознавание путает их на документах с двумя алфавитами
_SKEL_MAP = str.maketrans("АВЕКМНОРСТУХІЈЅ01", "ABEKMHOPCTYXIJSOI")

DL_SIGNS = ("DRIVING LICENCE", "DRIVING LICENSE", "DRIVER LICENSE", "DRIVER'S LICENSE", "ВОДИТЕЛЬСКОЕ УДОСТОВЕРЕНИЕ",
            "СВИДЕТЕЛСТВО ЗА УПРАВЛЕНИЕ", "FÜHRERSCHEIN", "PERMIS DE CONDUIRE", "PERMISO DE CONDUCCIÓN",
            "PATENTE DI GUIDA", "PRAWO JAZDY", "CARTA DE CONDUÇÃO", "SÜRÜCÜ BELGESİ", "ПОСВІДЧЕННЯ ВОДІЯ", "驾驶证",
            "RIJBEWIJS", "KÖRKORT", "AJOKORTTI", "KØREKORT", "FØRERKORT", "ŘIDIČSKÝ PRŮKAZ", "VODIČSKÝ PREUKAZ",
            "PERMIS DE CONDUCERE", "VEZETŐI ENGEDÉLY", "VOZNIŠKO DOVOLJENJE", "VOZAČKA DOZVOLA", "JUHILUBA",
            "VADĪTĀJA APLIECĪBA", "VAIRUOTOJO PAŽYMĖJIMAS", "ΑΔΕΙΑ ΟΔΗΓΗΣΗΣ", "驾驶执照")
ID_SIGNS = ("PASSPORT", "ПАСПОРТ", "PASSEPORT", "REISEPASS", "PASAPORTE", "PASSAPORTO", "PASZPORT", "PASAPORT",
            "PASSAPORTE", "PERSONALAUSWEIS", "IDENTITY CARD", "ЛИЧНА КАРТА", "CARTA D'IDENTITÀ", "DOWÓD OSOBISTY",
            "DOCUMENTO NACIONAL DE IDENTIDAD", "CARTE NATIONALE D'IDENTITÉ", "CARTE D'IDENTITÉ", "KIMLIK",
            "KİMLİK KARTI", "CARTÃO DE CIDADÃO", "OSOBNÍ PRŮKAZ", "OBČIANSKY PREUKAZ", "IDENTITEITSKAART",
            "IDENTITETSKORT", "HENKILÖKORTTI", "CARTE DE IDENTITATE", "ΔΕΛΤΙΟ ΤΑΥΤΟΤΗΤΑΣ", "ID-KAART",
            "RESIDENCE PERMIT", "ВИД НА ЖИТЕЛСТВО", "ВИД НА ЖИТЕЛЬСТВО", "AUFENTHALTSTITEL", "TITRE DE SÉJOUR",
            "РАЗРЕШЕНИЕ ЗА ПРЕБИВАВАНЕ", "PERMESSO DI SOGGIORNO", "PERMISO DE RESIDENCIA", "TARJETA DE RESIDENCIA",
            "TÍTULO DE RESIDENCIA", "AUTORIZAÇÃO DE RESIDÊNCIA", "TÍTULO DE RESIDÊNCIA", "KARTA POBYTU",
            "POVOLENÍ K POBYTU", "VERBLIJFSDOCUMENT", "VERBLIJFSVERGUNNING", "UPPEHÅLLSTILLSTÅND", "OPHOLDSTILLADELSE",
            "OPPHOLDSTILLATELSE", "OLESKELULUPA", "PERMIS DE ȘEDERE", "TARTÓZKODÁSI ENGEDÉLY", "ДОЗВІЛ НА ПРОЖИВАННЯ",
            "ПОСВІДКА НА ПРОЖИВАННЯ", "ИКАМЕТ", "İKAMET İZNİ", "ΑΔΕΙΑ ΔΙΑΜΟΝΗΣ",
            "居民身份证", "护照", "身份证")
ID_SIGNS_EXACT = ("DNI",)   # короткое: только отдельным словом заглавными («dni» по-польски «дни»)

# подписи полей паспорта и ID-карты: (вид значения, подписи); name: буквы, number и date: есть цифра, place: любое
DOC_LABELS = (
    ("name", ("SURNAME", "SURNAMES", "FORENAMES", "FORENAME", "СОБСТВЕНИ ИМЕНА", "ФАМИЛНО ИМЕ", "ФАМИЛНИ ИМЕНА",
              "FAMILY NAME", "LAST NAME", "GIVEN NAMES", "GIVEN NAME", "FIRST NAME", "NAME",
              "NAMES", "NOM", "NOMS", "PRÉNOMS", "PRÉNOM", "NOM D'USAGE", "VORNAMEN", "VORNAME", "GEBURTSNAME",
              "APELLIDOS", "APELLIDO", "NOMBRE", "COGNOME", "NOME", "NAZWISKO", "IMIONA", "IMIĘ", "APELIDOS",
              "SOBRENOME", "SOYADI", "ADI", "ФАМИЛИЯ", "ИМЕ", "ИМЕНА", "ПРЕЗИМЕ", "ИМЯ", "ОТЧЕСТВО", "ПРІЗВИЩЕ",
              "ІМ'Я", "ПО БАТЬКОВІ", "姓名")),
    ("number", ("DOCUMENT NO", "DOCUMENT NUMBER", "DOC NO", "PASSPORT NO", "PASSPORT NUMBER", "CARD NO", "NO", "NR",
                "NUMBER", "NUMMER", "NUMÉRO", "NÚMERO", "NUMERO", "NUMER", "НОМЕР", "НОМЕР НА ДОКУМЕНТА",
                "PERSONAL NO", "PERSONAL NUMBER", "PERSONAL CODE", "ЛИЧЕН", "ЕГН", "PESEL", "CODICE FISCALE",
                "СЕРИЯ", "ИДЕНТИФИКАЦИОНЕН НОМЕР", "公民身份号码")),
    ("date", ("DATE OF BIRTH", "BIRTH DATE", "CARD EXPIRY", "EXPIRY", "DATE OF EXPIRY", "DATE OF ISSUE", "EXPIRY DATE", "VALID UNTIL",
              "ДАТА РОЖДЕНИЯ", "ДАТА НА РАЖДАНЕ", "ДАТА ВЫДАЧИ", "ДАТА НА ИЗДАВАНЕ", "ВАЛИДНОСТ", "ДЕЙСТВИТЕЛЕН ДО",
              "СРОК ДЕЙСТВИЯ", "ДАТА НАРОДЖЕННЯ", "ДАТА ВИДАЧІ", "ДІЙСНИЙ ДО", "DATE DE NAISSANCE",
              "DATE D'EXPIRATION", "DATE DE DÉLIVRANCE", "GEBURTSDATUM", "GÜLTIG BIS", "AUSSTELLUNGSDATUM",
              "FECHA DE NACIMIENTO", "FECHA DE CADUCIDAD", "FECHA DE EXPEDICIÓN", "VALIDEZ", "DATA DI NASCITA",
              "SCADENZA", "DATA DI RILASCIO", "DATA URODZENIA", "DATA WAŻNOŚCI", "DATA WYDANIA", "DATA DE NASCIMENTO",
              "DATA DE VALIDADE", "DATA DE EMISSÃO", "DOĞUM TARİHİ", "SON GEÇERLİLİK", "GEÇERLİLİK TARİHİ",
              "出生日期", "有效期限")),
    ("place", ("PLACE OF BIRTH", "МЯСТО НА РАЖДАНЕ", "МЕСТО РОЖДЕНИЯ", "МІСЦЕ НАРОДЖЕННЯ", "LIEU DE NAISSANCE",
               "GEBURTSORT", "LUGAR DE NACIMIENTO", "LUOGO DI NASCITA", "MIEJSCE URODZENIA", "LOCAL DE NASCIMENTO",
               "DOĞUM YERİ", "ADDRESS", "АДРЕС", "ПОСТОЯНЕН АДРЕС", "ADRESSE", "ANSCHRIFT", "DOMICILIO", "INDIRIZZO",
               "ADRES", "MORADA", "АДРЕСА", "住址")),
)

# поля европейского удостоверения (Директива 2006/126/EC), которые закрываются: 1 фамилия, 2 имя, 3 дата и место
# рождения, 4a выдано, 4b годно до, 4c кем выдано, 4d личный номер, 5 номер удостоверения, 8 адрес; 7 подпись (место
# без слов); 6 фото; 9 категории остаются открытыми
EU_FIELDS = ("1", "2", "3", "4", "4a", "4b", "4c", "4d", "5", "8")   # «4»: буква поля не прочитана
EU_WRAP = ("1", "2", "3", "4c", "8")   # значение может идти на следующей строке (имя кириллицей и под ним латиницей,
# адрес; 1.36.4, фото владельца: «кем выдано» тоже на двух языках)
_SUBFIELD = {"a": "a", "а": "a", "@": "a", "à": "a", "b": "b", "в": "b", "б": "b", "6": "b", "ь": "b", "c": "c",
             "с": "c", "e": "e", "е": "e", "ç": "c", "d": "d", "д": "d", "đ": "d"}
# «4e»: распознавание читает так и «4a», и «4c» (проверка на фото удостоверения владельца 25.11.2026): дата после
# номера: 4a (выдано), иначе 4c (кем выдано)
_DOC_NUMBER = re.compile(r"^(?:[A-ZА-Я]{1,2}\d{7,12}|\d{8,12})$")   # вид на жительство BG: две буквы и 7 цифр
DOC_MAX_VALUE = 7   # слов в значении поля, не больше


@functools.lru_cache(maxsize=65536)
def _skel(text: str) -> str:
    """Скелет для сравнения надписей: заглавные, без диакритики, похожие кириллица и латиница одной буквой, только буквы
    и цифры («Führerschein» и «FUHRERSCHEIN», «ПАСПОРТ» латиницей и кириллицей одинаковы)."""
    s = unicodedata.normalize("NFKD", text.upper())
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).translate(_SKEL_MAP)
    return "".join(ch for ch in s if ch.isalnum())


def _allowed_errors(n: int) -> int:
    return 0 if n < 5 else 1 if n < 9 else 2 if n < 14 else 3


@functools.lru_cache(maxsize=4096)
def _grams(text: str) -> frozenset:
    """Куски по три знака подряд (для быстрого отсева в _near_end)."""
    return frozenset(text[i:i + 3] for i in range(len(text) - 2))


def _near_end(pattern: str, text: str, k: int, text_grams=None) -> int:
    """Конец (индекс после последнего знака) места в text, где pattern встречается с не больше чем k ошибками
    распознавания (замена, пропуск, лишний знак), или -1. text_grams: готовые _grams(text), если text один на много
    надписей (кусок из трёх знаков входит в text тогда и только тогда, когда он среди кусков text)."""
    m = len(pattern)
    if not m or not text:
        return -1
    if k == 0:
        i = text.find(pattern)
        return i + m if i >= 0 else -1
    grams = _grams(pattern)
    if text_grams is None:
        text_grams = frozenset(text[i:i + 3] for i in range(len(text) - 2))
    if grams and len(grams & text_grams) < 0.3 * len(grams):
        return -1   # быстрый отсев: у надписи почти нет общих кусков с этой строкой
    prev = list(range(m + 1))
    prev[0] = 0
    best, at = k + 1, -1
    for i, ch in enumerate(text):
        cur = [0] * (m + 1)
        for j in range(1, m + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (pattern[j - 1] != ch))
        if cur[m] < best:
            best, at = cur[m], i + 1
        prev = cur
    return at if best <= k else -1


def _median(values, default=0.0):
    values = sorted(values)
    return values[len(values) // 2] if values else default


def _doc_rows(words, idx) -> list:
    """Строки по положению на картинке (не по ключам строк распознавания: у проходов фото свои ключи): [[номера слов
    слева направо]] сверху вниз."""
    rows = []   # [верх, низ, слова]: полоса строки, средняя по словам
    for i in sorted(idx, key=lambda i: words[i].rect.center().y()):
        r = words[i].rect
        for row in reversed(rows[-3:]):
            # слово в строке, если перекрывает её полосу по высоте хотя бы наполовину меньшей из высот (проверка на фото
            # владельца: слова одной строки из разных проходов распознавания с разной высотой рамок делились на две)
            overlap = min(r.bottom(), row[1]) - max(r.top(), row[0])
            if overlap >= 0.5 * min(r.height(), row[1] - row[0]):
                row[2].append(i)
                n = len(row[2])
                row[0] += (r.top() - row[0]) / n
                row[1] += (r.bottom() - row[1]) / n
                break
        else:
            rows.append([r.top(), max(r.top() + 1.0, r.bottom()), [i]])
    out = [sorted(row[2], key=lambda i: words[i].rect.left()) for row in rows]
    out.sort(key=lambda row: min(words[i].rect.top() for i in row))
    return out


def _doc_words(words) -> list:
    """Слова для поиска на документе: с рамкой и текстом, без соринок фото: рамка выше 2,5 средних высот (распознавание
    фото на документе даёт «слова» на весь портрет, они склеивали строки) или ниже 0,3."""
    idx = [i for i, w in enumerate(words) if getattr(w, "rect", None) is not None and w.text.strip()]
    med = _median([words[i].rect.height() for i in idx])
    # строка машиночитаемой зоны на наклонном фото выше обычного слова в 3-4 раза (паспорт проверочного набора, шаг 3
    # плана: обе строки «<<<» отбрасывались как соринки): длинное слово из заглавных, цифр и «<» остаётся
    return [i for i in idx if 0.3 * med <= words[i].rect.height() <= 2.5 * med
            or (words[i].rect.height() <= 5 * med and len(words[i].text) >= 20 and words[i].text.count("<") >= 2
                and sum(ch.isupper() or ch.isdigit() or ch == "<" for ch in words[i].text) >= 0.9 * len(words[i].text))]


def _bbox(words, idx) -> QRectF:
    r = QRectF(words[idx[0]].rect)
    for i in idx[1:]:
        r = r.united(words[i].rect)
    return r


_URLISH = re.compile(r"://|^www\.|@|[a-z0-9-]\.[a-z]{2,}(?:/|$|\.[a-z])")


def _sign_words(words, row, phrases, exact=()) -> tuple:
    """Слова строки (или строки и следующей, row может быть склейкой двух), где стоит одна из надписей: (номера слов,
    надпись) или ((), "")."""
    for i in row:
        t = words[i].text.strip(".,:;()")
        if t in exact:
            return (i,), t
    marks, pos = [], []
    for i in row:
        if _URLISH.search(words[i].text):
            continue   # адрес ссылки или почты не надпись документа («reports.example.com» нечётко похоже на PASSPORT)
        sk = _skel(words[i].text)
        marks.extend([i] * len(sk))
        pos.append(sk)
    joined = "".join(pos)
    tg = frozenset(joined[i:i + 3] for i in range(len(joined) - 2))
    for phrase in phrases:
        sk = _skel(phrase)
        end = _near_end(sk, joined, _allowed_errors(len(sk)), tg)
        if end > 0:
            start = max(0, end - len(sk))
            return tuple(dict.fromkeys(marks[start:end])), phrase
    return (), ""


# слов в строке с названием документа, не больше (договоры, слова владельца 30.11.2026: слово «паспорт» в строке
# договора включало поиск полей документа и закрывало номера писем, «СНИЛС», «National Insurance»)
SIGN_ROW_MAX = 8


_SERIES_WORDS = ("СЕРИЯ", "СЕРИИ", "СЕРІЯ", "СЕРІЇ", "НОМЕР", "№", "N", "NO", "SERIES", "NUMBER")


_FORM_WORDS = ("ФИО", "Ф.И.О", "ДАТА", "ИМЯ", "ФАМИЛИЯ", "ОТЧЕСТВО", "АДРЕС", "ИМЕ", "ЕГН", "ТЕЛЕФОН", "NAME", "DATE", "ADDRESS",
               "PHONE", "ЗАКАЗЧИК", "ИСПОЛНИТЕЛЬ", "ПОКУПАТЕЛЬ", "ПРОДАВЕЦ", "ГРАЖДАНИН", "ГРАЖДАНКА")


def _field_label(words, rows, k, hit) -> bool:
    """Надпись «паспорт», «Паспорт:» это подпись поля в анкете или таблице реквизитов договора, а не название
    документа (проба владельца 30.11.2026; проверка 1.36.4, круги 5-7): поля тогда ищут правила подписей.
    Подпись поля, если сразу под надписью от того же левого края идёт «серия», «№», «номер»; либо надпись написана как
    подпись (строчными, или не целиком заглавными с двоеточием) и рядом анкета: выше в той же колонке есть строка
    поля («ФИО …», «дата рождения:») или вокруг слова реквизитов (ИНН, БИК, «Договор»). Название на самом
    удостоверении стоит первым, над полями, и обычно заглавными: оно остаётся названием и строчными, и с двоеточием."""
    order = sorted(hit, key=lambda i: words[i].rect.left())
    text = " ".join(words[i].text for i in order).strip()
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return False
    box = _bbox(words, order)
    h = max(4.0, box.height())
    # под надписью, от того же левого края: «серии: 0312», «№ 456789»
    for row in rows[k + 1:k + 3]:
        near = [i for i in row if abs(words[i].rect.left() - box.left()) <= 2.0 * h]
        if near and words[near[0]].rect.top() - box.bottom() <= 2.5 * h \
                and words[near[0]].text.strip(" :.").upper() in _SERIES_WORDS:
            return True
    upper = all(ch.isupper() for ch in letters)
    row = rows[k]
    after = [i for i in row if words[i].rect.left() > words[order[-1]].rect.left() and i not in hit]
    colon = text.rstrip(" .").endswith((":", ";")) or bool(after) and \
        words[min(after, key=lambda i: words[i].rect.left())].text.strip() in (":", ";")
    if upper or not (letters[0].islower() or colon):
        return False
    # анкета: выше в той же колонке строка поля
    for row in reversed(rows[max(0, k - 8):k]):
        near = [i for i in row if abs(words[i].rect.left() - box.left()) <= 2.0 * h]
        if not near or box.top() - words[near[0]].rect.bottom() > 12 * h:
            continue
        col = [i for i in row if words[i].rect.left() >= box.left() - 2.0 * h and i >= 0]
        first = words[near[0]].text.strip(" :.").upper()
        tail = [words[i].text.rstrip() for i in col[:4]]
        if first in _FORM_WORDS or any(t.endswith(":") for t in tail):
            return True
    near = QRectF(box.left() - 45 * h, box.top() - 30 * h, box.width() + 90 * h, box.height() + 60 * h)
    return paper_page([w for w in words if getattr(w, "rect", None) is not None and near.contains(w.rect.center())])


def document_areas(words) -> list:
    """Признак документа на снимке и где он: [(вид, область)], вид "dl" (водительское), "id" (паспорт, ID-карта),
    "mrz" (нижние строки «<<<»); область: где искать поля (в системе координат слов). [] : документа нет, поля не ищутся.
    Область считается от надписи в высотах строки: карточка водительского (85,6 x 54 мм) около 34 x 22 высот текста
    полей, разворот паспорта около 50 x 35."""
    idx = _doc_words(words)
    if not idx:
        return []
    h = max(4.0, _median([words[i].rect.height() for i in idx]))
    rows = _doc_rows(words, idx)
    out = []
    for k, row in enumerate(rows):
        if len(row) > SIGN_ROW_MAX:
            continue   # «паспорт серия 47 24 № 087689, выдан …» в договоре: строка текста, не название документа
        for phrases, exact, kind in ((DL_SIGNS, (), "dl"), (ID_SIGNS, ID_SIGNS_EXACT, "id")):
            hit, _phrase = _sign_words(words, row, phrases, exact)
            if not hit and k + 1 < len(rows) and len(rows[k + 1]) <= SIGN_ROW_MAX:
                hit, _phrase = _sign_words(words, row + rows[k + 1], phrases)   # надпись перенесена на вторую строку
            if hit and sum(1 for i in (row if len(hit) and hit[-1] in row else row + rows[k + 1])
                           if i not in hit and _prose_word(words[i].text)) >= TITLE_PROSE:
                hit = ()   # «Driving licence: how to renew», «Passport and visa requirements»: заголовок статьи (С1)
            if hit and _field_label(words, rows, k, hit):
                hit = ()   # «паспорт:» в таблице реквизитов договора: подпись поля, а не название документа
            if hit:
                b = _bbox(words, list(hit))
                if kind == "dl":
                    out.append((kind, QRectF(b.left() - 32 * h, b.top() - 5 * h, b.width() + 64 * h, b.height() + 29 * h)))
                else:
                    # название ID-карты бывает и внизу (вид на жительство ЕС: «RESIDENCE PERMIT» под подписью, фото
                    # владельца 27.11.2026: поля выше названия не искались, «Личных данных не найдено»): область и выше
                    out.append((kind, QRectF(b.left() - 42 * h, b.top() - 30 * h, b.width() + 84 * h, b.height() + 64 * h)))
                break
    for row in _mrz_rows(words, rows):
        b = _bbox(words, row)
        out.append(("mrz", QRectF(b.left() - 3 * h, b.top() - 36 * h, b.width() + 6 * h, b.height() + 39 * h)))
    return out


def _mrz_text(words, row) -> str:
    """Строка как знаки машиночитаемой зоны: «<» распознавание читает и как ««», «(», «{», «[»."""
    t = "".join(words[i].text for i in row)
    t = re.sub(r"\s", "", t.translate(str.maketrans({ch: "<" for ch in "«‹〈＜([{"}))).strip("-—–_.,'‘’`")
    # «<» мелким шрифтом распознаётся и как «c», «e», «€» (строчных и «€» в зоне не бывает): серия из них, рядом с «<»
    # или в конце строки, это заполнители (паспорт проверочного набора, шаг 3 плана)
    return re.sub(r"(?<=[<A-Z0-9])[ceсе€]{3,}$|(?<=<)[ceсе€]+(?=<|$)", lambda m: "<" * len(m.group(0)), t)


def _mrz_like(t: str, fillers: int = 3) -> bool:
    odd = sum(1 for ch in t if not ("A" <= ch <= "Z" or ch.isdigit() or ch == "<"))
    return 28 <= len(t) <= 46 and odd <= 2 and t.count("<") >= fillers and sum(ch.isalnum() for ch in t) >= 8


def _mrz_rows(words, rows) -> list:
    """Нижние строки паспорта и ID-карты (машиночитаемая зона): 30, 36 или 44 знака из заглавных, цифр и «<» (с запасом
    на ошибки распознавания), «<» не меньше трёх; соседняя с такой строка той же природы годится и с меньшим числом «<»
    (вторая строка паспорта)."""
    texts = [_mrz_text(words, row) for row in rows]
    sure = [k for k, t in enumerate(texts) if _mrz_like(t)]
    more = []
    for k in sure:
        h = max(words[i].rect.height() for i in rows[k])
        for n in (k - 1, k + 1):
            if 0 <= n < len(rows) and n not in sure and n not in more and _mrz_like(texts[n], 0):
                if abs(min(words[i].rect.top() for i in rows[n]) - min(words[i].rect.top() for i in rows[k])) < 2.5 * h:
                    more.append(n)
    return [rows[k] for k in sorted(sure + more)]


def _marker(text: str):
    """Номер поля удостоверения в начале слова: (поле, длина номера в слове) или None. «1.», «1», «4a.», «4а» (кириллица),
    «4.a», «46.» (b прочитано как 6), «1.IVANOV» и «4b.10.06.2034» (номер приклеен к значению). «4.» без буквы: ("4", n)
    (буква может прийти следующим словом). «10.06.2024», «1.5»: не номер."""
    t = text
    k = 0
    while k < len(t) and t[k] in "|([{":
        k += 1
    if k >= len(t) or t[k] not in "12345789":
        return None
    field = t[k]
    k += 1
    if field == "4":
        j = k + 1 if k < len(t) and t[k] in ".," else k
        if j < len(t) and (t[j].isalpha() or t[j] in _SUBFIELD) and (j + 1 == len(t) or not t[j + 1].isalnum()):
            # буква поля прочитана неузнаваемо («4h.»): всё равно поле 4 (все 4a-4d закрываются)
            field, k = "4" + _SUBFIELD.get(t[j].lower(), ""), j + 1
    sep = k < len(t) and not t[k].isalnum() and t[k] != "<"   # «4d.», «4d'», «8)»: точку распознавание читает по-разному
    if sep:
        k += 1
    rest = t[k:]
    if field == "4e" and rest:
        field = "4a" if rest[:1].isdigit() else "4c"   # без значения в слове: решает следующее слово (_marks_in_row)
    number = field in ("5", "4d") and re.fullmatch(r"[A-Z0-9]{5,}", rest.rstrip(".,;:")) is not None
    if rest and not (sep and (rest[0].isalpha() or number or _DATE.match(rest.rstrip(".,;:")))):
        return None   # «5.312345678»: номер удостоверения приклеен к номеру поля, это ещё поле
    return field, k


def _marks_in_row(words, row) -> list:
    """Номера полей в строке: [(позиция в строке, поле, номер слова, длина номера в слове, сколько слов занимает номер)]."""
    out = []
    j = 0
    while j < len(row):
        wi = row[j]
        text = words[wi].text
        # слово стоит отдельно: слева вплотную нет другого слова; слово, на которое это налезает (то же место из другого
        # прохода распознавания, проверка на фото владельца), не в счёт
        r0, h0 = words[wi].rect, words[wi].rect.height()
        alone = not any(0 <= r0.left() - words[i].rect.right() < 1.5 * h0 for i in row[:j]
                        if words[i].rect.right() <= r0.left() + 0.3 * h0)
        if alone and re.match(r"[Il|!][.,:]", text):
            text = "1" + text[1:]   # «1.» прочитано как «I.», «l.» (проверка на фото владельца): только в начале строки
        m = _marker(text)
        if m is None:
            j += 1
            continue
        field, n = m
        bare = n == len(text) and text[-1:].isalnum()   # «7» без точки: номер дома, а не поля
        if bare and not alone:
            j += 1
            continue
        if field == "4":
            nxt = words[row[j + 1]].text.strip(".,:;").lower() if j + 1 < len(row) else ""
            if len(nxt) == 1 and nxt in _SUBFIELD and n == len(text):   # «4.» и «a.» отдельными словами
                sub = _SUBFIELD[nxt]
                if sub == "e":
                    after = words[row[j + 2]].text if j + 2 < len(row) else ""
                    sub = "a" if after[:1].isdigit() else "c"
                out.append((j, "4" + sub, wi, n, 2))
                j += 2
                continue
            if not alone:
                j += 1
                continue
            # «4.» без буквы (буква потеряна, проверка на фото владельца) в начале строки: поле 4, значение закрывается
        if field == "4e":
            after = words[row[j + 1]].text if j + 1 < len(row) else ""
            field = "4a" if after[:1].isdigit() else "4c"
        out.append((j, field, wi, n, 1))
        j += 1
    return out


def _gap_run(words, row, start: int, h: float, stop: set, limit: int = DOC_MAX_VALUE) -> list:
    """Слова строки от позиции start подряд, пока между словами нет большого просвета (другая колонка) и не встретился
    номер следующего поля (позиции из stop)."""
    run = []
    for j in range(start, len(row)):
        if j in stop or len(run) >= limit:
            break
        if run and words[row[j]].rect.left() - words[run[-1]].rect.right() > 3 * h:
            break
        run.append(row[j])
    return run


def _has_alnum(words, idx) -> bool:
    return any(ch.isalnum() for i in idx for ch in words[i].text)


def _eu_fields(words, rows, in_area, dl: bool) -> list:
    """Поля европейского удостоверения: значения справа от номеров 1, 2, 3, 4a-4d, 5, 8 и место подписи справа от 7."""
    found = []   # (поле, ряд, номер слова с номером, части [(слово, от, до)], рамка значения)
    seven, nine = [], []
    for r, row in enumerate(rows):
        row = [i for i in row if in_area(i)]
        if not row:
            continue
        marks = _marks_in_row(words, row)
        stops = {pos for pos, *_ in marks}
        for pos, field, wi, n, used in marks:
            h = max(4.0, words[wi].rect.height())
            if field == "7":
                seven.append((r, wi))
                continue
            if field == "9":
                nine.append((r, wi))
            if field not in EU_FIELDS:
                continue
            parts = []
            if n < len(words[wi].text):   # номер приклеен к значению
                parts.append((wi, n, len(words[wi].text)))
            run = _gap_run(words, row, pos + used, h, stops)
            if parts and run and words[run[0]].rect.left() - words[wi].rect.right() > 3 * h:
                run = []
            parts += [(i, 0, len(words[i].text)) for i in run]
            if not parts or not any(ch.isalnum() for i, a, b in parts for ch in words[i].text[a:b]):
                continue
            found.append((field, r, wi, parts))
    fields = {f for f, *_ in found}
    if len(fields | ({"7"} if seven else set())) < 3 or not (dl or fields & {"4a", "4b", "4c", "4d"}):
        return []   # не похоже на удостоверение: «1. 2. 3.» обычного списка рядом с надписью
    if len({f for f, _r, _wi, parts in found if _eu_value(words, parts)}) < 2:
        return []   # справка о полях («1. Surname», «4c. Issuing authority») или список дел: значений нет (разбор кода С3)
    pieces = []
    marker_rows = {r for _f, r, *_ in found} | {r for r, _wi in seven}
    if not {"1", "2"} <= fields and fields & {"3", "4a", "4b", "4c", "4d", "5"}:
        # «1.» или «2.» не прочитаны (проверка на мелком фото удостоверения владельца 25.11.2026: фамилия и имя
        # оставались открытыми, номера полей распознавание не видело): строки над нижними полями в колонке значений
        lower = [x for x in found if x[0] in ("3", "4a", "4b", "4c", "4d", "5")]
        h = max(4.0, _median([words[wi].rect.height() for _f, _r, wi, _p in lower]))
        # колонка номеров полей: левый номер каждой строки, самая людная группа (правые «4b.» в строке «4a. … 4b. …»
        # и соринки фото слева в счёт не идут), при равенстве левая
        firsts = sorted(min(words[wi].rect.left() for _f, r, wi, _p in lower if r == row) for row in {x[1] for x in lower})
        groups = []
        for x in firsts:
            if groups and x - groups[-1][-1] < 1.5 * h:
                groups[-1].append(x)
            else:
                groups.append([x])
        best = max(groups, key=len)
        mcol = sum(best) / len(best)
        used = {i for *_x, parts in found for i, *_y in parts}
        for parts in _names_above(words, rows, min(r for _f, r, *_ in lower), mcol, h, in_area, used):
            pieces.append({"at": parts[0][0], "parts": parts, "tag": "1./2."})
    for field, r, wi, parts in found:
        if field in EU_WRAP:
            parts = parts + _wrap_parts(words, rows, r, parts, marker_rows, in_area)
        pieces.append({"at": wi, "parts": parts, "tag": field + "."})
    for r, wi in seven:
        area = _signature_area(words, rows, r, wi, found, in_area)
        if area is not None:
            pieces.append({"at": wi, "parts": [], "tag": "7.", "label": "privacy.doc_signature", "area": area})
    if not seven and nine:
        # «7.» не прочитано (мелкий номер у росчерка подписи читается плохо): подпись между последним закрытым полем
        # и строкой «9.» (категории), от начала значений до края карточки
        r9, w9 = nine[0]
        above = [(fr, parts) for _f, fr, _w, parts in found if fr < r9]
        if above:
            h = max(4.0, words[w9].rect.height())
            top = max(words[i].rect.bottom() for _fr, parts in above for i, *_ in parts) + 1
            bottom = min(words[w9].rect.top() - 1, top + 5 * h)
            x0 = min(words[parts[0][0]].rect.left() for _fr, parts in above)
            right = max(words[i].rect.right() for _fr, parts in above for i, *_ in parts)
            right = max(right, x0 + 14 * h)
            if bottom - top >= 1.0 * h:
                pieces.append({"at": w9, "parts": [], "tag": "7.", "label": "privacy.doc_signature",
                               "area": QRectF(x0, top, right - x0, bottom - top)})
    return pieces


def _eu_value(words, parts) -> bool:
    """Значение поля удостоверения, а не подпись поля и не фраза: без обычных строчных слов предложения и не одна только
    подпись поля («Surname», «Date of issue», «Personal number»)."""
    texts = [words[i].text[a:b] for i, a, b in parts]
    if not any(ch.isalnum() for t in texts for ch in t) or any(_prose_word(t) for t in texts):
        return False
    subs = [(k, sk) for k, t in enumerate(texts) for piece in re.split(r"[/:|]+", t) for sk in [_skel(piece)] if sk]
    hit = _label_at(subs, 0) if subs else None
    return not (hit and hit[1] == len(subs))


def _dl_unmarked(words, rows, dl_areas) -> list:
    """Водительское удостоверение с узнанным названием, но без прочитанных номеров полей (английское удостоверение
    проверочного набора, шаг 3 плана: номера «1.», «2.», «4a.» мелкие на градиенте, распознавание их не видит, и поля не
    закрывались совсем). Строки под названием в его области: до первой даты строки только из букв (фамилия, имена),
    даты (с местом рождения в той же строке), длинные номера (5, 4d), строки с цифрами и запятой или из трёх и больше
    слов после дат (адрес), строки только из букв после дат (кем выдано). Только при двух датах и строке имени:
    иначе это не удостоверение. Номер поля в строке, если прочитан, остаётся открытым; категории (короткие «AM B1»)
    тоже."""
    out = []
    for area in dl_areas:
        h = max(4.0, area.height() / 30)
        below = area.top() + 6.2 * h   # низ названия: область начинается за 5 высот над ним
        mine = []
        for row in rows:
            ws = [i for i in row if area.contains(words[i].rect.center()) and words[i].rect.top() >= below - 0.3 * h]
            if ws and not _sign_words(words, ws, DL_SIGNS + ID_SIGNS, ID_SIGNS_EXACT)[0]:
                mine.append(ws)
        dated = [k for k, ws in enumerate(mine) if any(_DATE.match(words[i].text.strip(".,;:")) for i in ws)]
        if len(dated) < 2 and sum(sum(1 for i in ws if _DATE.match(words[i].text.strip(".,;:"))) for ws in mine) < 2:
            continue
        first = dated[0]
        names = [ws for ws in mine[:first] if all(re.fullmatch(r"[^\W\d_][^\W\d_'\-]*", words[i].text.strip(",.")) for i in ws)
                 and 1 <= len(ws) <= 4]
        if not names:
            continue
        pieces = []
        for k, ws in enumerate(mine):
            ws = [i for i in ws if _marker(words[i].text) is None or _DATE.match(words[i].text.strip(".,;:"))]
            if not ws:
                continue
            texts = [words[i].text.strip(".,;:") for i in ws]
            letters_only = all(re.fullmatch(r"[^\W\d_][^\W\d_'\-]*", t) for t in texts if t)
            if k < first:
                if ws in names or letters_only:
                    pieces.append({"at": ws[0], "parts": [(i, 0, len(words[i].text)) for i in ws], "tag": "1./2."})
                continue
            if any(_DATE.match(t) for t in texts):
                pieces.append({"at": ws[0], "parts": [(i, 0, len(words[i].text)) for i in ws], "tag": "3./4."})
                continue
            joined = " ".join(texts)
            digits = sum(ch.isdigit() for ch in joined)
            longnum = [i for i, t in zip(ws, texts) if len(t) >= 8 and sum(ch.isdigit() for ch in t) >= 4]
            if longnum:
                pieces.append({"at": longnum[0], "parts": [(i, 0, len(words[i].text)) for i in longnum], "tag": "5."})
            elif digits and ("," in joined or len(ws) >= 3) and sum(ch.isalpha() for ch in joined) >= 4:
                pieces.append({"at": ws[0], "parts": [(i, 0, len(words[i].text)) for i in ws], "tag": "8."})
            elif letters_only and len(ws) <= 4 and sum(len(t) for t in texts) >= 4:
                pieces.append({"at": ws[0], "parts": [(i, 0, len(words[i].text)) for i in ws], "tag": "4c."})
        out += pieces
    return out


def _wrap_parts(words, rows, r, parts, marker_rows, in_area) -> list:
    """Продолжение значения на следующих строках (до двух): строка прямо под значением, начинается под его началом,
    левее нет номера поля."""
    first = words[parts[0][0]].rect
    left, bottom, h = first.left(), max(words[i].rect.bottom() for i, *_ in parts), max(4.0, first.height())
    out = []
    for n in range(r + 1, min(len(rows), r + 3)):
        if n in marker_rows:
            break
        row = [i for i in rows[n] if in_area(i)]
        if not row or min(words[i].rect.top() for i in row) > bottom + 1.0 * h:
            break
        starts = [j for j, i in enumerate(row) if abs(words[i].rect.left() - left) < 3 * h]
        if not starts or any(_marker(words[i].text) for i in row[:starts[0] + 1]):
            break
        run = _gap_run(words, row, starts[0], h, set())
        if not _has_alnum(words, run):
            break
        out += [(i, 0, len(words[i].text)) for i in run]
        bottom = max(words[i].rect.bottom() for i in run)
    return out


def _names_above(words, rows, start, mcol, h, in_area, used) -> list:
    """Фамилия и имя без номеров полей: до четырёх строк выше строки start (кириллица и латиница), которые начинаются
    в колонке номеров полей mcol или сразу за ней (колонка значений) и где есть буквы; короткое первое слово в колонке
    номеров (нечитаемый номер поля) остаётся открытым; выше надписи документа не ищется. [[(слово, от, до)]]."""
    out = []
    for n in range(start - 1, -1, -1):
        row = [i for i in rows[n] if in_area(i) and i not in used]
        if not row:
            continue
        if _sign_words(words, row, DL_SIGNS + ID_SIGNS, ID_SIGNS_EXACT)[0]:
            break
        if any(_marker(words[i].text) for i in row):
            continue
        starts = [j for j, i in enumerate(row) if mcol - 1.5 * h <= words[i].rect.left() <= mcol + 5 * h]
        if not starts:
            continue
        run = _gap_run(words, row, starts[0], h, set())
        if len(run) > 1 and sum(ch.isalnum() for ch in words[run[0]].text) <= 2:
            run = run[1:]
        if sum(ch.isalpha() for i in run for ch in words[i].text) < 2:
            continue
        out.append([(i, 0, len(words[i].text)) for i in run])
        if len(out) >= 4:
            break
    return out


def _signature_area(words, rows, r, wi, found, in_area):
    """Подпись (поле 7): картинку по словам не найти, закрывается место справа от «7.» до края карточки (правый край
    значений полей) по высоте около трёх строк, не заходя на строки других полей (9: категории остаются открытыми)."""
    mark = words[wi].rect
    h = max(4.0, mark.height())
    right = max([words[i].rect.right() for _f, _r, _w, parts in found for i, *_ in parts] + [mark.right() + 14 * h])
    x0 = mark.right() + 0.3 * h
    for i in rows[r]:   # следующий номер поля на той же строке
        if in_area(i) and words[i].rect.left() > mark.right() and _marker(words[i].text):
            right = min(right, words[i].rect.left() - 0.3 * h)
            break
    top, bottom = mark.top() - 1.0 * h, mark.bottom() + 1.0 * h
    for _f, fr, _w, parts in found:
        if fr == r:
            continue
        rb = max(words[i].rect.bottom() for i, *_ in parts)
        rt = min(words[i].rect.top() for i, *_ in parts)
        if fr < r:
            top = max(top, rb + 1)
        else:
            bottom = min(bottom, rt - 1)
    for n in range(r + 1, len(rows)):   # строка ниже с номером поля (9 и др.), даже не закрываемого
        if any(in_area(i) and _marker(words[i].text) for i in rows[n][:2]):
            bottom = min(bottom, min(words[i].rect.top() for i in rows[n]) - 1)
            break
    if right - x0 < 2 * h or bottom - top < 0.6 * h:
        return None
    return QRectF(x0, top, right - x0, bottom - top)


def _label_index():
    out = []
    for kind, labels in DOC_LABELS:
        for label in labels:
            parts = [_skel(p) for p in re.split(r"[\s/']+", label) if _skel(p)]
            out.append((kind, parts))
    out.sort(key=lambda kp: -len(kp[1]))   # длинные подписи раньше («Date of birth» раньше «No»)
    return out


_LABELS = _label_index()


@functools.lru_cache(maxsize=65536)
def _tok_eq(a: str, b: str) -> bool:
    """Слово a — это подпись b с не больше чем допустимым числом ошибок распознавания (короткие: только точно)."""
    if a == b:
        return True
    k = _allowed_errors(len(b))
    if k == 0 or abs(len(a) - len(b)) > k:
        return False
    prev = list(range(len(b) + 1))
    for i, ch in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (b[j - 1] != ch))
        prev = cur
    return prev[-1] <= k


def _label_at(subs, j):
    """Подпись поля с подслова j: (вид, сколько подслов) или None."""
    for kind, parts in _LABELS:
        if j + len(parts) <= len(subs) and all(_tok_eq(subs[j + n][1], p) for n, p in enumerate(parts)):
            return kind, len(parts)
    return None


def _subwords(words, row) -> list:
    """Слова строки, разрезанные по «/» и «:» («Surname/Nom»): [(номер слова, скелет)]."""
    out = []
    for i in row:
        for piece in re.split(r"[/:|]+", words[i].text):
            sk = _skel(piece)
            if sk:
                out.append((i, sk))
    return out


# 1.36.4 (разбор кода 30.11.2026, С1, С3): документ узнаётся по устройству, а не по одному слову «паспорт»: значения полей
# и даты в предложении обычного текста («Срок 30.11.2026 и …», «Номер на поръчка …», «1. Fill the form») подтверждением
# документа не считаются. Обычное слово предложения: строчное, от 3 букв, не сокращение с точкой («ул.», «гр.») и не
# частица имени («van», «von», «del»).
_NAME_PARTICLES = {"van", "von", "der", "den", "del", "della", "dos", "das", "ter", "ten", "bin", "ibn", "zu", "y"}
PROSE_ROW = 12   # слов в строке области документа больше этого: строка обычного текста, а не строка карты
TITLE_PROSE = 2  # обычных строчных слов в строке названия (кроме самого названия) от этого числа: заголовок статьи


def _prose_word(text: str) -> bool:
    t = text.strip(" ,;:!?()[]«»\"'„“”")
    if t.endswith("."):
        return False   # сокращение («ул.», «гр.», «бул.») или конец значения
    t = t.rstrip(".")
    return len(t) >= 3 and t.isalpha() and t[0].islower() and t not in _NAME_PARTICLES


def _right_of(words, row, i, h, gap: float = 1.5):
    """Слово строки row сразу справа от слова i (просвет не больше gap высот строки) или None."""
    r = words[i].rect
    best = None
    for j in row:
        if j == i:
            continue
        left = words[j].rect.left()
        if left >= r.right() - 0.3 * h and left - r.right() <= gap * h and abs(words[j].rect.center().y() - r.center().y()) < 0.6 * h:
            if best is None or left < words[best].rect.left():
                best = j
    return best


def _left_of(words, row, i, h, gap: float = 1.5):
    """Слово строки row сразу слева от слова i (просвет не больше gap высот строки) или None."""
    r = words[i].rect
    best = None
    for j in row:
        if j == i:
            continue
        right = words[j].rect.right()
        if right <= r.left() + 0.3 * h and r.left() - right <= gap * h and abs(words[j].rect.center().y() - r.center().y()) < 0.6 * h:
            if best is None or right > words[best].rect.right():
                best = j
    return best


def _after_label(words, row, i, h) -> bool:
    """Перед словом i вплотную стоит подпись поля документа из одного-трёх слов («Дата рождения 01.01.1990»)."""
    left, chain = i, []
    for _n in range(3):
        left = _left_of(words, row, left, h)
        if left is None:
            break
        chain.insert(0, left)
    subs = _subwords(words, chain)
    for j in range(len(subs)):
        hit = _label_at(subs, j)
        if hit and j + hit[1] == len(subs):
            return True
    return False


def _loose_date(words, row, i, h) -> bool:
    """Дата стоит как поле документа, а не в строке текста: справа не слово предложения, слева подпись поля, не слово
    предложения или просвет; длинная строка (больше PROSE_ROW слов, текст или код) только с просветом рядом с датой."""
    right, left = _right_of(words, row, i, h), _left_of(words, row, i, h)
    if right is not None and _prose_word(words[right].text):
        return False
    if left is not None and _prose_word(words[left].text) and not _after_label(words, row, i, h):
        return False
    return len(row) <= PROSE_ROW or left is None or right is None


def _value_like(words, piece) -> bool:
    """Значение поля с подписью похоже на значение документа, а не на текст: имя из слов с заглавной, дата с даты,
    номер с цифр; без обычных строчных слов предложения («Номер на поръчка 2026…», «Регистрирайте се: …»,
    «Date of birth 01.01.1990 example»)."""
    kind = piece.get("kind", "")
    texts = [words[i].text[a:b] for i, a, b in piece["parts"]]
    plain = [t.strip(" .,;:!?()[]«»\"'/") for t in texts]
    plain = [t for t in plain if t]
    if not plain:
        return False
    if any(_prose_word(t) for t in texts):
        return False
    if kind == "name":
        return all(t[0].isupper() or t.lower() in _NAME_PARTICLES for t in plain if t[0].isalpha()) \
            and not any(ch.isdigit() for t in plain for ch in t)
    if kind == "date":
        first = plain[0]
        return bool(_DATE.match(first) or _DAY_MONTH.match(first) or _YEAR.match(first))
    if kind == "number":
        return sum(ch.isdigit() for ch in plain[0]) >= 2
    return True


def _structural_label(words, rows, piece, in_area) -> bool:
    """Подпись поля стоит как на документе: строка короткая (карта, разворот паспорта) или перед подписью просвет."""
    ids = piece.get("label_ids") or []
    if not ids:
        return True
    r = piece.get("row")
    row = [i for i in rows[r] if in_area(i)] if r is not None else []
    if len(row) <= PROSE_ROW:
        return True
    first = min(ids, key=lambda i: words[i].rect.left())
    return _left_of(words, row, first, max(4.0, words[first].rect.height())) is None


def _value_ok(words, run, kind) -> bool:
    text = "".join(words[i].text for i in run)
    letters, digits = sum(ch.isalpha() for ch in text), sum(ch.isdigit() for ch in text)
    if kind == "name":
        return letters >= 2 and digits == 0
    if kind in ("number", "date"):
        return digits >= 2
    return letters + digits >= 2


def _labelled_fields(words, rows, in_area) -> list:
    """Поля паспорта и ID-карты по подписям: значение справа от подписи на той же строке или под ней (подписи бывают
    на двух языках одна под другой: тогда строкой ниже)."""
    pieces = []
    label_words = set()
    labelled = []
    for r, row in enumerate(rows):
        row = [i for i in row if in_area(i)]
        subs = _subwords(words, row)
        j = 0
        while j < len(subs):
            hit = _label_at(subs, j)
            if hit is None:
                j += 1
                continue
            kind, n = hit
            ids = [subs[j + q][0] for q in range(n)]
            while j + n < len(subs):   # «Фамилия / Surname»: подписи подряд считаются одной
                more = _label_at(subs, j + n)
                if more is None:
                    break
                ids += [subs[j + n + q][0] for q in range(more[1])]
                n += more[1]
            labelled.append((r, kind, list(dict.fromkeys(ids))))
            label_words.update(ids)
            j += n
    for r, kind, ids in labelled:
        row = [i for i in rows[r] if in_area(i)]
        h = max(4.0, max(words[i].rect.height() for i in ids))
        last = max(row.index(i) for i in ids)
        stop = {p for p, i in enumerate(row) if i in label_words and p > last}
        run = [i for i in _gap_run(words, row, last + 1, h, stop) if i not in label_words]
        lab_top = min(words[i].rect.top() for i in ids)
        if any(words[i].rect.top() >= lab_top + 0.5 * h for i in run):
            run = []   # справа от подписи слова ниже неё: это значение под подписью в той же строке, ищется целиком ниже
        if kind == "name" and stop:
            # строка подписей имени на двух языках («ФАМИЛНО/И ИМЕ/НА Собствени имена / SURNAMES Forenames», третий
            # снимок вида на жительство владельца 27.11.2026): между подписями тоже подписи, имя и фамилия ниже
            run = []
        if not (run and _value_ok(words, run, kind)):
            run = _below_value(words, rows, r, ids, label_words, in_area, kind)
        if run:
            tag = " ".join(words[i].text.strip(" :/") for i in ids)[:18]
            pieces.append({"at": run[0], "parts": [(i, 0, len(words[i].text)) for i in run], "tag": tag, "kind": kind,
                           "field": _label_field(kind, words, ids), "label_ids": list(ids), "row": r})
    return pieces


def _below_value(words, rows, r, ids, label_words, in_area, kind) -> list:
    lab = _bbox(words, ids)
    h = max(4.0, lab.height())
    bottom = lab.bottom()
    # значение под подписью попало в ту же строку вперемешку с ней (второй снимок вида на жительство владельца
    # 27.11.2026: подпись «ВАЛИДНОСТ / CARD EXPIRY» и дата под ней перекрываются по высоте): слова этой строки ниже
    # подписи хотя бы на полвысоты, под ней по горизонтали, стоящие вплотную друг к другу
    low = sorted((i for i in rows[r] if in_area(i) and i not in label_words
                  and words[i].rect.top() >= lab.top() + 0.5 * h
                  and lab.left() - 4 * h <= words[i].rect.center().x() <= lab.right() + h),
                 key=lambda i: words[i].rect.left())
    run = low[:1]
    for i in low[1:]:
        if words[i].rect.left() - words[run[-1]].rect.right() > 1.2 * h:
            break
        run.append(i)
    if run and _value_ok(words, run, kind):
        return run
    for n in range(r + 1, min(len(rows), r + 4)):
        row = [i for i in rows[n] if in_area(i)]
        if not row:
            continue
        if min(words[i].rect.top() for i in row) > bottom + 2.2 * h:
            return []
        starts = [p for p, i in enumerate(row) if lab.left() - 1.5 * h <= words[i].rect.left() <= lab.left() + 4 * h]
        if not starts:
            # значение под подписью, но начинается левее неё (вид на жительство ЕС, фото владельца 27.11.2026: подпись
            # «ДАТА НА РАЖДАНЕ / DATE OF BIRTH», кириллица не прочитана, дата под ней сдвинута влево): первое слово,
            # перекрывающее подпись по горизонтали, и вплотную стоящие перед ним, не дальше 4 высот левее подписи
            starts = [p for p, i in enumerate(row) if words[i].rect.right() > lab.left() - 1.5 * h
                      and words[i].rect.left() < lab.right() and words[i].rect.left() >= lab.left() - 4 * h]
            if not starts:
                continue
        p = starts[0]
        while p > 0 and words[row[p - 1]].rect.left() >= lab.left() - 4 * h \
                and words[row[p]].rect.left() - words[row[p - 1]].rect.right() <= 1.2 * h \
                and row[p - 1] not in label_words:
            p -= 1   # «01 02 1990» под подписью, начало левее неё: день не остаётся открытым
        if row[p] in label_words:   # подпись на втором языке под первой: значение ещё ниже
            bottom = max(words[i].rect.bottom() for i in row if i in label_words)
            continue
        stop = {q for q, i in enumerate(row) if i in label_words}
        run = _gap_run(words, row, p, h, stop)
        return run if run and _value_ok(words, run, kind) else []
    return []


def document_hint(words):
    """Подсказка для других проходов распознавания: документ, узнанный по этим словам ({"areas": [(вид, область)],
    "passport_top": верх названия паспорта или None}), или None. Паспорт РФ 28.11.2026: слово «Паспорт / Passport»
    прочитал только модуль, а кириллицу значений только Tesseract; без подсказки проход Tesseract не знал о документе
    и значения не искал."""
    words = list(words or [])
    if not document_pieces(words):
        return None
    rows = _doc_rows(words, _doc_words(words))
    top = None
    for row in rows:
        hit, _phrase = _sign_words(words, row, PASSPORT_SIGNS, PASSPORT_EXACT)
        if hit:
            top = min(words[i].rect.top() for i in hit)
            break
    return {"areas": document_areas(words), "passport_top": top}


def merge_hints(a, b):
    if not a or not b:
        return a or b
    tops = [t for t in (a.get("passport_top"), b.get("passport_top")) if t is not None]
    return {"areas": a["areas"] + b["areas"], "passport_top": min(tops) if tops else None}


# слова деловой бумаги: реквизиты фирмы и банка, стороны договора. На удостоверении личности их нет
PAPER_MARKS = frozenset("""ИНН ОГРН ОГРНИП КПП БИК ОКПО Р/С Р\\С К/С Р/СЧ РЕКВИЗИТЫ ДОГОВОР ДОГОВОРА ДОГОВОРУ ЗАКАЗЧИК ИСПОЛНИТЕЛЬ
ПОКУПАТЕЛЬ ПРОДАВЕЦ АРЕНДАТОР АРЕНДОДАТЕЛЬ ПОДРЯДЧИК ЕИК БУЛСТАТ ВЪЗЛОЖИТЕЛ ИЗПЪЛНИТЕЛ НАЕМАТЕЛ НАЕМОДАТЕЛ КУПУВАЧ ПРОДАВАЧ
IBAN BIC SWIFT CONTRACT AGREEMENT INVOICE VERTRAG RECHNUNG AUFTRAGGEBER AUFTRAGNEHMER CONTRAT FACTURE CONTRATO FACTURA
UMOWA FAKTURA NIP REGON ДОГОВІР ЗАМОВНИК ВИКОНАВЕЦЬ ЄДРПОУ""".split())


# те же слова в падежах («Договора», «Заказчику», «Исполнителем»): по началу слова, одно начало считается один раз
PAPER_STEMS = ("ДОГОВОР", "ЗАКАЗЧИК", "ИСПОЛНИТЕЛ", "ПОКУПАТЕЛ", "ПРОДАВЦ", "АРЕНДАТОР", "АРЕНДОДАТЕЛ", "ПОДРЯДЧИК",
               "ВЪЗЛОЖИТЕЛ", "ИЗПЪЛНИТЕЛ", "НАЕМАТЕЛ", "НАЕМОДАТЕЛ", "ЗАМОВНИК", "ВИКОНАВЦ")


_STEM_HEADS = frozenset(st[:3] for st in PAPER_STEMS)


def paper_page(words) -> bool:
    """Слова деловой бумаги (договор, реквизиты сторон, счёт): не меньше трёх разных слов из PAPER_MARKS; слова сторон
    договора считаются и в падежах (страница договора без реквизитов: «Договора», «Заказчика», «Исполнитель»)."""
    seen = set()
    for w in words:
        t = w.text.strip(" .,:;()«»\"„“").upper()
        if t in PAPER_MARKS:
            seen.add(next((st for st in PAPER_STEMS if t.startswith(st)), t))
        elif len(t) >= 7 and t[:3] in _STEM_HEADS:
            st = next((st for st in PAPER_STEMS if t.startswith(st) and len(t) <= len(st) + 4), None)
            if st:
                seen.add(st)
        if len(seen) >= 3:
            return True
    return False


def document_pieces(words, hint=None) -> list:
    """Что закрыть на документе: [{"at": номер слова (порядок в списке), "parts": [(слово, от, до)] знаков значения,
    "tag": номер поля или подпись, "label": ключ каталога вместо значения, "area": прямоугольник без слов}]. Пусто без
    признака документа и без его устройства: нижних строк «<<<», полей с номерами или двух полей с подписями."""
    words = list(words or [])
    areas = document_areas(words) + (list(hint["areas"]) if hint else [])
    if not areas:
        return []
    idx = _doc_words(words)
    rows = _doc_rows(words, idx)

    def in_area(i):
        c = words[i].rect.center()
        return any(a.contains(c) for _k, a in areas)
    pieces = []
    for row in _mrz_rows(words, rows):
        pieces.append({"at": row[0], "parts": [(i, 0, len(words[i].text)) for i in row], "label": "privacy.doc_mrz"})
    eu = _eu_fields(words, rows, in_area, any(k == "dl" for k, _a in areas))
    if not eu:   # 1.36.4 (шаг 3): название водительского прочитано, номера полей нет (мелкие на градиенте)
        eu = _dl_unmarked(words, rows, [a for k, a in areas if k == "dl"])
    labelled = _labelled_fields(words, rows, in_area)
    passport = _passport_values(words, rows, in_area, bool(pieces) or hint is not None,
                                hint.get("passport_top") if hint else None)
    card_dates = _card_dates(words, rows, in_area) if any(k == "id" for k, _a in areas) else []
    # 1.36.4 (разбор кода С1): подтверждают документ только поля, стоящие как на документе, со значениями, похожими на
    # значения (не слова предложения рядом с подписью); закрываются потом все найденные поля, как раньше
    good = [p for p in labelled if _value_like(words, p) and _structural_label(words, rows, p, in_area)]
    # название ID-карты, одно поле с подписью и две даты на самой карте: тоже документ (подпись второй даты не прочитана)
    if not (pieces or eu or len(good) >= 2 or passport or hint or (good and len(card_dates) >= 2)):
        return []   # одно слово «паспорт» на странице о паспортах: документа на снимке нет, номера заказов открыты
    for p in labelled:
        p.pop("label_ids", None)
        p.pop("row", None)
    pieces += eu + labelled
    if (labelled or card_dates) and any(k == "id" for k, _a in areas):   # документ уже подтверждён (проверка выше)
        # строки значений карты: поля с подписями и даты без подписи (иначе блок имён отсчитывался бы от нижней даты
        # и захватывал строку «пол, гражданство»)
        values = labelled + [{"at": run[0], "kind": "date"} for run in card_dates]
        pieces += _names_column(words, rows, in_area, values, {i for p in pieces for i, *_ in p["parts"]})
        sig = _signature_above_title(words, rows, in_area, values)
        if sig is not None:
            pieces.append(sig)
    used = {i for p in pieces for i, *_ in p["parts"]}
    for run in card_dates:   # даты на карте без прочитанной подписи (владелец 30.11.2026: дата рождения осталась открытой)
        if not any(i in used for i in run):
            pieces.append({"at": run[0], "parts": [(i, 0, len(words[i].text)) for i in run], "tag": "DATE"})
            used.update(run)
    id_card = any(k == "id" for k, _a in areas)
    for i in idx:   # длинные номера на документе (личный номер, номер документа)
        t = words[i].text.strip(".,:;()[]")
        # шесть цифр отдельным словом на ID-карте: номер доступа к чипу (CAN, правый нижний угол ID-карт и видов на
        # жительство ЕС; фото владельца 27.11.2026: остался открытым)
        can = id_card and len(t) == 6 and t.isdigit()
        if i not in used and in_area(i) and (_DOC_NUMBER.match(t) or can) and not _DATE.match(t) \
                and not _after_service(words, i):
            a = words[i].text.index(t)
            pieces.append({"at": i, "parts": [(i, a, a + len(t))], "tag": "№", "field": "can" if can else ""})
            used.add(i)
    for run in _spaced_numbers(words, rows, in_area, used):
        pieces.append({"at": run[0], "parts": [(i, 0, len(words[i].text)) for i in run], "tag": "№"})
    return pieces + passport


def _after_service(words, i) -> bool:
    """Перед числом служебное слово («письмо № 44300012», «договор № 3004567», «Order No.»): номер договора, заказа
    или отправления, а не документа (договоры, слова владельца 30.11.2026: номера договора не закрывать)."""
    from .privacy_rules import PAPER_SERVICE, norm
    k, hops = i - 1, 0
    while k >= 0 and words[k].line == words[i].line and hops < 3:
        if norm(words[k].text) in PAPER_SERVICE:
            return True
        k -= 1
        hops += 1
    return False


NAME_ROWS_UP = 6   # строк над первой строкой значений, где на ID-карте стоят фамилия и имя


def _names_column(words, rows, in_area, labelled, used) -> list:
    """Фамилия и имя на ID-карте без прочитанной подписи (вид на жительство ЕС, фото владельца 27.11.2026: подпись
    «ФАМИЛНО/И ИМЕ/НА / SURNAMES Forenames» мельче остального текста и не распознаётся): строки только из букв столбцом
    над первой строкой значений полей (пол, гражданство, дата рождения), с того же левого края. Только на документе,
    уже узнанном. У карты с названием внизу столбец и первая строка значений берутся по её названию и её полям (общий
    снимок 28.11.2026: рядом паспорт, его поля не задают блок имён карты)."""
    row_of = {i: r for r, row in enumerate(rows) for i in row}
    # строки значений: дата, номер, место; найденные по подписи имена (часть блока) их не задают
    vals = [p["at"] for p in labelled if p["at"] in row_of and p.get("kind") != "name"]
    if not vals:
        return []
    anchors = []
    for k, row in enumerate(rows):
        hit, _phrase = _sign_words(words, [i for i in row if in_area(i)], ID_SIGNS)
        if not hit:
            continue
        t = _bbox(words, list(hit))
        th = max(4.0, t.height())
        mine = [i for i in vals if words[i].rect.top() < t.top() and words[i].rect.top() > t.top() - 25 * th
                and t.left() - 3 * th <= words[i].rect.center().x() <= t.left() + 30 * th]
        if mine:
            first = min(mine, key=lambda i: (row_of[i], words[i].rect.top()))
            anchors.append((row_of[first], t.left(), QRectF(t.left() - 3 * th, 0, 33 * th, 1e9), words[first].rect.top()))
    if not anchors:
        v = min(row_of[i] for i in vals)
        first = [i for i in rows[v] if in_area(i)]
        if not first:
            return []
        anchors.append((v, min(words[i].rect.left() for i in first), None, min(words[i].rect.top() for i in first)))
    out = []
    for v, left, col, vtop in anchors:
        piece = _names_block(words, rows, in_area, used, row_of, v, left, col, vtop)
        if piece:
            out.append(piece)
    return out


def _names_block(words, rows, in_area, used, row_of, v, left, col, top):
    def inside(i):
        return in_area(i) and (col is None or col.contains(words[i].rect.center()))
    first = [i for i in rows[v] if inside(i)]
    if not first:
        return None
    h = max(4.0, _median([words[i].rect.height() for i in first]))
    out = []
    r_top = v
    stop = False
    for r in range(v, max(-1, v - 1 - NAME_ROWS_UP), -1):
        row = [i for i in rows[r] if inside(i)]
        if r == v:
            # в строке первого значения только слова выше него: последняя строка имени, распознанная одной строкой с
            # датой (общий снимок 28.11.2026: мелкая повёрнутая карта); «пол» и «гражданство» на уровне даты не имя
            row = [i for i in row if words[i].rect.center().y() < top and i not in used]
        if any(i in used for i in row) or (row and min(words[i].rect.top() for i in row) < top - 8 * h):
            break   # номер документа или название выше: блок имён кончился
        for p, i in enumerate(row):
            if abs(words[i].rect.left() - left) > 2 * h:
                continue
            run = [i]
            for j in row[p + 1:]:
                if words[j].rect.left() - words[run[-1]].rect.right() > 1.2 * h:
                    break
                run.append(j)
            text = "".join(words[j].text for j in run)
            subs = _subwords(words, run)
            if any(_label_at(subs, q) for q in range(len(subs))):
                stop = True   # строка подписей («Фамилия / Surname»): выше неё имён нет
                break
            if sum(ch.isalpha() for ch in text) >= 2 and not any(ch.isdigit() for ch in text):
                out.append(run)
                r_top = r
            break
        if stop:
            break
    if not out:
        return None
    # одна область на весь блок с запасом в строку сверху и снизу: на фото владельца распознавание пропустило одну из
    # четырёх строк имени (фамилия и имя кириллицей и латиницей), её закрывает запас
    out.reverse()
    every = [j for run in out for j in run]
    box = _bbox(words, every)
    tops = sorted(words[run[0]].rect.top() for run in out)
    pitch = _median([b - a for a, b in zip(tops, tops[1:])], 1.2 * h) if len(tops) > 1 else 1.2 * h
    pitch = min(max(pitch, 0.6 * h), 1.6 * h)
    bottom = min(box.bottom() + pitch, top - 0.1 * h)
    upper = box.top() - pitch
    above = [i for i in rows[r_top - 1] if inside(i)] if r_top > 0 else []
    if above:   # запас сверху не заходит на строку над именем (подпись «Фамилия / Surname» остаётся открытой)
        upper = max(upper, max(words[i].rect.bottom() for i in above) + 0.05 * h)
    # и никакое другое слово выше блока: строка подписи «SURNAMES Forenames» бывает наклонена или разбита на две
    # строки, тогда «строка над именем» не она, и запас закрывал низ двух букв подписи (вид на жительство, шаг 3 плана)
    x0, x1 = box.left() - 0.3 * h, box.right() + 2.0 * h
    member = set(every)
    for j, w in enumerate(words):
        r = getattr(w, "rect", None)
        if j in member or r is None or not w.text.strip() or r.center().y() >= box.top() \
                or r.right() <= x0 or r.left() >= x1 or r.bottom() <= upper:
            continue
        upper = max(upper, r.bottom() + 0.05 * h)
    upper = min(upper, box.top())
    right = box.right() + 2.0 * h
    for j, w in enumerate(words):   # справа от блока слово не из блока (подпись поля рядом): запас до него
        r = getattr(w, "rect", None)
        if j in member or r is None or not w.text.strip() or r.left() < box.right() - 0.1 * h \
                or r.bottom() <= upper or r.top() >= max(bottom, box.bottom()):
            continue
        right = min(right, max(box.right(), r.left() - 0.05 * h))
    area = QRectF(box.left() - 0.3 * h, upper, right - box.left() + 0.3 * h, max(bottom, box.bottom()) - upper)
    return {"at": every[0], "parts": [(j, 0, len(words[j].text)) for j in every], "tag": "name", "area": area}


PASSPORT_SIGNS = ("PASSPORT", "ПАСПОРТ", "PASSEPORT", "REISEPASS", "PASAPORTE", "PASSAPORTO", "PASZPORT", "PASAPORT",
                  "PASSAPORTE", "PASPOORT", "护照")
# короткое: только отдельным словом заглавными (разбор кода, находка В5 и privacy.md п. 3: подстрокой «PASS» были
# COMPASS, PASSWORD, PASSENGER, BYPASS)
PASSPORT_EXACT = ("PASS",)
HOLDER_SIGNS = ("HOLDER'S SIGNATURE", "ПОДПИСЬ ВЛАДЕЛЬЦА", "SIGNATURE DU TITULAIRE", "UNTERSCHRIFT DES INHABERS",
                "FIRMA DEL TITULAR", "FIRMA DEL TITOLARE", "PODPIS POSIADACZA", "ПІДПИС ВЛАСНИКА", "ПОДПИС НА ПРИТЕЖАТЕЛЯ")


def _passport_values(words, rows, in_area, mrz: bool, top=None) -> list:
    """Значения на странице паспорта по её устройству, без подписей полей (паспорт РФ, владелец 28.11.2026: подписи
    полей мелкие на двух языках и почти не распознаются, открытыми оставались фамилия, место рождения, даты, орган,
    подписи): ниже названия «Паспорт / Passport» закрываются слова заглавными буквами (от 4 букв: фамилия, имя, место
    рождения, орган), даты, номера от 5 цифр (с серией перед ними) и место подписи владельца у подписи поля. Подписи
    полей строчными остаются открытыми. Только если паспорт подтверждён: нижние строки «<<<» или две даты."""
    sign_row, sign = None, set()
    for k, row in enumerate(rows):
        hit, _phrase = _sign_words(words, [i for i in row if in_area(i)], PASSPORT_SIGNS, PASSPORT_EXACT)
        if hit:
            sign_row, sign = k, set(hit)
            break
    if sign_row is None and top is not None:   # название прочитал другой проход: строки ниже его верха
        sign_row = next((k for k, row in enumerate(rows)
                         if min(words[i].rect.top() for i in row) >= top - 0.5 * words[row[0]].rect.height()), None)
    if sign_row is None:
        return []
    mrz_words = {i for row in _mrz_rows(words, rows) for i in row}
    mrz_top = min((words[i].rect.top() for i in mrz_words), default=float("inf"))
    # только страница паспорта: от левого края названия до ширины разворота (общий снимок 28.11.2026: рядом лежал вид
    # на жительство, и правило паспорта закрывало на нём подписи полей)
    if sign:
        sb = _bbox(words, list(sign))
        sh = max(4.0, sb.height())
        page = QRectF(sb.left() - 4 * sh, sb.top() - 2 * sh, 70 * sh, 45 * sh)
    else:
        page = None

    def on_page(i):
        return page is None or page.contains(words[i].rect.center())
    out, dates = [], 0
    for k in range(sign_row, len(rows)):
        row = [i for i in rows[k] if in_area(i) and i not in sign and i not in mrz_words
               and words[i].rect.top() < mrz_top and on_page(i)]
        n = 0
        while n < len(row):
            i = row[n]
            t = words[i].text.strip(".,:;/()")
            letters = [ch for ch in t if ch.isalpha()]
            digits = sum(ch.isdigit() for ch in t)
            h = max(4.0, words[i].rect.height())
            if _DATE.match(t):
                if _loose_date(words, rows[k], i, h):
                    dates += 1   # дата в предложении («Срок 30.11.2026 и …») документ не подтверждает (разбор кода С1)
                out.append({"at": i, "parts": [(i, 0, len(words[i].text))], "tag": "PASSPORT", "field": "date"})
            elif digits >= 5 and digits >= 0.6 * len(t):
                run = [i]
                if n > 0 and row[n - 1] not in {j for p in out for j, *_ in p["parts"]}:
                    prev = words[row[n - 1]]
                    if prev.text.strip(".,:;").isdigit() and len(prev.text.strip(".,:;")) <= 4 \
                            and words[i].rect.left() - prev.rect.right() <= 1.5 * h:
                        run.insert(0, row[n - 1])   # серия перед номером (вымышленно: «12 3456789»)
                out.append({"at": run[0], "parts": [(j, 0, len(words[j].text)) for j in run], "tag": "№"})
            elif len(letters) >= 4 and not digits and sum(ch.isupper() for ch in letters) >= 0.8 * len(letters) \
                    and _label_at(_subwords(words, [i]), 0) is None:
                run = [i]   # слова заглавными подряд: одно значение (вымышленно: «ГОРОД ОБРАЗЕЦ»)
                while n + 1 < len(row):
                    nxt = words[row[n + 1]]
                    nt = nxt.text.strip(".,:;/()")
                    nl = [ch for ch in nt if ch.isalpha()]
                    gap = nxt.rect.left() - words[run[-1]].rect.right()
                    if gap > 1.5 * h or any(ch.isdigit() for ch in nt) or \
                            (nl and sum(ch.isupper() for ch in nl) < 0.8 * len(nl)):
                        break
                    run.append(row[n + 1])
                    n += 1
                out.append({"at": run[0], "parts": [(j, 0, len(words[j].text)) for j in run], "tag": "PASSPORT"})
            n += 1
    holders = []
    for k, row in enumerate(rows):
        hit, _phrase = _sign_words(words, [i for i in row if in_area(i)], HOLDER_SIGNS)
        if hit:
            holders.append((k, hit))
    labels = 0
    for k in range(sign_row, len(rows)):
        subs = _subwords(words, [i for i in rows[k] if in_area(i)])
        labels += sum(1 for j in range(len(subs)) if _label_at(subs, j))
    # подтверждение: нижние строки «<<<» или две даты вместе с подписью поля паспорта (страница сайта о паспортах со
    # словом «ПАСПОРТ» и датами документом не считается)
    if not (mrz or mrz_words or (dates >= 2 and (labels or holders))):
        return []
    for k, hit in holders:   # место подписи владельца: под подписью поля и справа от неё
        lab = _bbox(words, list(hit))
        h = max(4.0, lab.height())
        bottom = lab.bottom() + 4 * h
        for j in range(k + 1, len(rows)):
            real = [i for i in rows[j] if sum(ch.isalnum() for ch in words[i].text) >= 4
                    and words[i].rect.right() > lab.left() and words[i].rect.left() < lab.right() + 2 * h]
            if real:
                bottom = min(bottom, min(words[i].rect.top() for i in real) - 0.1 * h)
                break
        width = max(lab.width(), 10 * h)
        if bottom - lab.bottom() >= 1.0 * h:
            out.append({"at": hit[0], "parts": [], "tag": "", "label": "privacy.doc_signature",
                        "area": QRectF(lab.left() - 0.5 * h, lab.bottom() + 0.1 * h, width + h, bottom - lab.bottom())})
        right_end = lab.right() + 9 * h
        for i in rows[k]:
            if words[i].rect.left() > lab.right() and i not in hit:
                right_end = min(right_end, words[i].rect.left() - 0.3 * h)
        if right_end - lab.right() >= 3 * h:
            out.append({"at": hit[0], "parts": [], "tag": "", "label": "privacy.doc_signature",
                        "area": QRectF(lab.right() + 0.3 * h, lab.top() - 1.5 * h, right_end - lab.right() - 0.3 * h,
                                       lab.height() + 2.5 * h)})
    return out


SIGN_COLUMN = 8    # высот строки от левого края названия: столбец текста, где ищется строка над подписью
SIGN_WIDTH = 12    # ширина места подписи в высотах строки
SIGN_MAX = 5       # место подписи не выше этого числа высот над названием


def _signature_above_title(words, rows, in_area, labelled):
    """Место подписи на ID-карте с названием внизу (вид на жительство ЕС: подпись над «RESIDENCE PERMIT», под
    текстом; владелец 28.11.2026: «ещё бы сделать, чтобы подпись закрывалась»). Подпись не текст: закрывается
    прямоугольник от строки текста над ней до названия, в столбце текста, правее не заходит на номера. None: названия
    внизу нет или места под подпись нет."""
    row_of = {i: r for r, row in enumerate(rows) for i in row}
    vals = [row_of[p["at"]] for p in labelled if p["at"] in row_of]
    if not vals:
        return None
    last = max(vals)
    for k in range(len(rows) - 1, last, -1):
        hit, _phrase = _sign_words(words, [i for i in rows[k] if in_area(i)], ID_SIGNS)
        if hit:
            break
    else:
        return None
    t = _bbox(words, list(hit))
    h = max(4.0, t.height())
    bottom = t.top() - 0.15 * h
    top = t.top() - SIGN_MAX * h
    for j in range(k - 1, last - 1, -1):
        real = [i for i in rows[j] if in_area(i) and words[i].rect.left() < t.left() + SIGN_COLUMN * h
                and sum(ch.isalnum() for ch in words[i].text) >= 3 and words[i].rect.bottom() < bottom - 0.5 * h]
        if real:
            top = max(top, max(words[i].rect.bottom() for i in real) + 0.2 * h)
            break
    if bottom - top < 1.2 * h:
        return None
    left, right = t.left() - 0.5 * h, t.left() + SIGN_WIDTH * h
    for i in row_of:   # номер правее (номер доступа к чипу в углу): место подписи до него
        r = words[i].rect
        if in_area(i) and r.left() > t.left() + 4 * h and r.bottom() > top and r.top() < bottom \
                and sum(ch.isdigit() for ch in words[i].text) >= 4:
            right = min(right, r.left() - 0.3 * h)
    if right - left < 4 * h:
        return None
    return {"at": hit[0], "parts": [], "tag": "", "label": "privacy.doc_signature",
            "area": QRectF(left, top, right - left, bottom - top)}


_YEAR = re.compile(r"^(?:19|20)\d\d$")
_DAY_MONTH = re.compile(r"^\d{1,2}$")


def _card_boxes(words, rows, in_area) -> list:
    """Прямоугольники ID-карт на снимке по их названиям (не паспорт: у него своё правило): название внизу карты (вид на
    жительство ЕС) или вверху; размеры в высотах строки названия (карта 85,6 x 54 мм)."""
    signs = tuple(x for x in ID_SIGNS if x not in PASSPORT_SIGNS)
    idx = [i for row in rows for i in row if in_area(i)]
    out = []
    for row in rows:
        hit, _phrase = _sign_words(words, [i for i in row if in_area(i)], signs, ID_SIGNS_EXACT)
        if not hit:
            continue
        t = _bbox(words, list(hit))
        h = max(4.0, t.height())
        col = [i for i in idx if i not in hit and t.left() - 10 * h <= words[i].rect.center().x() <= t.left() + 16 * h]
        above = sum(1 for i in col if t.top() - 14 * h <= words[i].rect.center().y() < t.top())
        below = sum(1 for i in col if t.bottom() < words[i].rect.center().y() <= t.bottom() + 14 * h)
        if above > below:
            out.append(QRectF(t.left() - 10 * h, t.top() - 14 * h, 26 * h, 16 * h + t.height()))
        else:
            out.append(QRectF(t.left() - 16 * h, t.top() - 2 * h, 44 * h, 18 * h + t.height()))
    return out


def _card_dates(words, rows, in_area) -> list:
    """Даты на ID-карте: одним словом («01.02.1990») или тремя рядом («01 02 1990»: день, месяц, год), и без подписи
    поля. Только внутри прямоугольника карты: дата съёмки в углу фото не задевается."""
    boxes = _card_boxes(words, rows, in_area)
    if not boxes:
        return []

    def on_card(i):
        c = words[i].rect.center()
        return in_area(i) and any(b.contains(c) for b in boxes)

    def text(i):
        return words[i].text.strip(".,:;()")
    def loose(i, full):
        """Дата одним словом стоит отдельно: справа не слово предложения и рядом не другая дата (на карте даты разнесены
        по полям, «Ticket 30.11.2026 01.12.2026» это строка записи на приём; разбор кода С1)."""
        h = max(4.0, words[i].rect.height())
        nb = [j for j in (_left_of(words, full, i, h), _right_of(words, full, i, h)) if j is not None]
        if any(_DATE.match(text(j)) for j in nb):
            return False
        right = _right_of(words, full, i, h)
        return right is None or not _prose_word(words[right].text)
    out = []
    for full in rows:
        row = [i for i in full if on_card(i)]
        out.extend([i] for i in row if _DATE.match(text(i)) and loose(i, full))
        nums = [i for i in row if text(i).isdigit()]   # подпись поля может стоять между числами даты в той же строке
        k = 0
        while k + 2 < len(nums):
            a, b, c = nums[k:k + 3]
            h = max(4.0, words[c].rect.height())
            near = all(-0.3 * h <= words[y].rect.left() - words[x].rect.right() <= 1.5 * h
                       and abs(words[y].rect.top() - words[x].rect.top()) <= 0.5 * h for x, y in ((a, b), (b, c)))
            if near and _DAY_MONTH.match(text(a)) and _DAY_MONTH.match(text(b)) and _YEAR.match(text(c)) \
                    and 1 <= int(text(a)) <= 31 and 1 <= int(text(b)) <= 12:
                out.append([a, b, c])
                k += 3
            else:
                k += 1
    return out


def _spaced_numbers(words, rows, in_area, used) -> list:
    """Номер документа, напечатанный вразрядку (вид на жительство BG: крупный номер вверху карты распознаётся отдельными
    буквами и цифрами): подряд стоящие слова строки с промежутками не больше 1,2 высоты, вместе номер документа."""
    out = []
    for row in rows:
        row = [i for i in row if in_area(i) and i not in used]
        k = 0
        while k < len(row):
            run = [row[k]]
            while k + len(run) < len(row):
                a, b = words[run[-1]].rect, words[row[k + len(run)]].rect
                if b.left() - a.right() > 1.2 * max(a.height(), b.height()):
                    break
                run.append(row[k + len(run)])
            text = "".join(words[i].text.strip(".,:;()[]") for i in run)
            if len(run) > 1 and _DOC_NUMBER.match(text) and not _DATE.match(text):
                out.append(run)
            k += len(run)
    return out


# --- 1.36.4: находки нескольких проходов распознавания (план поиска личных данных, шаг 2) -----------------------------
# Проверяющий ChatGPT, круг 2 (25.11.2026): выбор одного «лучшего прохода» выбрасывал уникальные находки других проходов,
# а слияние слов всех проходов в одну кучу ломало поиск документа (мусорные слова чёрно-белых проходов на фото
# удостоверения владельца). Теперь каждый проход ищется по своим словам, а объединяются находки: одно место на холсте
# даёт одну строку, берётся более надёжный и полный вариант, уникальное каждого прохода остаётся.

SAME_PLACE = 0.5   # общая площадь рамок двух находок не меньше этой доли меньшей из них: это одно и то же место
_KIND_RANK = {CARD: 3, IBAN: 3, DOC: 2}   # при споре за одно место: проверенный номер главнее поля документа, оно прочих


def place_boxes(f: Finding, words) -> list:
    """Рамки находки в системе координат слов (закрыто целиком), по ним сравниваются места находок разных проходов."""
    if f.area is not None:
        return [QRectF(f.area)]
    try:
        return [r for r in f.rects(words, "full") if r.width() > 0 and r.height() > 0]
    except (IndexError, ValueError):
        return []


def _area(boxes) -> float:
    return sum(r.width() * r.height() for r in boxes)


def _overlap(a, b) -> float:
    """Доля площади меньшей из двух находок, накрытая другой."""
    inter = 0.0
    for r in a:
        for o in b:
            x = r.intersected(o)
            if not x.isEmpty():
                inter += x.width() * x.height()
    small = min(_area(a), _area(b))
    return min(1.0, inter / small) if small > 0 else 0.0   # рамки одной находки могут перекрываться между собой


def _strength(f: Finding, boxes) -> tuple:
    """Насколько находка надёжна и полна: подтверждённое (сумма, Лун, признак документа) главнее «Похоже», «Похоже»
    закрытое сразу главнее незакрытого; затем вид (_KIND_RANK); затем площадь (больше закрыто: полнее прочитано)."""
    sure = 2 if not f.maybe else (1 if f.hide_by_default else 0)
    return sure, _KIND_RANK.get(f.kind, 1), _area(boxes)


class PassMerge:
    """Находки всех проходов одного поиска. add(слова прохода, его находки): находка на новом месте добавляется, на
    уже занятом (рамки перекрываются не меньше SAME_PLACE) заменяет прежнюю, только если она надёжнее и полнее
    (_strength), иначе отбрасывается. Рамки проигравшего варианта остаются у победителя в extra: место, закрытое
    целиком, закрывается по обоим прочтениям (сдвиг рамки на несколько точек между проходами не открывает край). Находки одного add() между собой не сравниваются: внутри прохода их уже
    развёл privacy.find. words: слова всех проходов подряд, chars находок пересчитаны на эти номера."""

    def __init__(self):
        self.words = []
        self.findings = []
        self._boxes = []
        self._source = []
        self._sources = 0

    def add(self, words, found) -> int:
        """Сколько находок этого прохода попало в итог (новые места и замены)."""
        words = list(words)
        offset = len(self.words)
        src = self._sources
        self._sources += 1
        taken = 0
        for f in found:
            boxes = place_boxes(f, words)
            g = replace(f, chars=[(wi + offset, ci) for wi, ci in f.chars])
            same = [k for k, b in enumerate(self._boxes) if self._source[k] != src and _overlap(boxes, b) >= SAME_PLACE]
            if same:
                mine = _strength(g, boxes)
                if not all(mine > _strength(self.findings[k], self._boxes[k]) for k in same):
                    # место уже занято не хуже: прочитанное этим проходом иначе закрывается вместе с ним (extra)
                    keep = self.findings[same[0]]
                    keep.extra = keep.extra + [QRectF(r) for r in boxes]
                    continue
                g.extra = [QRectF(r) for k in same for r in self._boxes[k] + self.findings[k].extra]
                for k in reversed(same[1:]):
                    del self.findings[k], self._boxes[k], self._source[k]
                k = same[0]
                self.findings[k], self._boxes[k], self._source[k] = g, boxes, src
            else:
                self.findings.append(g)
                self._boxes.append(boxes)
                self._source.append(src)
            taken += 1
        if taken:
            self.words.extend(words)
        return taken


_CARD_LIKE = re.compile(r"(?<![\w+])[0-9OoDIlSBZ|]{4}(?:[ -][0-9OoDIlSBZ|]{2,6}){2,4}(?![\w])")


def near_misses(words, found=None) -> list:
    """Почти верные критические номера (1.36.4, правило запуска модуля распознавания и остановки проходов): номер
    карты или IBAN, который не прошёл проверку, скорее всего, из-за 1-2 знаков, испорченных распознаванием.
    Возвращает виды ([CARD, IBAN]), без значений. Карта: группы как у карты (4 знака, затем 2-4 группы), 13-19 знаков,
    из них не больше двух не цифр (O, l, S, B вместо 0, 1, 5, 8) или сумма Луна не сошлась, и на этом месте карта не
    найдена. IBAN: код страны и две цифры в начале слова, длина отличается от нужной не больше чем на 2 знака или
    совпадает, но сумма не сошлась (найдено только «Похоже»); подтверждённого IBAN на этом месте нет."""
    words = list(words or [])
    if not words:
        return []
    found = find(words) if found is None else found
    text, _pos = _stream(words)
    out = []
    sure_cards = {re.sub(r"\D", "", f.value) for f in found if f.kind == CARD}
    for m in _CARD_LIKE.finditer(text):
        raw = m.group(0)
        glyphs = re.sub(r"[ -]", "", raw)
        if not 13 <= len(glyphs) <= 19:
            continue
        bad = sum(not c.isdigit() for c in glyphs)
        digits = "".join(_TO_DIGIT.get(c.upper(), c) for c in glyphs)
        if bad > 2 or not digits.isdigit() or digits[0] not in "23456":
            continue
        if bad == 0 and luhn_ok(digits):
            continue   # верный номер (карта или длинное число, которое find отверг по форме): не почти верный
        if digits in sure_cards or re.search(r"[A-Z]{2}\d{2}[ -]?$", text[:m.start()]):
            continue   # уже найденная карта или цифры внутри IBAN («DE12 5001 0517 …»)
        out.append(CARD)
        break
    if any(f.kind == IBAN and f.maybe and (f.shaped or f.near_label) for f in found):
        out.append(IBAN)
    else:
        sure = [f.value.replace(" ", "") for f in found if f.kind == IBAN and not f.maybe]
        for chain, where in _iban_chains(text):
            starts, _ends = _bounds(chain, where)
            for i in sorted(starts):
                cc = chain[i:i + 2]
                want = IBAN_LENGTHS.get(cc)
                if not want or not cc.isupper() or not chain[i + 2:i + 4].isdigit():
                    continue
                rest = chain[i:]
                if abs(len(rest) - want) <= 2 and sum(c.isdigit() for c in rest) >= want // 2 \
                        and not any(s and s[:6] == rest[:6].upper() for s in sure):
                    out.append(IBAN)
                    break
            if IBAN in out:
                break
    return out


# --- 1.36.4, шаг 4 плана: вид поля по подписи и три уровня находок ---------------------------------------------------

# что уточняет подпись поля (по скелету _skel, часть слова): дата рождения, выдачи, срок действия, личный номер, адрес
_FIELD_WORDS = (
    ("date", "date_birth", ("BIRTH", "РОЖДЕН", "РАЖДАНЕ", "НАРОДЖЕН", "NAISSANCE", "GEBURT", "NACIMIENTO", "NASCITA",
                            "URODZENIA", "NASCIMENTO", "DOGUM", "出生")),
    ("date", "date_issue", ("ISSUE", "ВЫДАЧ", "ИЗДАВАНЕ", "ВИДАЧ", "DELIVRANCE", "AUSSTELLUNG", "EXPEDICION",
                            "RILASCIO", "WYDANIA", "EMISSAO")),
    ("date", "date_expiry", ("EXPIR", "VALID", "ВАЛИДНОСТ", "ДЕЙСТВИТЕЛ", "СРОК", "ДІЙСН", "GULTIG", "CADUCIDAD",
                             "SCADENZA", "WAZNOSCI", "GECERLILIK", "有效")),
    ("number", "number_personal", ("PERSONAL", "ЛИЧЕН", "ЕГН", "PESEL", "CODICE", "ИДЕНТИФИКАЦИОНЕН", "公民身份")),
    ("place", "address", ("ADDRESS", "АДРЕС", "ADRESSE", "ANSCHRIFT", "DOMICILIO", "INDIRIZZO", "ADRES", "MORADA",
                          "住址")),
)


def _label_field(kind: str, words, ids) -> str:
    """Вид поля по подписи для названия строки в панели (не текст подписи): name, number, date, place и, где подпись
    говорит точнее, date_birth, date_issue, date_expiry, number_personal, address, place_birth."""
    sk = "".join(_skel(words[i].text) for i in ids)
    for k, what, parts in _FIELD_WORDS:
        if k == kind and any(_skel(p) in sk for p in parts):
            return what
    return "place_birth" if kind == "place" else kind


SURE, CHECK, GUESS = "sure", "check", "guess"
# Три уровня находки (план поиска личных данных, шаг 4; проверяющий ChatGPT, круг 2, раздел 3):
#   SURE  «Скрыто»: подтверждено проверкой или устройством документа, закрыто сразу без пометки;
#   CHECK «Скрыто, проверьте»: вероятно, закрыто сразу, в панели пометка;
#   GUESS «Предположение, не скрыто»: слабое, в списке, на снимке не закрыто (человек решает сам).
# Правило для каждого вида (одна таблица, её же повторяет отчёт shag-4.md):
LEVEL_RULES = (
    (CARD, SURE, "номер прошёл проверку Луна и форму карты"),
    (IBAN, SURE, "длина страны и контрольная сумма сошлись"),
    (IBAN, CHECK, "«Похоже на IBAN»: сумма не сошлась, но отдельное слово точной длины страны (shaped) или подпись "
                  "счёта рядом (near_label)"),
    (IBAN, GUESS, "«Похоже на IBAN»: сумма не сошлась, ни формы, ни подписи счёта"),
    (DOC, SURE, "поле документа: ищется только при признаке документа (название, «<<<», поля с номерами)"),
    (HOLDER, CHECK, "имя заглавными под подтверждённой картой: найдено по месту, само имя не проверить"),
    (PHONE, SURE, "строгая форма телефона (phone_ok): «+» и 8-15 цифр, местные виды с разделителями"),
    (EMAIL, SURE, "форма адреса почты"),
    (LINK, SURE, "ссылка или ключ с параметром-секретом (token, key, password, ...)"),
    # шаг 3 (privacy_rules): правило находки в Finding.rule, ключ «вид:правило»
    (DOC + ":id_label", SURE, "личный номер: контрольная сумма сошлась и рядом подпись этого номера (ЕГН, ИНН, PESEL…)"),
    (DOC + ":id_fixed", CHECK, "личный номер с подписью, сумма сошлась после замены O/0, I/1, S/5"),
    (DOC + ":id_strong", CHECK, "сильный личный номер без подписи (ЕГН с верной датой, PESEL, DNI…) страны языка или BG"),
    (DOC + ":company", CHECK, "номер организации или банка у подписи (ЕИК, ИНН фирмы, КПП, ОГРН, VAT, БИК, BIC)"),
    (DOC + ":account_bik", SURE, "расчётный или корреспондентский счёт: контрольная цифра по БИК снимка сошлась"),
    (DOC + ":account", CHECK, "счёт у подписи «р/с», «к/с», БИК на снимке нет или цифра не сошлась"),
    (DOC + ":label", CHECK, "значение у подписи поля (имя, дата рождения, адрес, паспорт, подпись) без признака документа"),
    (CARD + ":card_fixed", CHECK, "номер карты, Лун сошёлся после замены O/0, I/1, S/5"),
    (PHONE + ":phone_label", CHECK, "номер без «+», 0 или 8 после подписи «Тел.:», phonenumbers признаёт настоящим"),
)
_RULE_LEVEL = {k: lv for k, lv, _why in LEVEL_RULES if ":" in k}


def level(f: Finding) -> str:
    """Уровень находки по таблице LEVEL_RULES. Закрыто сразу всё, кроме GUESS (совпадает с Finding.hide_by_default)."""
    if getattr(f, "rule", ""):   # шаг 3: уровень по правилу находки
        lv = _RULE_LEVEL.get(f.kind + ":" + f.rule)
        if lv:
            return lv
    if f.maybe:   # пока «Похоже» бывает только у IBAN; у другого вида без формы и подписи тоже предположение
        return CHECK if (f.shaped or f.near_label) else GUESS
    return CHECK if f.kind == HOLDER else SURE
