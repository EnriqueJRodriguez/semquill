"""Read-only source view: selection -> domain Target, annotation highlighting.

Each source block is one QTextBlock (in order). Highlights are drawn as
ExtraSelections, so the displayed source text is never modified.
"""

from __future__ import annotations

import hashlib
from typing import Iterable

from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QPlainTextEdit, QTextEdit

from semquill.domain.annotation import Annotation, Target
from semquill.domain.source import SourceDocument
from semquill.gui.offsets import codepoint_to_utf16, display_text, utf16_to_codepoint

PALETTE = ("#ffd6a5", "#caffbf", "#9bf6ff", "#bdb2ff", "#ffc6ff", "#fdffb6", "#a0c4ff")
FOCUS_COLOR = "#ff595e"
MARK_COLOR = "#1971c2"  # mentions of the entity selected in the explorer


class SelectionError(ValueError):
    """The current text selection cannot become an annotation target."""


def type_color(annotation_type: str) -> QColor:
    """Stable colour per annotation type."""
    digest = hashlib.sha1(annotation_type.encode("utf-8")).digest()
    return QColor(PALETTE[digest[0] % len(PALETTE)])


class SourceView(QPlainTextEdit):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self._source: SourceDocument | None = None
        self._annotation_selections: list[QTextEdit.ExtraSelection] = []
        self._focus_selections: list[QTextEdit.ExtraSelection] = []
        self._mark_selections: list[QTextEdit.ExtraSelection] = []
        self.focused_target: Target | None = None
        self.marked_targets: list[Target] = []
        # Actions offered for the selected passage (right-click), set by the window.
        self.selection_actions: list = []

    # --- content -------------------------------------------------------------
    def set_source(self, source: SourceDocument | None) -> None:
        self._source = source
        self.focused_target = None
        self._annotation_selections = []
        self._focus_selections = []
        self._mark_selections = []
        self.marked_targets = []
        if source is None:
            self.setPlainText("")
            return
        self.setPlainText("\n".join(display_text(b.text) for b in source.blocks))
        if self.document().blockCount() != max(len(source.blocks), 1):
            raise ValueError("source text contains characters that break block layout")
        self._apply()

    # --- Qt position <-> domain Target ---------------------------------------
    def _qt_block(self, index: int):
        return self.document().findBlockByNumber(index)

    def selection_target(self) -> Target:
        """Domain target (code-point offsets) for the current selection."""
        if self._source is None:
            raise SelectionError("no source loaded")
        cursor = self.textCursor()
        if not cursor.hasSelection():
            raise SelectionError("select some source text first")
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        first, last = self.document().findBlock(start), self.document().findBlock(end)
        if first.blockNumber() != last.blockNumber():
            raise SelectionError("a selection must stay within one paragraph")
        block = self._source.blocks[first.blockNumber()]
        shown = display_text(block.text)
        return Target(
            block.id,
            utf16_to_codepoint(shown, start - first.position()),
            utf16_to_codepoint(shown, end - first.position()),
        )

    def _cursor_for(self, target: Target) -> QTextCursor:
        index = next(i for i, b in enumerate(self._source.blocks) if b.id == target.block_id)
        shown = display_text(self._source.blocks[index].text)
        base = self._qt_block(index).position()
        cursor = QTextCursor(self.document())
        cursor.setPosition(base + codepoint_to_utf16(shown, target.start))
        cursor.setPosition(base + codepoint_to_utf16(shown, target.end),
                           QTextCursor.MoveMode.KeepAnchor)
        return cursor

    def select_target(self, target: Target) -> None:
        """Programmatically select a span (used by tests and navigation)."""
        self.setTextCursor(self._cursor_for(target))

    def selected_text(self, target: Target) -> str:
        return self._cursor_for(target).selectedText().replace(" ", "\n")

    # --- highlighting ---------------------------------------------------------
    def set_annotations(self, annotations: Iterable[Annotation],
                        descriptions: dict[str, str] | None = None) -> None:
        selections = []
        # outer spans first so nested (inner) spans are drawn on top
        order = {b.id: i for i, b in enumerate(self._source.blocks)} if self._source else {}
        for a in sorted(annotations, key=lambda a: (order.get(a.target.block_id, -1),
                                                    a.target.start, -a.target.end)):
            sel = QTextEdit.ExtraSelection()
            sel.cursor = self._cursor_for(a.target)
            fmt = QTextCharFormat()
            fmt.setBackground(type_color(a.type))
            fmt.setToolTip(descriptions.get(a.id, a.type) if descriptions is not None
                           else f"{a.type} ({a.id})")
            sel.format = fmt
            selections.append(sel)
        self._annotation_selections = selections
        self._apply()

    def focus_target(self, target: Target | None) -> None:
        """Navigate to and mark a source span (validation -> source)."""
        self.focused_target = target
        self._focus_selections = []
        if target is not None and self._source is not None:
            sel = QTextEdit.ExtraSelection()
            sel.cursor = self._cursor_for(target)
            fmt = QTextCharFormat()
            fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SingleUnderline)
            fmt.setUnderlineColor(QColor(FOCUS_COLOR))
            fmt.setFontWeight(700)
            sel.format = fmt
            self._focus_selections = [sel]
            self.setTextCursor(sel.cursor)
            self.ensureCursorVisible()
        self._apply()

    def mark_targets(self, targets: list[Target]) -> None:
        """Mark passages (e.g. the mentions of an entity) without moving the selection;
        the first one is scrolled into view."""
        self.marked_targets = list(targets)
        self._mark_selections = []
        if self._source is None:
            return
        for target in self.marked_targets:
            sel = QTextEdit.ExtraSelection()
            sel.cursor = self._cursor_for(target)
            fmt = QTextCharFormat()
            fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SingleUnderline)
            fmt.setUnderlineColor(QColor(MARK_COLOR))
            fmt.setForeground(QColor(MARK_COLOR))
            sel.format = fmt
            self._mark_selections.append(sel)
        if self.marked_targets:
            cursor = self._cursor_for(self.marked_targets[0])
            if not self.viewport().rect().contains(self.cursorRect(cursor)):
                self.verticalScrollBar().setValue(cursor.block().firstLineNumber())
        self._apply()

    def contextMenuEvent(self, event) -> None:  # noqa: N802 (Qt API)
        menu = self.createStandardContextMenu()
        if self.selection_actions and self.textCursor().hasSelection():
            first = menu.actions()[0] if menu.actions() else None
            for action in self.selection_actions:
                menu.insertAction(first, action)
            menu.insertSeparator(first)
        menu.exec(event.globalPos())

    def _apply(self) -> None:
        self.setExtraSelections(self._annotation_selections + self._mark_selections
                                + self._focus_selections)
