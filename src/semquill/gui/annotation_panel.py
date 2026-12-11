"""Annotation list and profile-driven property editor.

The panel never mutates the project: it emits requests that the main window
executes through ``Project`` (which enforces all domain rules).
"""

from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QSplitter,
    QTabBar,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from semquill.domain.mapping import AttributeUse, SemanticMapping
from semquill.domain.profile import ProfileError, ProfileRule, TEIProfile
from semquill.profiles.capabilities import POINTER_ATTRIBUTES
from semquill.project import workflow as wf


HIGHLIGHT_STYLE = "border: 2px solid #e67700; border-radius: 3px; padding: 1px;"
# The active category tab must stand out.
TAB_STYLE = ("QTabBar::tab { padding: 6px 14px; margin-right: 2px; border: 1px solid "
             "palette(mid); border-bottom: none; border-top-left-radius: 4px; "
             "border-top-right-radius: 4px; background: palette(button); }"
             "QTabBar::tab:selected { background: palette(base); font-weight: bold; "
             "border: 2px solid palette(highlight); border-bottom: none; }"
             "QTabBar::tab:disabled { color: palette(placeholder-text); }")
DROP_TARGET = QColor(255, 236, 179)  # row under the pointer while dragging an entity
PROFILE_HELP = ("The active TEI profile is a selection from the TEI standard: it defines "
                "which annotation types and attributes can be used in this project. "
                "TEI itself offers many more elements.")


def describe_use(use: AttributeUse) -> str:
    """One mapping use of an attribute, in plain words."""
    if use.role == "subject":
        return f"identifies the generated RDF resource (subject IRI, rule “{use.rule_id}”)"
    if use.role == "selector":
        return f"selects rule “{use.rule_id}” when it equals “{use.predicate}”"
    kind = "an IRI" if use.term == "iri" else (
        f"a {use.datatype} value" if use.datatype else "a text value")
    return f"generates {use.predicate} as {kind} (rule “{use.rule_id}”)"


class LinkEditor(QWidget):
    """Links from one annotation to other annotations (a pointer attribute such as
    TEI @corresp), edited by choosing annotations, never by typing identifiers.

    ``text()``/``setText()`` use the stored form ("#id #id"), so the property
    form treats it like any other field. A link whose target no longer exists
    stays visible and is marked, so it can be removed.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._labels: dict[str, str] = {}
        self._order: list[str] = []
        self.links = QListWidget()
        self.links.setAccessibleName("Linked annotations")
        self.links.setMaximumHeight(90)
        self.choice = QComboBox()
        self.choice.setAccessibleName("Annotation to link to")
        self.add_button = QPushButton("Add link")
        self.add_button.setToolTip("Link this annotation to the annotation chosen on the left")
        self.remove_button = QPushButton("Remove link")
        self.remove_button.setToolTip("Remove the selected link")
        row = QHBoxLayout()
        row.addWidget(self.choice, 1)
        row.addWidget(self.add_button)
        row.addWidget(self.remove_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.links)
        layout.addLayout(row)
        self.add_button.clicked.connect(self._add_chosen)
        self.remove_button.clicked.connect(self._remove_selected)

    def set_wording(self, list_name: str, choice_name: str, add: str, remove: str) -> None:
        """Researcher wording for one use (e.g. the object of a relation)."""
        self.links.setAccessibleName(list_name)
        self.choice.setAccessibleName(choice_name)
        self.add_button.setText(add)
        self.add_button.setToolTip(f"{add}: the entity chosen on the left")
        self.remove_button.setText(remove)

    def set_candidates(self, candidates: list[tuple[str, str]],
                       allowed: set[str] | None = None,
                       choice_labels: dict[str, str] | None = None) -> None:
        """(annotation id, label) of the annotations that can be linked to.

        ``allowed`` (if given) limits the annotations offered for new links;
        existing links to other annotations stay visible by their label.
        ``choice_labels`` are fuller labels (with the entity identifier) for
        the chooser."""
        self._labels = dict(candidates)
        self.choice.clear()
        for annotation_id, label in candidates:
            if allowed is None or annotation_id in allowed:
                self.choice.addItem((choice_labels or {}).get(annotation_id, label),
                                    annotation_id)
        self._refresh()

    def ids(self) -> list[str]:
        return list(self._order)

    def text(self) -> str:
        return " ".join(f"#{i}" for i in self._order)

    def setText(self, value: str) -> None:  # noqa: N802 (QLineEdit-compatible)
        self._order = []
        for token in (value or "").split():
            target = token[1:] if token.startswith("#") else token
            if target not in self._order:
                self._order.append(target)
        self._refresh()

    def add_link(self, annotation_id: str) -> None:
        if annotation_id and annotation_id not in self._order:
            self._order.append(annotation_id)
            self._refresh()

    def remove_link(self, annotation_id: str) -> None:
        if annotation_id in self._order:
            self._order.remove(annotation_id)
            self._refresh()

    changed = Signal()

    def _add_chosen(self) -> None:
        self.add_link(self.choice.currentData())
        self.changed.emit()

    def _remove_selected(self) -> None:
        item = self.links.currentItem()
        if item is not None:
            self.remove_link(item.data(Qt.ItemDataRole.UserRole))
            self.changed.emit()

    def _refresh(self) -> None:
        self.links.clear()
        for annotation_id in self._order:
            label = self._labels.get(annotation_id)
            item = QListWidgetItem(f"→ {label}" if label else
                                   f"⚠ #{annotation_id} (no such annotation: remove this link)")
            item.setData(Qt.ItemDataRole.UserRole, annotation_id)
            self.links.addItem(item)


class PropertyForm(QWidget):
    """One input per attribute the profile rule allows (generic, not hard-coded).

    Fields are labelled with the profile's human-readable attribute label and
    the exact TEI attribute name. Two things are kept apart: the attribute's
    TEI meaning (from the profile) and its use by the active mapping (from
    the mapping), shown under the field. A field can be marked as a repair
    candidate: the marker combines a border, an icon and explanatory text, so
    it never relies on colour alone.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._layout = QFormLayout(self)
        self._inputs: dict[str, QLineEdit | QComboBox] = {}
        self._labels: dict[str, QLabel] = {}
        self._markers: dict[str, QLabel] = {}
        self._usages: dict[str, QLabel] = {}
        self._meanings: dict[str, str] = {}
        self.highlighted: str | None = None
        self.rule: ProfileRule | None = None
        self.mapping: SemanticMapping | None = None
        self._link_candidates: list[tuple[str, str]] = []
        # Entity / attribute / relation reading of the current type.
        self.role: wf.TypeRole | None = None
        self._entities: list[wf.Entity] = []
        self._allowed_objects: set[str] | None = None
        self._choice_labels: dict[str, str] | None = None
        self.identity_choice: QComboBox | None = None
        self.identity_caption: QLabel | None = None
        self.rename_button: QPushButton | None = None
        self.object_note: QLabel | None = None
        self.value_note: QLabel | None = None
        self._type_labels: dict[str, str] = {}  # annotation type -> profile label
        self._syncing = False

    # Emitted when the identity, owner, subject or objects change (for the preview).
    changed = Signal()
    rename_clicked = Signal(str)  # current identifier

    def set_link_candidates(self, candidates: list[tuple[str, str]],
                            allowed: set[str] | None = None,
                            choice_labels: dict[str, str] | None = None) -> None:
        """Annotations offered by link editors: (id, label); ``allowed`` limits new links."""
        self._link_candidates = list(candidates)
        self._allowed_objects = allowed
        self._choice_labels = choice_labels
        for widget in self._inputs.values():
            if isinstance(widget, LinkEditor):
                widget.set_candidates(self._link_candidates, allowed, choice_labels)

    def set_type_labels(self, labels: dict[str, str]) -> None:
        self._type_labels = dict(labels)

    def set_entities(self, entity_list: list) -> None:
        """Entities offered as identity, owner or subject (fields are not rebuilt)."""
        self._entities = list(entity_list)
        self._fill_identity_choice()

    def set_role(self, role) -> None:
        """The declared role (entity, property, relation…) used when the next rule is
        shown; None shows the plain TEI attributes (advanced view, legacy profiles)."""
        self.role = role if role is not None and role.kind in wf.KINDS else None

    def _identity_options(self) -> list[tuple[str, str]]:
        role = self.role
        if role is None:
            return []
        if role.kind == wf.ENTITY:
            same = [e for e in self._entities if e.annotation_type == role.annotation_type
                    and e.identity]
            return ([("New entity — identifier generated automatically", "")]
                    + [(f"Link to existing entity: {e.display}", e.identity) for e in same])
        what = "entity it belongs to" if role.kind == wf.PROPERTY else "subject entity"
        return ([(f"— choose the {what} —", "")]
                + [(e.display, e.identity) for e in wf.identified_choices(role, self._entities)])

    def _fill_identity_choice(self) -> None:
        combo = self.identity_choice
        if combo is None:
            return
        self._syncing = True
        combo.clear()
        for label, value in self._identity_options():
            combo.addItem(label, value)
        self._syncing = False
        self._sync_choice_from_text()

    def _sync_choice_from_text(self) -> None:
        """Show in the chooser the entity whose identifier the field holds."""
        combo, role = self.identity_choice, self.role
        if combo is None or role is None or role.identity not in self._inputs:
            return
        value = self._inputs[role.identity].text().strip()
        self._syncing = True
        index = combo.findData(value) if value else 0
        if index < 0:  # an identifier typed by hand, or an entity not listed
            combo.setCurrentIndex(-1)
            combo.setPlaceholderText(f"Identifier entered by hand: {value}")
        else:
            combo.setCurrentIndex(index)
        self._syncing = False
        if self.rename_button is not None:
            self.rename_button.setEnabled(bool(value))

    def _choice_made(self) -> None:
        if self._syncing or self.identity_choice is None or self.role is None:
            return
        value = self.identity_choice.currentData()
        if value is None:
            return
        self._inputs[self.role.identity].setText(value)
        self.changed.emit()

    def suggest_identity(self, identity: str) -> bool:
        """Preselect an owner or subject (a suggestion: the field stays editable).

        Only an empty field is filled; False if nothing was changed."""
        role = self.role
        if role is None or role.kind not in (wf.PROPERTY, wf.RELATION) \
                or role.identity not in self._inputs:
            return False
        field = self._inputs[role.identity]
        if field.text().strip():
            return False
        field.setText(identity)
        self.changed.emit()
        return True

    def _allowed_text(self, types: tuple[str, ...]) -> str:
        return ", ".join(self._type_labels.get(t, t) for t in types)

    def _add_identity_chooser(self, column: QVBoxLayout, spec) -> None:
        role = self.role
        captions = {
            wf.ENTITY: "Which entity does this passage mention? A new entity (its identifier "
                       "is generated), or link the passage to an existing entity.",
            wf.PROPERTY: "Which entity does this property belong to?",
            wf.RELATION: "Subject of the relation (the entity it starts from):",
        }
        caption = captions[role.kind]
        if role.kind in (wf.PROPERTY, wf.RELATION):
            caption += (f" Allowed: {escape(self._allowed_text(role.allowed))} (declared by "
                        "the profile)." if role.allowed else " Any entity with an identifier.")
        self.identity_caption = QLabel(f"<small>{caption}</small>")
        self.identity_caption.setWordWrap(True)
        self.identity_choice = QComboBox()
        self.identity_choice.setAccessibleName(
            {wf.ENTITY: "Entity identity", wf.PROPERTY: "Owner entity",
             wf.RELATION: "Relation subject"}[role.kind])
        self.identity_choice.currentIndexChanged.connect(self._choice_made)
        column.addWidget(self.identity_caption)
        column.addWidget(self.identity_choice)
        if role.kind == wf.ENTITY:
            self.rename_button = QPushButton("Change identifier everywhere…")
            self.rename_button.setToolTip(
                "Rename this entity: every mention, property and relation that uses its "
                "identifier is updated, or nothing changes")
            self.rename_button.clicked.connect(self._rename)
            column.addWidget(self.rename_button)

    def _rename(self) -> None:
        if self.role is not None and self.role.identity in self._inputs:
            value = self._inputs[self.role.identity].text().strip()
            if value:
                self.rename_clicked.emit(value)

    def _add_object_note(self, column: QVBoxLayout) -> None:
        role = self.role
        if role.objects:
            text = (f"Allowed: {escape(self._allowed_text(role.objects))} (declared by the "
                    "profile).")
        else:
            text = "The profile allows any entity."
        if role.kind == wf.RELATION and not role.reflexive:
            text += " An entity cannot be related to itself."
        self.object_note = QLabel(f"<small>{text}</small>")
        self.object_note.setWordWrap(True)
        column.addWidget(self.object_note)

    def set_rule(self, rule: ProfileRule | None) -> None:
        while self._layout.rowCount():
            self._layout.removeRow(0)
        self._inputs, self._labels, self._markers, self._usages = {}, {}, {}, {}
        self._meanings, self._fixed = {}, {}
        self.highlighted = None
        self.rule = rule
        self.identity_choice = self.identity_caption = self.rename_button = None
        self.object_note = self.value_note = None
        if self.role is not None and (rule is None
                                      or self.role.annotation_type != rule.annotation_type):
            self.role = None
        if rule is None:
            return
        if not rule.attributes:
            self._layout.addRow(QLabel(f"<{rule.element}> has no attributes in this profile"))
        for spec in rule.attributes:
            if spec.fixed is not None:
                self._add_fixed_row(rule, spec)
                continue
            role = self.role
            if spec.name in POINTER_ATTRIBUTES:
                widget = LinkEditor()
                widget.set_candidates(self._link_candidates, self._allowed_objects,
                                      self._choice_labels)
                widget.changed.connect(self.changed.emit)
                if role is not None and spec.name == role.pointer:
                    what = "Object" if role.kind == wf.RELATION else role.link_label
                    widget.set_wording(what, f"Entity to choose as {what.lower()}",
                                       "Select entity", "Remove")
            elif spec.values is not None:
                widget = QComboBox()
                widget.addItems(["", *spec.values])
            else:
                widget = QLineEdit()
            required = " *" if spec.required else ""
            tei = f"TEI: @{spec.name}"
            caption = self._role_caption(spec.name) or spec.display_label
            label = QLabel(f"{escape(caption)}{required}"
                           + (f"<br><small>{tei}</small>" if spec.label or caption
                              != spec.display_label else ""))
            meaning = spec.description or f"TEI attribute @{spec.name} of <{rule.element}>."
            self._meanings[spec.name] = f"TEI meaning ({tei} on <{rule.element}>): {meaning}"
            label.setBuddy(widget)
            widget.setAccessibleName(caption)
            usage = QLabel()
            usage.setWordWrap(True)
            usage.setStyleSheet("color: palette(placeholder-text);")
            marker = QLabel()
            marker.setWordWrap(True)
            marker.setVisible(False)
            field = QWidget()
            column = QVBoxLayout(field)
            column.setContentsMargins(0, 0, 0, 0)
            if role is not None and spec.name == role.identity:
                self._add_identity_chooser(column, spec)
                if isinstance(widget, QLineEdit):
                    widget.setPlaceholderText(
                        "generated automatically when the entity is created"
                        if role.kind == wf.ENTITY else "identifier of the chosen entity")
                    widget.textChanged.connect(lambda _=None: self._sync_choice_from_text())
            if role is not None and spec.name == role.pointer:
                text = ("Object of the relation (the entity it points to): choose it and "
                        "press <i>Select entity</i>." if role.kind == wf.RELATION else
                        f"{escape(role.link_label)}: choose the entities and press "
                        "<i>Select entity</i>.")
                caption_label = QLabel(f"<small>{text}</small>")
                caption_label.setWordWrap(True)
                column.addWidget(caption_label)
            if (role is not None and role.kind == wf.PROPERTY
                    and spec.name == role.value_attribute and isinstance(widget, QLineEdit)):
                widget.setPlaceholderText(f"normalised value ({role.datatype}); the passage "
                                          "keeps the original text")
            column.addWidget(widget)
            if role is not None and spec.name == role.pointer:
                self._add_object_note(column)
            column.addWidget(usage)
            column.addWidget(marker)
            self._layout.addRow(label, field)
            self._inputs[spec.name] = widget
            self._labels[spec.name] = label
            self._markers[spec.name] = marker
            self._usages[spec.name] = usage
        if self.role is not None and self.role.kind == wf.PROPERTY \
                and self.role.value_source == "text":
            datatype = ("" if self.role.datatype == "string"
                        else f" It must be a valid {self.role.datatype}.")
            self.value_note = QLabel(f"<small>The selected passage is the value.{datatype}"
                                     "</small>")
            self.value_note.setWordWrap(True)
            self._layout.addRow(QLabel("Value"), self.value_note)
        self._fill_identity_choice()
        self._show_usage()

    def _role_caption(self, name: str) -> str:
        """Researcher wording of an attribute that plays a role (else "")."""
        role = self.role
        if role is None:
            return ""
        if name == role.identity:
            return {wf.ENTITY: "Entity identifier", wf.PROPERTY: "Belongs to (entity)",
                    wf.RELATION: "Subject (entity)"}[role.kind]
        if name == role.pointer:
            return "Object (target entity)" if role.kind == wf.RELATION else role.link_label
        if role.kind == wf.PROPERTY and name == role.value_attribute:
            return "Value (normalised)"
        return ""

    def _add_fixed_row(self, rule: ProfileRule, spec) -> None:
        """A profile-fixed attribute: shown, never editable by the researcher."""
        label = QLabel(f"Fixed TEI attribute<br><small>TEI: @{spec.name}</small>")
        value = QLabel(f"<b>@{escape(spec.name)} = {escape(spec.fixed)}</b> "
                       "<small>(set by the profile for every annotation of this type)</small>")
        value.setWordWrap(True)
        value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        meaning = spec.description or f"TEI attribute @{spec.name} of <{rule.element}>."
        tip = (f"TEI meaning (TEI: @{spec.name} on <{rule.element}>): {meaning}\n"
               f"Fixed by the annotation profile; it cannot be changed per annotation.")
        label.setToolTip(tip)
        value.setToolTip(tip)
        value.setAccessibleName(f"Fixed TEI attribute @{spec.name}")
        self._layout.addRow(label, value)
        self._fixed[spec.name] = value

    def fixed_label(self, name: str) -> QLabel:
        return self._fixed[name]

    def set_mapping(self, mapping: SemanticMapping | None) -> None:
        """Show how the active mapping uses each field (fields are not rebuilt)."""
        self.mapping = mapping
        self._show_usage()

    def mapping_usage(self, name: str) -> str:
        """Plain-text mapping usage of a field ("" without an active mapping)."""
        if self.mapping is None or self.rule is None:
            return ""
        # Only rules that can select this type: rules conditioned on another value
        # of an attribute the profile fixes for the type never apply to it.
        fixed = self.rule.fixed_attributes
        rules = {r.id: r for r in self.mapping.rules}
        uses = tuple(u for u in self.mapping.attribute_uses(self.rule.element, name)
                     if rules[u.rule_id].match is None
                     or rules[u.rule_id].match.attribute not in fixed
                     or fixed[rules[u.rule_id].match.attribute] == rules[u.rule_id].match.equals)
        if not uses:
            return "Active mapping: not used."
        return "Active mapping: " + "; ".join(describe_use(u) for u in uses) + "."

    def _show_usage(self) -> None:
        for name, usage in self._usages.items():
            text = self.mapping_usage(name)
            usage.setText(escape(text) and f"<small>{escape(text)}</small>")
            usage.setVisible(bool(text))
            tip = self._meanings[name] + (f"\n{text}" if text else "")
            self._labels[name].setToolTip(tip)
            self._inputs[name].setToolTip(tip)
            if self.highlighted != name:
                self._inputs[name].setAccessibleDescription(tip)

    def usage_label(self, name: str) -> QLabel:
        return self._usages[name]

    def values(self) -> dict[str, str]:
        out = {}
        for name, widget in self._inputs.items():
            value = widget.currentText() if isinstance(widget, QComboBox) else widget.text()
            if value.strip():
                out[name] = value.strip()
        return out

    def set_values(self, values: dict[str, str]) -> None:
        for name, widget in self._inputs.items():
            value = values.get(name, "")
            if isinstance(widget, QComboBox):
                widget.setCurrentText(value)
            else:
                widget.setText(value)

    def input(self, name: str):
        return self._inputs[name]

    def label(self, name: str) -> QLabel:
        return self._labels[name]

    def marker(self, name: str) -> QLabel:
        return self._markers[name]

    def highlight(self, name: str, message: str, focus: bool = True) -> bool:
        """Mark one field as a repair candidate; False if the field does not exist."""
        self.clear_highlight()
        if name not in self._inputs:
            return False
        widget, marker = self._inputs[name], self._markers[name]
        widget.setStyleSheet(HIGHLIGHT_STYLE)
        widget.setAccessibleDescription(f"Repair candidate. {message}")
        marker.setText(f"⚠ {message}")
        marker.setVisible(True)
        self.highlighted = name
        if focus:
            widget.setFocus()
        return True

    def clear_highlight(self) -> None:
        if self.highlighted is not None:
            self._inputs[self.highlighted].setStyleSheet("")
            self._markers[self.highlighted].setVisible(False)
            self._markers[self.highlighted].setText("")
        self.highlighted = None
        self._show_usage()


CREATE, EDIT = "create", "edit"


class AnnotationTable(QTableWidget):
    """The annotation list; a click on empty space below or beside the rows is
    reported as a request to stop editing instead of clearing the selection
    directly (headers and scrollbars are separate widgets and never count)."""

    empty_area_clicked = Signal()
    # A key press or a mouse gesture (press … release) is over. Qt may change
    # the selection more than once during one gesture; the panel asks once.
    gesture_finished = Signal()
    # One row dragged onto another with the mouse (source row, target row): a
    # relation is *proposed* between them; nothing is created until the user
    # confirms. The gesture is handled with the table's own mouse events (press,
    # move beyond the drag distance, release over another row) rather than a
    # platform drag-and-drop session, so rows are never moved and the gesture
    # is the same with every Qt platform plugin.
    row_dropped = Signal(int, int)

    def __init__(self, *args) -> None:
        super().__init__(*args)
        self._press = None  # (position, row) of a left press on a row
        self.dragging = False
        self.drop_row = -1  # row under the pointer while dragging

    def mousePressEvent(self, event) -> None:  # noqa: N802 (Qt override)
        index = self.indexAt(event.position().toPoint())
        if event.button() == Qt.MouseButton.LeftButton and not index.isValid():
            event.accept()
            self.empty_area_clicked.emit()
            return
        self._press = ((event.position().toPoint(), index.row())
                       if event.button() == Qt.MouseButton.LeftButton else None)
        self.dragging = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 (Qt override)
        if self._press is not None and event.buttons() & Qt.MouseButton.LeftButton:
            start, _ = self._press
            if (not self.dragging and (event.position().toPoint() - start).manhattanLength()
                    >= QApplication.startDragDistance()):
                self.dragging = True
                self.viewport().setCursor(Qt.CursorShape.DragLinkCursor)
            if self.dragging:  # the selection does not follow the pointer
                index = self.indexAt(event.position().toPoint())
                self._mark_drop(index.row() if index.isValid() else -1)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def _mark_drop(self, row: int) -> None:
        if row == self.drop_row:
            return
        for r, brush in ((self.drop_row, QBrush()), (row, QBrush(DROP_TARGET))):
            if 0 <= r < self.rowCount() and (self._press is None or r != self._press[1]):
                for col in range(self.columnCount()):
                    if (item := self.item(r, col)) is not None:
                        item.setBackground(brush)
        self.drop_row = row

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 (Qt override)
        if self.dragging:
            index = self.indexAt(event.position().toPoint())
            source = self._press[1]
            self._mark_drop(-1)
            self.viewport().unsetCursor()
            self._press, self.dragging = None, False
            event.accept()
            if index.isValid() and index.row() != source:
                self.row_dropped.emit(source, index.row())
            self.gesture_finished.emit()
            return
        self._press = None
        super().mouseReleaseEvent(event)
        self.gesture_finished.emit()

    def keyPressEvent(self, event) -> None:  # noqa: N802 (Qt override)
        super().keyPressEvent(event)
        self.gesture_finished.emit()


class AnnotationPanel(QWidget):
    """Annotation list, type chooser and property form, in one of two modes.

    * **Create mode** (no annotation selected): the Type combobox chooses the
      type of the *next* annotation and the form shows that type's attributes,
      initially empty. *Annotate selection* uses these values.
    * **Edit mode** (an annotation selected): the combobox and the form show the
      selected annotation's own type and stored values; *Apply properties*
      changes only that annotation. Choosing another type, pressing Esc or
      clicking empty table space leaves edit mode (``leave_edit_mode``: the
      selection is cleared) and starts a new annotation — it never retypes or
      overwrites the selected one.

    The form is never carried over from one context to another. Leaving a
    context whose form holds values that were not applied (edits to the
    selected annotation, or values typed for a new one) asks
    ``confirm_discard`` first; if the user declines, the previous context is
    restored. Profile changes and opening a project reset the form.
    """

    create_requested = Signal(str, dict)  # annotation type, properties
    modify_requested = Signal(str, dict)  # annotation id, properties
    delete_requested = Signal(str)  # annotation id
    annotation_selected = Signal(str)  # annotation id ("" when cleared)

    COLUMNS = ("Type", "Text", "Properties", "ID", "Reads as", "Category")
    ALL = "all"
    GROUPS = (wf.ENTITY, wf.PROPERTY, wf.RELATION, wf.MARKUP, ALL)
    GROUP_LABELS = ("Entities", "Properties", "Relations", "Text markup",
                    "All types (advanced)")
    # The create button says what it creates.
    ACTIONS = {wf.ENTITY: "Create entity", wf.PROPERTY: "Add property",
               wf.RELATION: "Create relation", wf.MARKUP: "Add markup",
               ALL: "Annotate selection"}
    rename_requested = Signal(str)  # identifier of the entity to rename

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._profile: TEIProfile | None = None
        self._ids: list[str] = []
        self._shown_id: str | None = None  # annotation whose context the panel is in
        self._loaded_id: str | None = None  # annotation whose stored values fill the form
        self._shown_type: str | None = None  # type of the shown annotation
        self._baseline: dict[str, str] = {}  # values the form held when the context began
        self._type_index = -1  # combobox index of the current context (to restore)
        self._loading = False
        self._keeping = False  # discard declined during the current table gesture
        # Asked before discarding values that were not applied; the main window
        # replaces it with a dialog. Returns True to discard.
        self.confirm_discard = lambda question: True
        # Declared roles (entity, property, relation, markup) from the profile.
        self._mapping: SemanticMapping | None = None
        self._text_selected = False  # the source view has a usable selection
        self.roles: dict[str, wf.TypeRole] = {}
        self.entity_list: list[wf.Entity] = []
        self._annotations: tuple = ()
        self._source = None
        self._kinds: dict[str, str | None] = {}
        self._reads: dict[str, str] = {}
        self._candidates: list[tuple[str, str]] = []
        self._choice_labels: dict[str, str] = {}
        self._group = self.ALL
        self._pending: tuple[str, str] | None = None  # proposed (subject identity, object id)
        # Main window hook: (type, properties) -> workflow.Preview for the current context.
        self.preview_provider = None

        self.group_bar = QTabBar()
        self.group_bar.setAccessibleName("What to annotate")
        self.group_bar.setStyleSheet(TAB_STYLE)
        self.group_bar.setExpanding(False)
        for label in self.GROUP_LABELS:
            self.group_bar.addTab(label)
        self._tab_tips = (
            "Entities mentioned in the text (persons, places, events…), as the profile "
            "declares them. Each entity has an identifier and one or more mentions.",
            "Properties of an entity: a value (for example a family name) stated by a "
            "passage about an entity you choose.",
            "Relations between two entities (subject → relation → object), with a passage "
            "as evidence.",
            "Text markup: TEI phenomena that are not entities, properties or relations.",
            "Every annotation type with its TEI element and attributes (advanced: no "
            "choosers; the TEI attributes are edited directly).")
        for i, tip in enumerate(self._tab_tips):
            self.group_bar.setTabToolTip(i, tip)
        self.kind_label = QLabel()
        self.kind_label.setWordWrap(True)
        self.kind_label.setAccessibleName("Kind of annotation being created")

        self.profile_label = QLabel()
        self.profile_label.setWordWrap(True)
        self.profile_label.setToolTip(PROFILE_HELP)
        self.type_combo = QComboBox()
        self.type_combo.setAccessibleName("Annotation type")
        self.type_description = QLabel()
        self.type_description.setWordWrap(True)
        self.annotate_button = QPushButton("Annotate selection")
        self.annotate_button.setShortcut(QKeySequence("Ctrl+Shift+A"))
        self.annotate_button.setToolTip(
            "Annotate the text selected in the source view (Ctrl+Shift+A)")
        top = QHBoxLayout()
        top.addWidget(QLabel("Type:"))
        top.addWidget(self.type_combo, 1)
        top.addWidget(self.annotate_button)
        # What the create button needs, or why it is disabled (never silent).
        self.hint_label = QLabel()
        self.hint_label.setWordWrap(True)
        self.hint_label.setAccessibleName("What is needed to annotate")

        self.table = AnnotationTable(0, len(self.COLUMNS))
        self.table.setAccessibleName("Annotations")
        self.table.setToolTip("Select an annotation to edit it. Press Esc or click an empty "
                              "part of the list to prepare a new annotation instead.")
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)

        self.form = PropertyForm()
        self.mode_label = QLabel()
        self.mode_label.setWordWrap(True)
        self.mode_label.setAccessibleName("Property editing context")
        self.apply_button = QPushButton("Apply properties")
        self.apply_button.setToolTip("Save these properties to the selected annotation only")
        self.delete_button = QPushButton("Delete annotation")
        buttons = QHBoxLayout()
        buttons.addWidget(self.apply_button)
        buttons.addWidget(self.delete_button)
        buttons.addStretch(1)
        self.properties_box = QGroupBox()
        box_layout = QVBoxLayout(self.properties_box)
        box_layout.addWidget(self.mode_label)
        box_layout.addWidget(self.form)
        box_layout.addLayout(buttons)

        self.preview_label = QLabel()
        self.preview_label.setWordWrap(True)
        self.preview_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.preview_label.setAccessibleName("RDF preview")
        self.preview_button = QPushButton("Preview RDF")
        self.preview_button.setToolTip("Show the statement and the triples the active mapping "
                                       "would generate (nothing is changed)")
        # The entity view: what the selected entity is, says and is linked to; each
        # line leads to its annotation (and its passage in the source).
        self.overview_title = QLabel()
        self.overview_title.setWordWrap(True)
        self.overview_list = QListWidget()
        self.overview_list.setAccessibleName("Entity overview")
        self.overview_list.setToolTip("Click a line to go to its annotation and passage")
        self.overview_list.setWordWrap(True)
        self.overview_list.setMinimumHeight(120)
        self.overview_box = QGroupBox("Entity")
        overview_layout = QVBoxLayout(self.overview_box)
        overview_layout.addWidget(self.overview_title)
        overview_layout.addWidget(self.overview_list)
        self.overview_box.setVisible(False)
        box_layout.insertWidget(box_layout.count() - 1, self.preview_label)
        buttons.insertWidget(2, self.preview_button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.profile_label)
        layout.addWidget(self.group_bar)
        layout.addLayout(top)
        layout.addWidget(self.hint_label)
        layout.addWidget(self.kind_label)
        layout.addWidget(self.type_description)
        # The box keeps its full height; the scroll area scrolls it instead of squeezing it.
        self.properties_box.layout().setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.properties_scroll = QScrollArea()
        self.properties_scroll.setWidgetResizable(True)
        self.properties_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        details = QWidget()
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.addWidget(self.overview_box)  # the entity first, when one is selected
        details_layout.addWidget(self.properties_box)
        details_layout.addStretch(1)
        self.properties_scroll.setWidget(details)
        # The list and the form share the height; the user can move the divider.
        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.table)
        self.splitter.addWidget(self.properties_scroll)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 3)
        self.splitter.setSizes([170, 460])  # the form and the entity view need room
        # but the list keeps empty space below its rows (a click there starts a new
        # annotation) and room to drag one row onto another
        self.table.setMinimumHeight(160)
        layout.addWidget(self.splitter, 1)

        self.type_combo.currentIndexChanged.connect(self._type_changed)
        self.annotate_button.clicked.connect(self._create)
        self.apply_button.clicked.connect(self._apply)
        self.delete_button.clicked.connect(self._delete)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.empty_area_clicked.connect(self.leave_edit_mode)
        self.table.gesture_finished.connect(self._end_keeping)
        self.group_bar.currentChanged.connect(self._group_changed)
        self.table.row_dropped.connect(
            lambda a, b: self.relate(self._ids[a], self._ids[b]))
        self.preview_button.clicked.connect(self._preview_clicked)
        self.form.changed.connect(self._form_changed)
        self.overview_list.itemClicked.connect(self._overview_clicked)
        self.form.rename_clicked.connect(self.rename_requested.emit)
        self._update_buttons()

    # --- population -------------------------------------------------------------
    def set_profile(self, profile: TEIProfile | None) -> None:
        """Show a (new) profile's types; the form is reset, never carried over."""
        self._profile = profile
        if profile is None:
            self.profile_label.setText("")
        else:
            name = escape(profile.display_name)
            ident = escape(f"{profile.id}, version {profile.version}")
            self.profile_label.setText(
                f"Annotation profile: <b>{name}</b> <small>({ident})</small><br>"
                "<small>Defines the annotation types and attributes available in this "
                "project — a selection from TEI, not the whole TEI standard.</small>")
        previous = self._shown_type or self.current_type()
        self.roles = wf.classify(profile) if profile is not None else {}
        self.form.set_type_labels({r.annotation_type: r.display_label
                                   for r in (profile.rules if profile else ())})
        categorised = profile is not None and profile.categorised
        for i, group in enumerate(self.GROUPS):
            enabled = group == self.ALL or categorised
            self.group_bar.setTabEnabled(i, enabled)
            self.group_bar.setTabToolTip(i, self._tab_tips[i] if enabled else (
                "Not available: the active profile does not declare what its types are "
                "(legacy profile). Import a categorised profile to use this tab."))
        if profile is not None and not categorised:
            self.profile_label.setText(
                self.profile_label.text() + "<br><small><b>Legacy profile:</b> its types are "
                "not classified as entities, properties or relations, so only the advanced "
                "view is available (TEI attributes edited directly; no identifiers generated, "
                "no choosers or restrictions). Import a categorised profile (<i>Profiles → "
                "Import profile package…</i>) to use them.</small>")
        if self._group != self.ALL and not categorised:
            self._group = self.ALL
        elif categorised and self._group == self.ALL and self._shown_id is None:
            self._group = wf.ENTITY  # a categorised profile opens on the entities
        self.group_bar.blockSignals(True)
        self.group_bar.setCurrentIndex(self.GROUPS.index(self._group))
        self.group_bar.blockSignals(False)
        self._fill_combo(previous)
        self._loaded_id = None  # the selected annotation (if any) is reloaded on refresh
        if self._shown_id is None or self.type_combo.findData(self._shown_type) < 0:
            self._enter_create()
        self._update_buttons()

    # --- groups: entities | properties | relations | text markup | all ------------------
    def kind_of(self, annotation_type: str | None) -> str | None:
        role = self.roles.get(annotation_type) if annotation_type else None
        return role.kind if role is not None else None

    def group(self) -> str:
        return self._group

    def _types_in_group(self, group: str) -> list:
        if self._profile is None:
            return []
        if group == self.ALL:
            return list(self._profile.rules)
        return [self._profile.rule_for_type(r.annotation_type)
                for r in wf.types_of_kind(self.roles, group)]

    def _fill_combo(self, keep: str | None = None) -> None:
        """Offer the types of the current group."""
        self._loading = True
        self.type_combo.clear()
        for rule in self._types_in_group(self._group):
            if self._group == self.ALL:  # advanced: TEI element (and category) shown
                role = self.roles[rule.annotation_type]
                text = f"{rule.display_label} <{rule.element}>" + (
                    f" — {role.kind_name}" if role.kind != wf.UNCLASSIFIED else "")
            else:
                text = rule.display_label
            self.type_combo.addItem(text, rule.annotation_type)
            index = self.type_combo.count() - 1
            self.type_combo.setItemData(index, rule.display_description,
                                        Qt.ItemDataRole.ToolTipRole)
        if keep is not None and (index := self.type_combo.findData(keep)) >= 0:
            self.type_combo.setCurrentIndex(index)
        self._loading = False
        self.annotate_button.setText(self.ACTIONS[self._group])
        self.annotate_button.setShortcut(QKeySequence("Ctrl+Shift+A"))  # setText resets it
        self.table.setColumnHidden(self.COLUMNS.index("Category"), self._group != self.ALL)
        self._show_rows()
        self._update_buttons()

    def set_group(self, group: str, keep_type: str | None = None) -> None:
        """Show one group (no question asked: callers leave edit mode first)."""
        self._group = group
        self.group_bar.blockSignals(True)
        self.group_bar.setCurrentIndex(self.GROUPS.index(group))
        self.group_bar.blockSignals(False)
        self._fill_combo(keep_type)

    def _group_changed(self, index: int) -> None:
        group = self.GROUPS[index]
        if group == self._group:
            return
        if self.mode == EDIT and not self.leave_edit_mode():
            self.set_group(self._group, self._shown_type)  # kept: restore the tab
            return
        if self.mode == CREATE and not self._may_discard():
            self.set_group(self._group, self.current_type())
            return
        self._pending = None
        self.set_group(group)
        self._enter_create()

    def _ensure_listed(self, annotation_type: str | None) -> None:
        """Switch to the group of a type the combobox does not list."""
        if annotation_type and self.type_combo.findData(annotation_type) < 0:
            kind = self.kind_of(annotation_type)
            self.set_group(kind if kind in self.GROUPS else self.ALL, annotation_type)

    def _show_rows(self) -> None:
        for row, annotation_id in enumerate(self._ids):
            kind = self._kinds.get(annotation_id)
            self.table.setRowHidden(row, self._group != self.ALL and kind != self._group)

    def set_annotations(self, annotations, source) -> None:
        """Refresh the list, keeping the current selection when it still exists."""
        keep = self.selected_id()
        self._annotations, self._source = tuple(annotations), source
        texts = {a.id: a.annotated_text(source) for a in annotations}
        self.entity_list = wf.entities(annotations, source, self.roles)
        self._kinds = {a.id: self.kind_of(a.type) for a in annotations}
        self._reads = {a.id: wf.reads_as(a, annotations, source, self.roles, self.entity_list)
                       for a in annotations}
        candidates, rich = [], {}
        for a in sorted(annotations, key=lambda a: ([b.id for b in source.blocks].index(a.target.block_id),
                                                    a.target.start, -a.target.end)):
            label = f"“{texts[a.id]}” — {self._type_label(a.type)}"
            candidates.append((a.id, label))
            entity = wf.entity_of(a, self.entity_list)
            if entity is not None:
                rich[a.id] = f"{label} · {entity.identity or 'identifier from xml:id'}"
        self._candidates, self._choice_labels = candidates, rich
        self.form.set_entities(self.entity_list)
        self._offer_objects()
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self._ids = []
        for a in sorted(annotations, key=lambda a: ([b.id for b in source.blocks].index(a.target.block_id),
                                                    a.target.start, -a.target.end)):
            row = self.table.rowCount()
            self.table.insertRow(row)
            props = ", ".join(f"{k}={self._show_value(k, v, texts)}" for k, v in a.properties.items())
            label = a.type
            if self._profile is not None:  # show the profile's label, not the internal id
                try:
                    label = self._profile.rule_for_type(a.type).display_label
                except ProfileError:
                    pass
            kind = self.roles[a.type].kind_name if a.type in self.roles else ""
            for col, text in enumerate((label, a.annotated_text(source), props, a.id,
                                        self._reads[a.id], kind)):
                self.table.setItem(row, col, QTableWidgetItem(text))
            self._ids.append(a.id)
        self._show_rows()
        self.table.blockSignals(False)
        if keep in self._ids:
            self.select(keep)
        else:
            self.table.clearSelection()
            if self._shown_id is not None and self._shown_id not in self._ids:
                # the selected annotation no longer exists (deleted, other project):
                # its context ends without a question
                self._enter_create()
            self._selection_changed()

    def _type_label(self, annotation_type: str) -> str:
        if self._profile is not None:
            try:
                return self._profile.rule_for_type(annotation_type).display_label
            except ProfileError:
                pass
        return annotation_type

    @staticmethod
    def _show_value(name: str, value: str, texts: dict[str, str]) -> str:
        """Links are shown by the text of their targets, not by identifiers."""
        if name not in POINTER_ATTRIBUTES:
            return value
        shown = []
        for token in value.split():
            target = token[1:] if token.startswith("#") else token
            shown.append(f"→“{texts[target]}”" if target in texts else f"→⚠{token}")
        return " ".join(shown)

    # --- selection ----------------------------------------------------------------
    def selected_id(self) -> str | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        return self._ids[rows[0].row()] if rows else None

    def select(self, annotation_id: str) -> bool:
        """Select an annotation (edit mode); False if the user kept the current context."""
        row = self._ids.index(annotation_id)
        if self.table.isRowHidden(row):
            kind = self._kinds.get(annotation_id)
            self.set_group(kind if kind in self.GROUPS else self.ALL, self.current_type())
        self.table.selectRow(row)
        self._end_keeping()  # a programmatic selection is a complete gesture
        return self.selected_id() == annotation_id

    @property
    def mode(self) -> str:
        return EDIT if self._shown_id is not None else CREATE

    def current_type(self) -> str | None:
        return self.type_combo.currentData()

    def set_mapping(self, mapping: SemanticMapping | None) -> None:
        """The mapping only adds RDF information (field use, predicates, preview);
        it never changes what a type is, which comes from the profile."""
        changed = mapping is not self._mapping
        self._mapping = mapping
        self.form.set_mapping(mapping)
        if changed:
            self._describe_kind()

    def _offer_objects(self) -> None:
        """Link candidates: for a declared relation or entity link, new links only to
        the entities the profile allows (by their first mention)."""
        role = self.form.role if self.form.role is not None else None
        role = role or (self.roles.get(self.current_type() or "")
                        if self._group != self.ALL else None)
        allowed, labels = None, self._choice_labels
        if role is not None and role.kind in wf.KINDS and role.pointer:
            choices = wf.object_choices(role, self.entity_list, self.roles)
            allowed = {c.annotation_id for c in choices if c.allowed}
            labels = {**self._choice_labels, **{c.annotation_id: c.label for c in choices}}
        self.form.set_link_candidates(self._candidates, allowed, labels)

    def _rule(self, annotation_type: str | None) -> ProfileRule | None:
        if self._profile is None or not annotation_type:
            return None
        try:
            return self._profile.rule_for_type(annotation_type)
        except ProfileError:
            return None

    def _describe_type(self) -> None:
        rule = self._rule(self.current_type())
        self._describe_kind()
        if rule is None:
            self.type_description.setText("")
            return
        text = rule.display_description
        self.type_description.setText(
            f"<small>{escape(text, quote=False)}<br>"
            "<i>Annotation type from the active profile.</i></small>")
        self.type_combo.setToolTip(text)
        self.type_combo.setAccessibleDescription(text)

    def _set_combo(self, annotation_type: str | None) -> None:
        self._ensure_listed(annotation_type)
        index = self.type_combo.findData(annotation_type)
        self._loading = True
        self.type_combo.setCurrentIndex(index)
        self._loading = False
        self._type_index = index
        self._describe_type()

    # --- contexts -------------------------------------------------------------------
    def unapplied(self) -> bool:
        """True if the form holds values that were not applied to their context."""
        if self.form.rule is None or (self._shown_id is not None and self._loaded_id is None):
            return False
        return self.form.values() != self._baseline

    def _may_discard(self) -> bool:
        """Ask before unapplied values are lost; on consent they no longer count."""
        if not self.unapplied():
            return True
        if self.mode == EDIT:
            text = self._row_text(self._shown_id)
            question = (f"The properties of the selected annotation “{text}” were changed "
                        "but not applied. Discard these changes?")
        else:
            question = ("The properties entered for the new annotation have not been used. "
                        "Discard them?")
        if not self.confirm_discard(question):
            return False
        self._baseline = self.form.values()
        return True

    def may_leave_selected(self) -> bool:
        """Before another action replaces the selected annotation's context."""
        return self.mode != EDIT or self._may_discard()

    def form_consumed(self) -> None:
        """The form's values were used (annotation created): nothing is unapplied."""
        self._baseline = self.form.values()
        self._pending = None

    # --- drag one entity onto another: a proposed relation -----------------------
    def compatible_relations(self, subject_annotation_id: str,
                             object_annotation_id: str) -> list[str]:
        """Relation types the profile allows between these two entities."""
        subject = next((e for e in self.entity_list if subject_annotation_id in e.mentions),
                       None)
        obj = next((e for e in self.entity_list if object_annotation_id in e.mentions), None)
        if subject is None or obj is None:
            return []
        return [r.annotation_type for r in wf.types_of_kind(self.roles, wf.RELATION)
                if (not r.allowed or subject.annotation_type in r.allowed)
                and (not r.objects or obj.annotation_type in r.objects)
                and (r.reflexive or subject.key != obj.key)]

    def relate(self, subject_annotation_id: str, object_annotation_id: str) -> bool:
        """Open the relation editor with subject and object chosen (nothing is created).

        The same form, chooser and validations as a relation started by hand
        are used; the user picks the relation and confirms with *Annotate*."""
        subject = next((e for e in self.entity_list if subject_annotation_id in e.mentions),
                       None)
        obj = next((e for e in self.entity_list if object_annotation_id in e.mentions), None)
        if subject is None or obj is None or not subject.identity:
            self.kind_label.setText("<b>Drag an entity onto another entity</b> to propose a "
                                    "relation; the subject needs an identifier.")
            return False
        choices = self.compatible_relations(subject_annotation_id, object_annotation_id)
        if not choices:
            self.kind_label.setText(
                f"The profile declares no relation from “{escape(subject.label)}” "
                f"({escape(subject.type_label)}) to “{escape(obj.label)}” "
                f"({escape(obj.type_label)}).")
            return False
        if self.mode == EDIT and not self.leave_edit_mode():
            return False
        self._pending = (subject.identity, object_annotation_id)
        self.set_group(wf.RELATION, choices[0])
        self._enter_create(choices[0])
        names = ", ".join(escape(self.roles[t].label) for t in choices)
        self.kind_label.setText(
            self.kind_label.text() + f"<br><small><b>Proposed:</b> {escape(subject.label)} → "
            f"? → {escape(obj.label)}. Relations the profile allows between them: {names}. "
            "Choose one and press <i>Create relation</i> to create it; choose another tab to "
            "cancel.</small>")
        return True

    def _apply_pending(self) -> None:
        role = self.form.role
        if self._pending is None or self.mode != CREATE or role is None \
                or role.kind != wf.RELATION:
            return
        identity, object_id = self._pending
        if role.identity in self.form._inputs:
            self.form.input(role.identity).setText(identity)
        if role.pointer in self.form._inputs:
            editor = self.form.input(role.pointer)
            if editor.choice.findData(object_id) >= 0:
                editor.add_link(object_id)
        self._baseline = self.form.values()  # proposed, not typed: changing type asks nothing

    def _enter_create(self, annotation_type: str | None = None) -> None:
        """Create mode: the form shows the chosen type's attributes, empty."""
        self.overview_box.setVisible(False)
        self._shown_id = self._loaded_id = self._shown_type = None
        self._baseline = {}
        if annotation_type is not None:
            self._set_combo(annotation_type)
        else:
            self._type_index = self.type_combo.currentIndex()
            self._describe_type()
        self._show_form(self.current_type())
        self._show_mode()
        self.update_preview()
        self._update_buttons()

    def _show_form(self, annotation_type: str | None) -> None:
        # The advanced view edits the TEI attributes directly (no role wording).
        self.form.set_role(None if self._group == self.ALL
                           else self.roles.get(annotation_type or ""))
        self._offer_objects()
        self.form.set_rule(self._rule(annotation_type))
        self._apply_pending()

    def _describe_kind(self) -> None:
        role = self.roles.get(self.current_type() or "")
        if role is None:
            self.kind_label.setText("")
            return
        verb = "Editing" if self.mode == EDIT else "Creating"
        if role.kind == wf.UNCLASSIFIED or self._group == self.ALL:
            note = ("unclassified type of a legacy profile" if role.kind == wf.UNCLASSIFIED
                    else f"{role.kind_name} (advanced view)")
            self.kind_label.setText(
                f"{verb} <i>{escape(role.label)}</i> — {note}.<br><small>Its TEI attributes "
                "are edited directly; identifiers, choosers and restrictions are in the "
                "category tabs.</small>")
            return
        what = {wf.ENTITY: "an <b>entity</b>", wf.PROPERTY: "a <b>property</b> of an entity",
                wf.RELATION: "a <b>relation</b> between two entities",
                wf.MARKUP: "<b>text markup</b> (no semantic role)"}[role.kind]
        detail = ""
        if role.kind == wf.RELATION:
            subjects = self.form._allowed_text(role.allowed) if role.allowed else "any entity"
            objects = self.form._allowed_text(role.objects) if role.objects else "any entity"
            detail = (f"subject ({escape(subjects)}) → {escape(role.label)} → object "
                      f"({escape(objects)}), as declared by the profile.")
            rule = self._rule(role.annotation_type)
            preds = wf.relation_predicates(rule, role.pointer, self._mapping) if rule else []
            if preds:
                detail += "<br>RDF (loaded mapping): " + "; ".join(
                    ("object → %s → subject (the mapping inverts the direction)" if inverse
                     else "subject → %s → object") % escape(p) for p, inverse in preds)
        elif role.kind == wf.PROPERTY:
            owners = self.form._allowed_text(role.allowed) if role.allowed else "any entity"
            value = ("the passage" if role.value_source == "text"
                     else "a normalised value; the passage keeps the original text")
            detail = (f"It belongs to an entity ({escape(owners)}); its value is {value}"
                      + (f" ({role.datatype})" if role.datatype != "string" else "") + ".")
        elif role.kind == wf.ENTITY:
            detail = ("Each passage is a mention; mentions with the same identifier are the "
                      "same entity." if role.identity else
                      "Each passage is an entity of its own (identified by its TEI xml:id).")
        self.kind_label.setText(f"{verb} {what}: <i>{escape(role.label)}</i>."
                                + (f"<br><small>{detail}</small>" if detail else ""))

    def _form_changed(self) -> None:
        self.update_preview()
        self._update_buttons()

    def _preview_clicked(self) -> None:
        """Slot for the button (``clicked`` passes ``checked``)."""
        self.update_preview(explicit=True)

    def update_preview(self, explicit: bool = False) -> None:
        """What the form states, and the triples the loaded mapping would generate.

        Without a mapping only the statement is shown while annotating; the
        reason there is no RDF is said only when the preview is asked for."""
        role = self.roles.get(self.current_type() or "")
        if role is None or self.preview_provider is None or self.form.rule is None:
            self.preview_label.setText("")
            self.preview_label.setVisible(False)
            return
        pv = self.preview_provider(self.current_type(), self.form.values())
        if pv is None:
            self.preview_label.setVisible(False)
            return
        parts = [f"<b>{escape(pv.statement)}</b>"] if pv.statement else []
        if pv.triples:
            parts.append("<pre>" + escape("\n".join(pv.triples)) + "</pre>")
        if explicit or self._mapping is not None:
            parts += [f"<i>{escape(m)}</i>" for m in pv.messages]
        self.preview_label.setText("<br>".join(parts))
        self.preview_label.setVisible(bool(parts))

    def _show_overview(self, annotation) -> None:
        entity = wf.entity_of(annotation, self.entity_list) if annotation is not None else None
        if entity is None or self._source is None:
            self.overview_box.setVisible(False)
            return
        ov = wf.overview(entity, self._annotations, self._source, self.roles, self.entity_list)
        self.overview_title.setText(
            f"<b>{escape(entity.label)}</b> · {escape(entity.type_label)}"
            + (f" · <code>{escape(entity.identity)}</code>" if entity.identity else ""))
        self.overview_list.clear()
        for title, items in (("Mentions", ov.mentions), ("Properties", ov.properties),
                             ("Outgoing relations", ov.outgoing),
                             ("Incoming relations", ov.incoming)):
            header = QListWidgetItem(f"{title} ({len(items)})")
            font = header.font()
            font.setBold(True)
            header.setFont(font)
            header.setFlags(Qt.ItemFlag.NoItemFlags | Qt.ItemFlag.ItemIsEnabled)
            self.overview_list.addItem(header)
            for item in items:
                text = item.text if title == "Mentions" else (
                    f"{item.text}   — evidence: “{item.passage}”")
                row = QListWidgetItem(f"    {text}")
                row.setData(Qt.ItemDataRole.UserRole, item.annotation_id)
                row.setToolTip(f"Go to this annotation: “{item.passage}”")
                self.overview_list.addItem(row)
        self.overview_box.setVisible(True)

    def overview_lines(self) -> list[str]:
        """The entity view as text (for tests and accessibility)."""
        return [self.overview_list.item(i).text().strip()
                for i in range(self.overview_list.count())]

    def _overview_clicked(self, item) -> None:
        """Navigate from the entity view to an annotation (and its passage)."""
        annotation_id = item.data(Qt.ItemDataRole.UserRole)
        if annotation_id and annotation_id in self._ids and annotation_id != self.selected_id():
            self.select(annotation_id)

    def suggest(self, identity: str) -> bool:
        """Preselect the owner or subject of a new attribute / relation."""
        return self.mode == CREATE and self.form.suggest_identity(identity)

    def show_annotation(self, annotation) -> None:
        """Edit mode: load an annotation's own type and stored values.

        Re-showing the same, unchanged annotation (e.g. after a refresh) keeps
        values typed but not yet applied."""
        rule = self._rule(annotation.type)
        if rule is None:
            return
        stored = dict(annotation.properties)
        unchanged = (annotation.id == self._loaded_id and self.form.rule == rule
                     and stored == self._baseline)
        self._shown_id, self._loaded_id = annotation.id, annotation.id
        self._shown_type = annotation.type
        self._set_combo(annotation.type)
        if not unchanged:
            self._show_form(annotation.type)
            self.form.set_values(stored)
        self._baseline = stored
        self._show_mode()
        self._describe_kind()
        self._show_overview(annotation)
        self.update_preview()
        self._update_buttons()

    def _row_text(self, annotation_id: str | None) -> str:
        if annotation_id not in self._ids:
            return ""
        item = self.table.item(self._ids.index(annotation_id), 1)
        return item.text() if item is not None else ""

    def _show_mode(self) -> None:
        rule = self._rule(self.current_type())
        if rule is None:
            self.properties_box.setTitle("Properties")
            self.mode_label.setText("")
            return
        kind = escape(f"{rule.display_label} <{rule.element}>")
        if self.mode == EDIT:
            self.properties_box.setTitle("Properties — selected annotation")
            text = escape(self._row_text(self._shown_id))
            self.mode_label.setText(
                f"<b>Editing the selected annotation</b> “{text}” ({kind}).<br><small>"
                "<i>Apply properties</i> changes only this annotation. To prepare a new "
                "annotation instead, press Esc, click an empty part of the list or choose "
                "another type; this annotation is never changed.</small>")
        else:
            self.properties_box.setTitle("Properties — new annotation")
            action = escape(self.ACTIONS[self._group])
            self.mode_label.setText(
                f"<b>New annotation</b> of type {kind}.<br><small>Select text in the source "
                f"and click <i>{action}</i>; these values are used for the new "
                "annotation only.</small>")
        self.mode_label.setAccessibleDescription(self.mode_label.text())

    def leave_edit_mode(self, annotation_type: str | None = None) -> bool:
        """The one transition from edit mode to create mode.

        Used by a type change, Esc, a click on empty table space and any other
        deselection. Asks before unapplied edits are discarded; if the user
        declines, the selection, type and field values stay as they were.
        Otherwise the selection is cleared and the form shows the attributes of
        ``annotation_type`` (default: the current type), empty, with fixed
        attributes read-only. The selected annotation is never modified.
        Returns False only when the user kept the edit context."""
        if self.mode != EDIT:
            return True
        if not self._may_discard():
            return False
        self._restore_selection(None)
        self.form.clear_highlight()
        self._enter_create(annotation_type)
        self._update_buttons()
        self.annotation_selected.emit("")
        return True

    def _restore_selection(self, annotation_id: str | None) -> None:
        """Select a row (or none) without starting a context change."""
        self.table.blockSignals(True)
        self.table.clearSelection()
        if annotation_id in self._ids:
            self.table.selectRow(self._ids.index(annotation_id))
        self.table.blockSignals(False)

    def _type_changed(self) -> None:
        if self._loading:
            return
        chosen = self.current_type()
        if self.mode == EDIT:
            if chosen != self._shown_type and not self.leave_edit_mode(chosen):
                self._set_combo(self._shown_type)  # kept: the type follows the annotation
            return
        if not self._may_discard():  # keep the draft of the new annotation
            self._loading = True
            self.type_combo.setCurrentIndex(self._type_index)
            self._loading = False
            return
        self._enter_create(chosen)

    def keyPressEvent(self, event) -> None:  # noqa: N802 (Qt override)
        """Esc leaves edit mode. Only keys the focused field or table did not use
        reach the panel, so open popups and dialogs keep their own Esc."""
        if (event.key() == Qt.Key.Key_Escape and self.mode == EDIT
                and event.modifiers() == Qt.KeyboardModifier.NoModifier):
            event.accept()
            self.leave_edit_mode()
            return
        super().keyPressEvent(event)

    def highlight_field(self, name: str, message: str, focus: bool = True) -> bool:
        return self.form.highlight(name, message, focus)

    def _keep_context(self) -> None:
        """The user declined to discard: keep the shown annotation selected for
        the rest of this gesture without asking again."""
        self._keeping = True
        self._restore_selection(self._shown_id)

    def _end_keeping(self) -> None:
        if self._keeping:
            self._keeping = False
            self._restore_selection(self._shown_id)

    def _selection_changed(self) -> None:
        selected = self.selected_id()
        if self._keeping and selected != self._shown_id:
            self._restore_selection(self._shown_id)  # same gesture: already answered
            return
        if selected == self._shown_id:
            self._update_buttons()
            self.annotation_selected.emit(selected or "")
            return
        if selected is None:
            # deselected through the table (e.g. Ctrl+click): same safe transition
            self._restore_selection(self._shown_id)
            if not self.leave_edit_mode():
                self._keep_context()
            return
        if not self._may_discard():  # restore the previous context
            self._keep_context()
            return
        self.form.clear_highlight()
        # edit mode; the main window loads the annotation (show_annotation)
        self._shown_id, self._loaded_id = selected, None
        self._update_buttons()
        self.annotation_selected.emit(selected)

    def set_text_selected(self, selected: bool) -> None:
        """The source view has (or no longer has) a usable text selection."""
        self._text_selected = selected
        self._update_buttons()

    def _relation_ready(self, role) -> bool:
        values = self.form.values()
        return bool(role is not None and role.identity and role.pointer
                    and values.get(role.identity) and values.get(role.pointer))

    def _update_buttons(self) -> None:
        has_selection = self.selected_id() is not None
        self.apply_button.setEnabled(has_selection)
        self.delete_button.setEnabled(has_selection)
        role = self.roles.get(self.current_type() or "")
        action = self.ACTIONS[self._group]
        if self._profile is None:
            enabled, hint = False, "Create or open a project to annotate."
        elif self.current_type() is None:
            enabled, hint = False, "No annotation type in this tab for the active profile."
        elif self._group == wf.RELATION and role is not None and role.kind == wf.RELATION:
            ready = self._relation_ready(role)
            enabled = self._text_selected or ready
            hint = ("Ready: the relation will use the selected passage as evidence."
                    if self._text_selected and ready else
                    "Ready: the evidence will be the shortest passage containing both "
                    "entities (or select another passage)." if ready else
                    "Choose the subject and the object below (or select the passage that "
                    "states the relation, then choose them).")
        else:
            # In the advanced view the button stays available, as for legacy profiles: the
            # main window explains a missing selection when it is pressed.
            enabled = self._text_selected or self._group == self.ALL
            hint = (f"Ready: press <i>{action}</i> to annotate the selected passage."
                    if self._text_selected else
                    f"Select a passage in the source text, then press <i>{action}</i>.")
        self.annotate_button.setEnabled(enabled)
        self.annotate_button.setToolTip(f"{action} (Ctrl+Shift+A). " +
                                        hint.replace("<i>", "").replace("</i>", ""))
        self.hint_label.setText(f"<small>{hint}</small>")

    # --- requests -------------------------------------------------------------------
    def _create(self) -> None:
        """New annotation of the shown type; in edit mode the selected annotation's
        values are never copied (the new annotation starts without properties)."""
        if self.current_type():
            values = self.form.values() if self.mode == CREATE else {}
            self.create_requested.emit(self.current_type(), values)

    def _apply(self) -> None:
        selected = self.selected_id()
        if selected is not None and selected == self._loaded_id:
            self.modify_requested.emit(selected, self.form.values())

    def _delete(self) -> None:
        if (selected := self.selected_id()) is not None:
            self.delete_requested.emit(selected)
