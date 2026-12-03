"""Qt instruction labels that emphasize short, author-selected phrases."""
from html import escape
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

from .presentation_fonts import chinese_sans_families


class InstructionLabel(QLabel):
    def __init__(self, text='', *, terms, parent=None):
        super().__init__(parent)
        families = ','.join(f'"{name}"' for name in chinese_sans_families())
        self.setStyleSheet(f'font-family:{families};')
        self._terms = re.compile('|'.join(re.escape(term) for term in sorted(set(terms), key=len, reverse=True)))
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setWordWrap(True)
        self.setText(text)

    def setText(self, text):
        self._plain = text
        chunks, end = [], 0
        for match in self._terms.finditer(text):
            chunks.extend((escape(text[end:match.start()]), '<b>', escape(match.group()), '</b>'))
            end = match.end()
        chunks.append(escape(text[end:]))
        super().setText(''.join(chunks).replace('\n', '<br>'))

    def text(self):
        # Callers copy status text, append diagnostics or pass it to a status bar.
        return self._plain

    def clear(self):
        self.setText('')
