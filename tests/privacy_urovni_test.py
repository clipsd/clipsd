# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""1.36.4 (план поиска личных данных, шаг 4): три уровня находок, понятные названия строк документа, группы мест.

Проверяется: privacy.level по таблице LEVEL_RULES (у каждого вида правило; «Скрыто», «Скрыто, проверьте»,
«Предположение, не скрыто»; незакрытое только предположение, как Finding.hide_by_default); названия строк документа
словами («Фамилия», «Срок действия», «Номер доступа к чипу», «Дата рождения»), а не метками («PASSPORT», «4b.», «№»)
и не прочитанным текстом подписи; вид поля по подписи на разных языках (privacy._label_field); панель: группы мест
документа свёрнуты, «N мест на снимке», общий выбор «скрыть/открыть», «По-разному», наведение на группу подсвечивает
все её места, наведение на место на снимке подсвечивает группу (свёрнутую) или строку (раскрытую), щелчок раскрывает
группу; пометка «Скрыто, проверьте» и раздел «Предположения»; «Скрыто: N из M»; два документа далеко друг от друга:
подзаголовки «Документ 1/2»; 12 языков без обрезки кнопок. Все данные вымышленные.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/privacy_urovni_test.py
"""
import tmpclean  # noqa: F401
import os
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
tmp = tempfile.mkdtemp(prefix="clipsd-urovni-")
for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
    os.environ[name] = os.path.join(tmp, name)
os.environ["HOME"] = tmp
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("CLIPSD_LANG", None)
os.environ["CLIPSD_MODULES_DIR"] = os.path.join(here, "output", "no-modules")

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QEnterEvent, QFont, QFontMetricsF, QImage, QPainter  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel  # noqa: E402

qapp = QApplication(sys.argv)
qapp.setQuitOnLastWindowClosed(False)
from clipshot import app as appmod, i18n, ocr, privacy  # noqa: E402
from clipshot import privacy_ui as pu  # noqa: E402
from clipshot.editor import EditorWindow  # noqa: E402
from clipshot.i18n import tr  # noqa: E402

failures = []


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def settle(n=6):
    for _ in range(n):
        qapp.processEvents()
        QTest.qWait(10)


def words_of(lines, cw=9.0, lh=18.0, x0=100.0, y0=100.0):
    out = []
    for n, line in enumerate(lines):
        col = 0
        if isinstance(line, tuple):
            col, line = line
        for tok in line.split(" "):
            if tok:
                out.append(ocr.Word(tok, QRectF(x0 + col * cw, y0 + n * lh * 1.5, len(tok) * cw, lh), (0, n)))
            col += len(tok) + 1
    return ocr.layout(out)


def W(spec, line0=0, dx=0, dy=0):
    return [ocr.Word(t, QRectF(x + dx, y + dy, w, h), (line0, n)) for n, (t, x, y, w, h) in enumerate(spec)]


def passport(dx=0, dy=0):
    """Страница паспорта РФ (как в privacy_doc_test), вымышленные данные."""
    s, b = 13, 19
    spec = [("РОССИЙСКАЯ", 190, 600, 110, b), ("ФЕДЕРАЦИЯ/RUSSIAN", 305, 600, 190, b), ("FEDERATION", 500, 600, 110, b),
            ("ПАСПОРТ/PASSPORT", 134, 630, 106, s), ("Тип/Type", 283, 630, 52, s),
            ("P", 302, 650, 14, b), ("RUS", 402, 650, 36, b), ("12", 505, 650, 22, b), ("3456789", 535, 650, 80, b),
            ("Фамилия/Surname", 282, 676, 90, s), ("ТЕСТОВА", 282, 694, 80, b), ("TESTOVA", 282, 718, 80, b),
            ("Имя/Given", 282, 744, 52, s), ("names", 339, 744, 32, s), ("МАРИЯ", 280, 762, 60, b), ("ИВАНОВНА", 346, 762, 96, b),
            ("Дата", 280, 790, 24, s), ("рождения/Date", 308, 790, 70, s), ("of", 382, 790, 10, s), ("birth", 396, 790, 26, s),
            ("01.02.1990", 279, 808, 84, b), ("Ж/F", 278, 836, 40, b), ("ГОРОД", 410, 836, 62, b), ("ОБРАЗЕЦ", 478, 836, 84, b),
            ("Дата", 280, 864, 24, s), ("выдачи/Date", 308, 864, 60, s), ("of", 372, 864, 10, s), ("issue", 386, 864, 28, s),
            ("Орган/Authority", 522, 864, 90, s), ("20.09.2014", 279, 882, 84, b), ("ФМС", 522, 882, 36, b), ("12345", 562, 882, 50, b),
            ("Дата", 280, 910, 24, s), ("окончания/Date", 308, 910, 76, s), ("of", 388, 910, 10, s),
            ("expiry", 402, 910, 32, s), ("Подпись", 521, 910, 40, s), ("владельца/Holder's", 565, 910, 96, s),
            ("signature", 665, 910, 50, s), ("03.04.2030", 279, 928, 84, b),
            ("PNRUSTESTOVA<<MARIIA<IVANOVNA<<<<<<<<<<<<<<<<", 140, 975, 560, b),
            ("1234567897RUS9002012F3004038<<<<<<<<<<<<<<06", 140, 1000, 560, b)]
    return W(spec, 0, dx, dy)


def permit(dx=0, dy=0):
    """Вид на жительство (как в privacy_doc_test), вымышленные данные."""
    spec = [("BGR", 53, 397, 84, 36)] + [(t, 266 + 44 * k, 385, 22, 35) for k, t in enumerate("ZX12345")] \
        + [("67", 574, 385, 44, 35), ("ZX1234567", 60, 428, 106, 24),
           ("Мария", 268, 475, 61, 20), ("TESTOVA", 269, 489, 68, 18), ("Maria", 269, 502, 60, 21),
           ("DATE", 547, 513, 26, 19), ("OF", 580, 513, 13, 19), ("BIRTH", 599, 513, 33, 19),
           ("M/M", 269, 534, 37, 18), ("UTO", 356, 530, 102, 23),
           ("01", 505, 526, 22, 24), ("02", 539, 526, 23, 24), ("1990", 573, 526, 46, 24),
           ("TYPE", 355, 551, 22, 17), ("OF", 383, 551, 10, 17), ("PERMIT", 399, 551, 33, 17),
           ("EXPIRY", 566, 546, 69, 20), ("03", 507, 561, 22, 23), ("04", 541, 561, 23, 23), ("2030", 575, 561, 46, 23),
           ("PROLONGED", 269, 599, 84, 19), ("RESIDENCE", 362, 599, 85, 19), ("654321", 530, 684, 117, 32),
           ("RESIDENCE", 268, 721, 87, 22), ("PERMIT", 365, 721, 59, 22)]
    return W(spec, 1, dx, dy)


def text_lines(lines, x0, y0, key=10):
    font = QFont("DejaVu Sans")
    font.setPixelSize(18)
    fm = QFontMetricsF(font)
    out, y = [], y0
    for li, line in enumerate(lines):
        x = x0
        for t in line.split(" "):
            if t:
                w = fm.horizontalAdvance(t)
                out.append(ocr.Word(t, QRectF(x, y, w, 22), (key + li, 0)))
                x += w + fm.horizontalAdvance(" ")
        y += 34
    return out


MONEY = ["Карта 4111 1111 1111 1111", "", "Счёт DE89 3704 0044 0532 0130 00", "IBAN: DE89 3704 0044 0532 0130 01",
         "Получатель BNBG96611020345678", "Телефон +359 88 123 4567", "Почта test@example.com"]


def docs(found):
    return [f for f in found if f.kind == privacy.DOC]


def title(f):
    return tr(pu.doc_title_key(f))


# ---------------------------------------------------------------- 1. уровни
print("== уровни")
F = privacy.Finding
check({k.split(":")[0] for k, _lv, _why in privacy.LEVEL_RULES} == set(privacy.KINDS), "у каждого вида находки есть правило уровня")
check(all(why for _k, _lv, why in privacy.LEVEL_RULES), "у каждого правила есть объяснение")
found = privacy.find(text_lines(MONEY, 100, 100), ("BG",))
lv = {(f.kind, f.maybe, f.near_label, f.shaped): privacy.level(f) for f in found}
card = next(f for f in found if f.kind == privacy.CARD)
sure_iban = next(f for f in found if f.kind == privacy.IBAN and not f.maybe)
near = next(f for f in found if f.kind == privacy.IBAN and f.maybe and f.near_label)
bare = next(f for f in found if f.kind == privacy.IBAN and f.maybe and not f.near_label and not f.shaped)
check(privacy.level(card) == privacy.SURE, "карта с проверкой Луна: «Скрыто»")
check(privacy.level(sure_iban) == privacy.SURE, "IBAN с контрольной суммой: «Скрыто»")
check(privacy.level(near) == privacy.CHECK, "«Похоже на IBAN» рядом с подписью счёта: «Скрыто, проверьте»")
check(privacy.level(bare) == privacy.GUESS, "«Похоже на IBAN» без формы и подписи: «Предположение, не скрыто»")
shaped = privacy.find(text_lines(["Получатель DE89370400440532013001"], 100, 100))
shaped = [f for f in shaped if f.kind == privacy.IBAN and f.shaped]
check(shaped and privacy.level(shaped[0]) == privacy.CHECK, "«Похоже на IBAN» по форме (точная длина страны): «Скрыто, проверьте»")
for kind in (privacy.PHONE, privacy.EMAIL):
    f = next(f for f in found if f.kind == kind)
    check(privacy.level(f) == privacy.SURE, f"{kind}: «Скрыто»")
check(privacy.level(F(privacy.HOLDER, "IVAN PETROV", [])) == privacy.CHECK, "имя на карте (по месту): «Скрыто, проверьте»")
check(privacy.level(F(privacy.LINK, "https://example.com/?token=abc123", [])) == privacy.SURE, "ссылка с ключом: «Скрыто»")
everything = found + privacy.find(passport() + permit(700, 210)) + [F(privacy.HOLDER, "IVAN PETROV", [])]
check(all((privacy.level(f) != privacy.GUESS) == f.hide_by_default for f in everything),
      "закрыто сразу всё, кроме предположения (уровень совпадает с прежним правилом закрытия)")
check(all(privacy.level(f) == privacy.SURE for f in docs(everything)), "поля узнанного документа: «Скрыто»")

# ---------------------------------------------------------------- 2. названия строк документа
print("== названия")
LICENCE = ["REPUBLIKA BALGARIA", (12, "СВИДЕТЕЛСТВО ЗА УПРАВЛЕНИЕ"), (12, "DRIVING LICENCE"),
           (12, "1. ПЕТКОВА"), (15, "PETKOVA"), (12, "2. ЕЛЕНА ИВАНОВА"), (15, "ELENA IVANOVA"),
           (12, "3. 14.03.1979 ВАРНА"), (12, "4a. 02.09.2021 4b. 02.09.2031"), (12, "4c. МВР ВАРНА"),
           (12, "4d. 7903146321"), (12, "5. 312345678"), (12, "7. ~~~"), (12, "8. УЛ. ТЕСТОВА 7"), (15, "ВАРНА 9000"),
           (12, "9. AM B1 B")]
lic = {f.tag: title(f) for f in docs(privacy.find(words_of(LICENCE)))}
want = {"1.": "privacy.doc_surname", "2.": "privacy.doc_given", "3.": "privacy.doc_birth", "4a.": "privacy.doc_date_issue",
        "4b.": "privacy.doc_date_expiry", "4c.": "privacy.doc_issuer", "4d.": "privacy.doc_number_personal",
        "5.": "privacy.doc_number", "8.": "privacy.doc_address", "7.": "privacy.doc_signature"}
check(all(lic.get(t) == tr(k) for t, k in want.items()), f"водительское: поля названы словами ({lic})")
PASS = ["PASSPORT ПАСПОРТ", (20, "Surname / Фамилия"), (20, "ERIKSSON"), (20, "Given names / Имена"), (20, "ANNA MARIA"),
        (20, "Date of birth 12.08.1974"), (20, "Date of expiry"), (20, "15.04.2032"), (20, "Personal No. 1234567890"),
        "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<", "L898902C36UTO7408122F1204159ZE184226B<<<<<10"]
pas = {f.value: title(f) for f in docs(privacy.find(words_of(PASS))) if f.value}
check(pas.get("12.08.1974") == tr("privacy.doc_date_birth") and pas.get("15.04.2032") == tr("privacy.doc_date_expiry")
      and pas.get("1234567890") == tr("privacy.doc_number_personal") and pas.get("ERIKSSON") == tr("privacy.doc_name"),
      f"паспорт с подписями: дата рождения, срок действия, личный номер, имя ({pas})")
mrz = [f for f in docs(privacy.find(words_of(PASS))) if f.label]
check(mrz and all(title(f) == tr("privacy.doc_mrz") for f in mrz), "строки «<<<»: «Машиночитаемая строка»")
per = docs(privacy.find(ocr.layout(permit())))
can = [f for f in per if f.value == "654321"]
check(can and title(can[0]) == tr("privacy.doc_can"), "6 цифр в углу ID-карты: «Номер доступа к чипу»")
birth = [f for f in per if "1990" in f.value]
check(birth and title(birth[0]) == tr("privacy.doc_date_birth"), "дата под подписью DATE OF BIRTH: «Дата рождения»")
ru = docs(privacy.find(ocr.layout(passport())))
issue = [f for f in ru if f.value == "20.09.2014"]
check(issue and title(issue[0]) == tr("privacy.doc_date_issue"), "паспорт РФ: «Дата выдачи» по подписи «Дата выдачи/Date of issue»")
service = {"PASSPORT", "name", "№", "DATE", "EXPIRY"}
alltitles = [title(f) for f in ru + per + docs(privacy.find(words_of(LICENCE))) + docs(privacy.find(words_of(PASS)))]
check(not any(t in service or t.endswith("***") or "/" in t for t in alltitles),
      f"нет служебных меток и прочитанных подписей в названиях ({sorted(set(alltitles))})")
check(not any(t == tr("privacy.kind_doc") for t in alltitles), "у каждой находки документа своё название поля")


def lf(kind, text):
    ws = [ocr.Word(t, QRectF(10 * k, 0, 9, 9), (0, k)) for k, t in enumerate(text.split())]
    return privacy._label_field(kind, ws, list(range(len(ws))))


for kind, text, what in (("date", "ДАТА НА РАЖДАНЕ", "date_birth"), ("date", "ВАЛИДНОСТ", "date_expiry"),
                         ("date", "DATE DE DÉLIVRANCE", "date_issue"), ("date", "GEBURTSDATUM", "date_birth"),
                         ("date", "GÜLTIG BIS", "date_expiry"), ("date", "SCADENZA", "date_expiry"),
                         ("date", "DATA WYDANIA", "date_issue"), ("date", "出生日期", "date_birth"),
                         ("date", "СРОК ДЕЙСТВИЯ", "date_expiry"), ("number", "ЕГН", "number_personal"),
                         ("number", "DOCUMENT NO", "number"), ("number", "PESEL", "number_personal"),
                         ("place", "МЯСТО НА РАЖДАНЕ", "place_birth"), ("place", "АДРЕС", "address"),
                         ("place", "ANSCHRIFT", "address"), ("name", "SURNAME", "name")):
    check(lf(kind, text) == what, f"подпись «{text}»: вид поля {what} ({lf(kind, text)})")
for lang in i18n.LANGUAGES:
    cat = i18n._load(lang)
    keys = set(pu.DOC_FIELD_KEYS.values()) | {"privacy.group_places", "privacy.group_place", "privacy.short_mixed",
                                               "privacy.level_check", "privacy.level_check_open", "privacy.level_guess_head",
                                               "privacy.level_guess_hint", "privacy.summary", "privacy.doc_n",
                                               "privacy.holder_check", "privacy.group_open", "privacy.group_close",
                                               "privacy.group_tip"}
    check(all(k in cat for k in keys), f"{lang}: названия полей, уровни и группы переведены")


# ---------------------------------------------------------------- 3. панель
class Ctx:
    def __init__(self, dark=False):
        self.config = dict(appmod.DEFAULTS, tour_done=True, theme_chosen=True, privacy_second_pass=False)
        if dark:
            self.config["ui_theme"] = "pro"
        self.icon = appmod.make_icon()

    def save_config(self):
        pass

    def notify(self, text):
        pass


def picture(words, w=1500, h=1000):
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    p.setPen(QColor("#101418"))
    for wd in words:
        f = QFont("DejaVu Sans")
        f.setPixelSize(max(8, int(wd.rect.height() * 0.8)))
        p.setFont(f)
        p.drawText(wd.rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, wd.text)
    p.end()
    return img


def editor(words, img, dark=False):
    ed = EditorWindow(img, Ctx(dark), QPoint(0, 0))
    ed.resize(1400, 980)
    ed.present()
    settle()
    ed.canvas.set_words(words, ed.canvas.base.devicePixelRatio())
    ed.hide_personal()
    settle(10)
    return ed


def finish(ed):
    ed.canvas.modified = False
    ed.close()


print("== панель")
words = ocr.layout(passport(0, -350) + permit(700, -140) + text_lines(MONEY, 820, 690))
img = picture(words)
ed = editor(words, img)
s, p, c = ed.privacy_session, ed.privacy_panel, ed.canvas
n = len(s.findings)
check(n >= 20 and len(p.rows) == n, f"у каждой находки строка (в том числе внутри групп): {len(p.rows)} из {n}")
groups = p.groups
check(len(groups) >= 4 and all(not g.opened and not g.box.isVisible() for g in groups), f"места документа сгруппированы, группы свёрнуты ({len(groups)})")
visible = [r for r in p.rows if r.isVisible()] + [g for g in groups if g.isVisible()]
check(len(visible) < n - 5, f"список короче: видно {len(visible)} строк вместо {n}")
check(all(g.note.full == tr("privacy.group_places", n=len(g.indices)) for g in groups), "у группы «N мест на снимке»")
check(len({(g.title_text) for g in groups}) == len(groups), "в одном документе у групп разные названия")
docs_i = [i for i, f in enumerate(s.findings) if f.kind == privacy.DOC]
check(sorted(j for g in groups for j in g.indices) + sorted(r.index for r in p.rows if r.group is None and r.index in docs_i)
      and set(j for g in groups for j in g.indices) | {r.index for r in p.rows if r.group is None and r.index in docs_i} == set(docs_i),
      "каждое место документа в группе или своей строкой")
g = next(g for g in groups if len(g.indices) >= 2)
members = [r for r in p.rows if r.group is g]
check([r.label.full for r in members] == [tr("privacy.group_place", n=k + 1) for k in range(len(members))],
      "строки внутри группы: «Место 1», «Место 2»")
check(g.label.full == tr(pu.doc_title_key(s.findings[g.indices[0]])) and g.button.text().startswith(tr("privacy.short_full")),
      "группа: название поля и «Скрыто»")
# наведение на группу: все места в рамке
QApplication.sendEvent(g, QEnterEvent(QPointF(3, 3), QPointF(3, 3), QPointF(3, 3)))
want = [r for i in g.indices for r in s.rect_union(i)]
check(c.highlight == want and len(want) >= len(g.indices), f"наведение на группу: все её места в рамке ({len(c.highlight)})")
QApplication.sendEvent(g, QEvent(QEvent.Type.Leave))
check(c.highlight == [], "курсор ушёл с группы: рамок нет")
# наведение на место на снимке: свёрнутая группа подсвечена
i0 = g.indices[-1]
r0 = s.rect_union(i0)[0]
QTest.mouseMove(c, QPoint(int(r0.center().x() * c.zoom), int(r0.center().y() * c.zoom)))
settle()
check(bool(g.property("hot")) and bool(c.highlight), "наведение на место из свёрнутой группы: группа подсвечена, место в рамке")
vp = p.scroll.viewport()
top = g.mapTo(vp, QPoint(0, 0)).y()
check(0 <= top and top + g.height() <= vp.height() + 2, "группа прокручена в видимую часть списка")
free = next(QPoint(x, y) for y in range(2, c.height(), 7) for x in range(2, c.width(), 7)
            if s.finding_at(QPointF(x / c.zoom, y / c.zoom)) < 0)
QTest.mouseMove(c, free)
settle()
check(not g.property("hot") and not c.highlight, "мышь ушла: подсветка группы снята")
# раскрыть: наведение подсвечивает саму строку места
g.toggle.click()
settle()
check(g.opened and g.box.isVisible() and all(r.isVisible() for r in members), "стрелка раскрывает группу")
QTest.mouseMove(c, QPoint(int(r0.center().x() * c.zoom), int(r0.center().y() * c.zoom)))
settle()
hot = [r.index for r in p.rows if r.property("hot")]
check(hot == [i0] and not g.property("hot"), f"раскрытая группа: подсвечена строка места ({hot})")
QTest.mouseMove(c, free)
settle()
g.set_open(False)
settle()
# щелчок по месту на снимке раскрывает группу и выделяет строку
QTest.mouseClick(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                 QPoint(int(r0.center().x() * c.zoom), int(r0.center().y() * c.zoom)))
settle()
check(g.opened and p.selected_index() == i0, "щелчок по месту на снимке: группа раскрыта, строка выделена")
row0 = next(r for r in p.rows if r.index == i0)
top = row0.mapTo(vp, QPoint(0, 0)).y()
check(0 <= top and top + row0.height() <= vp.height() + 2, "выделенная строка места видна")
# общий выбор группы
g._fill_menu()
check([a.text() for a in g.menu.actions()] == [pu.mode_title(privacy.DOC, m) for m in privacy.MODES[privacy.DOC]],
      "меню группы: «Скрыть полностью» и «Открыть полностью»")
g.chosen.emit(g.indices, "open")
settle()
check(all(s.modes[i] == "open" and not s.shapes.get(i) for i in g.indices), "«Открыть полностью» у группы открыло все её места")
check(g.button.text().startswith(tr("privacy.short_open")), "группа: «Открыто»")
check(p.summary.isVisible() and p.summary.text() == tr("privacy.summary", hidden=n - len(g.indices) - 1, n=n),
      f"«Скрыто: N из M» считает открытые места ({p.summary.text()})")
p._chosen(g.indices[0], "full")
check(g.button.text().startswith(tr("privacy.short_mixed")), "одно место скрыто, другие открыты: «По-разному»")
g.chosen.emit(g.indices, "full")
settle()
check(all(s.modes[i] == "full" and s.shapes.get(i) for i in g.indices) and g.button.text().startswith(tr("privacy.short_full")),
      "«Скрыть полностью» у группы закрыло все места снова")
# уровни в панели
check_rows = [r for r in p.rows if r.level == privacy.CHECK]
check(check_rows and all(r.note.isVisible() and r.note.full == tr("privacy.level_check") for r in check_rows),
      "вероятное: пометка «Скрыто, проверьте» под значением")
cr = check_rows[0]
p._chosen(cr.index, "open")
check(cr.note.full == tr("privacy.level_check_open"), "вероятное открыто: пометка «Проверьте»")
p._chosen(cr.index, "full")
sure_rows = [r for r in p.rows if r.level == privacy.SURE and r.group is None]
check(sure_rows and not any(r.note.isVisible() for r in sure_rows), "подтверждённое без пометки")
labels = [w.text() for w in p.body.findChildren(QLabel) if w.objectName() == "privacyKind"]
guess_rows = [r for r in p.rows if r.level == privacy.GUESS]
check(labels[-1] == tr("privacy.level_guess_head") + " · " + str(len(guess_rows)), f"раздел «Предположения» внизу списка ({labels})")
check(guess_rows and all(r.mode == "open" and r.guess_section and r.note.full == tr("privacy.kind_iban") for r in guess_rows),
      "предположение: не скрыто, в своём разделе, под значением вид находки")
check(p.summary.isVisible() and p.summary.text() == tr("privacy.summary", hidden=n - len(guess_rows), n=n),
      "предположение не скрыто: «Скрыто: N из M»")
p._set_all("full")
check(not p.summary.isVisible(), "всё скрыто: строки «Скрыто: N из M» нет")
check(all(lbl.text() != "" for lbl in p.findChildren(QLabel) if lbl.isVisible() and lbl.objectName() in ("privacyValue", "privacyLevel")),
      "у видимых надписей строк есть текст")
finish(ed)

# конец списка не уходит под нижние кнопки, названия кнопок обводки понятные (разбор интерфейса 30.11.2026)
print("== конец списка и кнопки обводки")
for h in (980, 620):
    ed = editor(words, img)
    ed.resize(900, h)
    settle(6)
    p = ed.privacy_panel
    sb = p.scroll.verticalScrollBar()
    sb.setValue(sb.maximum())
    settle(3)
    vp = p.scroll.viewport()
    last = [r for r in p.rows if r.isVisible()][-1]
    bottom = last.mapTo(vp, QPoint(0, last.height())).y()
    buttons_top = min(b.mapTo(p, QPoint(0, 0)).y() for b in p.tool_buttons.values())
    check(bottom <= vp.height() and p.scroll.geometry().bottom() < buttons_top,
          f"окно {h}: последняя строка видна целиком над нижними кнопками ({bottom} из {vp.height()})")
    check(p.scroll.height() >= pu.LIST_MIN_H, f"окно {h}: список не сжат ({p.scroll.height()})")
    for key, b in p.tool_buttons.items():
        check(b.text() == tr(pu.TOOL_KEYS[key][0]) and "кус" not in b.text() and b.toolTip().startswith("Нажмите и обведите"),
              f"кнопка «{b.text()}»: понятное название и подсказка «обведите мышью»")
    finish(ed)

# ---------------------------------------------------------------- 4. быстрая кнопка, мигание, кнопка у места
print("== быстрая кнопка")


def wait(ms):
    QTest.qWait(ms)
    settle(2)


def at(c, r):
    return QPoint(int(r.center().x() * c.zoom), int(r.center().y() * c.zoom))


ed = editor(words, img)
s, p, c = ed.privacy_session, ed.privacy_panel, ed.canvas
i_mail = [f.kind for f in s.findings].index(privacy.EMAIL)
row = next(r for r in p.rows if r.index == i_mail)
doc_row = next(r for r in p.rows if r.finding.kind == privacy.DOC)
check(row.more.isVisible() and doc_row.more.isHidden(), "стрелка меню только у строк с частичными режимами")
check(row.button.menu() is None and row.more.menu() is row.menu, "быстрая кнопка без меню, меню у маленькой стрелки")
check(row.button.toolTip() == tr("privacy.quick_open_tip") and not row.button.icon().isNull(),
      "у быстрой кнопки значок глаза и подсказка «Открыть на снимке»")
spot = s.place_rects(i_mail)
row.button.click()
settle(2)
check(s.modes[i_mail] == "open" and not s.shapes.get(i_mail), "одно нажатие открыло место")
check(row.button.text().startswith(tr("privacy.short_open")) and row.button.toolTip() == tr("privacy.quick_hide_tip"),
      "строка сразу показывает «Открыто», подсказка «Скрыть на снимке»")
check(c.highlight == spot and ed._privacy_flashing is not None, "место открыто: рамка вокруг него появилась")
seen = set()
for _ in range(8):
    QTest.qWait(40)
    qapp.processEvents()
    seen.add(bool(c.highlight))
check(seen == {True, False}, "рамка мигает (появляется и пропадает)")
wait(900)
check(ed._privacy_flashing is None and c.highlight == [], "мигание закончилось, рамки нет (мышь не над местом)")
row.button.click()
settle(2)
check(s.modes[i_mail] == "full" and s.shapes.get(i_mail) and row.button.text().startswith(tr("privacy.short_full")),
      "второе нажатие скрыло место снова")
wait(900)
p._chosen(i_mail, "domain")
check(row.button.toolTip() == tr("privacy.quick_open_tip") and ed._privacy_flashing is not None,
      "частичный режим из меню: место считается скрытым, рамка мигает")
row.button.click()
settle(2)
check(s.modes[i_mail] == "open", "частично скрытое одно нажатие открывает целиком")
wait(900)
row.button.click()
wait(900)
# группа: одно нажатие для всех мест
g = next(g for g in p.groups if len(g.indices) >= 2)
g.button.click()
settle(2)
check(all(s.modes[i] == "open" for i in g.indices) and g.button.text().startswith(tr("privacy.short_open")),
      "группа: одно нажатие открыло все места")
check(len(c.highlight) >= len(g.indices), "группа: мигают все её места")
wait(900)
p._chosen(g.indices[0], "full")
wait(900)
g.button.click()
settle(2)
check(all(s.modes[i] == "open" for i in g.indices), "группа «По-разному»: одно нажатие открывает все")
g.button.click()
settle(2)
check(all(s.modes[i] == "full" and s.shapes.get(i) for i in g.indices), "группа: ещё нажатие скрыло все места")
wait(900)
# мышь над местом во время мигания: после мигания остаётся обычная рамка наведения
r_mail = s.rect_union(i_mail)[0]
QTest.mouseMove(c, at(c, r_mail))
settle()
row.button.click()
wait(900)
check(ed._privacy_flashing is None and c.highlight == s.place_rects(i_mail),
      "мышь над местом: после мигания осталась рамка наведения")
check(s.place_at(r_mail.center()) == i_mail and s.finding_at(r_mail.center()) == -1,
      "открытое место находится наведением (place_at), хотя заливки нет")
row.button.click()
wait(900)
# кнопка у места на снимке
print("== кнопка у места")
place = ed.privacy_place
free = next(QPoint(x, y) for y in range(2, c.height(), 7) for x in range(2, c.width(), 7)
            if s.place_at(QPointF(x / c.zoom, y / c.zoom)) < 0)
QTest.mouseMove(c, free)
wait(900)
check(not place.isVisible(), "мышь не над местом: кнопки у места нет")
before = ed.render_image()
QTest.mouseMove(c, at(c, r_mail))
settle()
check(place.isVisible() and place.index == i_mail and place.text() == tr("privacy.place_open")
      and place.toolTip() == tr("privacy.place_open_tip"), "наведение на закрытое место: кнопка «Открыть» с подсказкой")
box = QRectF(r_mail.left() * c.zoom, r_mail.top() * c.zoom, r_mail.width() * c.zoom, r_mail.height() * c.zoom)
check(not QRectF(place.geometry()).intersects(box), "кнопка у края места, само место не закрывает")
check(QRectF(c.rect()).contains(QRectF(place.geometry())), "кнопка внутри холста")
check(ed.render_image() == before, "кнопка у места не попадает в сохраняемый и копируемый снимок")
QTest.mouseMove(c, free)
settle()
check(place.isVisible(), "мышь ушла с места: кнопка ещё видна (можно дотянуться)")
QTest.mouseMove(place, QPoint(5, 5))
QApplication.sendEvent(place, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
wait(900)
check(place.isVisible(), "мышь над кнопкой: кнопка не прячется")
place.click()
settle(2)
check(s.modes[i_mail] == "open" and row.button.text().startswith(tr("privacy.short_open")),
      "нажатие кнопки у места открыло его, строка в списке обновлена")
check(ed._privacy_flashing is not None, "нажатие кнопки у места: рамка мигает")
check(place.isVisible() and place.text() == tr("privacy.place_hide"), "у открытого места кнопка «Скрыть»")
place.click()
settle(2)
check(s.modes[i_mail] == "full" and s.shapes.get(i_mail), "кнопка «Скрыть» у места закрыла его обратно")
QTest.mouseMove(c, free)
QApplication.sendEvent(place, QEvent(QEvent.Type.Leave))
wait(900)
check(not place.isVisible(), "мышь ушла и с кнопки: кнопка спряталась")
QTest.mouseMove(c, at(c, r_mail))
settle()
c.set_zoom(c.zoom * 1.5)
settle()
r_now = QRectF(r_mail.left() * c.zoom, r_mail.top() * c.zoom, r_mail.width() * c.zoom, r_mail.height() * c.zoom)
g_now = QRectF(place.geometry())
check(abs(g_now.center().y() - r_now.center().y()) < r_now.height() + g_now.height() and not g_now.intersects(r_now),
      "другой масштаб: кнопка у места встала по новому масштабу")
c.set_zoom(c.zoom / 1.5)
settle()
# двойной щелчок по месту
print("== двойной щелчок")
QTest.mouseDClick(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(c, r_mail))
settle(2)
check(s.modes[i_mail] == "open" and p.selected_index() == i_mail, "двойной щелчок по закрытому месту открыл его")
n_shapes = len(c.shapes)
QTest.mouseDClick(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(c, r_mail))
settle(2)
check(s.modes[i_mail] == "full" and len(c.shapes) == n_shapes + len(s.shapes[i_mail]), "двойной щелчок по открытому месту скрыл его снова")
QTest.mouseDClick(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, free)
settle(2)
check(all(m != "open" or lv == privacy.GUESS for m, lv in zip(s.modes, (privacy.level(f) for f in s.findings))),
      "двойной щелчок мимо мест ничего не переключает")
# закрыть панель и окно во время мигания
row.button.click()
settle(1)
p.close_panel()
settle(2)
check(ed._privacy_flashing is None and not ed._privacy_flash_timer.isActive() and c.highlight == [] and not place.isVisible(),
      "панель закрыта во время мигания: таймер остановлен, рамки и кнопки нет")
finish(ed)
ed = editor(words, img)
ed.privacy_panel.rows[0].button.click()
settle(1)
ed.canvas.modified = False
ed.close()
ed.deleteLater()
wait(900)
check(True, "окно закрыто во время мигания: без ошибок")

# два документа далеко друг от друга: подзаголовки «Документ 1» и «Документ 2»
print("== два документа")
two = ocr.layout(passport(0, 0) + permit(4200, 300))
found = privacy.find(two)
reg = pu.document_regions(two, found)
check(set(reg.values()) == {0, 1}, f"два документа на снимке: два номера ({sorted(set(reg.values()))})")
check(all(reg[i] == (0 if privacy.place_boxes(found[i], two)[0].left() < 2000 else 1) for i in reg),
      "место отнесено к своему документу, «Документ 1» первым в списке")
img2 = picture(two, 5000, 1100)
ed = editor(two, img2)
p = ed.privacy_panel
heads = [w.text() for w in p.body.findChildren(QLabel) if w.objectName() == "privacyDocHead"]
check(len(heads) == 2 and heads[0].startswith(tr("privacy.doc_n", n=1)) and heads[1].startswith(tr("privacy.doc_n", n=2)),
      f"подзаголовки документов ({heads})")
check(all(len({reg[j] for j in g.indices}) == 1 for g in p.groups), "группа не смешивает места разных документов")
finish(ed)

# 12 языков: надписи групп и кнопок без обрезки, тёмная тема
print("== языки и темы")
for lang in i18n.LANGUAGES:
    i18n.set_language(lang, notify=False)
    ed = editor(words, img)
    p = ed.privacy_panel
    for name in ("full", "open", "mixed"):
        short = tr(pu.SHORT_KEYS[name])
        check(p.groups[0].button.fontMetrics().horizontalAdvance(short) <= pu.QUICK_TEXT_W,
              f"{lang}: «{short}» на кнопке группы без обрезки")
    place = ed.privacy_place
    for key in ("privacy.place_open", "privacy.place_hide"):
        place.setText(tr(key))
        place.adjustSize()
        check(place.width() < 160, f"{lang}: кнопка у места «{tr(key)}» небольшая ({place.width()})")
    check(all("{" not in g.note.full and "{" not in g.label.full for g in p.groups), f"{lang}: подписи групп заполнены")
    check(p.groups[0].toggle.accessibleName() != "", f"{lang}: у стрелки раскрытия есть имя для экранного диктора")
    finish(ed)
i18n.set_language("ru", notify=False)
for dark in (False, True):
    ed = editor(words, img, dark)
    css = ed.privacy_panel.styleSheet()
    check("privacyLevel" in css and "privacyToggle" in css and "border-left: 3px" not in css,
          f"{'тёмная' if dark else 'светлая'} тема: пометки и стрелки из палитры, без цветных полосок")
    finish(ed)

print("\nИТОГ:", "провалено %d" % len(failures) if failures else "всё хорошо")
for f in failures:
    print("FAIL", f)
sys.exit(1 if failures else 0)
