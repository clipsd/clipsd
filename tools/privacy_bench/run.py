# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Замер «Скрыть личные данные» на проверочном наборе (make_set.py).

Каждый снимок открывается в EditorWindow (offscreen) и проходит тем же путём, что кнопка «Скрыть личные данные»:
hide_personal() -> распознавание в потоке -> цепочка дополнительных проходов (_privacy_run / _privacy_second_pass) ->
сплошные закрытия на холсте. Закрытия (BLUR solid) сравниваются с разметкой в точках снимка:
- фрагмент найден, если закрытия покрывают не меньше --threshold его площади (по умолчанию 80 %);
- закрытие верное, если не меньше половины его площади лежит на размеченных фрагментах (с запасом 3 точки, считая
  и необязательные), иначе ложное.
Полнота по обязательным фрагментам (optional не считаются), точность по закрытиям; на снимках без личных данных
каждое закрытие ложное (число и площадь). Время: от нажатия до показа панели.

Код программы берётся из --code (по умолчанию корень этой рабочей копии); модуль «Распознавание для фото» включается
--mode module (папка модулей --modules, по умолчанию ~/.local/share/clipsd/modules), --mode none: папка модулей пустая.
Снимки делятся между --jobs процессами; каждый процесс со своими временными XDG-папками (настройки владельца не
трогаются). Итог в --out: results.jsonl (по снимкам), fragments.csv, images.csv, report.md, summary.json.

Примеры:
  python tools/privacy_bench/run.py --mode none --out ~/.cache/clipsd-work/privacy-bench/run-next-none --jobs 4
  python tools/privacy_bench/run.py --mode module --code ~/.cache/clipsd-work/privacy-bench/code/proba-rapidocr \\
         --out ~/.cache/clipsd-work/privacy-bench/run-proba-module --jobs 3
  python tools/privacy_bench/run.py --report-only --out DIR          # пересчитать отчёт по results.jsonl
  python tools/privacy_bench/run.py --compare DIR_A DIR_B            # таблицы двух замеров рядом (markdown)
"""
import argparse
import csv
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
SET_DIR = Path.home() / ".cache" / "clipsd-work" / "privacy-bench" / "set-v1"
MODULES = Path.home() / ".local" / "share" / "clipsd" / "modules"
THRESHOLD = 0.8
TOL = 3.0            # запас вокруг фрагмента, точки: закрытие с полями PAD программы остаётся верным
HIT_SHARE = 0.5      # доля площади закрытия на фрагментах, чтобы закрытие считалось верным
TIMEOUT = 300        # секунд на снимок
NOW_TYPES = ("card", "iban", "phone", "email", "link", "holder", "doc")   # программа уже называет такие виды


# --- геометрия -------------------------------------------------------------------------------------------------------

def _xyxy(b):
    x, y, w, h = b
    return (x, y, x + w, y + h)


def _inter(a, b):
    x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None


def _area(r):
    return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])


def union_area(rects) -> float:
    """Площадь объединения прямоугольников (x0, y0, x1, y1), сжатие координат по x."""
    rects = [r for r in rects if r and _area(r) > 0]
    if not rects:
        return 0.0
    xs = sorted({r[0] for r in rects} | {r[2] for r in rects})
    total = 0.0
    for xa, xb in zip(xs, xs[1:]):
        ys = sorted((r[1], r[3]) for r in rects if r[0] <= xa and r[2] >= xb)
        length, cur0, cur1 = 0.0, None, None
        for y0, y1 in ys:
            if cur1 is None or y0 > cur1:
                if cur1 is not None:
                    length += cur1 - cur0
                cur0, cur1 = y0, y1
            else:
                cur1 = max(cur1, y1)
        if cur1 is not None:
            length += cur1 - cur0
        total += length * (xb - xa)
    return total


def coverage(box, closures) -> float:
    r = _xyxy(box)
    a = _area(r)
    return union_area([_inter(r, c) for c in closures]) / a if a > 0 else 0.0


def score_image(meta: dict, closures: list, threshold: float = THRESHOLD) -> dict:
    """Сравнение закрытий (x, y, w, h в точках) с разметкой одного снимка."""
    cl = [_xyxy(c) for c in closures]
    frags = []
    for f in meta["fragments"]:
        cov = coverage(f["box"], cl)
        frags.append(dict(f, coverage=round(cov, 3), found=cov >= threshold))
    grown = [(x0 - TOL, y0 - TOL, x1 + TOL, y1 + TOL) for x0, y0, x1, y1 in (_xyxy(f["box"]) for f in meta["fragments"])]
    verdict = []
    for c in cl:
        a = _area(c)
        on = union_area([_inter(c, g) for g in grown]) / a if a > 0 else 0.0
        verdict.append(dict(box=[round(c[0], 1), round(c[1], 1), round(c[2] - c[0], 1), round(c[3] - c[1], 1)],
                            on_pii=round(on, 3), true=on >= HIT_SHARE))
    w, h = meta["size_points"]
    total = union_area(cl)
    inside = union_area([_inter(c, g) for c in cl for g in grown]) if cl and grown else 0.0
    return dict(fragments=frags, closures=verdict, closed_area=total, false_area=max(0.0, total - inside),
                image_area=float(w * h))


# --- прогон одного процесса -----------------------------------------------------------------------------------------

def worker(items: list, out_jsonl: Path, code: Path, timeout: float):
    sys.path.insert(0, str(code))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtCore import QPoint
    from PyQt6.QtGui import QImage
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv[:1])
    from clipshot import app as appmod
    from clipshot.editor import EditorWindow
    from clipshot.shapes import BLUR
    if os.environ.get("PRIVACY_BENCH_CAPTURE"):   # слова проходов для быстрого повтора (replay.py)
        sys.path.insert(0, str(HERE))
        from replay import install_capture
        install_capture(out_jsonl.parent / out_jsonl.name.replace("part-", "passes-"), sys.modules[__name__])

    class Ctx:
        def __init__(self):
            self.config = dict(appmod.DEFAULTS, tour_done=True, theme_chosen=True)
            self.icon = appmod.make_icon()

        def save_config(self):
            pass

        def notify(self, text):
            pass

    with open(out_jsonl, "w", encoding="utf-8") as fh:
        for meta in items:
            img = QImage(meta["path"])
            img.setDevicePixelRatio(meta["dpr"])
            rec = dict(id=meta["id"], error="", timeout=False)
            ed = EditorWindow(img, Ctx(), QPoint(0, 0))
            ed.present()
            for _ in range(4):
                app.processEvents()
            done = []
            orig = ed._after_panel

            def finished(orig=orig, done=done):
                done.append(time.monotonic())
                orig()
            ed._after_panel = finished
            t0 = time.monotonic()
            try:
                ed.hide_personal()
                while not done and time.monotonic() - t0 < timeout:
                    QTest.qWait(30)
                    if getattr(ed, "_ocr_job", None) is None and getattr(ed, "_privacy_pass2", None) is None \
                            and getattr(ed, "_ocr_dialog", None) is not None and not done:
                        rec["error"] = "ocr_dialog"
                        break
            except Exception as exc:   # noqa: BLE001 - снимок с ошибкой записывается, прогон идёт дальше
                rec["error"] = f"{type(exc).__name__}: {exc}"[:300]
            rec["seconds"] = round((done[0] if done else time.monotonic()) - t0, 3)
            rec["timeout"] = not done and not rec["error"]
            closures = [s.rect() for s in ed.canvas.shapes if s.kind == BLUR and getattr(s, "solid", False)]
            rec["closures"] = [[round(r.x(), 2), round(r.y(), 2), round(r.width(), 2), round(r.height(), 2)] for r in closures]
            s = ed.privacy_session
            rec["findings"] = ([dict(kind=f.kind, maybe=bool(f.maybe), mode=s.modes[i], tag=getattr(f, "tag", ""),
                                     label=getattr(f, "label", "")) for i, f in enumerate(s.findings)] if s else [])
            rec["words"] = len(ed.canvas.words) if hasattr(ed.canvas, "words") else 0
            try:
                ed._cancel_privacy_pass2()
                ed.canvas.modified = False
                ed.exported = True
                ed.close()
                for _ in range(3):
                    app.processEvents()
            except Exception:   # noqa: BLE001
                pass
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            print(f"{rec['id']}: {rec['seconds']} с, закрытий {len(rec['closures'])}{' ' + rec['error'] if rec['error'] else ''}"
                  f"{' ТАЙМАУТ' if rec['timeout'] else ''}", flush=True)


# --- отчёт ----------------------------------------------------------------------------------------------------------

def load_items(set_dir: Path) -> dict:
    out = {}
    for j in sorted(set_dir.glob("*__*.json")):
        m = json.loads(j.read_text(encoding="utf-8"))
        m["path"] = str(set_dir / m["file"])
        out[m["id"]] = m
    return out


def pct(a, b):
    return f"{100.0 * a / b:.0f} %" if b else "н/д"


def summarize(items: dict, results: list, threshold: float = THRESHOLD) -> dict:
    rows, frag_rows = [], []
    for rec in results:
        meta = items.get(rec["id"])
        if meta is None:
            continue
        sc = score_image(meta, rec["closures"], threshold)
        row = dict(id=rec["id"], base=meta["base"], lang=meta["lang"], kind=meta["kind"], polarity=meta["polarity"],
                   variant=meta["variant"], theme=meta["theme"], seconds=rec["seconds"], error=rec.get("error", ""),
                   timeout=rec.get("timeout", False), words=rec.get("words", 0),
                   closures=len(sc["closures"]), true_closures=sum(c["true"] for c in sc["closures"]),
                   false_closures=sum(not c["true"] for c in sc["closures"]),
                   false_area_pct=round(100 * sc["false_area"] / sc["image_area"], 3),
                   req=sum(not f["optional"] for f in sc["fragments"]),
                   found=sum(f["found"] for f in sc["fragments"] if not f["optional"]),
                   findings=";".join(sorted({f["kind"] + ("?" if f["maybe"] else "") for f in rec.get("findings", [])})))
        rows.append(row)
        for f in sc["fragments"]:
            frag_rows.append(dict(id=rec["id"], lang=meta["lang"], kind=meta["kind"], variant=meta["variant"],
                                  type=f["type"], optional=f["optional"], coverage=f["coverage"], found=f["found"],
                                  text=f["text"], box=" ".join(str(v) for v in f["box"])))
    return dict(rows=rows, frags=frag_rows)


def _agg_recall(frags, key):
    d = defaultdict(lambda: [0, 0, 0.0])
    for f in frags:
        if f["optional"]:
            continue
        k = key(f)
        d[k][0] += f["found"]
        d[k][1] += 1
        d[k][2] += f["coverage"]
    return d


def _agg_prec(rows, key):
    d = defaultdict(lambda: [0, 0])
    for r in rows:
        k = key(r)
        d[k][0] += r["true_closures"]
        d[k][1] += r["closures"]
    return d


def metrics(s: dict) -> dict:
    rows, frags = s["rows"], s["frags"]
    pos = [r for r in rows if r["polarity"] == "pos"]
    neg = [r for r in rows if r["polarity"] == "neg"]
    req = [f for f in frags if not f["optional"]]
    secs = [r["seconds"] for r in rows]
    m = dict(
        images=len(rows), pos_images=len(pos), neg_images=len(neg),
        recall=(sum(f["found"] for f in req), len(req)),
        mean_coverage=round(statistics.mean([f["coverage"] for f in req]), 3) if req else 0,
        precision_pos=(sum(r["true_closures"] for r in pos), sum(r["closures"] for r in pos)),
        neg_false=sum(r["false_closures"] for r in neg),
        neg_images_hit=sum(1 for r in neg if r["closures"]),
        neg_false_area_pct=round(statistics.mean([r["false_area_pct"] for r in neg]), 3) if neg else 0,
        pos_false=sum(r["false_closures"] for r in pos),
        pos_false_area_pct=round(statistics.mean([r["false_area_pct"] for r in pos]), 3) if pos else 0,
        errors=sum(1 for r in rows if r["error"]), timeouts=sum(1 for r in rows if r["timeout"]),
        sec_mean=round(statistics.mean(secs), 2) if secs else 0, sec_median=round(statistics.median(secs), 2) if secs else 0,
        sec_p90=round(sorted(secs)[int(0.9 * (len(secs) - 1))], 2) if secs else 0, sec_max=round(max(secs), 2) if secs else 0,
        sec_total=round(sum(secs), 1),
        by_type=_agg_recall(frags, lambda f: f["type"]),
        by_lang=_agg_recall(frags, lambda f: f["lang"]),
        by_kind=_agg_recall(frags, lambda f: f["kind"]),
        by_variant=_agg_recall(frags, lambda f: f["variant"]),
        by_kind_lang=_agg_recall(frags, lambda f: (f["kind"], f["lang"])),
        prec_lang=_agg_prec(pos, lambda r: r["lang"]), prec_kind=_agg_prec(pos, lambda r: r["kind"]),
        prec_variant=_agg_prec(pos, lambda r: r["variant"]),
        neg_kind=defaultdict(lambda: [0, 0.0]),
        sec_variant=defaultdict(list), sec_kind=defaultdict(list),
    )
    for r in neg:
        m["neg_kind"][r["kind"]][0] += r["false_closures"]
        m["neg_kind"][r["kind"]][1] += r["false_area_pct"]
    for r in rows:
        m["sec_variant"][r["variant"]].append(r["seconds"])
        m["sec_kind"][r["kind"]].append(r["seconds"])
    return m


def report_md(m: dict, title: str, meta: dict) -> str:
    L = [f"# {title}", ""]
    for k, v in meta.items():
        L.append(f"- {k}: {v}")
    rc = m["recall"]
    pp = m["precision_pos"]
    L += ["", "## Итог", "", "| Показатель | Значение |", "|---|---|",
          f"| Снимков (с личными / без) | {m['images']} ({m['pos_images']} / {m['neg_images']}) |",
          f"| Полнота: найдено обязательных фрагментов (покрытие ≥ порога) | {rc[0]} из {rc[1]} ({pct(*rc)}) |",
          f"| Среднее покрытие фрагмента | {100 * m['mean_coverage']:.0f} % |",
          f"| Точность закрытий на снимках с личными данными | {pp[0]} из {pp[1]} ({pct(*pp)}) |",
          f"| Ложные закрытия на снимках с личными данными | {m['pos_false']}, площадь в среднем {m['pos_false_area_pct']:.2f} % снимка |",
          f"| Ложные закрытия на снимках без личных данных | {m['neg_false']} на {m['neg_images_hit']} снимках из {m['neg_images']}, площадь в среднем {m['neg_false_area_pct']:.2f} % снимка |",
          f"| Время на снимок: среднее / медиана / 90 % / максимум | {m['sec_mean']} / {m['sec_median']} / {m['sec_p90']} / {m['sec_max']} с |",
          f"| Ошибки / таймауты | {m['errors']} / {m['timeouts']} |", ""]

    def table(name, d, label, order=None):
        keys = order or sorted(d)
        out = ["", f"## {name}", "", f"| {label} | Найдено | Полнота | Среднее покрытие |", "|---|---|---|---|"]
        for k in keys:
            if k in d:
                a, b, c = d[k]
                out.append(f"| {k if not isinstance(k, tuple) else ' / '.join(k)} | {a} из {b} | {pct(a, b)} | {100 * c / b:.0f} % |")
        return out

    L += table("Полнота по типам", m["by_type"], "Тип", sorted(m["by_type"], key=lambda k: (k not in NOW_TYPES, k)))
    L += table("Полнота по языкам", m["by_lang"], "Язык", ["bg", "ru", "en"])
    L += table("Полнота по видам снимков", m["by_kind"], "Вид")
    L += table("Полнота по вариантам", m["by_variant"], "Вариант", ["s1", "s15", "jpg", "low"])
    L += ["", "## Точность закрытий на снимках с личными данными", "", "| Разрез | Верных закрытий | Точность |", "|---|---|---|"]
    for name, d in (("язык", m["prec_lang"]), ("вид", m["prec_kind"]), ("вариант", m["prec_variant"])):
        for k in sorted(d):
            a, b = d[k]
            L.append(f"| {name}: {k} | {a} из {b} | {pct(a, b)} |")
    L += ["", "## Ложные закрытия на снимках без личных данных", "", "| Вид | Закрытий (все варианты, 3 языка) | Средняя площадь, % снимка |", "|---|---|---|"]
    for k in sorted(m["neg_kind"]):
        a, area = m["neg_kind"][k]
        n = sum(1 for _ in m["sec_kind"][k]) or 1
        L.append(f"| {k} | {a} | {area / n:.2f} |")
    L += ["", "## Время по вариантам", "", "| Вариант | Среднее, с | Максимум, с |", "|---|---|---|"]
    for k in ("s1", "s15", "jpg", "low"):
        v = m["sec_variant"].get(k)
        if v:
            L.append(f"| {k} | {statistics.mean(v):.2f} | {max(v):.2f} |")
    L += ["", "## Полнота по видам и языкам", "", "| Вид | bg | ru | en |", "|---|---|---|---|"]
    for kind in sorted({k[0] for k in m["by_kind_lang"]}):
        cells = []
        for lang in ("bg", "ru", "en"):
            v = m["by_kind_lang"].get((kind, lang))
            cells.append(f"{v[0]}/{v[1]}" if v else "")
        L.append(f"| {kind} | " + " | ".join(cells) + " |")
    return "\n".join(L) + "\n"


def write_outputs(out: Path, items: dict, info: dict, threshold: float):
    results = [json.loads(line) for line in (out / "results.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    s = summarize(items, results, threshold)
    with open(out / "images.csv", "w", newline="", encoding="utf-8") as fh:
        if s["rows"]:
            w = csv.DictWriter(fh, fieldnames=list(s["rows"][0]))
            w.writeheader()
            w.writerows(s["rows"])
    with open(out / "fragments.csv", "w", newline="", encoding="utf-8") as fh:
        if s["frags"]:
            w = csv.DictWriter(fh, fieldnames=list(s["frags"][0]))
            w.writeheader()
            w.writerows(s["frags"])
    m = metrics(s)
    (out / "report.md").write_text(report_md(m, f"Замер «Скрыть личные данные»: {info.get('label', out.name)}", info),
                                   encoding="utf-8")
    plain = {k: (dict((" / ".join(kk) if isinstance(kk, tuple) else kk, vv) for kk, vv in v.items())
                 if isinstance(v, dict) else v) for k, v in m.items()}
    (out / "summary.json").write_text(json.dumps(dict(info=info, metrics=plain), ensure_ascii=False, indent=1),
                                      encoding="utf-8")
    return m


def compare(dirs) -> str:
    """Главные показатели нескольких замеров рядом (markdown)."""
    sums = [json.loads((Path(d) / "summary.json").read_text(encoding="utf-8")) for d in dirs]
    names = [s["info"].get("label", Path(d).name) for s, d in zip(sums, dirs)]
    L = ["| Показатель | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]

    def row(title, fn):
        L.append(f"| {title} | " + " | ".join(fn(s["metrics"]) for s in sums) + " |")

    row("Полнота", lambda m: f"{m['recall'][0]}/{m['recall'][1]} ({pct(*m['recall'])})")
    row("Среднее покрытие", lambda m: f"{100 * m['mean_coverage']:.0f} %")
    row("Точность (снимки с данными)", lambda m: f"{m['precision_pos'][0]}/{m['precision_pos'][1]} ({pct(*m['precision_pos'])})")
    row("Ложные на отрицательных", lambda m: f"{m['neg_false']} на {m['neg_images_hit']}/{m['neg_images']} снимках, {m['neg_false_area_pct']:.2f} %")
    row("Время среднее / медиана / макс., с", lambda m: f"{m['sec_mean']} / {m['sec_median']} / {m['sec_max']}")
    row("Ошибки / таймауты", lambda m: f"{m['errors']} / {m['timeouts']}")
    for key, title, order in (("by_type", "тип", None), ("by_lang", "язык", ["bg", "ru", "en"]),
                              ("by_kind", "вид", None), ("by_variant", "вариант", ["s1", "s15", "jpg", "low"])):
        keys = order or sorted({k for s in sums for k in s["metrics"][key]})
        for k in keys:
            row(f"{title}: {k}", lambda m, k=k, key=key: (f"{m[key][k][0]}/{m[key][k][1]} ({pct(m[key][k][0], m[key][k][1])})"
                                                          if k in m[key] else "-"))
    return "\n".join(L) + "\n"


def git_head(code: Path) -> str:
    try:
        return subprocess.run(["git", "-C", str(code), "log", "-1", "--format=%h %s"], capture_output=True, text=True,
                              timeout=10).stdout.strip()[:120]
    except Exception:   # noqa: BLE001
        return ""


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--set", default=str(SET_DIR))
    ap.add_argument("--code", default=str(ROOT))
    ap.add_argument("--mode", choices=("none", "module"), default="none")
    ap.add_argument("--modules", default=str(MODULES))
    ap.add_argument("--out", default="")
    ap.add_argument("--only", default="", help="подстрока id через запятую: pos-bg,__s1")
    ap.add_argument("--variants", default="")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--threshold", type=float, default=THRESHOLD)
    ap.add_argument("--timeout", type=float, default=TIMEOUT)
    ap.add_argument("--label", default="")
    ap.add_argument("--lang", default="ru", help="язык интерфейса (CLIPSD_LANG), от него языки распознавания")
    ap.add_argument("--report-only", action="store_true")
    ap.add_argument("--compare", nargs="+")
    ap.add_argument("--capture", action="store_true", help="записать слова проходов для replay.py")
    ap.add_argument("--worker", default="", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.compare:
        print(compare(a.compare))
        return
    set_dir = Path(a.set).expanduser()
    items = load_items(set_dir)
    if a.worker:
        ids = json.loads(Path(a.worker).read_text(encoding="utf-8"))
        worker([items[i] for i in ids], Path(a.out) / f"part-{Path(a.worker).stem}.jsonl", Path(a.code), a.timeout)
        return
    out = Path(a.out or (set_dir.parent / f"run-{a.mode}-{time.strftime('%Y%m%d-%H%M%S')}")).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    info_path = out / "info.json"
    if a.report_only:
        info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.exists() else {}
        m = write_outputs(out, items, info, a.threshold)
        print((out / "report.md").read_text(encoding="utf-8"))
        return
    sel = sorted(items)
    if a.only:
        pats = [p for p in a.only.split(",") if p]
        sel = [i for i in sel if any(p in i for p in pats)]
    if a.variants:
        vs = set(a.variants.split(","))
        sel = [i for i in sel if items[i]["variant"] in vs]
    code = Path(a.code).expanduser().resolve()
    info = dict(label=a.label or f"{a.mode}", code=str(code), commit=git_head(code), mode=a.mode,
                modules=(a.modules if a.mode == "module" else "нет (пустая папка)"), set=str(set_dir),
                images=len(sel), jobs=a.jobs, threshold=a.threshold, interface_lang=a.lang,
                started=time.strftime("%Y-%m-%d %H:%M:%S"))
    jobs = max(1, min(a.jobs, len(sel)))
    shards = [sel[k::jobs] for k in range(jobs)]
    procs = []
    tmp_root = Path(tempfile.mkdtemp(prefix="xdg-", dir=out))
    empty_mods = out / "no-modules"
    for k, ids in enumerate(shards):
        lst = out / f"shard{k}.json"
        lst.write_text(json.dumps(ids), encoding="utf-8")
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", CLIPSD_LANG=a.lang,
                   CLIPSD_MODULES_DIR=(a.modules if a.mode == "module" else str(empty_mods)))
        if a.capture:
            env["PRIVACY_BENCH_CAPTURE"] = "1"
        for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
            d = tmp_root / f"w{k}" / name
            d.mkdir(parents=True, exist_ok=True)
            env[name] = str(d)
        env.pop("CLIPSD_CONFIG_DIR", None)
        log = open(out / f"shard{k}.log", "w", encoding="utf-8")
        procs.append((subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--set", str(set_dir), "--code",
                                        str(code), "--out", str(out), "--timeout", str(a.timeout), "--worker", str(lst)],
                                       env=env, stdout=log, stderr=subprocess.STDOUT), log))
    t0 = time.monotonic()
    for p, log in procs:
        p.wait()
        log.close()
    info["wall_seconds"] = round(time.monotonic() - t0, 1)
    info["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(out / "results.jsonl", "w", encoding="utf-8") as fh:
        for k in range(jobs):
            part = out / f"part-shard{k}.jsonl"
            if part.exists():
                fh.write(part.read_text(encoding="utf-8"))
    info_path.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    write_outputs(out, items, info, a.threshold)
    print((out / "report.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
