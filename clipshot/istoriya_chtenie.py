# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GNU GPL v3 section 7 apply; see TRADEMARKS.md.
# Copyright (C) 2026 Sergey Dayneko
"""Чтение слов со снимков для поиска в «Истории снимков» (1.37). Одно на программу и от окна не зависит: окно закрыли,
чтение идёт дальше; сделали новый снимок, его слова читаются сами. Включает его человек («Искать по тексту на снимках»),
читает этот компьютер, интернет не нужен."""
from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from . import istoriya, pochta

NEW_SHOT_MS = 15_000   # новый снимок ещё могут поправить и сохранить снова: читать его сразу незачем


class Reading(QObject):
    moved = pyqtSignal()          # прочитано ещё сколько-то снимков или чтение началось
    stopped = pyqtSignal(str)     # чтение закончилось; причина, если распознавание не работает, иначе пусто

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.reader = None
        self.progress = None      # (прочитано, всего), пока чтение идёт
        self.broken = False       # распознавание не работает: каждый новый снимок об этом не напоминает
        self._again = False       # пока читали, попросили прочитать ещё
        self._later = QTimer(self, singleShot=True, interval=NEW_SHOT_MS)
        self._later.timeout.connect(self.wake)

    def wake(self, entries=None, retry: bool = False):
        """Прочитать непрочитанное. entries: список снимков, если он уже есть (иначе папку прочитает фоновый поток).
        retry: человек сам открыл окно или включил поиск, распознавание могло заработать."""
        if not istoriya.text_enabled(self.ctx.config):
            if istoriya.text_left():
                istoriya.drop_text()   # поиск выключен, а файл слов в тот раз был занят (Windows): убрать сейчас
            return
        if retry:
            self.broken = False
        if self.broken:
            return
        if self.reader is not None:
            self._again = True
            return
        folder = istoriya.shots_folder(self.ctx.config)

        def todo():
            found = istoriya.scan(folder) if entries is None else entries
            istoriya.prune_text(found, folder)
            return istoriya.unread(found, istoriya.load_text())

        self._again = False
        turn = [None]   # сообщения остановленного чтения к новому не относятся
        step, end = pochta.to(self._step), pochta.to(self._end)
        self.reader = turn[0] = istoriya.TextReader(
            todo, self.ctx.config.get("ocr_langs", "auto"), lambda done, total: step(turn[0], done, total),
            lambda reason: end(turn[0], reason), threads=istoriya.text_threads())
        self.reader.start()

    def soon(self):
        """Сделан или исправлен снимок."""
        if istoriya.text_enabled(self.ctx.config):
            self._later.start()

    def stop(self):
        """Поиск по тексту выключили или программа выходит."""
        self._later.stop()
        self._again = False
        if self.reader is not None:
            self.reader.stop()
            self.reader, self.progress = None, None
            self.moved.emit()

    def _step(self, reader, done, total):
        if reader is self.reader:
            self.progress = (done, total)
            self.moved.emit()

    def _end(self, reader, reason):
        if reader is not self.reader:
            return
        self.reader, self.progress, self.broken = None, None, bool(reason)
        self.stopped.emit(reason)
        if self._again:
            self.wake()
