# ClipSD: снимки экрана с редактором. Copyright (C) 2026 Sergey Dayneko (Сергей Дайнеко)
# SPDX-License-Identifier: GPL-3.0-or-later. Распространяется по лицензии GNU GPL v3 или более поздней,
# без каких-либо гарантий; полный текст: файл LICENSE или <https://www.gnu.org/licenses/gpl-3.0.html>.
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
"""Закрытое на снимке не уходит наружу (1.36.4, находка В1 разбора кода 30.11.2026).

Закраска «Скрыть личные данные», обычное размытие и залитые вручную фигуры живут отдельными фигурами поверх снимка,
а сам снимок (canvas.base) не меняется. Перевод и «Копировать текст» брали слова исходного снимка: закрытый номер
карты уходил в сервис перевода и в буфер обмена. Правило: перевод и копирование текста всегда уважают закрытое.

- masked_crop: кусок снимка для перевода, на котором закрытые места закрашены (распознавание их не видит);
- visible_words: слова без закрытых (слово закрыто, если закраска лежит хотя бы на десятой части его рамки).
Вставленная картинка и наклейка (эмодзи, плашка, номер) тоже закрывают то, что под ними (проверка 1.36.4, Ж1):
в картинку перевода они ложатся как на сохранённом снимке, слово под ними не копируется, если закрыто наполовину.
Стрелки, линии, маркер и текст пометок не закрывают текст и в картинку перевода не попадают, как и раньше.
"""
from PyQt6.QtCore import QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter

from .privacy_ui import already_hidden
from .shapes import BLUR, ELLIPSE, FSHAPE, IMAGE, RECT, STICKER

FILL_KINDS = (RECT, ELLIPSE, FSHAPE)   # фигуры, которые закрывают текст, только если залиты
MIN_ALPHA = 128    # полупрозрачная заливка текст не закрывает
WORD_SHARE = 0.1   # слово закрыто, если закраска лежит на такой доле его рамки (край соседней закраски не в счёт)
OVER_KINDS = (IMAGE, STICKER)   # лежат поверх снимка как есть: под непрозрачной частью текста не видно
OVER_SHARE = 0.5   # наклейка у края слова его не закрывает: слово закрыто, если под ней половина его рамки
OVER_ALPHA = 128   # прозрачные места картинки и наклейки текст не закрывают


def covers(shapes) -> list:
    """Копии фигур, закрывающих текст, в виде сплошной непрозрачной заливки (размытие тоже: подбором его читают)."""
    out = []
    for s in shapes:
        if s.kind == BLUR:
            c = s.copy()
            c.solid = True
            out.append(c)
        elif s.kind in FILL_KINDS and s.filled and s.color.alpha() >= MIN_ALPHA:
            c = s.copy()
            c.color = QColor(s.color)
            c.color.setAlpha(255)
            out.append(c)
        elif s.kind in OVER_KINDS:
            out.append(s)   # рисуется как на сохранённом снимке, без изменений
    return out


def masked_crop(canvas, phys: QRect) -> QImage:
    """canvas.base.copy(phys) с закрашенными закрытыми местами. phys в пикселях снимка, фигуры в точках снимка."""
    base = canvas.base
    img = base.copy(phys)
    cov = covers(canvas.shapes)
    if not cov or img.isNull():
        return img   # закрытого нет: картинка как раньше, точь-в-точь
    ratio = base.devicePixelRatio() or 1.0
    dpr = img.devicePixelRatio()
    img.setDevicePixelRatio(1.0)   # рисуем в пикселях снимка, масштаб задаётся явно
    p = QPainter(img)
    p.translate(-phys.x(), -phys.y())
    p.scale(ratio, ratio)
    for s in cov:
        s.paint(p, base)
    p.end()
    img.setDevicePixelRatio(dpr)
    return img


def _share_covered(canvas, rect: QRectF, cov, min_alpha=1) -> float:
    near = [s for s in cov if s.bounding_rect().intersects(rect)]
    if not near:
        return 0.0
    r = rect.toAlignedRect()
    if r.width() < 1 or r.height() < 1:
        return 0.0
    mask = QImage(r.width(), r.height(), QImage.Format.Format_ARGB32_Premultiplied)
    mask.fill(Qt.GlobalColor.transparent)
    p = QPainter(mask)
    p.translate(-r.x(), -r.y())
    for s in near:
        s.paint(p, canvas.base)
    p.end()
    sx, sy = max(1, r.width() // 40), max(1, r.height() // 12)
    n = hit = 0
    for y in range(0, r.height(), sy):
        for x in range(0, r.width(), sx):
            n += 1
            hit += mask.pixelColor(x, y).alpha() >= min_alpha
    return hit / n if n else 0.0


def visible_words(canvas, words) -> list:
    """Слова (рамки в точках холста) без закрытых закраской, размытием или залитой фигурой."""
    cov = over = None
    out = []
    for w in words:
        if already_hidden(canvas, [w.rect]):
            continue
        if cov is None:
            cov = covers(canvas.shapes)
            over = [s for s in cov if s.kind in OVER_KINDS]
            cov = [s for s in cov if s.kind not in OVER_KINDS]
        if cov and _share_covered(canvas, w.rect, cov) >= WORD_SHARE:
            continue
        if over and _share_covered(canvas, w.rect, over, OVER_ALPHA) >= OVER_SHARE:
            continue
        out.append(w)
    return out
