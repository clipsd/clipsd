# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
# Copyright (C) 2026 Sergey Dayneko
"""Итог фонового потока окну (1.37). Окно могут закрыть, пока поток работает: слать сигнал самого окна из потока нельзя,
к этой минуте его уже может не быть, и программа падает целиком (проба 28.12.2026: «История снимков» закрыта, пока
читались слова). Здесь сигнал шлёт объект, который живёт столько же, сколько программа, а жив ли получатель, проверяется
уже в основном потоке."""
import weakref

from PyQt6.QtCore import QObject, Qt, pyqtSignal

_mail = None


class _Mail(QObject):
    letter = pyqtSignal(object, object)

    def __init__(self):
        super().__init__()
        self.letter.connect(self._open, Qt.ConnectionType.QueuedConnection)

    def _open(self, address, args):
        from PyQt6 import sip
        method = address()
        if method is None or (isinstance(method.__self__, sip.simplewrapper) and sip.isdeleted(method.__self__)):
            return   # получателя больше нет
        method(*args)


def to(method):
    """Функция для фонового потока: вызванная там, она зовёт method (метод окна или другого объекта) в основном потоке.
    Сам объект она не держит. Зовётся из основного потока."""
    global _mail
    if _mail is None:
        _mail = _Mail()
    mail, address = _mail, weakref.WeakMethod(method)
    return lambda *args: mail.letter.emit(address, args)
