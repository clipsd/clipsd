# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""1.36.4 (разбор кода 30.11.2026, находка В5): «Скрыть личные данные» на снимке с большим количеством текста не держит
окно секундами. Самое тяжёлое место было в privacy.label_candidates: на каждую подпись счёта («Account», «IBAN»)
перебирались и сортировались все слова снимка (таблица из 1000 строк «Account» около 3-8 с).

Проверяется (все данные вымышленные):
- label_candidates даёт то же, что прежний перебор всех слов (образец прежнего кода здесь же), на таблицах, подписях
  с значением справа, далеко справа (колонка), под подписью, с масками «****», на обычном тексте;
- find на таблице из 1000 строк «Account» (5000 слов) укладывается в 2,5 с, label_candidates в 0,6 с (было 8,5 и 7,8 с
  на той же машине); на обычном экране из 5000 слов label_candidates не дольше 0,4 с (было 1,3 с);
- find на обычном экране, со словом Passport и с договором даёт те же находки, что и раньше (число и виды).
Пороги с запасом в 3-5 раз на загрузку машины во время набора тестов.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/privacy_skorost_test.py
"""
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QRectF  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

qapp = QApplication.instance() or QApplication(sys.argv)
from clipshot import ocr, privacy  # noqa: E402

failures = []


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def words_of(lines, cw=6.0, lh=12.0, x0=100.0, y0=100.0):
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


def reference(words) -> list:
    """Прежний label_candidates (до 1.36.4): перебор всех слов на каждую подпись. Образец для сравнения."""
    out = []
    for i, w in enumerate(words):
        if getattr(w, "rect", None) is None or not privacy._label_word(w.text):
            continue
        h = max(6.0, w.rect.height())

        def same_line(o):
            return abs(o.rect.center().y() - w.rect.center().y()) < 0.6 * h and o.rect.left() >= w.rect.right() - 2

        def below(o):
            return w.rect.bottom() - 2 <= o.rect.top() < w.rect.bottom() + 2.5 * h and o.rect.right() > w.rect.left() - 4 * h
        for pick in (same_line, below):
            cand = sorted((j for j, o in enumerate(words) if j != i and pick(o)),
                          key=lambda j: (words[j].rect.top() // (0.6 * h), words[j].rect.left()))
            run = []
            for j in cand:
                chars = privacy._token_chars(words[j].text)
                if len(chars) < 2 or len(chars) != len(words[j].text.strip(".,;:")):
                    if run:
                        break
                    continue
                if run and not (abs(words[j].rect.center().y() - words[run[-1]].rect.center().y()) < 0.6 * h
                                and words[j].rect.left() - words[run[-1]].rect.right() < 2.5 * h):
                    break
                run.append(j)
            joined = "".join(privacy._token_chars(words[j].text) for j in run)
            if len(joined) >= 10 and sum(c.isdigit() for c in joined) >= 4:
                out.append((run[0], run[-1]))
                break
    return out


def best_of(fn, n=2):
    best, res = 9e9, None
    for _ in range(n):
        t0 = time.perf_counter()
        res = fn()
        best = min(best, time.perf_counter() - t0)
    return best, res


# --- те же итоги, что у прежнего перебора ---------------------------------------------------------------------------
random.seed(11)
cases = {
    "подпись и значение справа": ["IBAN: BG80 BNBG 9661 1020 3456 78", "Account 1234 5678 9012 34", "Сметка: ****5678 1234"],
    "колонка далеко справа": [(0, "Account"), (40, "Total"), (0, "Name"), (40, "1234 5678 9012"),
                              (0, "Konto"), (60, "DE89 3704 0044 0532 0130 00")],
    "значение под подписью": ["Account number", "1234 5678 9012 3456", "IBAN", "  GB29 NWBK 6016 1331 9268 19"],
    "маски и мусор": ["acct ***** 1234 5678", "account no. 1234567890123", "Konto: 12 34 56 78 90 12", "IBAN"],
    "обычный текст": [" ".join(random.choice(["the", "account", "of", "2026", "1 234,56", "IBAN", "EUR", "x7", "12345"])
                               for _ in range(14)) for _ in range(60)],
}
for name, lines in cases.items():
    for cw, lh in ((6.0, 12.0), (9.0, 18.0)):
        w = words_of(lines, cw=cw, lh=lh)
        got, want = privacy.label_candidates(w), reference(w)
        check(got == want, f"label_candidates как прежде: {name}, {cw:.0f}x{lh:.0f} ({len(got)} мест)")
table = words_of(["Account 12345 Name Test %d" % i for i in range(300)])
check(privacy.label_candidates(table) == reference(table), "label_candidates как прежде: таблица из 300 строк")

# --- время на 5000 словах -------------------------------------------------------------------------------------------
table = words_of(["Account 12345 Name Test %d" % i for i in range(1000)])
t_lab, lab = best_of(lambda: privacy.label_candidates(table))
check(len(lab) == 1000, f"таблица: 1000 строк найдены ({len(lab)})")
check(t_lab < 0.6, f"таблица из 1000 строк «Account»: label_candidates {t_lab * 1000:.0f} мс (не больше 600)")
t_find, found = best_of(lambda: privacy.find(table, ("BG",)))
check(t_find < 2.5, f"таблица из 1000 строк «Account»: find {t_find * 1000:.0f} мс (не больше 2500)")
check(len(found) == 1000 and {f.kind for f in found} == {privacy.IBAN}, f"таблица: 1000 мест «Похоже на IBAN» ({len(found)})")

VOC = ["def", "return", "self", "value", "None", "True", "import", "from", "class", "for", "in", "if", "else",
       "2026-11-30", "12:34:56", "1.36.4", "0x7ffd5c3a", "INFO", "DEBUG", "Account", "Name", "Number", "No",
       "Total", "EUR", "1 234,56", "4096", "8765", "user", "path", "=", "#", "->", "(x)", "[0]", "Date", "Address"]


def screen(extra=()):
    random.seed(7)
    lines = list(extra)
    for n in range(125):
        toks = [random.choice(VOC) for _ in range(40)]
        if n % 17 == 0:
            toks[3] = str(random.randint(10**9, 10**10 - 1))
        lines.append(" ".join(toks))
    return words_of(lines)


CONTRACT = ["Гражданин Тестов Тест Тестович, дата рождения 11.05.1973, ЕГН 8508071127,",
            "паспорт серия 47 24 № 087689, выдан ОВД района Примерный г. Примерска", "Адрес: гр. Варна, ул. Примерна 12,",
            "Тел.: +359 88 123 4567, e-mail: test@example.com", "Подпись ____ (Тестов Т. Т.)"]
# число и виды находок на этих экранах до ускорения (dev/next dca83ec): ускорение итогов не меняет
for name, extra, want in (("обычный экран", (), (92, "doc,iban")),
                          # 101: с 547f5fd расшифровка подписи «Подпись ____ (Тестов Т. Т.)» отдельная находка
                          ("договор среди текста", CONTRACT, (101, "doc,email,iban,phone"))):
    w = screen(extra)
    t_lab, lab = best_of(lambda: privacy.label_candidates(w), 1)
    check(t_lab < 0.4, f"{name}, {len(w)} слов: label_candidates {t_lab * 1000:.0f} мс (не больше 400)")
    check(lab == reference(w), f"{name}: label_candidates как прежде")
    t_find, found = best_of(lambda: privacy.find(w, ("BG",)), 1)
    got = (len(found), ",".join(sorted({f.kind for f in found})))
    print(f"     {name}: find {t_find * 1000:.0f} мс")
    check(got == want, f"{name}: находки как прежде {got}")

print("\nИТОГ:", "провалено %d" % len(failures) if failures else "всё хорошо")
sys.exit(1 if failures else 0)
