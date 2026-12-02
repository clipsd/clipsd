# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Проверочный набор «Скрыть личные данные» (tools/privacy_bench/make_set.py, шаг 1 плана 25.11.2026).

Генератор по одному seed даёт те же файлы (sha256 и разметка), другой seed даёт другие данные; разметка согласована с
картинкой: рамки внутри снимка и на нарисованном (внутри рамки не один цвет), типы из списка, у снимков с личными
данными есть обязательные фрагменты, у снимков без них фрагментов нет; номера с контрольными суммами верные (карта по
Луна, IBAN mod 97, ЕГН, MRZ); вариант s15 крупнее в 1,5 раза с той же разметкой; метрика замера (run.py) считает
покрытие и ложные закрытия.

Запуск: QT_QPA_PLATFORM=offscreen python3 tests/privacy_bench_test.py
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "privacy_bench"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tmpclean  # noqa: E402,F401  (временные папки этого теста убираются при его выходе)
import make_set as ms  # noqa: E402
import run as bench  # noqa: E402

failures = []


def check(cond, msg):
    print(("OK   " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


ms.ensure_app()
ids = ms.base_ids()
check(len(ids) == 60 and sum(i.startswith("pos-") for i in ids) == 30, "60 снимков: 30 с личными данными, 30 без")
check(all(sum(i.startswith(f"pos-{lang}-") for i in ids) == 10 for lang in ms.LANGS), "по 10 с личными данными на bg, ru, en")

# --- детерминированность по seed -------------------------------------------------------------------------------------
tmp = Path(tempfile.mkdtemp(prefix="privacy-bench-"))
try:
    # каждый набор своим процессом, как при обычном запуске: в одном процессе кэш глифов Qt рисует крупный текст
    # второй раз с отличиями в сглаживании (проверено на карте 44 пт при масштабе 1,5)
    import subprocess
    some = "pos-bg-licence,pos-ru-passport,pos-en-card_photo,neg-ru-code"

    def gen(name, seed, variants):
        subprocess.run([sys.executable, str(ROOT / "tools" / "privacy_bench" / "make_set.py"), "--seed", str(seed),
                        "--only", some, "--variants", variants, "--out", str(tmp / name)], check=True,
                       capture_output=True, timeout=300)
        items = json.loads((tmp / name / "index.json").read_text(encoding="utf-8"))["items"]
        return [json.loads((tmp / name / it["json"]).read_text(encoding="utf-8")) for it in items]

    a = gen("a", 7, "s1,s15,jpg,low")
    b = gen("b", 7, "s1,s15,jpg,low")
    c = gen("c", 8, "s1")
    check(len(a) == 16 and [m["sha256"] for m in a] == [m["sha256"] for m in b], "тот же seed: те же файлы (sha256)")
    check([m["fragments"] for m in a] == [m["fragments"] for m in b], "тот же seed: та же разметка")
    a1 = {m["id"]: m for m in a}
    check(any(a1[m["id"]]["sha256"] != m["sha256"] for m in c), "другой seed: другие картинки")
    check(all((tmp / "a" / (m["id"] + ".json")).exists() and (tmp / "a" / m["file"]).exists() for m in a),
          "рядом с каждой картинкой JSON разметки")
    idx = json.loads((tmp / "a" / "index.json").read_text(encoding="utf-8"))
    check(len(idx["items"]) == 16 and idx["seed"] == 7, "index.json: все картинки и seed")
    for m in a:
        if m["variant"] == "s15":
            s1 = a1[m["base"] + "__s1"]
            check(m["dpr"] == 1.5 and m["size_pixels"] == [round(1.5 * v) for v in s1["size_pixels"]]
                  and m["fragments"] == s1["fragments"], f"{m['base']}: s15 в 1,5 раза крупнее, разметка та же")
    from PyQt6.QtGui import QImage
    jpg = next(m for m in a if m["variant"] == "jpg")
    check(not QImage(str(tmp / "a" / jpg["file"])).isNull() and jpg["file"].endswith(".jpg"), "вариант jpg читается")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

# --- разметка согласована с картинкой --------------------------------------------------------------------------------


def colors_in(img, box, scale=1.0, step=2):
    x, y, w, h = (v * scale for v in box)
    seen = set()
    for yy in range(int(y), int(y + h), step):
        for xx in range(int(x), int(x + w), step):
            if 0 <= xx < img.width() and 0 <= yy < img.height():
                seen.add(img.pixel(xx, yy))
                if len(seen) > 2:
                    return len(seen)
    return len(seen)


bad_type, bad_box, flat, total = [], [], [], 0
sums = {"card": [], "iban": [], "mrz": [], "egn": []}
for bid in ids:
    img, frags, info = ms.render(bid, ms.SEED, 1.0)
    w, h = info["size_points"]
    req = [f for f in frags if not f["optional"]]
    if bid.startswith("pos-"):
        check(len(req) >= 2, f"{bid}: обязательные фрагменты есть ({len(req)})")
    else:
        check(not frags, f"{bid}: без личных фрагментов")
    for f in frags:
        total += 1
        x, y, fw, fh = f["box"]
        if f["type"] not in ms.TYPES:
            bad_type.append((bid, f["type"]))
        if not (x >= 0 and y >= 0 and fw > 1 and fh > 1 and x + fw <= w + 0.01 and y + fh <= h + 0.01):
            bad_box.append((bid, f["type"], f["box"]))
        if colors_in(img, f["box"]) < 2:
            flat.append((bid, f["type"], f["box"]))
        t = f["text"]
        if f["type"] == "card" and "•" not in t:
            sums["card"].append(ms.luhn_ok(t.replace(" ", "")))
        if f["type"] == "iban":
            s = t.replace(" ", "")
            sums["iban"].append(int(ms._iban_digits(s[4:] + s[:4])) % 97 == 1)
        if f["type"] == "national_id" and info["lang"] == "bg":
            sums["egn"].append(ms.egn_ok(t))
        if f["type"] == "mrz" and not t.startswith("P<"):
            sums["mrz"].append(t[9] == ms.mrz_check(t[:9]) and t[19] == ms.mrz_check(t[13:19])
                               and t[27] == ms.mrz_check(t[21:27]) and t[43] == ms.mrz_check(t[:10] + t[13:20] + t[21:43]))
check(total > 300, f"фрагментов в наборе: {total}")
check(not bad_type, f"типы из списка {bad_type[:3]}")
check(not bad_box, f"рамки внутри снимка {bad_box[:3]}")
check(not flat, f"внутри каждой рамки нарисованное (не один цвет) {flat[:3]}")
for k, v in sums.items():
    check(len(v) >= 2 and all(v), f"контрольные суммы {k}: {sum(v)} из {len(v)}")
types = {f["type"] for bid in ids for f in ms.render(bid, ms.SEED, 1.0)[1]}
check({"card", "iban", "phone", "email", "link", "holder", "doc", "name", "address", "birthdate", "national_id", "mrz",
       "face", "signature"} <= types, f"в наборе все основные типы ({sorted(types)})")

# --- метрика замера --------------------------------------------------------------------------------------------------
meta = dict(size_points=[100, 100], fragments=[dict(type="phone", box=[10, 10, 40, 10], text="", optional=False),
                                               dict(type="amount", box=[10, 50, 20, 10], text="", optional=True)])
sc = bench.score_image(meta, [[8, 8, 30, 14], [70, 70, 10, 10]])
check(abs(sc["fragments"][0]["coverage"] - 0.7) < 1e-6 and not sc["fragments"][0]["found"], "покрытие 70 %: не найдено при пороге 80 %")
check([c["true"] for c in sc["closures"]] == [True, False] and abs(sc["false_area"] - 100) < 1e-6,
      "закрытие на фрагменте верное, в пустом месте ложное (площадь)")
sc = bench.score_image(meta, [[8, 8, 22, 14], [28, 8, 24, 14]])
check(sc["fragments"][0]["found"] and sc["fragments"][0]["coverage"] == 1.0, "два закрытия вместе покрывают фрагмент целиком")
check(abs(bench.union_area([(0, 0, 10, 10), (5, 5, 15, 15)]) - 175) < 1e-9, "площадь объединения")

print("\nИТОГ:", "провалено %d" % len(failures) if failures else "всё хорошо")
sys.exit(1 if failures else 0)
