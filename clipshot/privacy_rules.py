# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later. Распространяется по лицензии GNU GPL v3 или более поздней,
# без каких-либо гарантий; полный текст: файл LICENSE или <https://www.gnu.org/licenses/gpl-3.0.html>.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Правила поиска личных данных с контрольными суммами и подписями полей (1.36.4, шаг 3 плана поиска личных данных).

Каждое правило: основное совпадение (вид номера, проверка контрольной суммы), слова рядом (подпись поля на одном из
12 языков интерфейса) и уровень уверенности, как в Microsoft Purview:
- SURE «Скрыто»: контрольная сумма сошлась и рядом подпись этого номера («ЕГН 7523169263», «ИНН …»);
- CHECK «Скрыто, проверьте»: сильный номер без подписи (ЕГН с верной датой и суммой, PESEL, DNI…), номер после
  исправления путаницы распознавания (O и 0, I и 1, S и 5), имя, адрес или дата рождения рядом с подписью поля;
- GUESS «Предположение, не скрыто»: сюда пока ничего не выдаётся (панель покажет этот уровень на шаге 4 плана).
Номер, у которого контрольная сумма слабая (одна цифра mod 10 или mod 11: ИНН, ЕИК, NIP, ЄДРПОУ…), без подписи
рядом не закрывается: такие суммы сходятся у каждого десятого случайного числа (номера заказов, артикулы).

Проверки номеров стран берутся из python-stdnum (LGPL-2.1+), если он установлен; без него работают встроенные
проверки рынка по умолчанию (ЕГН, ЛНЧ, ЕИК Болгарии, ИНН и СНИЛС России, номер страхования Великобритании), остальные
страны не ищутся. Телефоны дополнительно проверяет phonenumbers (Apache-2.0), если он установлен: номер горячей линии
(бесплатный, платный, общий: 0800, 8 800, 0700) не личный и не закрывается; номер без «+», 0 или 8 рядом с подписью
«Тел.» закрывается, если phonenumbers признаёт его настоящим. Без библиотек ClipSD работает, как раньше.
Модуль ничего не пишет в журналы и не выходит в сеть.
"""
import functools
import re
import unicodedata

try:   # необязательные библиотеки: без них правила стран, которых нет во встроенных проверках, не ищутся
    import stdnum   # noqa: F401
    HAVE_STDNUM = True
except Exception:   # noqa: BLE001 - любая ошибка загрузки: работаем без библиотеки
    HAVE_STDNUM = False
try:
    import phonenumbers as _pn
    HAVE_PHONENUMBERS = True
except Exception:   # noqa: BLE001
    _pn = None
    HAVE_PHONENUMBERS = False

SURE, CHECK, GUESS = "sure", "check", "guess"

# --- нормализация --------------------------------------------------------------------------------------------------

_LOOK = str.maketrans("АВЕКМНОРСТУХІЈЅ01", "ABEKMHOPCTYXIJSOI")
_PUNCT = " .,:;()[]{}«»\"'„“”‘’!?·•|/\\-–—№#°*"


@functools.lru_cache(maxsize=65536)
def norm(token: str) -> str:
    """Слово для сравнения с подписью: заглавные, без диакритики и знаков по краям, похожие кириллица и латиница одной
    буквой («Тел.:» и «ТЕЛ», «EГH» латиницей и «ЕГН» кириллицей одинаковы)."""
    s = unicodedata.normalize("NFKD", token.strip(_PUNCT).upper())
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).translate(_LOOK)
    return "".join(ch for ch in s if ch.isalnum() or ch in "'")


@functools.lru_cache(maxsize=65536)
def _edit_ok(a: str, b: str) -> bool:
    """a совпадает с подписью b с допуском на ошибку распознавания: короткие подписи (до 5 знаков) только точно,
    длинные с одной ошибкой, от 10 знаков с двумя."""
    if a == b:
        return True
    k = 0 if len(b) < 6 else 1 if len(b) < 10 else 2
    if k == 0 or abs(len(a) - len(b)) > k:
        return False
    prev = list(range(len(b) + 1))
    for i, ch in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (b[j - 1] != ch))
        prev = cur
    return prev[-1] <= k


def _phrase(label: str) -> tuple:
    return tuple(t for t in (norm(p) for p in re.split(r"[\s/]+", label)) if t)


# слова между подписью и значением: «№», «No.», «:»; они не закрываются и не мешают подписи
FILLERS = {"", "NO", "NR", "N", "NUM", "NUMBER", "НОМЕР", "N0", "NO:", "NE", "IS", "Е", "E", "МИ", "МИ Е", "SERIES"}

# --- проверки номеров ------------------------------------------------------------------------------------------------


def egn_ok(s: str) -> bool:
    """ЕГН (Болгария): 10 цифр, дата рождения (месяц +20 до 1900, +40 с 2000), контрольная цифра mod 11."""
    if not re.fullmatch(r"\d{10}", s):
        return False
    y, m, d = int(s[:2]), int(s[2:4]), int(s[4:6])
    if 41 <= m <= 52:
        m -= 40
    elif 21 <= m <= 32:
        m -= 20
    if not (1 <= m <= 12 and 1 <= d <= (29 if m == 2 else 30 if m in (4, 6, 9, 11) else 31)):
        return False
    c = sum(int(a) * b for a, b in zip(s, (2, 4, 8, 5, 10, 9, 7, 3, 6))) % 11
    return str(0 if c == 10 else c) == s[9]


def lnch_ok(s: str) -> bool:
    """ЛНЧ (личен номер на чужденец, Болгария): 10 цифр, веса 21 19 17 13 11 9 7 3 1, mod 10."""
    if not re.fullmatch(r"\d{10}", s):
        return False
    return sum(int(a) * b for a, b in zip(s, (21, 19, 17, 13, 11, 9, 7, 3, 1))) % 10 == int(s[9])


def eik_ok(s: str) -> bool:
    """ЕИК/БУЛСТАТ (Болгария): 9 цифр (веса 1-8, mod 11; при 10 веса 3-10) или 13 цифр (клон)."""
    if not re.fullmatch(r"\d{9}|\d{13}", s):
        return False

    def nine(t):
        c = sum(int(a) * (i + 1) for i, a in enumerate(t[:8])) % 11
        if c == 10:
            c = sum(int(a) * (i + 3) for i, a in enumerate(t[:8])) % 11
            c = 0 if c == 10 else c
        return c == int(t[8])
    if not nine(s):
        return False
    if len(s) == 9:
        return True
    c = sum(int(a) * w for a, w in zip(s[8:12], (2, 7, 3, 5))) % 11
    if c == 10:
        c = sum(int(a) * w for a, w in zip(s[8:12], (4, 9, 5, 7))) % 11
        c = 0 if c == 10 else c
    return c == int(s[12])


def inn_ok(s: str) -> bool:
    """ИНН (Россия): 10 цифр (организация) или 12 (человек, предприниматель), контрольные цифры mod 11 mod 10."""
    def chk(t, w):
        return sum(int(a) * b for a, b in zip(t, w)) % 11 % 10
    if re.fullmatch(r"\d{10}", s):
        return chk(s, (2, 4, 10, 3, 5, 9, 4, 6, 8)) == int(s[9])
    if re.fullmatch(r"\d{12}", s):
        return chk(s, (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)) == int(s[10]) and \
            chk(s, (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)) == int(s[11])
    return False


def snils_ok(s: str) -> bool:
    """СНИЛС (Россия): 9 цифр и две контрольные (сумма цифр на веса 9..1, mod 101, 100 и 101 дают 00)."""
    if not re.fullmatch(r"\d{11}", s) or len(set(s[:9])) < 2:
        return False
    total = sum(int(a) * (9 - i) for i, a in enumerate(s[:9]))
    c = total % 101
    return (0 if c == 100 else c) == int(s[9:])


_NINO = re.compile(r"(?!BG|GB|NK|KN|TN|NT|ZZ)[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z]\d{6}[A-D]")


def nino_ok(s: str) -> bool:
    """Номер национального страхования Великобритании: две буквы (без D, F, I, Q, U, V; вторая не O), шесть цифр,
    буква A-D. Контрольной суммы нет: только вид."""
    return _NINO.fullmatch(s) is not None


def _std(path: str):
    """is_valid из python-stdnum или None, если библиотеки нет."""
    if not HAVE_STDNUM:
        return None
    try:
        import importlib
        mod = importlib.import_module("stdnum." + path)
    except Exception:   # noqa: BLE001
        return None

    def ok(s, mod=mod):
        try:
            return bool(mod.is_valid(s))
        except Exception:   # noqa: BLE001
            return False
    return ok


def ogrn_ok(s: str) -> bool:
    """ОГРН (13 цифр, остаток от деления на 11) и ОГРНИП (15 цифр, на 13), последняя цифра остатка."""
    if re.fullmatch(r"\d{13}", s):
        return int(s[:12]) % 11 % 10 == int(s[12])
    if re.fullmatch(r"\d{15}", s):
        return int(s[:14]) % 13 % 10 == int(s[14])
    return False


PAGE_BIKS = set()   # БИК, найденные на снимке (id_hits): по ним проверяется контрольная цифра счёта


def account_ok(s: str) -> bool:
    """Расчётный или корреспондентский счёт РФ: 20 цифр, начинается с 3 или 4 (только с подписью «р/с», «к/с»)."""
    return re.fullmatch(r"[34]\d{19}", s) is not None


_RU_ACCOUNT = re.compile(r"(?:40[5-8]|42[1-6]|30[1-3])\d{17}")   # начало счёта: организации и люди, вклады, корсчёт


def account_bik_ok(s: str) -> bool:
    """Контрольная цифра счёта по БИК снимка (веса 7 1 3: последние три цифры БИК и счёт, для корреспондентского «0»
    и 5-6 цифры БИК)."""

    def good(key):
        return sum(int(c) * (7, 1, 3)[i % 3] for i, c in enumerate(key + s)) % 10 == 0
    return any(good(b[-3:]) or good("0" + b[4:6]) for b in PAGE_BIKS)


def _vat_ok(s: str) -> bool:
    """НДС-номер ЕС и Великобритании с кодом страны («BG175074752», «GB980780684»): python-stdnum, без него только BG
    (код страны и ЕИК или ЕГН)."""
    if not re.fullmatch(r"[A-Z]{2}[0-9A-Z]{8,12}", s):
        return False
    if s[:2] == "BG":
        return eik_ok(s[2:]) or egn_ok(s[2:]) or lnch_ok(s[2:])
    if s[:2] == "GB":
        if HAVE_STDNUM:
            ok = _std("gb.vat")
            return bool(ok and ok(s))
        body = s[2:]
        if not re.fullmatch(r"\d{9}", body):
            return False
        total = sum(int(a) * w for a, w in zip(body[:7], range(8, 1, -1))) + int(body[7:])
        return total % 97 in (0, 55)
    ok = _std("eu.vat")
    return bool(ok and ok(s))


class IdRule:
    """Вид номера: tag (как в панели: «ЕГН», «ИНН»), field: national_id (человек) или company_id, shape: вид без
    разделителей (регулярное выражение целиком), check: проверка (None: без библиотеки не ищется), strong: можно
    закрывать и без подписи рядом (сумма плюс дата рождения или буква-проверка: у случайного числа почти не сходится),
    labels: подписи рядом, digits_only: замены O/0, I/1, S/5 допустимы, spaced: вид с разделителями, при котором номер
    без подписи тоже узнаётся (СНИЛС «123-456-789 01», «JT 12 34 56 A»)."""

    def __init__(self, tag, field, shape, check, labels, strong=False, digits_only=True, spaced=None, cc=""):
        self.cc = cc   # страна: без подписи рядом номер узнаётся только в странах языка интерфейса и Болгарии
        self.tag, self.field, self.shape = tag, field, re.compile(shape)
        self.check = check
        self.labels = [_phrase(x) for x in labels]
        self.strong, self.digits_only = strong, digits_only
        self.spaced = re.compile(spaced) if spaced else None


def _rules():
    def std_or(path, own=None):
        ok = _std(path)
        return ok or own
    person, company = "national_id", "company_id"
    rules = [
        # Болгария
        IdRule("ЕГН", person, r"\d{10}", std_or("bg.egn", egn_ok),
               ("ЕГН", "EGN", "ЕГН/ЛНЧ", "ЛНЧ/ЕГН", "ЕГН/ЛН", "личен номер", "personal no", "personal number",
                "единен граждански номер"), strong=True),
        IdRule("ЛНЧ", person, r"\d{10}", std_or("bg.pnf", lnch_ok),
               ("ЛНЧ", "LNCH", "ЕГН/ЛНЧ", "ЛНЧ/ЕГН", "личен номер на чужденец")),
        IdRule("ЕИК", company, r"\d{9}|\d{13}", eik_ok,
               ("ЕИК", "БУЛСТАТ", "EIK", "BULSTAT", "UIC", "ЕИК/БУЛСТАТ", "ЕИК/ПИК", "ЕИК по БУЛСТАТ",
                "идентификационен код", "Company ID")),
        # НДС-номера с кодом страны
        IdRule("VAT", company, r"[A-Z]{2}[0-9A-Z]{8,12}", _vat_ok,
               ("VAT", "VAT No", "VAT number", "VAT Reg", "VAT Reg No", "VAT ID", "Customer VAT", "ДДС", "ДДС №",
                "ИН по ДДС", "ИН ДДС", "Ид. № по ДДС", "НДС", "USt-IdNr", "USt-ID", "UStIdNr", "TVA",
                "N° TVA", "TVA intracommunautaire", "IVA", "P.IVA", "Partita IVA", "NIF-IVA", "BTW", "NIP UE", "KDV",
                "增值税"), digits_only=False, strong=True),
        # Россия
        # ИНН из 10 цифр у организации, из 12 у человека (в панели «Номер организации» и «Личный номер»)
        IdRule("ИНН", company, r"\d{10}", std_or("ru.inn", inn_ok), ("ИНН", "INN", "ИНН/КПП")),
        IdRule("ИНН", person, r"\d{12}", std_or("ru.inn", inn_ok), ("ИНН", "INN", "ИНН/КПП")),
        IdRule("СНИЛС", person, r"\d{11}", snils_ok, ("СНИЛС", "SNILS", "страховой номер"),
               spaced=r"\d{3}-\d{3}-\d{3}[ -]\d{2}"),
        IdRule("ОГРН", company, r"\d{13}|\d{15}", std_or("ru.ogrn", ogrn_ok), ("ОГРН", "ОГРНИП", "OGRN")),
        IdRule("КПП", company, r"\d{4}[0-9A-Z]{2}\d{3}", lambda t: True, ("КПП", "KPP")),
        IdRule("БИК", "bank_code", r"04\d{7}", lambda t: True, ("БИК", "BIK")),
        IdRule("Счёт", "account", r"\d{20}", account_ok,
               ("р/с", "р\\с", "р/сч", "р\\сч", "к\\с", "р/счёт", "р/счет", "расчётный счёт", "расчетный счет", "расч. счёт", "к/с", "к/сч",
                "корр. счёт", "корр. счет", "корреспондентский счёт", "корреспондентский счет", "сч", "лицевой счёт",
                "лицевой счет", "счёт №", "счет №"), digits_only=False),
        IdRule("BIC", "bank_code", r"[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?",
               lambda t: re.fullmatch(r"[A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?", t) is not None,
               ("BIC", "SWIFT", "BIC/SWIFT", "SWIFT/BIC", "БИК/BIC"), digits_only=False),
        # Великобритания
        IdRule("NI", person, r"[A-Z]{2}\d{6}[A-D]", nino_ok,
               ("National Insurance", "National Insurance No", "National Insurance number", "NI No", "NI number",
                "NINO", "NI"), digits_only=False, spaced=r"[A-Z]{2} ?\d{2} ?\d{2} ?\d{2} ?[A-D]"),
        IdRule("NHS", person, r"\d{10}", _std("gb.nhs"), ("NHS", "NHS No", "NHS number")),
        IdRule("SSN", person, r"\d{9}", _std("us.ssn"), ("SSN", "Social Security", "Social Security No",
                                                         "Social Security number")),
        # Германия
        IdRule("Steuer-ID", person, r"\d{11}", _std("de.idnr"),
               ("Steuer-ID", "Steuer-IdNr", "IdNr", "Steuerliche Identifikationsnummer", "Identifikationsnummer",
                "Steuer ID", "Steueridentifikationsnummer")),
        # Франция
        IdRule("NIR", person, r"[12]\d{12}\d{2}", _std("fr.nir"),
               ("NIR", "Sécurité sociale", "N° de sécurité sociale", "Numéro de sécurité sociale", "N° SS", "NSS",
                "INSEE"), strong=True, spaced=r"[12] ?\d{2} ?\d{2} ?\d{2} ?\d{3} ?\d{3} ?\d{2}"),
        IdRule("SIREN", company, r"\d{9}", _std("fr.siren"), ("SIREN",)),
        IdRule("SIRET", company, r"\d{14}", _std("fr.siret"), ("SIRET",)),
        # Испания
        IdRule("DNI", person, r"\d{8}[A-Z]", _std("es.dni"), ("DNI", "NIF", "D.N.I.", "N.I.F."), strong=True,
               digits_only=False),
        IdRule("NIE", person, r"[XYZ]\d{7}[A-Z]", _std("es.nie"), ("NIE", "N.I.E.", "NIF"), strong=True,
               digits_only=False),
        IdRule("CIF", company, r"[ABCDEFGHJNPQRSUVW]\d{7}[0-9A-J]", _std("es.cif"), ("CIF", "NIF", "C.I.F."),
               digits_only=False),
        # Италия
        IdRule("CF", person, r"[A-Z]{6}\d{2}[A-EHLMPRST]\d{2}[A-Z]\d{3}[A-Z]", _std("it.codicefiscale"),
               ("Codice fiscale", "C.F.", "CF", "Cod. fiscale"), strong=True, digits_only=False),
        IdRule("P.IVA", company, r"\d{11}", _std("it.iva"), ("Partita IVA", "P.IVA", "P. IVA", "P.I.")),
        # Польша
        IdRule("PESEL", person, r"\d{11}", _std("pl.pesel"), ("PESEL",), strong=True),
        IdRule("NIP", company, r"\d{10}", _std("pl.nip"), ("NIP",)),
        IdRule("REGON", company, r"\d{9}|\d{14}", _std("pl.regon"), ("REGON",)),
        # Португалия
        IdRule("NIF", person, r"\d{9}", _std("pt.nif"), ("NIF", "Contribuinte", "N.º contribuinte", "NIPC",
                                                         "N.º de contribuinte")),
        IdRule("CC", person, r"\d{9}[A-Z0-9]{2}\d", _std("pt.cc"),
               ("Cartão de Cidadão", "CC", "N.º documento", "Nº do documento"), digits_only=False),
        # Турция
        IdRule("TCKN", person, r"[1-9]\d{10}", _std("tr.tckimlik"),
               ("TC Kimlik", "T.C. Kimlik No", "Kimlik No", "TCKN", "TC No", "T.C.", "TC Kimlik No"), strong=True),
        IdRule("VKN", company, r"\d{10}", _std("tr.vkn"), ("VKN", "Vergi No", "Vergi Kimlik No", "Vergi numarası")),
        # Украина
        IdRule("РНОКПП", person, r"\d{10}", _std("ua.rntrc"),
               ("РНОКПП", "ІПН", "Ідентифікаційний код", "Ідентифікаційний номер", "ИНН", "РНУКПН")),
        IdRule("ЄДРПОУ", company, r"\d{8}", _std("ua.edrpou"), ("ЄДРПОУ", "ЕДРПОУ", "Код ЄДРПОУ", "EDRPOU")),
        # Китай
        IdRule("身份证", person, r"\d{17}[\dX]", _std("cn.ric"),
               ("身份证", "身份证号", "身份证号码", "公民身份号码", "证件号码"), strong=True, digits_only=False),
        IdRule("统一社会信用代码", company, r"[0-9A-HJ-NPQRTUWXY]{18}", _std("cn.uscc"),
               ("统一社会信用代码", "信用代码"), digits_only=False),
    ]
    cc = {"ЕГН": "BG", "ЛНЧ": "BG", "ЕИК": "BG", "ИНН": "RU", "СНИЛС": "RU", "ОГРН": "RU", "NI": "GB", "NHS": "GB",
          "SSN": "US", "Steuer-ID": "DE", "NIR": "FR", "SIREN": "FR", "SIRET": "FR", "DNI": "ES", "NIE": "ES",
          "CIF": "ES", "CF": "IT", "P.IVA": "IT", "PESEL": "PL", "NIP": "PL", "REGON": "PL", "NIF": "PT", "CC": "PT",
          "TCKN": "TR", "VKN": "TR", "РНОКПП": "UA", "ЄДРПОУ": "UA", "身份证": "CN", "统一社会信用代码": "CN"}
    for r in rules:
        r.cc = cc.get(r.tag, "")
    return [r for r in rules if r.check is not None]


def home_countries(countries=()) -> set:
    """Страны, где номер узнаётся и без подписи: страна языка интерфейса, переданные страны, Болгария."""
    try:
        from . import i18n
        lang = LANG_REGION.get(i18n.current())
    except Exception:   # noqa: BLE001
        lang = None
    return {c for c in [lang, "BG", *countries] if c}


_RULES = None
_STRONG = re.compile("x^")   # виды номеров, которые берутся и без подписи (сильные и с особыми разделителями)


_STRONG_FOR = None


def id_rules() -> list:
    global _RULES, _STRONG, _STRONG_FOR
    if _RULES is None:
        _RULES = _rules()
    if _STRONG_FOR is not _RULES:
        _STRONG = re.compile("|".join("(?:%s)" % r.shape.pattern for r in _RULES if r.strong or r.spaced) or "x^")
        _STRONG_FOR = _RULES
    return _RULES


# --- подписи полей на 12 языках --------------------------------------------------------------------------------------
# field: name, birthdate, address, doc_number, phone; значение справа на той же строке (после подписи, «:» и «№»)
# или под подписью (анкета, колонка таблицы)
FIELD_LABELS = {
    "name": (
        # bg
        "Име", "Имена", "Фамилия", "Презиме", "Собствено име", "Три имена", "Име и фамилия", "Титуляр", "Получател",
        "Наредител", "Клиент", "Лице за контакт", "Превод от", "Превод към", "Плащане от",
        # договоры (слова владельца 30.11.2026): стороны, представители, подписи
        "Долуподписаният", "Долуподписаната", "Долуподписаният/ата", "Долуподписаните", "Представлявано от",
        "Представляван от", "Представлявана от", "В лицето на", "МОЛ", "Управител", "Гражданин", "Гражданка",
        "Гражданин РФ", "Гражданка РФ", "В лице", "Директор", "Генеральный директор", "Представитель", "Я",
        "Represented by", "Director", "Signed by", "Vertreten durch", "Représenté par", "Représentée par",
        "Representado por", "Representada por", "Rappresentato da", "Rappresentata da", "Reprezentowany przez",
        "Reprezentowana przez", "Temsilen", "В особі", "Громадянин", "Громадянка", "法定代表人",
        # ru
        "Имя", "Отчество", "ФИО", "Ф.И.О.", "Владелец", "Получатель", "Плательщик", "Перевод от", "Перевод для",
        "Контактное лицо",
        # en
        "Name", "Full name", "First name", "Last name", "Surname", "Given name", "Given names", "Forename",
        "Forenames", "Account holder", "Cardholder", "Card holder", "Customer", "Recipient", "Contact person",
        "Transfer from", "Transfer to", "Payment from", "Payee", "Patient",
        # de
        "Vorname", "Nachname", "Familienname", "Kontoinhaber", "Inhaber", "Empfänger", "Kunde", "Überweisung von",
        # fr
        "Nom", "Prénom", "Prénoms", "Nom de famille", "Titulaire", "Destinataire", "Virement de",
        # es
        "Nombre", "Apellido", "Apellidos", "Titular", "Destinatario", "Cliente", "Transferencia de",
        # it
        "Nome", "Cognome", "Intestatario", "Titolare", "Bonifico da",
        # pl
        "Imię", "Imiona", "Nazwisko", "Imię i nazwisko", "Właściciel", "Odbiorca", "Klient", "Przelew od",
        # pt
        "Apelido", "Sobrenome", "Nome completo", "Destinatário", "Transferência de",
        # tr
        "Ad", "Adı", "Soyad", "Soyadı", "Ad Soyad", "Adı Soyadı", "Hesap sahibi", "Alıcı", "Müşteri",
        # uk
        "Ім'я", "Прізвище", "По батькові", "ПІБ", "Власник", "Одержувач", "Отримувач", "Клієнт",
        # zh
        "姓名", "名字", "收件人", "户名", "客户", "联系人",
    ),
    "birthdate": (
        "Дата на раждане", "Роден на", "Родена на", "Роден", "Родена", "Дата рождения", "Родился", "Родилась",
        "Date of birth", "Birth date", "Birthdate", "Born", "Born on", "DOB", "D.O.B.", "Geburtsdatum", "Geboren am",
        "Geb.", "Date de naissance", "Né le", "Née le", "Fecha de nacimiento", "Nacido el", "Nacida el",
        "Data di nascita", "Nato il", "Nata il", "Data urodzenia", "Urodzony", "Urodzona", "Data de nascimento",
        "Nascido em", "Nascida em", "Doğum tarihi", "Дата народження", "Народився", "Народилася", "出生日期", "生日",
    ),
    "address": (
        "Адрес", "Адресът е", "Адресът", "С адрес", "Адрес на управление", "Седалище и адрес на управление",
        "Юридический адрес", "Почтовый адрес", "Фактический адрес", "Registered office", "Registered address", "Постоянен адрес", "Настоящ адрес", "Адрес за доставка",
        "Адрес за кореспонденция", "Адрес регистрации", "Адрес проживания", "Адрес доставки", "По адресу",
        "Место регистрации", "Место жительства", "Место проживания", "Место фактического проживания", "Юр. адрес",
        "Зарегистрирован по адресу", "Зарегистрирована по адресу", "Зарегистрированный по адресу",
        "Проживающий по адресу", "Проживающая по адресу", "Address", "Home address", "Delivery address",
        "Billing address", "Postal address", "Residential address", "of", "residing at", "living at", "Adresse", "Anschrift", "Wohnort",
        "Lieferadresse", "Domicile", "Adresse postale", "Dirección", "Domicilio", "Indirizzo", "Residenza",
        "Adres", "Adres zamieszkania", "Endereço", "Morada", "İkamet adresi", "Adresi", "Адреса",
        "Місце проживання", "Адреса проживання", "地址", "住址", "收货地址",
    ),
    "doc_number": (
        "л.к.", "л.к. №", "лк", "IK", "lk", "лична карта", "лична карта №", "л. к.", "паспорт", "паспорт №", "паспорт серия",
        "паспорт гражданина", "удостоверение личности", "passport no", "passport number", "passport",
        "ID card no", "ID card number", "ID no", "ID number", "identity card no", "document no", "document number",
        "Personalausweis", "Personalausweis-Nr", "Ausweisnummer", "Reisepass-Nr", "Passeport", "Passeport n°",
        "Carte d'identité n°", "Pasaporte", "Pasaporte n.º", "Passaporto", "Passaporto n.", "Carta d'identità n.",
        "Dowód osobisty", "Nr dowodu", "Nr paszportu", "Paszport", "Passaporte", "Passaporte n.º",
        "Pasaport", "Pasaport no", "Паспорт серії", "护照号码", "护照号", "серия", "паспорт серия", "серії",
        "серии", "паспорт серии", "паспорта серия", "паспорта серии",   # проверка 1.36.4, круг 2 (Б1)
    ),
    "issuer": (
        "выдан", "выдана", "кем выдан", "орган, выдавший", "издадена от", "издаден от", "issued by", "от",
        "authority", "ausgestellt von", "délivré par", "délivrée par", "expedido por", "rilasciato da", "wydany przez",
        "emitido por", "veren makam", "виданий", "ким виданий", "签发机关",
    ),
    "issue_date": (
        "издадена на", "издаден на", "дата на издаване", "дата выдачи", "когда выдан", "когда выдана", "issued on", "date of issue", "ausgestellt am",
        "délivré le", "délivrée le", "fecha de expedición", "rilasciato il", "data wydania", "data de emissão",
        "veriliş tarihi", "дата видачі",
    ),
    "dept_code": ("код подразделения", "код підрозділу"),
    "signature": ("Подпись", "Подпис", "Signature", "Signed", "Unterschrift", "Firma", "Podpis", "Assinatura", "İmza",
                  "Підпис", "签名", "签字", "Подпись владельца"),
    "phone": (
        "Тел", "Тел.", "Телефон", "Телефонът ми е", "Моб", "Мобилен", "GSM", "Мобильный", "Мой телефон", "Phone",
        "Tel", "Tel.", "Telephone", "Mobile", "Mob", "Mob.", "My number is", "Telefon", "Handy", "Téléphone",
        "Portable", "Teléfono", "Móvil", "Telefono", "Cellulare", "Telefone", "Telemóvel", "Celular", "Cep",
        "Телефон", "Моб.", "电话", "手机", "联系电话",
    ),
}
# после этих подписей перед именем бывает должность строчными («в лице генерального директора Иванова И. И.»)
ROLE_LABELS = {_phrase(x) for x in ("В лице", "В лицето на", "Represented by", "Представлявано от", "Представляван от",
                                     "Представлявана от", "В особі", "Vertreten durch", "Représenté par")}
# имя стоит ПЕРЕД этими словами: «Иванов Иван Иванович, именуемый в дальнейшем…», «Петя Петрова, ЕГН …»
NAME_BEFORE = tuple(norm(x) for x in ("именуем", "наричан", "hereinafter", "ЕГН", "ЛНЧ", "ИНН", "СНИЛС", "паспорт",
                                       "родена", "роден", "born", "дата", "л.к", "date", "National"))
COMPANY_FORMS = {norm(x) for x in ("ООО", "ЕООД", "ООД", "АД", "ЕАД", "АО", "ПАО", "ЗАО", "Ltd", "LLC", "GmbH", "Inc",
                                    "PLC", "SA", "SRL", "Sp", "AŞ", "ТОВ", "ПрАТ", "有限公司")}
# дата перед этими словами: «11.05.1973 года рождения», «1973 г. р.»
BIRTH_AFTER = {(norm("года"), norm("рождения")), (norm("г."), norm("р.")), (norm("г.р."),)}

# столбцы таблиц, где под заголовком имена людей (CRM, список клиентов)
NAME_COLUMNS = ("Клиент", "Клиенти", "Име", "Имя", "Клиенты", "ФИО", "Customer", "Name", "Full name", "Contact",
                "Kunde", "Client", "Cliente", "Klient", "Müşteri", "Клієнт", "ПІБ", "客户", "姓名")
GREETINGS = ("Здравейте", "Здравей", "Уважаеми", "Уважаема", "Скъпи", "Скъпа", "Здравствуйте", "Привет", "Уважаемый",
             "Уважаемая", "Дорогой", "Дорогая", "Hello", "Hi", "Dear", "Hallo", "Liebe", "Lieber", "Bonjour", "Cher",
             "Chère", "Hola", "Estimado", "Estimada", "Ciao", "Gentile", "Caro", "Cara", "Szanowny", "Szanowna",
             "Olá", "Prezado", "Prezada", "Merhaba", "Sayın", "Вітаю", "Шановний", "Шановна", "Привіт")


def _index(phrases) -> list:
    out = sorted({_phrase(p) for p in phrases if _phrase(p)}, key=lambda p: -len(p))
    return out


_FIELD_INDEX = None


def field_index():
    global _FIELD_INDEX
    if _FIELD_INDEX is None:
        _FIELD_INDEX = {k: _index(v) for k, v in FIELD_LABELS.items()}
        _FIELD_INDEX["_column"] = _index(NAME_COLUMNS)
        _FIELD_INDEX["_greet"] = _index(GREETINGS)
        every = set()
        for k, v in FIELD_LABELS.items():
            every |= set(_index(v))
        for r in id_rules():
            every |= set(r.labels)
        _FIELD_INDEX["_all"] = sorted(every, key=lambda p: -len(p))
    return _FIELD_INDEX


def phrase_at(norms, j, phrases):
    """Подпись, которая начинается с слова j: число слов или 0."""
    for p in phrases:
        if j + len(p) <= len(norms) and all(_edit_ok(norms[j + n], t) for n, t in enumerate(p)):
            return len(p)
    return 0


def phrase_ending(norms, k, phrases, gap: int = 2):
    """Подпись, кончающаяся не дальше чем за gap слов-заполнителей («№», «No.») до слова k: (начало, конец) или None."""
    for back in range(0, gap + 1):
        end = k - back
        if end <= 0:
            break
        if back and norms[end] not in FILLERS:
            break
        for p in phrases:
            s = end - len(p)
            if s >= 0 and all(_edit_ok(norms[s + n], t) for n, t in enumerate(p)):
                return s, end
    return None


# --- даты, имена, адреса ---------------------------------------------------------------------------------------------

_DATE_WORD = re.compile(r"^(?:\d{1,2}[./-]\d{1,2}[./-](?:19|20)\d\d|(?:19|20)\d\d[./-]\d{1,2}[./-]\d{1,2})г?\.?$")
_MONTHS = {norm(m) for m in (
    "January February March April May June July August September October November December Jan Feb Mar Apr Jun Jul "
    "Aug Sep Sept Oct Nov Dec января февраля марта апреля мая июня июля августа сентября октября ноября декабря "
    "януари февруари март април май юни юли август септември октомври ноември декември").split()}


def date_tokens(texts) -> int:
    """Сколько первых слов составляют дату («12.03.1985», «12 03 1985», «3 November 1985»): 0, если не дата."""
    if texts and _DATE_WORD.match(texts[0].rstrip(",;")):
        return 1
    if len(texts) >= 3:
        a, b, c = (t.rstrip(",;.") for t in texts[:3])
        if re.fullmatch(r"\d{1,2}", a) and re.fullmatch(r"(?:19|20)\d\d(?:г)?", c) and \
                (re.fullmatch(r"\d{1,2}", b) and 1 <= int(b) <= 12 or norm(b) in _MONTHS) and 1 <= int(a) <= 31:
            return 3
    return 0


def name_word(t: str) -> bool:
    if t.rstrip().endswith(":"):
        return False   # «Име:» подпись следующего поля, не имя
    if t.lstrip("(")[:1] in ("«", "„", "“", "\""):
        return False   # в кавычках название или роль («Резидента», «Пример Сервис»), а не имя человека
    t = t.strip(",;!?)(«»\"")
    if not t:
        return False
    if all("一" <= ch <= "鿿" for ch in t):
        return 2 <= len(t) <= 4
    if not t[0].isalpha() or not t[0].isupper():
        return False
    body = t.replace("-", "").replace("'", "").replace("’", "").rstrip(".")
    return body.isalpha() and (len(body) >= 2 or t.endswith("."))


def address_ok(text: str) -> bool:
    letters, digits = sum(ch.isalpha() for ch in text), sum(ch.isdigit() for ch in text)
    return letters >= 4 and digits >= 1 and len(text) >= 8 and not text.lstrip().startswith("(")


# адрес может начинаться со строчного сокращения: «гр. Варна», «г. Казань», «ул. …»
ADDRESS_STARTS = {norm(x) for x in ("гр.", "rp.", "r.", "г.", "ул.", "бул.", "пр.", "пр-т", "с.", "д.", "пл.", "кв.", "ж.к.", "обл.",
                                     "р-н", "пос.", "м.", "вул.", "c/", "via", "rue", "ul.", "str.", "av.", "calle")}
ADDRESS_STOPS = ("ИМЕНУЕМ", "НАРИЧАН", "HEREINAFTER", "THE", "ТЕЛ", "PHONE", "EMAIL", "EMAIL", "ИМЕЙЛ", "ЗАРЕГИСТРИР",
                 "ПАСПОРТ", "PASSPORT", "ЕГН", "ИНН", "СЕ", "SE")


# --- телефоны (phonenumbers) ---------------------------------------------------------------------------------------

LANG_REGION = {"bg": "BG", "ru": "RU", "en": "GB", "de": "DE", "fr": "FR", "es": "ES", "it": "IT", "pl": "PL",
               "pt": "PT", "tr": "TR", "uk": "UA", "zh": "CN"}


def regions(countries=()) -> list:
    """Страны, по правилам которых читается номер без «+»: страна языка интерфейса, переданные страны, Болгария
    (рынок по умолчанию), затем страны остальных языков интерфейса. Номер относится к первой стране, где он верен."""
    try:
        from . import i18n
        lang = LANG_REGION.get(i18n.current())
    except Exception:   # noqa: BLE001
        lang = None
    out = [lang] + [c for c in countries if c] + ["BG"] + list(LANG_REGION.values())
    return list(dict.fromkeys(c for c in out if c))


def _first_valid(raw: str, countries=()):
    for region in regions(countries):
        try:
            n = _pn.parse(raw, region)
        except Exception:   # noqa: BLE001
            continue
        if _pn.is_valid_number(n):
            return n
    return None


def phone_service(raw: str, countries=()) -> bool:
    """Номер горячей линии компании (бесплатный, платный, общий, единый: 0800 …, 8 800 …, 0700 …): True, если
    phonenumbers признаёт номер настоящим и такого вида. Без библиотеки False (как раньше: закрывается)."""
    if not HAVE_PHONENUMBERS or not raw.strip().lstrip("(").startswith(("+", "0", "8")):
        return False   # горячая линия в своей стране пишется с кодом выхода на межгород (0800, 8 800) или с «+»
    n = _first_valid(raw, countries)
    return n is not None and _pn.number_type(n) in (
        _pn.PhoneNumberType.TOLL_FREE, _pn.PhoneNumberType.PREMIUM_RATE, _pn.PhoneNumberType.SHARED_COST,
        _pn.PhoneNumberType.UAN)


def phone_valid(raw: str, countries=()) -> bool:
    """Настоящий личный номер по phonenumbers (первая страна из regions, где номер верен; не горячая линия)."""
    if not HAVE_PHONENUMBERS or not 7 <= len(re.sub(r"\D", "", raw)) <= 15:
        return False
    return _first_valid(raw, countries) is not None and not phone_service(raw, countries)


# --- замены распознавания внутри кандидата ---------------------------------------------------------------------------
OCR_DIGIT = {"O": "0", "o": "0", "I": "1", "l": "1", "|": "1", "S": "5", "s": "5"}
OCR_MAX = 2


def ocr_digits(s: str):
    """Строка с не больше чем OCR_MAX перепутанными знаками (O и 0, I и 1, S и 5) в цифры: (цифры, число замен) или
    None, если есть другие буквы."""
    out, n = [], 0
    for ch in s:
        if ch.isdigit():
            out.append(ch)
        elif ch in OCR_DIGIT:
            out.append(OCR_DIGIT[ch])
            n += 1
        else:
            return None
    return ("".join(out), n) if n <= OCR_MAX else None


# --- поиск по словам распознавания ---------------------------------------------------------------------------------

class Page:
    """Слова снимка для правил: подслова для подписей («ЕГН/ЛНЧ», «Тел.:»), строки, высоты."""

    def __init__(self, words):
        self.words = words
        self.subs = []    # [(номер слова, нормализованное подслово)]
        for i, w in enumerate(words):
            for piece in re.split(r"[/:]+", w.text):
                n = norm(piece)
                if n or piece.strip() in ("№", "#"):
                    self.subs.append((i, n))
        self.norms = [n for _i, n in self.subs]
        self._sub_words = [i for i, _n in self.subs]   # номера слов подслов по возрастанию: для отбора bisect
        self.labels = self._labels()
        self._lefts = None

    def near_left(self, x0: float, x1: float) -> list:
        """Номера слов с левым краем в [x0, x1] (по порядку слов), по отсортированному списку левых краёв."""
        import bisect
        if self._lefts is None:
            order = sorted((w.rect.left(), k) for k, w in enumerate(self.words) if getattr(w, "rect", None) is not None)
            self._lefts = ([x for x, _k in order], [k for _x, k in order])
        xs, ks = self._lefts
        return sorted(ks[bisect.bisect_left(xs, x0):bisect.bisect_right(xs, x1)])

    def sub_norms(self, a: int, b: int) -> tuple:
        """Нормализованные подслова слов с a по b включительно (подслова идут по порядку слов)."""
        import bisect
        return tuple(self.norms[bisect.bisect_left(self._sub_words, a):bisect.bisect_right(self._sub_words, b)])

    def h(self, i) -> float:
        r = getattr(self.words[i], "rect", None)
        return max(4.0, r.height()) if r is not None else 10.0

    def same_line(self, a, b) -> bool:
        return self.words[a].line == self.words[b].line

    def close(self, a, b, k=0.9) -> bool:
        """b стоит сразу за a на той же строке (просвет не больше k высоты строки)."""
        if not self.same_line(a, b):
            return False
        ra, rb = getattr(self.words[a], "rect", None), getattr(self.words[b], "rect", None)
        if ra is None or rb is None:
            return True
        return rb.left() - ra.right() <= k * max(ra.height(), rb.height())

    def _labels(self) -> list:
        """Подписи на странице: [(первое слово, последнее слово, поле или правило номера)]; самая длинная подпись
        с каждого места; слова подписи помечены (значением не бывают)."""
        idx = field_index()
        table = [(p, f) for f, ps in FIELD_LABELS.items() for p in idx[f]]
        table += [(p, r) for r in id_rules() for p in r.labels]
        table += [(p, "_column") for p in idx["_column"]] + [(p, "_greet") for p in idx["_greet"]]
        out, j = [], 0
        self.label_words = set()
        by_first, long_first = _label_table(table)
        while j < len(self.norms):
            best = None
            n0 = self.norms[j]
            cands = list(by_first.get(n0, ()))
            if len(n0) >= 5:
                for ft in _fuzzy_firsts(n0, len(table)):
                    cands += by_first[ft]
            cands.sort(key=lambda pf: -len(pf[0]))
            for p, f in cands:
                if best and len(p) < len(best[0]):
                    break
                if j + len(p) <= len(self.norms) and all(_edit_ok(self.norms[j + n], t) for n, t in enumerate(p)):
                    ws = [self.subs[j + n][0] for n in range(len(p))]
                    if all(self.same_line(ws[0], w) for w in ws):
                        best = (p, [f] if best is None else best[1] + [f], ws)
            if best:
                p, fields, ws = best
                out.append((ws[0], ws[-1], fields))
                self.label_words.update(ws)
                j += len(p)
            else:
                j += 1
        return out


_TABLE_CACHE = {}


def _label_table(table):
    """Подписи по первому слову: ({первое слово: [(подпись, поле)]}, [первые слова от 6 знаков для нечёткого сравнения])."""
    key = len(table)
    if key not in _TABLE_CACHE:
        by_first = {}
        for p, f in table:
            by_first.setdefault(p[0], []).append((p, f))
        _TABLE_CACHE[key] = (by_first, [ft for ft in by_first if len(ft) >= 6])
    return _TABLE_CACHE[key]


@functools.lru_cache(maxsize=16384)
def _fuzzy_firsts(n0: str, key: int) -> tuple:
    """Первые слова подписей (от 6 знаков), на которые слово n0 похоже с ошибкой распознавания."""
    _by_first, long_first = _TABLE_CACHE[key]
    # быстрый отсев: при одной-двух ошибках совпадает начало или конец слова
    return tuple(ft for ft in long_first if ft != n0 and abs(len(ft) - len(n0)) <= 2
                 and (ft[:2] == n0[:2] or ft[-2:] == n0[-2:] or ft[2:4] == n0[2:4]) and _edit_ok(n0, ft))


def _strip(t: str) -> str:
    return t.strip(" ,;:()[]«»\"'.")


def id_hits(page: Page, free, countries=()) -> list:
    """Номера с контрольными суммами: [(первое слово, последнее слово, правило, уверенность, подпись рядом)].
    free(слово): слово ещё не занято другой находкой."""
    words = page.words
    id_rules()
    label_end = {}   # последнее слово подписи -> правила этой подписи
    for a, b, fields in page.labels:
        for f in fields:
            if isinstance(f, IdRule):
                label_end.setdefault(b, []).append(f)
    out = []
    i = 0
    n = len(words)
    home = home_countries(countries)
    PAGE_BIKS.clear()
    for w in words:
        t = _strip(w.text)
        if re.fullmatch(r"04\d{7}", t):
            PAGE_BIKS.add(t)
    while i < n:
        if not free(i) or i in page.label_words or not any(ch.isdigit() for ch in words[i].text) and \
                not re.search(r"[A-Z]{2}", words[i].text):
            i += 1
            continue
        best = None
        labels = _labels_before(page, i, label_end)
        service = _service_before(page, i)
        last = i   # слова подряд вплотную, свободные: дальше кандидат не тянется
        while last + 1 < min(n, i + 6) and free(last + 1) and last + 1 not in page.label_words \
                and page.close(last, last + 1):
            last += 1
        for j in range(last, i - 1, -1):
            raw = " ".join(_strip(words[k].text) if k in (i, j) else words[k].text for k in range(i, j + 1)).strip()
            raw = raw.lstrip("№#").strip()
            compact = re.sub(r"[\s\-./]", "", raw).upper()
            if not 8 <= len(compact) <= 20 or not compact.isalnum():
                continue
            if not service and PAGE_BIKS and _RU_ACCOUNT.fullmatch(compact) and not any(r.field == "account" for r in labels):
                # счёт рядом с БИК и без распознанной подписи: «р\с» распознавание читает как попало (проба владельца
                # 30.11.2026); 20 цифр с началом расчётного или корреспондентского счёта на снимке с БИК это счёт
                acc = next((r for r in id_rules() if r.field == "account"), None)
                if acc is not None:
                    best = (i, j, acc, SURE if account_bik_ok(compact) else CHECK, False)
                    break
            if not labels and _STRONG.fullmatch(compact) is None:
                continue   # без подписи берутся только сильные виды: остальное не проверяем
            hit = _match(compact, raw, labels, service, home)
            if hit and hit[0].field == "account" and not (PAGE_BIKS and account_bik_ok(compact)):
                hit = (hit[0], CHECK)   # БИК на снимке нет или контрольная цифра по нему не сошлась: «проверьте»
            if hit:
                best = (i, j) + hit + (hit[0] in labels,)
                break
        if best:
            out.append(best)
            i = best[1] + 1
        else:
            i += 1
    return out


def _labels_before(page: Page, i: int, label_end) -> list:
    """Правила, чья подпись стоит прямо перед словом i (через слова-заполнители «№», «No.», «:»)."""
    words = page.words
    k = i - 1
    hops = 0
    while k >= 0 and page.same_line(k, i) and hops <= 2:
        if k in label_end:
            return label_end[k]
        t = norm(words[k].text)
        if t not in FILLERS and words[k].text.strip() not in (":", "-", "–", "—", "№", "#"):
            return []
        k -= 1
        hops += 1
    return []


# слова перед числом, после которых это служебный номер, а не личный (номер заказа, артикул, партия, накладная)
SERVICE_WORDS = {norm(w) for w in (
    "заказ заказа поръчка поръчката order orders invoice inv фактура счёт счет сметка receipt бон чек батч batch "
    "партида партия lot tracking трек товарителница накладная sku артикул ean isbn serial сериен серийный sn "
    "request заявка заявката ticket тикет ref reference референция build версия version job id uuid код code "
    "модел модель model bestellung commande pedido ordine zamówienie pedido sipariş замовлення 订单 договор договора "
    "договору договорът contract agreement письмо писмо letter parcel посылка пратка отправление пункт точка clause "
    "чл").split()}


# номер после этих слов на документе тоже не номер документа: договор, заказ, письмо, отправление
PAPER_SERVICE = {norm(w) for w in (
    "договор договора договору договорът contract agreement письмо писмо letter parcel посылка пратка отправление "
    "заказ заказа поръчка order invoice фактура счёт счет receipt tracking трек накладная товарителница").split()}


def _service_before(page: Page, i: int) -> bool:
    """Перед словом i на той же строке (до трёх слов) служебное слово: «Заказ № …», «Order No. …», «EAN …»."""
    k, hops = i - 1, 0
    while k >= 0 and page.same_line(k, i) and hops < 3:
        if norm(page.words[k].text) in SERVICE_WORDS:
            return True
        k -= 1
        hops += 1
    return False


def _match(compact: str, raw: str, labels: list, service: bool = False, home=None):
    """(правило, уверенность) или None. service: перед числом служебное слово, без подписи номер не берётся."""
    rules = id_rules()
    order = [r for r in labels if r in rules] + [r for r in rules if r not in labels]
    fx = ocr_digits(compact) if labels else None   # замены знаков только рядом с подписью
    for r in order:
        labelled = r in labels
        exact = r.shape.fullmatch(compact) is not None and r.check(compact)
        fixed = False
        if not exact and r.digits_only and labelled:
            fixed = fx is not None and fx[1] > 0 and r.shape.fullmatch(fx[0]) is not None and r.check(fx[0])
        if exact and labelled:
            return r, SURE
        if fixed and labelled:
            return r, CHECK
        cc = r.cc or (compact[:2] if r.tag == "VAT" else "")
        if exact and not service and (home is None or cc in home) and \
                (r.strong or (r.spaced is not None and r.spaced.fullmatch(raw.upper()))):
            return r, CHECK
    return None


def field_hits(page: Page, free, countries=(), only=None) -> list:
    """Значения рядом с подписями полей: [(поле, [номера слов], подпись)]; имена, даты рождения, адреса, номера
    документов, телефоны (с phonenumbers); столбец имён под заголовком таблицы; имя после приветствия."""
    words = page.words
    out = []
    used = set()

    def ok(k):
        return free(k) and k not in page.label_words and k not in used and words[k].text.strip()

    for a, b, fields in page.labels:
        if not free(a):
            continue   # подпись внутри узнанного документа или уже занята: её поле ищут правила документа
        fields = [f for f in fields if isinstance(f, str) and (only is None or f in only)]
        fields.sort(key=lambda f: f != "_column")   # «Клиент» заголовком столбца: сначала весь столбец
        if not fields:
            continue
        tag = " ".join(words[k].text for k in range(a, b + 1)).strip(" :")[:24]
        for field in fields:
            got = None
            if field == "_greet":
                got = _greeting(page, b, ok)
                field = "name"
            elif field == "_column":
                cells = _column(page, a, b, ok)
                for cell in cells:
                    out.append(("name", cell, tag))
                    used.update(cell)
                if cells:
                    break
                continue
            elif field == "signature":
                got = _signature(page, a, b, ok)
                if got:
                    area, decode = got
                    out.append(("signature", area, tag))
                    if decode:
                        out.append(("name", decode, tag))
                        used.update(decode)
                    break
                continue
            elif field == "issuer":
                if norm(words[a].text) == norm("от") and not (
                        (a == 0 or not page.same_line(a - 1, a)) and a > 0
                        and any(norm(words[j].text).startswith(norm("издаден")) for j in range(max(0, a - 12), a)
                                if page.same_line(j, a - 1))):
                    continue   # «от» только в начале строки после «…издадена на 14.03.2019 г.»
                got = _issuer(page, b, ok)
                if got:
                    for part in got:
                        out.append(("issuer" if part is got[0] else "issue_date", part, tag))
                        used.update(part)
                    break
                k = _cell_below(page, a, b, ok)   # таблица реквизитов: «Кем выдан:» и орган под подписью на 1-3 строках
                if k is not None and words[k].text[:1].isupper():
                    run = [k]
                    while run[-1] + 1 < len(words) and page.same_line(k, run[-1] + 1) and len(run) < 8 \
                            and ok(run[-1] + 1):
                        run.append(run[-1] + 1)
                    run = _cell_more(page, run, ok, 2)
                    out.append(("issuer", run, tag))
                    used.update(run)
                    break
                continue
            elif field == "address" and norm(words[a].text) == "OF" and a == b:
                # «John Smith, of 12 Example Road, …» (договор на английском): только после запятой, с номера дома
                # и слова с заглавной; «a term of 12 months» не адрес
                got = None
                k = a + 1
                if a > 0 and words[a - 1].text.rstrip().endswith(",") and k + 1 < len(words) \
                        and re.fullmatch(r"\d{1,4}[A-Za-z]?", words[k].text) and name_word(words[k + 1].text):
                    got = _take(page, field, k, ok, countries, True, True)
            else:
                role = page.sub_norms(a, b) in ROLE_LABELS
                got = _inline(page, field, b, ok, countries, role)
                if got is None and field == "doc_number" and _skel_series(tag):
                    got = _series(page, b, ok)   # «серии: 0312» отдельной строкой, номер строкой ниже
                if got is None and field in ("issue_date", "dept_code") and not _in_cell(page, a):
                    continue
                if got is None:
                    got = _below(page, field, a, b, ok, countries)
                if got and field == "name":
                    got = _cell_more(page, got, ok, 1, name_word, 2)
                elif got and field == "address":
                    # адрес в ячейке таблицы занимает до трёх строк: добираем недостающие
                    got = _cell_more(page, got, ok, max(0, 3 - len({words[k].line for k in got})))
            if got:
                out.append((field, got, tag))
                used.update(got)
                break
    if only is None or "name" in only:
        for run in _names_before(page, ok):
            out.append(("name", run, ""))
            used.update(run)
    if only is None:
        for run in _org_names(page, ok):
            out.append(("company_name", run, ""))
            used.update(run)
        for run in _amounts(page, ok):
            out.append(("amount", run, ""))
            used.update(run)
    if only is None or "name" in only:
        for run in _names_initials(page, ok):
            out.append(("name", run, ""))
            used.update(run)
    if only is None or "birthdate" in only:
        for run in _dates_before(page, ok):
            out.append(("birthdate", run, ""))
            used.update(run)
    return out


def _names_before(page: Page, ok) -> list:
    """Имя прямо перед запятой и словом-указателем («Иванов Иван Иванович, именуемый…», «Петя Петрова, ЕГН …»,
    «Olivia Sampleworth, born …»): 2-4 слова с заглавной, перед ними начало строки, «и», «между:», номер стороны
    («1.», «(2)») или запятая; название фирмы (ООО, ЕООД, Ltd) не имя."""
    words = page.words
    out = []
    for k in range(1, len(words)):
        n = norm(words[k].text)
        if not n or not any(n.startswith(t) for t in NAME_BEFORE) or not page.same_line(k - 1, k):
            continue
        if not words[k - 1].text.rstrip().endswith(","):
            continue
        run = []
        j = k - 1
        while j >= 0 and page.same_line(j, k) and len(run) < 4:
            t = words[j].text.rstrip(",")
            if not (ok(j) and name_word(t)) or (run and words[j].text.rstrip().endswith(",")):
                break
            run.insert(0, j)
            j -= 1
        if len(run) < 2:
            continue
        before = words[j].text.strip() if j >= 0 and page.same_line(j, k) else ""
        if before and not (re.fullmatch(r"\(?\d{1,2}[.)]", before) or norm(before) in ("И", "AND", "Я", "I")
                           or before.endswith((",", ":"))):
            continue
        if any(norm(words[i].text) in COMPANY_FORMS for i in range(max(0, run[0] - 2), k)):
            continue
        out.append(run)
    return out


_ORG_FORMS = frozenset("""ООО ОАО ЗАО ПАО АО НАО ИП НКО АНО ГУП МУП ФГУП ЕООД ООД ЕАД АД ЕТ ТОВ ПП ФОП ПРАТ
LTD LLC INC GMBH AG UG SARL SAS SRL SPA BV PLC OOO""".split())
# --- суммы на деловой бумаге (слова владельца 30.11.2026: сумма договора должна закрываться) ------------------------
_CURRENCY = frozenset("""РУБ РУБЛЕЙ РУБЛЯ РУБЛЬ РУБЛИ ₽ RUB RUR ЛВ ЛЕВА ЛЕВ ЛЕВОВЕ BGN EUR EURO ЕВРО € USD ДОЛЛАРОВ ДОЛЛАРА ДОЛЛАР
ДОЛАРА $ GBP £ PLN ZŁ ZL ZLOTYCH ГРН ГРИВЕН ГРИВНИ ГРИВЕНЬ UAH TL ₺ TRY CHF RON KZT ТЕНГЕ""".split())
_SUBUNITS = frozenset("КОП КОПЕЕК КОПЕЙКИ КОПЕЙКА СТ СТОТИНКИ СТОТИНКА ЦЕНТОВ ЦЕНТА CENTS CENT GR GROSZY КОПІЙОК КОПІЙКИ".split())
_TOTAL_WORDS = frozenset("ИТОГО ВСЕГО ИТОГ TOTAL ОБЩО GESAMT SUMME GESAMTBETRAG RAZEM ВСЬОГО РАЗОМ".split())
_NUM_HEAD = re.compile(r"\d{1,3}")
_NUM_GROUP = re.compile(r"\d{3}(?:[.,]\d{1,2})?")
_NUM_WHOLE = re.compile(r"\d{1,3}(?:[.,\u00a0]\d{3})*(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?")
_NUM_GLUED = re.compile(r"(?i)(?:[€$£₽₺]\d[\d.,]*|\d[\d.,]*(?:[€$£₽₺]|руб\.?|лв\.?|eur|usd|bgn|грн\.?))")


def _amounts(page: Page, ok) -> list:
    """Суммы с валютой на деловой бумаге (договор, счёт, акт: privacy.paper_page): [[слова]]. Берётся целиком число,
    сумма прописью в скобках, валюта и копейки: «45000 (сорок пять тысяч) рублей 00 копеек», «1 250,00 лв.»,
    «EUR 1 200», «1200€»; число после «Итого», «Всего», «Total» и без валюты. Количество дней, проценты, даты, номера
    пунктов и число без валюты не суммы. На обычных снимках (магазин, переписка) суммы не трогаются; сумма с прописью
    в скобках («45000 (сорок пять тысяч) рублей») берётся везде: так пишут только в договорах и расписках."""
    from .privacy import paper_page
    words = page.words
    n = len(words)
    if n < 3:
        return []
    paper = paper_page(words)   # без слов реквизитов берётся только сумма с прописью в скобках: так пишут в договорах

    def plain(k):
        return words[k].text.strip(" «»\"„“(),.;:").upper()

    def number_run(k):
        """Число с начала слова k: [слова] («45000», «80 000», «1 250,00») или None."""
        t = words[k].text.strip(" ,;:")
        if not _NUM_WHOLE.fullmatch(t.rstrip(".")) or _DATE_WORD.match(t.rstrip(",.;")):
            return None
        run = [k]
        if _NUM_HEAD.fullmatch(t):
            while run[-1] + 1 < n and ok(run[-1] + 1) \
                    and _NUM_GROUP.fullmatch(words[run[-1] + 1].text.strip(" ,;:").rstrip(".")):
                a, b = run[-1], run[-1] + 1
                if re.search(r"[.,]\d{1,2}$", words[a].text.strip(" ,;:").rstrip(".")):
                    break   # число с копейками закончено: «3 200,00» и «750,00» строкой ниже разные числа
                if not page.close(a, b, 0.8):
                    # перенос строки между разрядами в тексте: «…не более 12» и «500,00 рублей» строкой ниже
                    # (проверка 1.36.4, Ж13б и Ж14). Только в строке предложения (не меньше четырёх слов, число в ней
                    # последнее) и только с первого слова следующей строки: в таблице счёта «кол-во 12» и цена
                    # строкой ниже, столбец цен, «Страница 2» и сумма под ней не склеиваются
                    ra, rb = getattr(words[a], "rect", None), getattr(words[b], "rect", None)
                    if page.same_line(a, b) or ra is None or rb is None or len(run) > 1 \
                            or not 0 < rb.top() - ra.top() <= 2.6 * page.h(a) or rb.left() >= ra.left() \
                            or not (a >= 3 and page.same_line(a - 3, a)):
                        break
                run.append(b)
        return run

    def tail(j):
        """После числа (последнее слово j): необязательная сумма прописью в скобках, затем валюта и копейки:
        номер последнего слова суммы или None, если валюты нет."""
        c = j + 1
        if c < n and words[c].text.lstrip().startswith("("):
            e = c
            while e < min(n, c + 14) and not words[e].text.rstrip(" ,.;").endswith(")"):
                e += 1
            if e >= min(n, c + 14) or any(ch.isdigit() for q in range(c, e + 1) for ch in words[q].text):
                return None
            c = e + 1
        if c >= n or plain(c) not in _CURRENCY or not ok(c):
            return None
        end = c
        if end + 2 < n and re.fullmatch(r"\d{1,2}", words[end + 1].text.strip(" ,.;")) and plain(end + 2) in _SUBUNITS:
            end += 2
        return end
    out, k = [], 0
    while k < n:
        if not ok(k):
            k += 1
            continue
        t = words[k].text.strip(" ,;:")
        run = None
        if not paper:
            num = number_run(k)
            end = tail(num[-1]) if num and num[-1] + 1 < n and words[num[-1] + 1].text.lstrip().startswith("(") else None
            if end is not None and all(ok(q) for q in range(k, end + 1)):
                run = list(range(k, end + 1))
        elif _NUM_GLUED.fullmatch(t.rstrip(".")) and any(ch.isdigit() for ch in t):
            run = [k]   # «1200€», «$500», «45000руб.»
        elif plain(k) in _CURRENCY and k + 1 < n and ok(k + 1) and page.close(k, k + 1, 1.2):
            num = number_run(k + 1)   # «EUR 1 200», «€ 1 200,50»
            if num:
                run = [k] + num
        else:
            num = number_run(k)
            if num and words[num[-1]].text.rstrip().endswith(",") and num[-1] + 1 < n and ok(num[-1] + 1) \
                    and re.fullmatch(r"\d{2}", words[num[-1] + 1].text.strip(" .;:")) \
                    and not page.same_line(num[-1], num[-1] + 1):
                num = num + [num[-1] + 1]   # «12 500,» в конце строки и «00 руб.» на следующей (проверка 1.36.4, Ж13)
            if num:
                end = tail(num[-1])
                if end is not None and all(ok(q) for q in range(k, end + 1)):
                    run = list(range(k, end + 1))
                elif k > 0 and any(plain(q) in _TOTAL_WORDS for q in range(max(0, k - 3), k) if page.same_line(q, k)) \
                        and (len(num) > 1 or re.search(r"[.,]\d{2}$", t) or len(re.sub(r"\D", "", t)) >= 4) \
                        and not (len(num) == 1 and re.fullmatch(r"(?:19|20)\d\d", t.rstrip("."))):
                    run = num   # «Итого: 64 861,34» без валюты; «Всего в 2026 году» не сумма
                elif len(num) >= 2 and re.search(r",\d{2}$", words[num[-1]].text.strip(" .;:")):
                    # «250 000,00 ₽»: знак рубля распознавание читает как «?» или теряет (проверка 1.36.4, Ж12).
                    # Число с разрядами через пробел и двумя знаками после запятой на деловой бумаге это деньги
                    run = num
                    q = num[-1] + 1
                    if q < n and ok(q) and page.close(num[-1], q, 1.2) and words[q].text.strip() in ("?", "Р", "P", "₽", "р.", "p."):
                        run = num + [q]
        if run:
            out.append(run)
            k = run[-1] + 1
        else:
            k += 1
    return out


_PERSON_FORMS = frozenset(("ИП", "ЕТ", "ФОП"))   # предприниматель: после формы идёт имя человека
_BANK_STEMS = ("БАНК", "BANK", "ФИЛИАЛ", "ОТДЕЛЕНИ", "КЛОН ", "BRANCH")


def _org_names(page: Page, ok) -> list:
    """Название организации и банка на деловой бумаге (проба владельца 30.11.2026, реквизиты сторон: «ООО
    ПРОИЗВОДСТВЕННЫЙ ЦЕНТР «ПРИМЕР ПЛЮС»», «в Филиале № 1234 АО Пример Банк» оставались открытыми): [[слова]].
    Только на снимке со словами реквизитов (privacy.paper_page): «ООО Ромашка» в переписке не трогаем.
    Название: от слова правовой формы (ООО, АО, ЕООД, Ltd …) до конца строки или запятой и дальше по строкам ниже,
    пока идут слова заглавными или в кавычках (не больше двух строк). Банк: короткая строка со словом «банк»,
    «филиал», «отделение» целиком и строка под ней, если она продолжает название."""
    from .privacy import paper_page
    words = page.words
    n = len(words)
    if n < 6 or not paper_page(words):
        return []
    lines, cur = [], []
    for k in range(n):
        if cur and not page.same_line(cur[-1], k):
            lines.append(cur)
            cur = []
        cur.append(k)
    if cur:
        lines.append(cur)

    def plain(k):
        return words[k].text.strip(" «»\"„“(),.;:").upper()

    def capital(k):   # слово названия: заглавными, в кавычках или продолжение открытой кавычки
        t = words[k].text.strip(" (),.;:")
        core = t.strip("«»\"„“")
        return bool(core) and (t[:1] in "«\"„“" or t[-1:] in "»\"“" or (core.isupper() and any(ch.isalpha() for ch in core)))

    def below(prev, nxt):   # строка nxt сразу под строкой prev, от того же края, не подпись поля
        a, b = words[prev[0]], words[nxt[0]]
        if getattr(a, "rect", None) is None or getattr(b, "rect", None) is None:
            return False
        h = page.h(prev[0])
        return 0 <= b.rect.top() - a.rect.top() <= 2.6 * h and abs(b.rect.left() - a.rect.left()) <= 3 * h \
            and nxt[0] not in page.label_words and _in_cell(page, prev[0]) == _in_cell(page, nxt[0]) \
            and (not _in_cell(page, prev[0]) or a.line[2] == b.line[2])
    out, taken = [], set()
    for li, line in enumerate(lines):
        if any(k in taken for k in line):
            continue
        text = " ".join(words[k].text for k in line).upper()
        run = None
        if len(line) <= 8 and any(st in text + " " for st in _BANK_STEMS) and not any(k in page.label_words for k in line):
            run = [k for k in line if ok(k) and not (k == line[0] and plain(k) in ("В", "ВО", "IN", "AT", "ПРИ"))]
            if li + 1 < len(lines) and len(lines[li + 1]) <= 4 and below(line, lines[li + 1]) \
                    and all(ok(k) and not any(ch.isdigit() for ch in words[k].text) for k in lines[li + 1]) \
                    and (plain(line[-1]) in _ORG_FORMS or any(st in " ".join(words[k].text for k in lines[li + 1]).upper() + " "
                                                               for st in _BANK_STEMS)):
                run += lines[li + 1]
        else:
            for pos, k in enumerate(line):
                if plain(k) in _ORG_FORMS and words[k].text.strip(" «»\"„“(").isupper() and ok(k):
                    run = [k]
                    person = plain(k) in _PERSON_FORMS   # у предпринимателя название и есть его имя: 2-3 слова имени
                    for j in line[pos + 1:]:
                        if not ok(j) or not (capital(j) or person and len(run) <= 3 and name_word(words[j].text)):
                            break
                        run.append(j)
                        if words[j].text.rstrip().endswith((",", ";")):
                            break
                    if run[-1] == line[-1]:
                        prev = line
                        for nxt in lines[li + 1:li + 3]:
                            if not below(prev, nxt) or len(nxt) > 5 or not all(ok(j) and capital(j) for j in nxt):
                                break
                            run += nxt
                            prev = nxt
                    if len(run) < 2:
                        run = None
                    break
        if run and len(run) >= 2:
            out.append(run)
            taken.update(run)
    return out


_INITIALS = re.compile(r"[A-ZА-ЯЁ]\.\s?[A-ZА-ЯЁ]\.\)[,.;]?")


def _names_initials(page: Page, ok) -> list:
    """Расшифровка подписи в скобках отдельной строкой: «(Шаблонов Р.Э.)», фамилия и инициалы (проба владельца
    30.11.2026: фамилия директора под названием фирмы оставалась открытой). Инициалы слитно или через пробел
    («(Тестова М. И.)»). Только в конце строки и не больше трёх слов перед скобкой («Директор ____ (…)»): «как показано
    ранее (Иванов И.И.), метод…» и «Иванов И.И.» в тексте статьи не трогаем (проверка 1.36.4, круги 9 и 10)."""
    words = page.words
    out = []
    n = len(words)
    for k in range(n - 1):
        t = words[k].text
        if not (t.startswith("(") and len(t) >= 4 and name_word(t[1:]) and ok(k)):
            continue
        if k > 3 and page.same_line(k - 4, k):
            continue   # перед скобкой в строке больше трёх слов: это предложение, а не «Директор ____ (…)»
        run = None
        if ok(k + 1) and page.close(k, k + 1, 1.2):
            if _INITIALS.fullmatch(words[k + 1].text.strip()):
                run = [k, k + 1]
            elif k + 2 < n and ok(k + 2) and page.close(k + 1, k + 2, 1.2) \
                    and re.fullmatch(r"[A-ZА-ЯЁ]\.", words[k + 1].text.strip()) \
                    and re.fullmatch(r"[A-ZА-ЯЁ]\.\)[,.;]?", words[k + 2].text.strip()):
                run = [k, k + 1, k + 2]
        if run and not (run[-1] + 1 < n and page.same_line(run[-1], run[-1] + 1)):
            out.append(run)
    return out


def _dates_before(page: Page, ok) -> list:
    """Дата рождения перед «года рождения», «г. р.»: «11.05.1973 года рождения», «16 08 1979 года рождении» (окончание
    слова распознавание путает)."""
    words = page.words
    out = []
    for k in range(1, len(words)):
        if not page.same_line(k - 1, k):
            continue
        nxt = [norm(words[k + q].text) for q in range(2) if k + q < len(words) and page.same_line(k, k + q)]
        birth = (len(nxt) == 2 and nxt[0] == norm("года") and nxt[1].startswith(norm("рожд"))) \
            or tuple(nxt[:2]) in BIRTH_AFTER or tuple(nxt[:1]) in BIRTH_AFTER
        if not birth:
            continue
        if ok(k - 1) and _DATE_WORD.match(words[k - 1].text.rstrip(",")):
            out.append([k - 1])
        elif k >= 3 and all(ok(j) and page.same_line(j, k) for j in range(k - 3, k)) \
                and date_tokens([words[j].text for j in range(k - 3, k)]) == 3:
            out.append(list(range(k - 3, k)))
    return out

def _signature(page: Page, a: int, b: int, ok):
    """Подпись (росчерк) правее подписи поля «Подпись», «Подпис», «Signature»: (область без слов, [расшифровка]) или
    None. Только когда подпись поля в начале строки или с двоеточием, а дальше в строке пусто, «____» или расшифровка
    в скобках или между «/»: «Полета: Фамилия · Подпис» в инструкции не подпись."""
    words = page.words
    lab = getattr(words[a], "rect", None)
    if lab is None:
        return None
    h = page.h(a)
    first = a == 0 or not page.same_line(a - 1, a) or words[a - 1].rect.right() < lab.left() - 4 * h
    colon = words[b].text.rstrip().endswith(":")
    if not (first or colon):
        return None
    rest = [k for k in range(b + 1, len(words)) if page.same_line(b, k)]
    decode = []
    other = []
    junk = []
    for k in rest:
        t = words[k].text.strip()
        if re.fullmatch(r"[_.\-–—]+", t):
            continue
        if t.startswith(("(", "/")) or decode and not words[decode[-1]].text.rstrip().endswith((")", "/")):
            if ok(k):
                decode.append(k)
            continue
        if not decode and _scribble(t):
            junk.append(k)   # росчерк подписи, прочитанный распознаванием как «и», «2», «~S/N»
            continue
        other.append(k)
        break
    if other:
        return None
    if not decode:   # расшифровка строкой ниже: «(Р. Примерова)» под подписью
        k = (rest[-1] if rest else b) + 1
        below = [j for j in range(k, min(len(words), k + 4)) if not page.same_line(b, j)]
        if below and words[below[0]].text.lstrip().startswith("(") and \
                abs(words[below[0]].rect.top() - lab.bottom()) < 3.5 * h:
            for j in below:
                if not page.same_line(below[0], j) or not ok(j):
                    break
                decode.append(j)
                if words[j].text.rstrip().endswith(")"):
                    break
    decode = [k for k in decode if name_word(words[k].text.strip("()/ ,"))]
    x0 = words[b].rect.right() + 0.3 * h
    same = [k for k in decode if page.same_line(b, k)]
    x1 = words[same[0]].rect.left() - 0.2 * h if same else x0 + 12 * h
    if junk:
        x1 = max(x1, max(words[k].rect.right() for k in junk) + 0.3 * h)
    # соседняя ячейка таблицы и строки над и под подписью не закрываются (реквизиты сторон, 30.11.2026: область
    # подписи заходила на соседнюю колонку и на телефон строкой выше)
    skip = set(rest) | set(decode) | set(range(a, b + 1))
    top, bottom = lab.top() - 1.2 * h, lab.bottom() + 1.2 * h
    for k, w in enumerate(words):
        r = getattr(w, "rect", None)
        if r is None or k in skip or re.fullmatch(r"[_.\-–—]+", w.text.strip()):
            continue
        if r.left() > x0 + 3 * h and r.left() < x1 and r.bottom() > lab.top() and r.top() < lab.bottom():
            x1 = r.left() - 0.3 * h   # слово той же строки правее: дальше другая ячейка
    for k, w in enumerate(words):
        r = getattr(w, "rect", None)
        if r is None or k in skip or r.right() <= x0 or r.left() >= x1 or re.fullmatch(r"[_.\-–—]+", w.text.strip()):
            continue
        if r.bottom() <= lab.top() + 0.2 * h:
            top = max(top, r.bottom() + 0.1 * h)
        elif r.top() >= lab.bottom() - 0.2 * h:
            bottom = min(bottom, r.top() - 0.1 * h)
    if x1 - x0 < 3 * h or bottom - top < lab.height():
        return None
    from PyQt6.QtCore import QRectF
    area = QRectF(x0, top, x1 - x0, bottom - top)
    return area, decode


def _scribble(t: str) -> bool:
    """Слово-соринка из росчерка подписи: до двух букв или цифр, или почти без букв («~S/N\\N»)."""
    al = sum(ch.isalnum() for ch in t)
    return al <= 2 or al < 0.6 * len(t)


def _issuer(page: Page, b: int, ok):
    """Кем выдан документ: слова до конца строки или до запятой (не больше 8), и дата выдачи сразу за ними или в
    начале следующей строки: [[слова органа], [дата]] или None."""
    words = page.words
    start = _value_start(page, b, ok)
    if start is None:
        return None
    first_date = None
    if _DATE_WORD.match(words[start].text.rstrip(",.;")):
        # «выдан 12.03.2015 ОВД района …», «выдан 12.03.2015 г. ОВД …»: дата перед органом (проверка 1.36.4, Ж3)
        first_date = [start]
        start += 1
        if start < len(words) and page.same_line(first_date[0], start) and norm(words[start].text) in ("Г", "ГОДА"):
            start += 1
        if start >= len(words) or not page.same_line(first_date[0], start) or not ok(start):
            return None
    run = []
    k = start
    while k < len(words) and page.same_line(start, k) and len(run) < 8 and ok(k):
        if _DATE_WORD.match(words[k].text.rstrip(",.;")):
            break
        run.append(k)
        if words[k].text.rstrip().endswith((",", ";")):
            break
        k += 1
    if not run or sum(ch.isalpha() for i in run for ch in words[i].text) < 3 or \
            not words[run[0]].text.lstrip("«\"„(")[:1].isupper():
        return None   # «Доверенность выдана сроком на 1 год»: после «выдана» не орган
    out = [run]
    if first_date:
        out.append(first_date)
        return out
    nxt = run[-1] + 1
    if nxt < len(words) and ok(nxt) and _DATE_WORD.match(words[nxt].text.rstrip(",.;г")):
        out.append([nxt])
    return out


def _value_start(page: Page, b: int, ok):
    """Первое слово значения справа от подписи на той же строке (через «:», «№»): номер или None."""
    words = page.words
    k = b + 1
    hops = 0
    while k < len(words) and page.same_line(b, k) and hops <= 2:
        t = words[k].text.strip()
        if norm(t) in FILLERS and t not in ("Е", "е", "E") or t in (":", "-", "–", "—", "№", "#"):
            k += 1
            hops += 1
            continue
        r0, r1 = getattr(words[k - 1], "rect", None), getattr(words[k], "rect", None)
        if r0 is not None and r1 is not None and r1.left() - r0.right() > 4 * page.h(b):
            return None   # другая колонка
        return k if ok(k) else None
    return None


def _take(page: Page, field, start, ok, countries, colon: bool, inline: bool, role: bool = False):
    """Слова значения поля от start по строке: [номера] или None."""
    words = page.words
    line = []
    k = start
    while k < len(words) and page.same_line(start, k) and len(line) < 12:
        if k != start and not page.close(line[-1], k, 3.0):
            break
        if not ok(k):
            break
        line.append(k)
        k += 1
    if not line:
        return None
    texts = [words[k].text for k in line]
    if field in ("birthdate", "issue_date"):
        n = date_tokens(texts)
        return line[:n] if n else None
    if field == "dept_code":
        t = texts[0].rstrip(",.;")
        return line[:1] if re.fullmatch(r"\d{3}-?\d{3}", t) else None
    if field == "name":
        run = []
        skip = 0
        if role:   # «в лице генерального директора Иванова И. И.»: должность строчными пропускается
            while skip < min(3, len(texts) - 1) and texts[skip][:1].islower():
                skip += 1
        for k, t in zip(line[skip:], texts[skip:]):
            if not name_word(t) or k in page.label_words:
                break
            run.append(k)
            if t.rstrip()[-1:] in ",;!?" or len(run) >= 4:
                break
        need = 1 if (colon or not inline) else 2
        if len(run) >= need and not (len(run) == 1 and len(texts[0].strip(",.;:")) < 2):
            return run
        return None
    if field == "address":
        run = []
        for k, t in zip(line, texts):
            n = norm(t)
            if run and any(n.startswith(norm(s)) for s in ADDRESS_STOPS) and len(n) >= 2:
                break
            run.append(k)
            if t.rstrip().endswith(";") or t.rstrip().endswith(")"):
                break
        while run and norm(words[run[-1]].text) in ("И", "AND", "ЗА"):
            run.pop()
        text = " ".join(words[k].text for k in run)
        first = words[run[0]].text.lstrip("„\"«(") if run else ""
        if run and not address_ok(text) and _in_cell(page, run[0]) and run[-1] == line[-1]:
            # ячейка таблицы реквизитов: адрес на двух-трёх коротких строках, целиком он виден только вместе
            more = _cell_more(page, run, ok, 2)
            if len(more) > len(run) and address_ok(" ".join(words[k].text for k in more)):
                run, text = more, " ".join(words[k].text for k in more)
        if not (run and address_ok(text)) or not (first[:1].isdigit() or first[:1].isupper()
                                                 or norm(first) in ADDRESS_STARTS):
            return None   # «Адреса и реквизиты сторон»: после подписи не адрес
        # длинный адрес с переносом: строка кончилась запятой, следующая начинается не подписью и не стоп-словом
        k = run[-1] + 1
        if run[-1] == line[-1] and words[run[-1]].text.rstrip().endswith(",") and k < len(words) \
                and not page.same_line(run[-1], k):
            more = []
            while k < len(words) and page.same_line(run[-1] + 1, k) and len(more) < 8 and ok(k):
                n = norm(words[k].text)
                if any(n.startswith(norm(s)) for s in ADDRESS_STOPS) and len(n) >= 2:
                    break
                more.append(k)
                if words[k].text.rstrip().endswith((";", ")")):
                    break
                k += 1
            if more and any(ch.isdigit() for i in more for ch in words[i].text):
                run += more
        return run
    if field == "doc_number":
        for m in range(min(4, len(line)), 0, -1):
            raw = " ".join(_strip(words[k].text).lstrip("№#") for k in line[:m]   # «номер» как «№»; «№456789» слитно
                           if words[k].text.strip() not in ("№", "No", "No.", "N") and words[k].text.strip(" :.").lower() != "номер")
            compact = re.sub(r"[\s\-./]", "", raw).upper()
            if re.fullmatch(r"(?:[A-ZА-Я]{1,2})?\d{6,10}", compact) and not _DATE_WORD.match(raw) \
                    and sum(ch.isdigit() for ch in compact) >= 6 \
                    and all(page.close(a, b, 1.2) for a, b in zip(line, line[1:m])):
                return line[:m]
        return None
    if field == "phone":
        for m in range(min(5, len(line)), 0, -1):
            raw = " ".join(_strip(words[k].text) for k in line[:m])
            if re.fullmatch(r"[\d\s()+\-]{7,}", raw) and phone_valid(raw, countries):
                return line[:m]
        return None
    return None


def _inline(page: Page, field, b, ok, countries, role=False):
    start = _value_start(page, b, ok)
    words = page.words
    colon = words[b].text.rstrip().endswith(":") or (b + 1 < len(words) and words[b + 1].text.strip() == ":")
    if start is not None:
        got = _take(page, field, start, ok, countries, colon, True, role)
        if got:
            return got
    if field == "address" and (b + 1 >= len(words) or not page.same_line(b, b + 1)) \
            and not words[b].text.rstrip().endswith((".", ";", "!", "?")):
        # «зарегистрирована по адресу:» в конце строки: адрес на следующей строке, с её начала («…ЕГН и адрес.» конец
        # предложения, «5.1. Споровете…» номер пункта: не адрес)
        k = b + 1
        if k < len(words) and ok(k) and not re.fullmatch(r"\(?\d+(?:\.\d+)*[.)]?", words[k].text):
            return _take(page, field, k, ok, countries, True, True)
    return None


def _skel_series(tag: str) -> bool:
    return tag.strip(" :.").lower() in ("серия", "серии", "серії", "паспорт серия", "паспорт серии")


def _series(page: Page, b: int, ok):
    """Серия паспорта отдельно от номера («серии: 0312», «серия 03 12»): четыре цифры одним словом или двумя по две."""
    k = _value_start(page, b, ok)
    if k is None:
        return None
    words = page.words
    t = words[k].text.strip(" ,.;")
    if re.fullmatch(r"\d{4}", t):
        return [k]
    if re.fullmatch(r"\d{2}", t) and k + 1 < len(words) and page.close(k, k + 1, 1.2) and ok(k + 1) \
            and re.fullmatch(r"\d{2}", words[k + 1].text.strip(" ,.;")):
        return [k, k + 1]
    return None


def _in_cell(page: Page, k) -> bool:
    """Слово стоит в ячейке таблицы, разложенной по колонкам (privacy.table_columns)."""
    line = page.words[k].line
    return isinstance(line, tuple) and len(line) == 3 and line[0] == "col"


def _cell_more(page: Page, run, ok, lines: int, check=None, limit: int = 8) -> list:
    """Продолжение значения в ячейке таблицы (реквизиты сторон: «ФИО Примерова Ирина» и отчество строкой ниже, адрес
    на двух-трёх строках): следующие строки той же колонки сразу под значением, пока не началась подпись другого
    поля. Только когда значение дошло до конца своей строки; не больше lines строк."""
    words = page.words
    run = list(run)
    for _ in range(lines):
        last, k = run[-1], run[-1] + 1
        if not _in_cell(page, last) or k >= len(words) or page.same_line(last, k) or not _in_cell(page, k):
            break
        if words[k].line[2] != words[last].line[2] \
                or words[k].rect.top() - words[last].rect.bottom() > 1.5 * page.h(last) \
                or words[k].rect.top() < words[last].rect.top():
            break
        more = []
        while k < len(words) and page.same_line(last + 1, k) and len(more) < limit:
            if k in page.label_words or not ok(k) or (check is not None and not check(words[k].text)) \
                    or set(words[k].text) <= set("_-–—."):
                break
            more.append(k)
            k += 1
        if not more:
            break
        run += more
        if k < len(words) and page.same_line(more[-1], k):
            break   # строка взята не целиком: дальше другое
    return run


def _cell_below(page: Page, a, b, ok):
    """Первое слово значения под подписью в ячейке таблицы («Кем выдан:», пустая строка, значение) или None."""
    words = page.words
    lab = getattr(words[a], "rect", None)
    if lab is None or not _in_cell(page, a):
        return None
    k = b + 1
    if k < len(words) and page.same_line(b, k):
        return None
    h = page.h(a)
    if k >= len(words) or not _in_cell(page, k) or words[k].line[2] != words[a].line[2] or not ok(k) \
            or k in page.label_words or not lab.bottom() - 0.3 * h <= words[k].rect.top() <= lab.bottom() + 2.6 * h \
            or set(words[k].text) <= set("_-–—."):
        return None
    return k


def _below(page: Page, field, a, b, ok, countries):
    """Значение под подписью (анкета: подпись над полем ввода)."""
    words = page.words
    lab = getattr(words[a], "rect", None)
    if lab is None:
        return None
    h = page.h(a)
    k = b + 1
    while k < len(words) and k in page.label_words and page.same_line(b, k):
        k += 1   # «Дата рождения/Date of birth»: подпись на втором языке справа
    if k < len(words) and page.same_line(b, k) and words[k].rect.left() - words[k - 1].rect.right() < 4 * h:
        return None   # справа на той же строке текст: это не подпись над полем
    cands = [k for k in page.near_left(lab.left() - 1.0 * h, lab.left() + 3.0 * h) if ok(k)
             and lab.bottom() - 0.3 * h <= words[k].rect.top() <= lab.bottom() + 2.6 * h]
    if not cands:
        return None
    k = min(cands, key=lambda k: (words[k].rect.top(), words[k].rect.left()))
    return _take(page, field, k, ok, countries, True, False)


def _column(page: Page, a, b, ok) -> list:
    """Имена в столбце под заголовком таблицы («Клиент», «Customer»): ячейки с тем же левым краем ниже заголовка, не
    меньше двух подряд похожих на имя (2-4 слова с заглавной); [[номера слов]]."""
    words = page.words
    head = getattr(words[a], "rect", None)
    if head is None or words[b].text.rstrip().endswith(":"):
        return []
    h = page.h(a)
    lines = {}
    for k in page.near_left(head.left() - 1.5 * h, head.left() + 1.5 * h):
        w = words[k]
        if w.rect.top() < head.bottom() - 0.2 * h:
            continue
        lines.setdefault(w.line, []).append(k)
    cells = []
    last = head.bottom()
    for line in sorted(lines.values(), key=lambda ks: words[ks[0]].rect.top()):
        top = words[line[0]].rect.top()
        if top - last > 4 * h:
            break
        k = line[0]
        run = [k]
        while run[-1] + 1 < len(words) and page.close(run[-1], run[-1] + 1, 1.2) and len(run) < 4:
            run.append(run[-1] + 1)
        if all(ok(x) and name_word(words[x].text) for x in run) and 2 <= len(run) <= 4:
            cells.append(run)
            last = max(words[x].rect.bottom() for x in run)
        else:
            break
    return cells if len(cells) >= 2 else []


def _greeting(page: Page, b, ok):
    """Имя после приветствия: «Здравейте, Елена,», «Hello Jane,», «Dear Mr Smith,»: 1-2 слова с заглавной, после них
    запятая, «!» или конец строки."""
    words = page.words
    if words[b].text.rstrip()[-1:] in "!.?":
        return None
    k = b + 1
    run = []
    while k < len(words) and page.same_line(b, k) and len(run) < 3:
        t = words[k].text
        if not (ok(k) and name_word(t)):
            break
        run.append(k)
        if t.rstrip()[-1:] in ",!":
            return run if len(run) <= 2 or norm(words[run[0]].text) in ("MR", "MRS", "MS", "DR") else None
        k += 1
    if run and len(run) <= 2 and (k >= len(words) or not page.same_line(b, k)):
        return run
    return None


def selfcheck_line() -> str:
    """Строка самопроверки сборки (--selfcheck): python-stdnum и phonenumbers в сборке и работают (модули стран и
    данные регионов подгружаются по имени, без --collect-submodules их в сборке нет). Вымышленные номера."""
    parts = []
    if HAVE_STDNUM:
        try:
            from stdnum.pl import pesel
            ok = pesel.is_valid("90010112349") and egn_ok("8508071127")
            parts.append(f"stdnum {stdnum.__version__} ({'ok' if ok else 'FAILED'})")
        except Exception as exc:   # noqa: BLE001
            parts.append(f"stdnum FAILED ({type(exc).__name__})")
    if HAVE_PHONENUMBERS:
        try:
            ok = phone_service("0800 000 0000", ("GB",)) and _pn.is_valid_number(_pn.parse("+359 88 123 4567", None))
            parts.append(f"phonenumbers {_pn.__version__} ({'ok' if ok else 'FAILED'})")
        except Exception as exc:   # noqa: BLE001
            parts.append(f"phonenumbers FAILED ({type(exc).__name__})")
    return "privacy-rules: " + (" ".join(parts) if parts else "built-in only")
