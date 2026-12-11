"""Semantic annotation workspace: entity explorer and contextual panel.

The window is organised around what the researcher builds — entities, their
properties and the relations between them, each with its evidence in the text —
not around TEI elements or RDF rules. These widgets only *read* the project
through the core (``project.semantic``, ``project.workflow``) and emit requests;
``MainWindow`` performs every change through the core and refreshes them.

Vocabulary: entity, property, relation, subject, object, evidence, identifier.
No TEI element or attribute names and no mapping notices appear here; they are
in the advanced editor and in the Export view.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QCompleter,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from semquill.domain.profile import datatype_problem
from semquill.project import semantic as sem
from semquill.project import workflow as wf

KEY = Qt.ItemDataRole.UserRole
VALUE = "value:"  # item data prefix of a value held by the entity (profile contract 3)
ENTITIES, PROPERTIES, RELATIONS = 0, 1, 2
NAV_LABELS = ("Entities", "Properties", "Relations")
DROP_TARGET = QColor("#d0ebff")
NAV_STYLE = (
    "QTabBar::tab { padding: 6px 16px; margin-right: 2px; border: 1px solid #adb5bd;"
    " border-bottom: none; border-top-left-radius: 4px; border-top-right-radius: 4px;"
    " background: #f1f3f5; color: #495057; }"
    "QTabBar::tab:selected { background: #1971c2; color: white; font-weight: bold; }"
)
PLACEHOLDERS = {"date": "e.g. 1250-03-12 or 1250", "integer": "e.g. 1250",
                "decimal": "e.g. 12.5", "iri": "e.g. #name or https://…", "token": "one word",
                "string": ""}


def _hint(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet("color: #495057;")
    return label


def _heading(text: str) -> QLabel:
    label = QLabel(text)
    font = label.font()
    font.setBold(True)
    label.setFont(font)
    return label


def _list(height: int = 90, maximum: int = 170) -> QListWidget:
    widget = QListWidget()
    widget.setWordWrap(True)
    widget.setMinimumHeight(height)
    widget.setMaximumHeight(maximum)  # compact cards: actions stay in view
    widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    return widget


def _item(text: str, key: str | None, tooltip: str = "") -> QListWidgetItem:
    item = QListWidgetItem(text)
    item.setData(KEY, key)
    if tooltip:
        item.setToolTip(tooltip)
    return item


class EntityChooser(QComboBox):
    """A combo box with type-ahead search over entities (by visible name or identifier)."""

    def __init__(self, placeholder: str = "Search or choose an entity…") -> None:
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.lineEdit().setPlaceholderText(placeholder)
        completer = QCompleter(self.model(), self)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.setCompleter(completer)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(18)

    def set_entities(self, entities, labels: dict[str, str], keep: str | None = None) -> None:
        keep = self.key() if keep is None else keep
        self.blockSignals(True)
        self.clear()
        for e in entities:
            self.addItem(labels.get(e.key, e.label), e.key)
        self.setCurrentIndex(self.findData(keep) if keep else -1)
        if self.currentIndex() < 0:
            self.setEditText("")
        self.blockSignals(False)

    def key(self) -> str | None:
        index = self.currentIndex()
        if index < 0 or self.itemText(index) != self.currentText():
            return None
        return self.itemData(index)

    def choose(self, key: str | None) -> bool:
        index = self.findData(key) if key else -1
        self.setCurrentIndex(index)
        if index < 0:
            self.setEditText("")
        return index >= 0


class ValueEditor(QWidget):
    """Entry of a typed value: text, number, date, boolean, closed list or identifier."""

    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.line = QLineEdit()
        self.combo = QComboBox()
        self.problem_label = QLabel()
        self.problem_label.setStyleSheet("color: #c92a2a;")
        self.problem_label.setWordWrap(True)
        for w in (self.line, self.combo, self.problem_label):
            layout.addWidget(w)
        self.line.textChanged.connect(self._changed)
        self.combo.currentIndexChanged.connect(self._changed)
        self.datatype = "string"
        self.configure("string")

    def configure(self, datatype: str, values: tuple[str, ...] | None = None) -> None:
        self.datatype = datatype or "string"
        choices = list(values) if values else (["", "true", "false"]
                                               if self.datatype == "boolean" else None)
        self.combo.blockSignals(True)
        self.combo.clear()
        for value in choices or ():
            self.combo.addItem(value or "(none)", value)
        self.combo.blockSignals(False)
        self.combo.setVisible(choices is not None)
        self.line.setVisible(choices is None)
        self.line.setPlaceholderText(PLACEHOLDERS.get(self.datatype, ""))
        self.line.clear()
        self._changed()

    def value(self) -> str:
        if self.combo.isVisibleTo(self):
            return self.combo.currentData() or ""
        return self.line.text().strip()

    def set_value(self, value: str) -> None:
        if self.combo.isVisibleTo(self):
            self.combo.setCurrentIndex(max(self.combo.findData(value), 0))
        else:
            self.line.setText(value)

    def problem(self) -> str | None:
        value = self.value()
        return datatype_problem(self.datatype, value) if value else None

    def _changed(self) -> None:
        problem = self.problem()
        self.problem_label.setText(problem or "")
        self.problem_label.setVisible(bool(problem))
        self.changed.emit()


# --- explorer -----------------------------------------------------------------------------
class EntityList(QListWidget):
    """Entity list with a mouse gesture: drag an entity onto another to relate them."""

    dropped = Signal(str, str)

    def __init__(self) -> None:
        super().__init__()
        self.setWordWrap(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._press: tuple[QPoint, str] | None = None
        self.dragging = False
        self.drop_key: str | None = None

    def mousePressEvent(self, event) -> None:  # noqa: N802 (Qt API)
        item = self.itemAt(event.position().toPoint())
        self._press = (event.position().toPoint(), item.data(KEY)) if item else None
        self.dragging = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._press is None or not (event.buttons() & Qt.MouseButton.LeftButton):
            super().mouseMoveEvent(event)
            return
        start, _ = self._press
        if (event.position().toPoint() - start).manhattanLength() >= \
                QApplication.startDragDistance():
            self.dragging = True
            self.viewport().setCursor(Qt.CursorShape.DragLinkCursor)
            self._mark(self.itemAt(event.position().toPoint()))
        # no call to the base class while dragging: the selection must not follow

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        press, dragging = self._press, self.dragging
        self._press, self.dragging = None, False
        self.viewport().unsetCursor()
        self._mark(None)
        if dragging and press is not None:
            item = self.itemAt(event.position().toPoint())
            if item is not None and item.data(KEY) and item.data(KEY) != press[1]:
                self.dropped.emit(press[1], item.data(KEY))
            return
        super().mouseReleaseEvent(event)

    def _mark(self, target) -> None:
        self.drop_key = target.data(KEY) if target is not None else None
        for row in range(self.count()):
            item = self.item(row)
            item.setBackground(DROP_TARGET if item is target else QColor(0, 0, 0, 0))


class EntityExplorer(QWidget):
    """Navigable list of the entities recorded in the project."""

    entity_selected = Signal(str)
    relation_dropped = Signal(str, str)
    without_mention_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(_heading("Entities"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search entities…")
        self.search.setClearButtonEnabled(True)
        self.type_filter = QComboBox()
        self.list = EntityList()
        self.summary = _hint()
        self.new_button = QPushButton("New entity without mention…")
        self.new_button.setToolTip("Record an entity the text implies but does not name "
                                   "(only for types the profile allows)")
        for w in (self.search, self.type_filter):
            layout.addWidget(w)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.summary)
        layout.addWidget(self.new_button)
        self.entities: list[wf.Entity] = []
        self.search.textChanged.connect(self._refresh)
        self.type_filter.currentIndexChanged.connect(self._refresh)
        self.list.itemSelectionChanged.connect(self._selected)
        self.list.dropped.connect(self.relation_dropped)
        self.new_button.clicked.connect(lambda: self.without_mention_requested.emit())
        self._quiet = False

    def set_entities(self, entities, roles, can_create_without_mention: bool) -> None:
        keep_type = self.type_filter.currentData()
        self.entities = list(entities)
        self.type_filter.blockSignals(True)
        self.type_filter.clear()
        self.type_filter.addItem("All types", None)
        for role in wf.types_of_kind(roles, wf.ENTITY):
            self.type_filter.addItem(role.label, role.annotation_type)
        self.type_filter.setCurrentIndex(max(self.type_filter.findData(keep_type), 0))
        self.type_filter.blockSignals(False)
        self.new_button.setEnabled(can_create_without_mention)
        self._refresh()

    def _refresh(self) -> None:
        keep = self.selected_key()
        shown = sem.search(self.entities, self.search.text(), self.type_filter.currentData())
        self._quiet = True
        self.list.clear()
        for e in shown:
            if e.mentions:
                count = f"{len(e.mentions)} mention" + ("s" if len(e.mentions) > 1 else "")
            else:
                count = "no mention in the text"
            item = _item(f"{e.label}\n{e.type_label} · {count}", e.key,
                         f"{e.label} — {e.type_label}; {count}")
            if not e.mentions:
                font = item.font()
                font.setItalic(True)
                item.setFont(font)
            self.list.addItem(item)
        self._quiet = False
        self.select(keep, emit=False)
        n = len(self.entities)
        if not n:
            self.summary.setText("No entities yet. Select a passage in the text and choose "
                                 "“Create entity”.")
        else:
            self.summary.setText(f"{len(shown)} of {n} entities shown." if len(shown) != n
                                 else f"{n} entities.")

    def selected_key(self) -> str | None:
        items = self.list.selectedItems()
        return items[0].data(KEY) if items else None

    def select(self, key: str | None, emit: bool = True) -> bool:
        self._quiet = not emit
        found = False
        for row in range(self.list.count()):
            if self.list.item(row).data(KEY) == key:
                self.list.setCurrentRow(row)
                found = True
                break
        if not found:
            self.list.clearSelection()
        self._quiet = False
        return found

    def row_of(self, key: str) -> int:
        return next((r for r in range(self.list.count()) if self.list.item(r).data(KEY) == key),
                    -1)

    def _selected(self) -> None:
        if not self._quiet and (key := self.selected_key()):
            self.entity_selected.emit(key)


# --- entity forms -------------------------------------------------------------------------
class EntityForm(QWidget):
    """Create an entity from the selected passage, or without mention."""

    create_requested = Signal(str, str)  # type, visible name   (from the selection)
    create_without_mention_requested = Signal(str, str)
    cancelled = Signal()
    link_instead = Signal()

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        self.title = _heading("New entity")
        self.passage_label = _hint()
        form = QFormLayout()
        self.type_combo = QComboBox()
        self.name_edit = QLineEdit()
        self.identifier_label = _hint()
        form.addRow("Type:", self.type_combo)
        form.addRow("Name:", self.name_edit)
        form.addRow("Identifier:", self.identifier_label)
        self.hint = _hint()
        buttons = QHBoxLayout()
        self.create_button = QPushButton("Create entity")
        self.create_button.setDefault(True)
        self.cancel_button = QPushButton("Cancel")
        self.link_button = QPushButton("Link to an existing entity instead…")
        buttons.addWidget(self.create_button)
        buttons.addWidget(self.cancel_button)
        buttons.addStretch(1)
        layout.addWidget(self.title)
        layout.addWidget(self.passage_label)
        layout.addLayout(form)
        layout.addWidget(self.hint)
        layout.addLayout(buttons)
        layout.addWidget(self.link_button)
        layout.addStretch(1)
        self.without_mention = False
        self.identifier_for = lambda annotation_type: None  # set by the workspace
        self.type_combo.currentIndexChanged.connect(self._type_changed)
        self.name_edit.textChanged.connect(self._update)
        self.create_button.clicked.connect(self._create)
        self.cancel_button.clicked.connect(lambda: self.cancelled.emit())
        self.link_button.clicked.connect(lambda: self.link_instead.emit())

    def open(self, roles: list[wf.TypeRole], passage: str | None,
             preferred: str | None = None, return_note: str = "") -> None:
        self.without_mention = passage is None
        self.type_combo.blockSignals(True)
        self.type_combo.clear()
        for role in roles:
            self.type_combo.addItem(role.label, role.annotation_type)
        index = self.type_combo.findData(preferred) if preferred else 0
        self.type_combo.setCurrentIndex(max(index, 0))
        self.type_combo.blockSignals(False)
        if self.without_mention:
            self.title.setText("New entity without mention")
            self.passage_label.setText("The text implies this entity but does not name it. No "
                                       "passage will be attached: it is recorded as an entity "
                                       "without mention." + (f"<br>{return_note}"
                                                             if return_note else ""))
            self.name_edit.clear()
            self.name_edit.setPlaceholderText("Name shown for the entity, e.g. "
                                              "“Compensation of 1299”")
        else:
            self.title.setText("New entity")
            self.passage_label.setText(f"Mention: <b>“{passage}”</b>"
                                       + (f"<br>{return_note}" if return_note else ""))
            self.name_edit.setText(passage)
        self.link_button.setVisible(not self.without_mention)
        self._type_changed()
        self.name_edit.setFocus()

    def current_type(self) -> str | None:
        return self.type_combo.currentData()

    def _type_changed(self) -> None:
        identifier = self.identifier_for(self.current_type()) if self.current_type() else None
        self.identifier_label.setText(
            f"generated automatically ({identifier})" if identifier else
            "none: each mention is its own entity")
        self._update()

    def _update(self) -> None:
        problem = None
        if self.type_combo.count() == 0:
            problem = ("The profile has no entity type that can be created without a mention."
                       if self.without_mention else "The profile defines no entity types.")
        elif not self.name_edit.text().strip():
            problem = "Give the entity a name."
        self.hint.setText(problem or "")
        self.create_button.setEnabled(problem is None)

    def _create(self) -> None:
        if not self.create_button.isEnabled():
            return
        signal = (self.create_without_mention_requested if self.without_mention
                  else self.create_requested)
        signal.emit(self.current_type(), self.name_edit.text().strip())


class LinkForm(QWidget):
    """Link the selected passage to an entity that already exists (a new mention)."""

    link_requested = Signal(str)
    cancelled = Signal()
    create_instead = Signal()

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.addWidget(_heading("Link to an existing entity"))
        self.passage_label = _hint()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by name or identifier…")
        self.search.setClearButtonEnabled(True)
        self.type_filter = QComboBox()
        self.list = _list(140, 16777215)
        self.hint = _hint()
        buttons = QHBoxLayout()
        self.link_button = QPushButton("Link mention")
        self.link_button.setDefault(True)
        self.cancel_button = QPushButton("Cancel")
        self.create_button = QPushButton("Create a new entity instead…")
        buttons.addWidget(self.link_button)
        buttons.addWidget(self.cancel_button)
        buttons.addStretch(1)
        for w in (self.passage_label, self.search, self.type_filter):
            layout.addWidget(w)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.hint)
        layout.addLayout(buttons)
        layout.addWidget(self.create_button)
        self.entities: list[wf.Entity] = []
        self.labels: dict[str, str] = {}
        self.search.textChanged.connect(self._refresh)
        self.type_filter.currentIndexChanged.connect(self._refresh)
        self.list.itemSelectionChanged.connect(self._update)
        self.list.itemDoubleClicked.connect(lambda _: self._link())
        self.link_button.clicked.connect(self._link)
        self.cancel_button.clicked.connect(lambda: self.cancelled.emit())
        self.create_button.clicked.connect(lambda: self.create_instead.emit())

    def open(self, passage: str, entities, roles, labels: dict[str, str]) -> None:
        self.passage_label.setText(f"New mention: <b>“{passage}”</b>")
        self.entities = [e for e in entities if e.identity]  # only shared identities
        self.labels = labels
        self.type_filter.blockSignals(True)
        self.type_filter.clear()
        self.type_filter.addItem("All types", None)
        for role in wf.types_of_kind(roles, wf.ENTITY):
            if role.identity:
                self.type_filter.addItem(role.label, role.annotation_type)
        self.type_filter.blockSignals(False)
        self.search.setText(passage)
        self._refresh()
        if self.list.count() == 0 and passage:
            self.search.clear()  # no name matches the passage: show everything
        self.search.setFocus()

    def _refresh(self) -> None:
        self.list.clear()
        for e in sem.search(self.entities, self.search.text(), self.type_filter.currentData()):
            count = f"{len(e.mentions)} mention(s)" if e.mentions else "no mention yet"
            self.list.addItem(_item(f"{self.labels.get(e.key, e.label)} — {count}", e.key))
        if self.list.count() == 1:
            self.list.setCurrentRow(0)
        self._update()

    def selected_key(self) -> str | None:
        items = self.list.selectedItems()
        return items[0].data(KEY) if items else None

    def choose(self, key: str) -> bool:
        for row in range(self.list.count()):
            if self.list.item(row).data(KEY) == key:
                self.list.setCurrentRow(row)
                return True
        return False

    def _update(self) -> None:
        self.link_button.setEnabled(self.selected_key() is not None)
        self.hint.setText("" if self.entities else "There are no entities to link to yet: "
                          "create one.")

    def _link(self) -> None:
        if (key := self.selected_key()) is not None:
            self.link_requested.emit(key)


class EntityCard(QWidget):
    """Identification, properties, relations and mentions of the selected entity."""

    rename_requested = Signal(str, str)
    identifier_requested = Signal(str)
    delete_requested = Signal(str)
    add_property_requested = Signal(str)
    add_relation_requested = Signal(str)
    add_mention_requested = Signal(str)
    navigate_requested = Signal(str)  # annotation id (mention or evidence)
    open_property = Signal(str)
    open_value = Signal(str, str)  # entity key, attribute
    open_relation = Signal(str)
    open_entity = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        self.title = QLabel()
        font = self.title.font()
        font.setPointSize(font.pointSize() + 3)
        font.setBold(True)
        self.title.setFont(font)
        self.title.setWordWrap(True)
        self.subtitle = _hint()
        layout.addWidget(self.title)
        layout.addWidget(self.subtitle)

        name_row = QHBoxLayout()
        self.name_edit = QLineEdit()
        self.rename_button = QPushButton("Rename")
        name_row.addWidget(QLabel("Name:"))
        name_row.addWidget(self.name_edit, 1)
        name_row.addWidget(self.rename_button)
        layout.addLayout(name_row)
        self.details_toggle = QToolButton()
        self.details_toggle.setText("Identifier ▸")
        self.details_toggle.setCheckable(True)
        self.details_toggle.setAutoRaise(True)
        self.details = QWidget()
        details = QHBoxLayout(self.details)
        details.setContentsMargins(12, 0, 0, 0)
        self.identifier_label = QLabel()
        self.identifier_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        self.identifier_button = QPushButton("Change identifier…")
        details.addWidget(self.identifier_label, 1)
        details.addWidget(self.identifier_button)
        self.details.setVisible(False)
        layout.addWidget(self.details_toggle)
        layout.addWidget(self.details)

        self.properties_list = _list(70)
        self.add_property_button = QPushButton("Add property")
        self.relations_list = _list(70)
        self.add_relation_button = QPushButton("Create relation")
        self.mentions_list = _list(60)
        self.add_mention_button = QPushButton("Add mention (selected passage)")
        self.sections: dict[str, tuple] = {}
        for title, widget, button in (("Properties", self.properties_list,
                                       self.add_property_button),
                                      ("Relations", self.relations_list,
                                       self.add_relation_button),
                                      ("Mentions in the text", self.mentions_list,
                                       self.add_mention_button)):
            row = QHBoxLayout()
            heading = _heading(title)
            row.addWidget(heading)
            row.addStretch(1)
            row.addWidget(button)
            layout.addLayout(row)
            layout.addWidget(widget)
            self.sections[title] = (heading, widget, button)
        self.delete_button = QPushButton("Delete entity…")
        layout.addWidget(self.delete_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
        self.key: str | None = None
        self.details_toggle.toggled.connect(self._toggle_details)
        self.rename_button.clicked.connect(self._rename)
        self.name_edit.returnPressed.connect(self._rename)
        self.identifier_button.clicked.connect(
            lambda: self.key and self.identifier_requested.emit(self.key))
        self.delete_button.clicked.connect(lambda: self.key and self.delete_requested.emit(self.key))
        self.add_property_button.clicked.connect(
            lambda: self.key and self.add_property_requested.emit(self.key))
        self.add_relation_button.clicked.connect(
            lambda: self.key and self.add_relation_requested.emit(self.key))
        self.add_mention_button.clicked.connect(
            lambda: self.key and self.add_mention_requested.emit(self.key))
        self.mentions_list.itemClicked.connect(
            lambda item: self.navigate_requested.emit(item.data(KEY)))
        self.properties_list.itemClicked.connect(self._property_clicked)
        self.relations_list.itemClicked.connect(self._relation_clicked)

    def _toggle_details(self, shown: bool) -> None:
        self.details.setVisible(shown)
        self.details_toggle.setText("Identifier ▾" if shown else "Identifier ▸")

    def _rename(self) -> None:
        if self.key is not None:
            self.rename_requested.emit(self.key, self.name_edit.text().strip())

    def _relation_clicked(self, item) -> None:
        self.open_relation.emit(item.data(KEY))

    def _property_clicked(self, item) -> None:
        key = item.data(KEY)
        if key and key.startswith(VALUE):
            self.open_value.emit(self.key, key[len(VALUE):])
        elif key:
            self.open_property.emit(key)

    def show_entity(self, entity: wf.Entity, view: wf.EntityOverview, role: wf.TypeRole,
                    selection: bool, values=(), property_types: int = 0) -> None:
        """``values``: the entity's declared values (``semantic.EntityValue``);
        ``property_types``: how many property types the profile allows for it. With
        neither, the Properties section is hidden (nothing is missing) and creating a
        relation is the highlighted action."""
        self.key = entity.key
        self.title.setText(entity.label)
        if entity.mentions:
            evidence = (f"{len(entity.mentions)} mention" + ("s" if len(entity.mentions) > 1
                                                             else "") + " in the text")
        else:
            evidence = "<b>no mention in the text</b> (recorded without a passage)"
        self.subtitle.setText(f"{entity.type_label} · {evidence}")
        self.name_edit.setText(entity.label)
        self.identifier_label.setText(entity.identity or "none (each mention is its own entity)")
        self.identifier_button.setEnabled(bool(entity.identity))
        self.properties_list.clear()
        for value in values:
            shown = value.value or "not defined"
            self.properties_list.addItem(_item(
                f"{value.label}: {shown}" + (f"\n   evidence: “{value.evidence}”"
                                             if value.value and value.evidence else ""),
                VALUE + value.attribute, "Click to enter or edit it"))
        for item in view.properties:
            self.properties_list.addItem(_item(f"{item.text}\n   evidence: “{item.passage}”",
                                               item.annotation_id))
        if not view.properties and not values:
            self.properties_list.addItem(_item("No properties yet.", None))
        has_properties = bool(values) or property_types > 0 or bool(view.properties)
        for widget in self.sections["Properties"]:
            widget.setVisible(has_properties)
        font = self.add_relation_button.font()
        font.setBold(not has_properties)
        self.add_relation_button.setFont(font)
        self.add_relation_button.setDefault(not has_properties)
        self.relations_list.clear()
        for item in view.outgoing:
            self.relations_list.addItem(_item(f"→ {item.text}\n   evidence: “{item.passage}”",
                                              item.annotation_id))
        for item in view.incoming:
            self.relations_list.addItem(_item(f"← {item.text}\n   evidence: “{item.passage}”",
                                              item.annotation_id))
        if not (view.outgoing or view.incoming):
            self.relations_list.addItem(_item("No relations yet.", None))
        self.mentions_list.clear()
        for item in view.mentions:
            self.mentions_list.addItem(_item(item.text, item.annotation_id,
                                             "Click to show it in the text"))
        if not view.mentions:
            self.mentions_list.addItem(_item("No mention: the entity is recorded without a "
                                             "passage of the text.", None))
        can_own = bool(entity.identity)
        self.add_property_button.setEnabled(can_own or bool(values))
        self.add_relation_button.setEnabled(can_own)
        self.add_mention_button.setEnabled(bool(entity.identity) and selection)
        self.add_mention_button.setToolTip("" if selection else
                                           "Select a passage in the text first")


# --- properties ---------------------------------------------------------------------------
class PropertyEditor(QWidget):
    """Entity → Add property → type and value, with its evidence in the text."""

    create_requested = Signal(str, str, str)  # owner key, type, normalised value
    value_requested = Signal(str, str)  # annotation id, normalised value (edit)
    entity_value_requested = Signal(str, str, str)  # entity key, attribute, value ("" clears)
    edit_requested = Signal(str)  # annotation id of an existing property
    delete_requested = Signal(str)
    create_owner_requested = Signal()
    navigate_requested = Signal(str)
    selection_wanted = Signal()  # “Use selected passage”
    new_requested = Signal()  # “Add property”

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        self.header = _heading("Properties")
        self.list = _list(80)
        row = QHBoxLayout()
        self.new_button = QPushButton("Add property")
        self.delete_button = QPushButton("Delete property")
        row.addWidget(self.new_button)
        row.addWidget(self.delete_button)
        row.addStretch(1)
        layout.addWidget(self.header)
        layout.addWidget(self.list)
        layout.addLayout(row)

        self.form = QFrame()
        self.form.setFrameShape(QFrame.Shape.StyledPanel)
        form_layout = QVBoxLayout(self.form)
        self.form_title = _heading("New property")
        fields = QFormLayout()
        self.owner = EntityChooser()
        self.create_owner_button = QPushButton("Create entity…")
        owner_row = QHBoxLayout()
        owner_row.addWidget(self.owner, 1)
        owner_row.addWidget(self.create_owner_button)
        self.type_combo = QComboBox()
        self.passage_label = _hint()
        self.use_selection_button = QPushButton("Use selected passage")
        passage_row = QHBoxLayout()
        passage_row.addWidget(self.passage_label, 1)
        passage_row.addWidget(self.use_selection_button)
        self.normalised = ValueEditor()
        self.normalised_label = QLabel("Normalised value:")
        fields.addRow("Belongs to:", owner_row)
        fields.addRow("Property:", self.type_combo)
        fields.addRow("Value and evidence:", passage_row)
        fields.addRow(self.normalised_label, self.normalised)
        self.hint = _hint()
        buttons = QHBoxLayout()
        self.save_button = QPushButton("Add property")
        self.save_button.setDefault(True)
        self.clear_button = QPushButton("Remove value")
        self.cancel_button = QPushButton("Cancel")
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.clear_button)
        buttons.addWidget(self.cancel_button)
        buttons.addStretch(1)
        form_layout.addWidget(self.form_title)
        form_layout.addLayout(fields)
        form_layout.addWidget(self.hint)
        form_layout.addLayout(buttons)
        layout.addWidget(self.form)
        layout.addStretch(1)

        self.target = None  # the passage captured for the property
        self.passage = ""
        self.editing: str | None = None  # annotation id when an existing property is shown
        self.roles: dict = {}
        self.types_for = lambda owner_key: []  # set by the workspace
        self.values_for = lambda owner_key: []  # declared entity values (semantic.EntityValue)
        self.edit_id: str | None = None  # existing property whose value is being edited
        self.owner.currentIndexChanged.connect(self._owner_changed)
        self.owner.editTextChanged.connect(lambda _: self._update())
        self.type_combo.currentIndexChanged.connect(self._type_changed)
        self.normalised.changed.connect(self._update)
        self.save_button.clicked.connect(self._save)
        self.clear_button.clicked.connect(self._clear)
        self.cancel_button.clicked.connect(self.close_form)
        self.new_button.clicked.connect(lambda: self.new_requested.emit())
        self.use_selection_button.clicked.connect(lambda: self.selection_wanted.emit())
        self.delete_button.clicked.connect(
            lambda: self.editing and self.delete_requested.emit(self.editing))
        self.create_owner_button.clicked.connect(lambda: self.create_owner_requested.emit())
        self.list.itemClicked.connect(self._item_clicked)
        self.form.setVisible(False)

    # list
    def set_assertions(self, items: list[sem.Assertion], owner_label: str | None) -> None:
        keep = self.editing
        self.header.setText(f"Properties of {owner_label}" if owner_label else "All properties")
        self.list.clear()
        for a in items:
            mark = "⚠ " if a.problems else ""
            self.list.addItem(_item(f"{mark}{a.text}\n   evidence: “{a.passage}”",
                                    a.annotation_id, "\n".join(a.problems)))
        if not items:
            self.list.addItem(_item("No properties yet. Select an entity and choose “Add "
                                    "property”, or select the passage that states the value.",
                                    None))
        if keep:
            self.select(keep)
        self.delete_button.setEnabled(self.editing is not None)

    def select(self, annotation_id: str) -> bool:
        for row in range(self.list.count()):
            if self.list.item(row).data(KEY) == annotation_id:
                self.list.setCurrentRow(row)
                return True
        return False

    def _item_clicked(self, item) -> None:
        key = item.data(KEY)
        if key:
            self.editing = key
            self.delete_button.setEnabled(True)
            self.navigate_requested.emit(key)
            self.edit_requested.emit(key)

    # form
    def open_form(self, entities, labels, owner_key: str | None, target, passage: str,
                  candidates: list[str] = (), preferred_type: str | None = None) -> None:
        self.editing = None
        self.edit_id = None
        self.delete_button.setEnabled(False)
        self.form.setVisible(True)
        self.form_title.setText("New property")
        self.owner.setEnabled(True)
        self.type_combo.setEnabled(True)
        self.owner.set_entities([e for e in entities if e.identity or self.values_for(e.key)],
                                labels, keep="")
        if candidates and owner_key is None and len(candidates) == 1:
            owner_key = candidates[0]
        self.owner.choose(owner_key)
        self.candidates = list(candidates)
        self.set_passage(target, passage)
        self._owner_changed(preferred_type)

    def set_passage(self, target, passage: str) -> None:
        self.target, self.passage = target, passage
        self.passage_label.setText(f"“{passage}”" if target is not None else
                                   "<i>select in the text the passage that states the value, "
                                   "then press “Use selected passage”</i>")
        self._update()

    def open_edit(self, entities, labels, owner_key: str, annotation_type: str, passage: str,
                  value: str, annotation_id: str) -> None:
        """Edit the normalised value of an existing property (its owner, type and
        passage stay; delete and recreate the property to change those)."""
        self.open_form(entities, labels, owner_key, None, passage, (), annotation_type)
        self.edit_id = self.editing = annotation_id
        self.delete_button.setEnabled(True)
        self.form_title.setText("Edit property")
        self.owner.setEnabled(False)
        self.type_combo.setEnabled(False)
        self.passage_label.setText(f"“{passage}”")
        self.use_selection_button.setVisible(False)
        self.normalised.set_value(value)
        self._update()

    def close_form(self) -> None:
        self.form.setVisible(False)
        self.target = None
        self.edit_id = None

    def _owner_changed(self, preferred_type: str | None = None) -> None:
        keep = preferred_type if isinstance(preferred_type, str) else self.type_combo.currentData()
        self.type_combo.blockSignals(True)
        self.type_combo.clear()
        for value in self.values_for(self.owner.key()):
            self.type_combo.addItem(value.label, VALUE + value.attribute)
        for role in self.types_for(self.owner.key()):
            self.type_combo.addItem(role.label, role.annotation_type)
        self.type_combo.setCurrentIndex(max(self.type_combo.findData(keep), 0))
        self.type_combo.blockSignals(False)
        self._type_changed()

    def current_type(self) -> str | None:
        return self.type_combo.currentData()

    def current_value(self):
        """The entity value being entered (``semantic.EntityValue``), or None."""
        kind = self.current_type() or ""
        if not kind.startswith(VALUE):
            return None
        attribute = kind[len(VALUE):]
        return next((v for v in self.values_for(self.owner.key()) if v.attribute == attribute),
                    None)

    def _type_changed(self) -> None:
        value = self.current_value()
        role = self.roles.get(self.current_type())
        regularised = (value is None and role is not None and role.value_source != "attribute"
                       and role.regularised)
        normalised = value is not None or regularised or (
            role is not None and role.value_source == "attribute")
        self.normalised_label.setVisible(normalised)
        self.normalised.setVisible(normalised)
        self.use_selection_button.setVisible(value is None and self.edit_id is None)
        self.clear_button.setVisible(value is not None and bool(value.value))
        if value is not None:
            self.normalised_label.setText(f"{value.label}:")
            self.normalised.configure(value.datatype)
            self.normalised.set_value(value.value or "")
            self.passage_label.setText(
                f"the mention “{value.evidence}”" if value.evidence else
                "no passage (entity without mention)")
            self.save_button.setText("Save")
            self.form_title.setText(f"{value.label} — entered by the researcher")
        else:
            self.normalised_label.setText("Regularised form (optional):" if regularised
                                          else "Normalised value:")
            self.normalised.setToolTip(
                "The form as regularised by you (e.g. modern spelling); the passage as written "
                "is kept. Leave it empty if the passage needs none." if regularised else "")
            if normalised:
                self.normalised.configure("string" if regularised else role.datatype)
            if self.edit_id is None:
                self.set_passage(self.target, self.passage)
                self.save_button.setText("Add property")
                self.form_title.setText("New property")
            else:
                self.save_button.setText("Save")
        self._update()

    def problem(self) -> str | None:
        if self.owner.key() is None:
            if getattr(self, "candidates", None) and len(self.candidates) > 1:
                return "Several entities contain this passage: choose the one it belongs to."
            return "Choose the entity the property belongs to (or create it)."
        if self.current_type() is None:
            return "The profile defines no property for this kind of entity."
        if self.current_value() is not None:
            if not self.normalised.value():
                return "Enter the value (it is never filled in automatically)."
            return self.normalised.problem()
        if self.edit_id is not None:
            return self.normalised.problem()
        if self.target is None:
            return "Select the passage that states the value."
        role = self.roles.get(self.current_type())
        if role is not None and role.value_source == "text" and role.datatype != "string":
            if (why := datatype_problem(role.datatype, self.passage)) is not None:
                return f"The selected passage is not a valid value: {why}."
        return self.normalised.problem() if self.normalised.isVisibleTo(self.form) else None

    def _update(self) -> None:
        problem = self.problem()
        self.hint.setText(problem or "")
        self.save_button.setEnabled(problem is None)
        self.create_owner_button.setVisible(self.owner.key() is None)

    def _save(self) -> None:
        if self.problem() is not None:
            return
        value = self.normalised.value() if self.normalised.isVisibleTo(self.form) else ""
        entity_value = self.current_value()
        if entity_value is not None:
            self.entity_value_requested.emit(self.owner.key(), entity_value.attribute, value)
        elif self.edit_id is not None:
            self.value_requested.emit(self.edit_id, value)
        else:
            self.create_requested.emit(self.owner.key(), self.current_type(), value)

    def _clear(self) -> None:
        entity_value = self.current_value()
        if entity_value is not None:
            self.entity_value_requested.emit(self.owner.key(), entity_value.attribute, "")


# --- relations ----------------------------------------------------------------------------
class RelationEditor(QWidget):
    """Subject → relation → object, with its evidence in the text."""

    create_requested = Signal(str, str, str)  # subject key, type, object key
    change_requested = Signal(str, str, str)  # annotation id, subject key, object key
    delete_requested = Signal(str)
    create_object_requested = Signal()
    navigate_requested = Signal(str)
    selection_wanted = Signal()  # “Use selected passage”
    new_requested = Signal()  # “Create relation”

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        self.header = _heading("Relations")
        self.list = _list(80)
        row = QHBoxLayout()
        self.new_button = QPushButton("Create relation")
        self.delete_button = QPushButton("Delete relation")
        row.addWidget(self.new_button)
        row.addWidget(self.delete_button)
        row.addStretch(1)
        layout.addWidget(self.header)
        layout.addWidget(self.list)
        layout.addLayout(row)

        self.form = QFrame()
        self.form.setFrameShape(QFrame.Shape.StyledPanel)
        form_layout = QVBoxLayout(self.form)
        self.form_title = _heading("New relation")
        fields = QFormLayout()
        self.subject = EntityChooser()
        self.type_combo = QComboBox()
        self.object = EntityChooser()
        self.create_object_button = QPushButton("Create entity…")
        object_row = QHBoxLayout()
        object_row.addWidget(self.object, 1)
        object_row.addWidget(self.create_object_button)
        self.evidence_label = _hint()
        self.use_selection_button = QPushButton("Use selected passage")
        evidence_row = QHBoxLayout()
        evidence_row.addWidget(self.evidence_label, 1)
        evidence_row.addWidget(self.use_selection_button)
        fields.addRow("Subject:", self.subject)
        fields.addRow("Relation:", self.type_combo)
        fields.addRow("Object:", object_row)
        fields.addRow("Evidence:", evidence_row)
        self.statement = QLabel()
        self.statement.setWordWrap(True)
        self.hint = _hint()
        buttons = QHBoxLayout()
        self.save_button = QPushButton("Create relation")
        self.save_button.setDefault(True)
        self.cancel_button = QPushButton("Cancel")
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.cancel_button)
        buttons.addStretch(1)
        form_layout.addWidget(self.form_title)
        form_layout.addLayout(fields)
        form_layout.addWidget(self.statement)
        form_layout.addWidget(self.hint)
        form_layout.addLayout(buttons)
        layout.addWidget(self.form)
        layout.addStretch(1)

        self.target = None
        self.passage = ""
        self.editing: str | None = None
        self.entities: list[wf.Entity] = []
        self.labels: dict[str, str] = {}
        self.types_for = lambda subject_key, object_key: []
        self.objects_for = lambda annotation_type, subject_key: []
        self.auto_evidence = lambda subject_key, object_key: None  # -> (target, passage)
        self.subject.currentIndexChanged.connect(self._participants_changed)
        self.object.currentIndexChanged.connect(self._participants_changed)
        self.subject.editTextChanged.connect(lambda _: self._update())
        self.object.editTextChanged.connect(lambda _: self._update())
        self.type_combo.currentIndexChanged.connect(self._type_changed)
        self.save_button.clicked.connect(self._save)
        self.cancel_button.clicked.connect(self.close_form)
        self.new_button.clicked.connect(lambda: self.new_requested.emit())
        self.use_selection_button.clicked.connect(lambda: self.selection_wanted.emit())
        self.delete_button.clicked.connect(
            lambda: self.editing and self.delete_requested.emit(self.editing))
        self.create_object_button.clicked.connect(lambda: self.create_object_requested.emit())
        self.list.itemClicked.connect(self._item_clicked)
        self.form.setVisible(False)
        self._evidence_auto = False

    def set_assertions(self, items: list[sem.Assertion], subject_label: str | None) -> None:
        keep = self.editing
        self.header.setText(f"Relations of {subject_label}" if subject_label else "All relations")
        self.list.clear()
        for a in items:
            mark = "⚠ " if a.problems else ""
            self.list.addItem(_item(f"{mark}{a.text}\n   evidence: “{a.passage}”",
                                    a.annotation_id, "\n".join(a.problems)))
        if not items:
            self.list.addItem(_item("No relations yet. Choose “Create relation”, or drag an "
                                    "entity onto another in the entity list.", None))
        if keep:
            self.select(keep)
        self.delete_button.setEnabled(self.editing is not None)

    def select(self, annotation_id: str) -> bool:
        for row in range(self.list.count()):
            if self.list.item(row).data(KEY) == annotation_id:
                self.list.setCurrentRow(row)
                return True
        return False

    def _item_clicked(self, item) -> None:
        key = item.data(KEY)
        if key:
            self.editing = key
            self.delete_button.setEnabled(True)
            self.navigate_requested.emit(key)

    def open_form(self, entities, labels, subject_key: str | None, object_key: str | None,
                  target, passage: str, annotation_type: str | None = None) -> None:
        self.editing = None
        self.delete_button.setEnabled(False)
        self.entities, self.labels = list(entities), labels
        self.form.setVisible(True)
        self.form_title.setText("New relation")
        self.subject.set_entities([e for e in entities if e.identity], labels, keep="")
        self.subject.choose(subject_key)
        self.object.set_entities(entities, labels, keep="")
        self.object.choose(object_key)
        self.target, self.passage, self._evidence_auto = target, passage, False
        self._participants_changed(annotation_type)

    def draft(self) -> dict:
        return {"subject": self.subject.key(), "object": self.object.key(),
                "type": self.current_type(), "target": None if self._evidence_auto
                else self.target, "passage": "" if self._evidence_auto else self.passage}

    def set_passage(self, target, passage: str) -> None:
        self.target, self.passage, self._evidence_auto = target, passage, False
        self._update()

    def close_form(self) -> None:
        self.form.setVisible(False)
        self.target = None

    def current_type(self) -> str | None:
        return self.type_combo.currentData()

    def _participants_changed(self, preferred_type=None) -> None:
        keep = preferred_type if isinstance(preferred_type, str) else self.current_type()
        self.type_combo.blockSignals(True)
        self.type_combo.clear()
        for role in self.types_for(self.subject.key(), self.object.key()):
            self.type_combo.addItem(role.label, role.annotation_type)
        index = self.type_combo.findData(keep) if keep else -1
        self.type_combo.setCurrentIndex(index if index >= 0 else
                                        (0 if self.type_combo.count() == 1 else -1))
        self.type_combo.blockSignals(False)
        self._type_changed()

    def _type_changed(self) -> None:
        # the object chooser offers only what the profile allows for this relation
        if self.current_type():
            allowed = self.objects_for(self.current_type(), self.subject.key())
            keep = self.object.key()
            self.object.blockSignals(True)
            self.object.set_entities(allowed, self.labels, keep=keep or "")
            self.object.blockSignals(False)
        if self._evidence_auto or self.target is None:
            found = self.auto_evidence(self.subject.key(), self.object.key())
            if found is not None:
                self.target, self.passage = found
                self._evidence_auto = True
            elif self._evidence_auto:
                self.target, self.passage, self._evidence_auto = None, "", False
        self._update()

    def problem(self) -> str | None:
        if self.subject.key() is None:
            return "Choose the subject entity."
        if self.object.key() is None:
            return "Choose the object entity (or create it)."
        if self.type_combo.count() == 0:
            return "The profile defines no relation between these two entities."
        if self.current_type() is None:
            return "Choose the relation."
        if self.target is None:
            return "Select in the text the passage that states this relation (its evidence)."
        return None

    def _update(self) -> None:
        if self.target is None:
            self.evidence_label.setText("<i>select the passage that states the relation, then "
                                        "press “Use selected passage”</i>")
        else:
            note = " (passage mentioning both)" if self._evidence_auto else ""
            self.evidence_label.setText(f"“{self.passage}”{note}")
        subject = self.labels.get(self.subject.key() or "", "…").split(" · ")[0]
        obj = self.labels.get(self.object.key() or "", "…").split(" · ")[0]
        relation = self.type_combo.currentText() or "…"
        self.statement.setText(f"<b>{subject}</b> → {relation} → <b>{obj}</b>")
        problem = self.problem()
        self.hint.setText(problem or "")
        self.save_button.setEnabled(problem is None)

    def _save(self) -> None:
        if self.problem() is None:
            self.create_requested.emit(self.subject.key(), self.current_type(),
                                       self.object.key())


# --- the contextual panel -------------------------------------------------------------------
class SelectionBar(QFrame):
    """What can be done with the passage selected in the text (also in the context menu)."""

    def __init__(self) -> None:
        super().__init__()
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet("SelectionBar { background: #fff9db; }")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 3, 6, 3)
        self.label = QLabel()
        self.label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.create_button = QPushButton("Create entity")
        self.link_button = QPushButton("Link to entity")
        self.property_button = QPushButton("Add property")
        self.relation_button = QPushButton("Use as relation evidence")
        layout.addWidget(self.label, 1)
        for b in (self.create_button, self.link_button, self.property_button,
                  self.relation_button):
            layout.addWidget(b)


class ContextPanel(QWidget):
    """Entities | Properties | Relations, with the editor for the operation in hand."""

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        top = QHBoxLayout()
        self.nav = QTabBar()
        for label in NAV_LABELS:
            self.nav.addTab(label)
        self.nav.setStyleSheet(NAV_STYLE)
        self.nav.setDrawBase(False)
        self.advanced_button = QToolButton()
        self.advanced_button.setText("Advanced ▸")
        self.advanced_button.setCheckable(True)
        self.advanced_button.setToolTip("Advanced editor: TEI annotations and text markup "
                                        "(also for projects opened with an older profile)")
        top.addWidget(self.nav)
        top.addStretch(1)
        top.addWidget(self.advanced_button)
        layout.addLayout(top)
        self.selection_bar = SelectionBar()
        layout.addWidget(self.selection_bar)
        self.notice = QLabel()
        self.notice.setWordWrap(True)
        self.notice.setStyleSheet("background: #fff4e6; padding: 6px;")
        self.notice_buttons = QWidget()
        nb = QHBoxLayout(self.notice_buttons)
        nb.setContentsMargins(0, 0, 0, 0)
        self.import_button = QPushButton("Import a categorised profile…")
        self.continue_button = QPushButton("Continue in the advanced editor")
        nb.addWidget(self.import_button)
        nb.addWidget(self.continue_button)
        nb.addStretch(1)
        layout.addWidget(self.notice)
        layout.addWidget(self.notice_buttons)

        self.entity_stack = QStackedWidget()
        self.empty = _hint()
        self.empty.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.card = EntityCard()
        self.entity_form = EntityForm()
        self.link_form = LinkForm()
        for w in (self.empty, self.card, self.entity_form, self.link_form):
            self.entity_stack.addWidget(w)
        self.properties = PropertyEditor()
        self.relations = RelationEditor()
        self.advanced = QWidget()  # replaced by the advanced editor (MainWindow)
        self.pages = QStackedWidget()
        for w in (self.entity_stack, self.properties, self.relations):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(w)
            self.pages.addWidget(scroll)
        self.advanced_page = QWidget()
        QVBoxLayout(self.advanced_page).setContentsMargins(0, 0, 0, 0)
        self.pages.addWidget(self.advanced_page)
        layout.addWidget(self.pages, 1)
        self.nav.currentChanged.connect(self._nav_changed)
        self.advanced_button.toggled.connect(self.show_advanced)

    def set_advanced_editor(self, widget: QWidget) -> None:
        self.advanced_page.layout().addWidget(widget)

    def operation(self) -> int:
        return -1 if self.advanced_button.isChecked() else self.nav.currentIndex()

    def show_operation(self, index: int) -> None:
        self.advanced_button.setChecked(False)
        self.nav.setCurrentIndex(index)
        self.pages.setCurrentIndex(index)

    def show_advanced(self, shown: bool = True) -> None:
        self.advanced_button.blockSignals(True)
        self.advanced_button.setChecked(shown)
        self.advanced_button.blockSignals(False)
        self.advanced_button.setText("Advanced ▾" if shown else "Advanced ▸")
        self.pages.setCurrentIndex(3 if shown else self.nav.currentIndex())

    def _nav_changed(self, index: int) -> None:
        self.show_advanced(False)
        self.pages.setCurrentIndex(index)
