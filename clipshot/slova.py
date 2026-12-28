# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
# Copyright (C) 2026 Sergey Dayneko
"""Поиск по словам (1.37): одно и то же слово в разных формах находится одинаково.

Человек пишет «зима», а на снимке «зиму» или «зимой»: это одно слово. Словарей нет (у программы 12 языков), есть
окончания. Из слова запроса получаются его возможные основы («зима»: «зим»), и подходит слово, которое состоит из такой
основы и любого окончания из списка. Отдельно учтена беглая гласная: «плёнка» и «плёнок», «потолок» и «потолка».
Начало слова, как и раньше, находит всё слово: «термо» находит «терморегулятор»."""
import re
from bisect import bisect_right
from functools import lru_cache

# Окончания по родам слов: окончание запроса и окончание на снимке должны быть из одного набора, иначе «поля» находило бы
# «полить». В каждом наборе две части: после основы от BASE букв и (первая буква согласная, короткая основа обманывает:
# «пла-та» и «пла-н») только после основы от LONG букв. Русский, украинский и болгарский вместе: буквы общие, а чужое
# окончание у слова не встретится.
CYR_NAMES = ("""- а у ы и е о ю я ь й ой ей ою ею ом ем ам ям ах ях ами ями ов ев ию ия ие ии ий ием иям иях иями ью ья ье ьи ьев
ьям ьями ьях ый ая ое ые ую ого его ому ему ым им ых их ыми ими юю яя ее і ї ії ію єю ів їв ові еві ът ят ият ия""",
             "та то те ите ата ята ето ове овете")
_REFLEXIVE = """ать ять ить еть уть ал ала ало али ял яла яло яли ил ила ило или ел ела ело ели ут ют ат ят ет ит ем им ешь
ишь ете ите у ю и ай айте уй уйте овать овал овала овало овали ую ует уем уешь уете уют"""
CYR_VERBS = (_REFLEXIVE + " " + " ".join(w + ("сь" if w[-1] in "аоиеую" else "ся") for w in _REFLEXIVE.split()),
             "ть л ла ло ли т м шь те ться лся лась лось лись тся мся")
CYR_DONE = ("", "н на но ны нный нная нное нные нного нному нным нных нными нной нную нном")   # оплачен, оплаченный
LAT_NAMES = ("- a e i o u y s", """es ed er ers ing ings en em n ens as os is ie ies us um am ah ach ami om ow ów owi iem ez ent
ons ait ant ante anti ado ada ados adas ato ata ati ate ar ir re are ere ire ny na ne nego nemu nej nym nych nymi ego emu ej ym
ych ymi ą ę lar ler ı ü in ın un ün da de ta te dan den""")
SETS = {"cyr": (CYR_NAMES, CYR_VERBS, CYR_DONE), "lat": (LAT_NAMES,)}
BASE = 3          # короче основы не бывает: по «домом» находится «дома», но по «дам» не находится «да»
LONG = {"cyr": 5, "lat": 4}
VOWELS = "аеиоуыэюяіїє"
MANY = 32         # слов запроса, которые ищутся
NEAR = 12         # слова запроса не дальше стольких слов друг от друга: одна фраза
PIECES = 3        # кусков во фразе под снимком

_CJK = "぀-ヿ㐀-鿿豈-﫿"
_cjk_gap = re.compile(f"(?<=[{_CJK}]) (?=[{_CJK}])")
_cjk = re.compile(f"[{_CJK}]")
_wrapped = re.compile(r"(?<=[^\W\d_]{2})[-\u00ad\u2010] (?=[^\W\d_]{2})")   # слово перенесено на другую строку: «отопле- ние»
_torn, _rest = re.compile(r"[^\W\d_]{2}[-\u00ad\u2010]$"), re.compile(r"[^\W\d_]{2}")   # оно же двумя словами
_plain = {ord("ё"): "е", ord("ı"): "i", ord("’"): "'", ord("ʼ"): "'", 0x00AD: None}
_plain.update({ord(c): base for base, many in {
    "a": "àáâãäåāăą", "c": "çćč", "d": "ďđ", "e": "èéêëēėęě", "g": "ğ", "i": "ìíîïī", "l": "ł", "n": "ñńň",
    "o": "òóôõöőø", "r": "ř", "s": "śşš", "t": "ťţ", "u": "ùúûüůű", "y": "ýÿ", "z": "źżž", "ae": "æ", "oe": "œ"}.items()
    for c in many})


def _light(text: str) -> str:
    return text.casefold().replace("i\u0307", "i").translate(_plain)


def fold(text: str) -> str:
    """Без разницы регистра, «е» и «ё», знаков над латинскими буквами (распознавание их часто теряет), переносов строк
    и пробелов между иероглифами (распознавание ставит их само)."""
    out = " ".join(_light(_wrapped.sub("", " ".join(text.split()))).split())
    return _cjk_gap.sub("", out) if _cjk.search(out) else out


def _endings(words: str) -> list:
    """Длинные первыми; «-» в наборе: слово бывает и совсем без окончания."""
    return sorted({"" if w == "-" else fold(w) for w in words.split()}, key=lambda w: (-len(w), w))


_SETS = {script: [(_endings(short), _endings(long)) for short, long in sets] for script, sets in SETS.items()}


def _script(word: str) -> str:
    if re.fullmatch(r"[а-яіїєґ]+", word):
        return "cyr"
    return "lat" if re.fullmatch(r"[a-zıß]+", word) else ""


def _fleeting(stem: str) -> set:
    """Та же основа с беглой гласной или без неё: «пленок» и «пленк», «потолк» и «потолок»."""
    last = stem[-1]
    if last in VOWELS + "ьъй":
        return set()
    if stem[-2] in "ое":
        return {stem[:-2] + last, stem[:-2] + "ь" + last} if len(stem) > BASE and stem[-3] not in VOWELS else set()
    if stem[-2] == "ь":                       # «письмо» и «писем»
        return {stem[:-2] + "е" + last}
    return {stem[:-1] + "о" + last, stem[:-1] + "е" + last} if stem[-2] not in VOWELS + "ъй" else set()


def _forms(word: str, script: str) -> list:
    """Куски выражения: основа слова и окончания того же набора."""
    out = []
    for short, long in _SETS[script]:
        stems = {word[:len(word) - len(e)] for e in short if word.endswith(e) and len(word) - len(e) >= BASE}
        stems |= {word[:-len(e)] for e in long if word.endswith(e) and len(word) - len(e) >= LONG[script]}
        if script == "cyr" and "" in short:
            stems |= {other for stem in stems for other in _fleeting(stem)}
        for group, tails in ((stems, short), ({s for s in stems if len(s) >= LONG[script]}, long)):
            if group and tails:
                out.append(f"(?:{'|'.join(sorted(group))})(?:{'|'.join(tails)})")
    return out


@lru_cache(maxsize=256)
def _patterns(word: str) -> tuple:
    """Чем искать слово запроса: (подходит ли снимок, слово целиком в любой его форме, начало слова). Длинный кусок
    находится и в середине слова."""
    # перед словом не буква, цифра можно: «вт» находит «1500Вт»; перед числом нет и цифры: «5» не находит «15»
    before = "" if not word[0].isalnum() else r"(?<![^\W_])" if word[0].isdigit() else r"(?<![^\W\d_])"
    after = "" if not word[-1].isalnum() else r"(?![^\W_])" if word[-1].isdigit() else r"(?![^\W\d_])"
    script = _script(word)
    whole = f"{before}(?:{'|'.join(_forms(word, script)) if script and len(word) >= BASE else re.escape(word)}){after}"
    part = ("" if len(word) > BASE or _cjk.search(word) else before) + re.escape(word)
    return re.compile(f"{part}|{whole}"), re.compile(whole), re.compile(part)


def _asked(query: str) -> list:
    """Слова запроса по разу. В поиск могли вставить целую страницу: столько слов искать незачем."""
    return list(dict.fromkeys(fold(query).split()))[:MANY]


def matches(query: str, text: str) -> bool:
    """Все слова запроса есть в тексте, каждое в любой форме. text: уже после fold()."""
    return all(_patterns(word)[0].search(text) for word in _asked(query))


def tight(left: str, right: str) -> bool:
    """Между этими кусками пробел не ставится: иероглифы."""
    return bool(left and right and _cjk.match(left[-1]) and _cjk.match(right))


def lay(words) -> tuple:
    """Слова снимка одной строкой, такой же, как fold(), и место каждого слова в ней."""
    line, starts, size, last, glued = [], [], 0, "", True
    for n, word in enumerate(words):
        torn = n + 1 < len(words) and _torn.search(word) and _rest.match(words[n + 1])
        piece = _light(word[:-1] if torn else word)
        if piece and not glued and not tight(last, piece):
            line.append(" ")
            size += 1
        starts.append(size)
        if piece:
            line.append(piece)
            size, last, glued = size + len(piece), piece[-1], bool(torn)
    return "".join(line), starts


def found(query: str, words) -> tuple:
    """Где на снимке слова запроса: (номера найденных слов, куски для показа [(первое слово, последнее)]). Нашлось слово
    целиком, и его начало в других словах не считается: по «тёплый пол» «получить» не нужно. Куски: слова запроса, которые
    стоят рядом; далеко друг от друга, и кусков несколько."""
    line, starts = lay(words)
    hits = []
    for n, word in enumerate(_asked(query)):
        _any, whole, part = _patterns(word)
        for m in list(whole.finditer(line)) or part.finditer(line):
            hits.append((bisect_right(starts, m.start()) - 1, bisect_right(starts, m.end() - 1) - 1, n))
    hits.sort()
    pieces, left = [], {n for _a, _b, n in hits}
    while left and len(pieces) < PIECES:
        best = None
        for i, (first, last, n) in enumerate(hits):
            if n not in left:
                continue
            seen = [n]
            for _a, b, other in hits[i + 1:]:
                if b - first >= NEAR:
                    break
                if other in left and other not in seen:
                    seen.append(other)
                    last = max(last, b)
            score = len(seen), seen == sorted(seen), first - last   # больше слов, в том же порядке, ближе друг к другу
            if best is None or score > best[0]:
                best = score, (first, last), seen
        pieces.append(best[1])
        left.difference_update(best[2])
    return {n for a, b, _n in hits for n in range(a, b + 1)}, sorted(pieces)
