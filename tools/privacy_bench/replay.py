# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Быстрый повтор замера без распознавания (шаг 3 плана поиска личных данных).

Распознавание занимает почти всё время замера, а правила поиска (privacy.find) меняются часто. Замер run.py с ключом
--capture записывает рядом со своими итогами слова каждого прохода распознавания (passes-*.jsonl: текст, рамка, строка,
уверенность, признаки прохода own/clean/second). Этот скрипт повторяет по ним объединение находок, как
EditorWindow._privacy_run (PassMerge, документ по словам всех проходов), но кодом из --code, и считает те же
показатели. Число проходов не пересчитывается (оно зависит от качества чтения): итог близок к полному замеру, но не
заменяет его; окончательные цифры только полным замером run.py.

  python tools/privacy_bench/replay.py --captured DIR --out DIR2 [--code КОРЕНЬ] [--only pos-bg]
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def _plain(v):
    if isinstance(v, tuple):
        return [_plain(x) for x in v]
    return v


def _tuple(v):
    if isinstance(v, list):
        return tuple(_tuple(x) for x in v)
    return v


def dump_words(words) -> list:
    out = []
    for w in words:
        r = w.rect
        out.append([w.text, round(r.x(), 3), round(r.y(), 3), round(r.width(), 3), round(r.height(), 3),
                    _plain(w.line), getattr(w, "conf", None)])
    return out


def load_words(rows) -> list:
    from PyQt6.QtCore import QRectF
    from clipshot.ocr import Word
    return [Word(t, QRectF(x, y, w, h), _tuple(line), conf) for t, x, y, w, h, line, conf in rows]


def install_capture(path: Path, runmod):
    """В процессе замера: каждый вызов EditorWindow._privacy_run записывается (слова и признаки прохода); снимок
    отделяется строкой печати run.worker «<id>: …»."""
    from clipshot.editor import EditorWindow
    passes = []
    orig = EditorWindow._privacy_run

    def wrapped(self, words, second=False, left=None, own=None, clean=False):
        passes.append(dict(words=dump_words(words), own=(dump_words(own) if own is not None else None),
                           second=bool(second), clean=bool(clean)))
        return orig(self, words, second, left, own, clean)
    EditorWindow._privacy_run = wrapped
    fh = open(path, "w", encoding="utf-8")
    real_print = print

    def printer(*args, **kw):
        text = " ".join(str(a) for a in args)
        if ": " in text and passes is not None:
            fh.write(json.dumps(dict(id=text.split(": ", 1)[0], passes=list(passes)), ensure_ascii=False) + "\n")
            fh.flush()
            passes.clear()
        real_print(*args, **kw)
    runmod.print = printer


def replay_one(passes, privacy, merge_pass, countries) -> list:
    """Закрытия (x, y, w, h) по записанным проходам, как EditorWindow._privacy_run."""
    merge = privacy.PassMerge()
    owns, first = [], None
    for p in passes:
        words = load_words(p["words"])
        own = load_words(p["own"]) if p["own"] is not None else None
        mine = list(words if own is None else own)
        owns.append(mine)
        merge.add(mine, privacy.find(mine, countries))
        if not p["second"]:
            first = mine
        if own is not None:
            merge.add(words, [f for f in privacy.find(words, countries) if f.kind != privacy.DOC])
        if own and p["clean"]:
            pair = merge_pass(list(first or []), own, "c")
            merge.add(pair, [f for f in privacy.find(pair, countries) if f.kind == privacy.DOC])
    hint = None
    for w in owns:
        hint = privacy.merge_hints(hint, privacy.document_hint(w))
    if hint:
        for w in owns:
            merge.add(w, [f for f in privacy.find(w, countries, doc_hint=hint) if f.kind == privacy.DOC])
    out = []
    for f in merge.findings:
        if not f.hide_by_default:
            continue
        for r in f.rects(merge.words, "full"):
            out.append([round(r.x(), 2), round(r.y(), 2), round(r.width(), 2), round(r.height(), 2)])
    return out, merge.findings


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--captured", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--code", default=str(HERE.parent.parent))
    ap.add_argument("--set", default="")
    ap.add_argument("--only", default="")
    ap.add_argument("--lang", default="ru")
    ap.add_argument("--label", default="повтор без распознавания")
    a = ap.parse_args()
    sys.path.insert(0, str(Path(a.code).expanduser().resolve()))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("CLIPSD_LANG", a.lang)
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv[:1])   # noqa: F841
    import run as runmod
    from clipshot import privacy
    from clipshot import i18n
    from clipshot.editor import merge_privacy_pass
    countries = privacy.countries_hint(i18n.current())
    items = runmod.load_items(Path(a.set).expanduser() if a.set else runmod.SET_DIR)
    cap = Path(a.captured).expanduser()
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    pats = [p for p in a.only.split(",") if p]
    results = []
    old = {}
    if (cap / "results.jsonl").exists():
        for line in (cap / "results.jsonl").read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            old[r["id"]] = r
    t0 = time.monotonic()
    for part in sorted(cap.glob("passes-*.jsonl")):
        for line in part.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            if rec["id"] not in items or (pats and not any(p in rec["id"] for p in pats)):
                continue
            closures, found = replay_one(rec["passes"], privacy, merge_privacy_pass, countries)
            results.append(dict(id=rec["id"], error="", timeout=False, seconds=old.get(rec["id"], {}).get("seconds", 0.0),
                                closures=closures, words=len(rec["passes"][0]["words"]) if rec["passes"] else 0,
                                findings=[dict(kind=f.kind, maybe=bool(f.maybe), mode="full" if f.hide_by_default else "open",
                                               tag=f.tag, label=f.label) for f in found]))
    with open(out / "results.jsonl", "w", encoding="utf-8") as fh:
        for r in results:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    info = dict(label=a.label, code=str(a.code), commit=runmod.git_head(Path(a.code)), mode="replay",
                captured=str(cap), images=len(results), replay_seconds=round(time.monotonic() - t0, 1))
    (out / "info.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    sel = {r["id"]: items[r["id"]] for r in results}
    runmod.write_outputs(out, sel, info, runmod.THRESHOLD)
    print((out / "report.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
