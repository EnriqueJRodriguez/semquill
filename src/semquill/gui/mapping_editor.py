"""No-code form editor for the semantic mapping.

Holds domain ``MappingRule`` values and builds the immutable
``SemanticMapping`` from the forms; all validation is the domain's.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from semquill.domain.mapping import (
    SUBJECT_SOURCES,
    AttributeMatch,
    TERM_KINDS,
    VALUE_SOURCES,
    MappingError,
    MappingRule,
    PropertyRule,
    SemanticMapping,
    SubjectRule,
)

PROPERTY_COLUMNS = ("Predicate", "Value source", "Attribute / constant", "Term", "Datatype",
                    "Inverse", "Target elements", "Fallback", "Contained element")


class MappingEditor(QWidget):
    apply_requested = Signal(object)  # SemanticMapping
    error = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rules: list[MappingRule] = []
        self._current = -1

        # header
        self.id_edit, self.version_edit, self.base_edit = QLineEdit(), QLineEdit(), QLineEdit()
        header = QFormLayout()
        header.addRow("Mapping id", self.id_edit)
        header.addRow("Version", self.version_edit)
        header.addRow("Base IRI", self.base_edit)

        # namespaces
        self.ns_table = QTableWidget(0, 2)
        self.ns_table.setHorizontalHeaderLabels(("Prefix", "Namespace IRI"))
        self.ns_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        add_ns, del_ns = QPushButton("Add namespace"), QPushButton("Remove namespace")
        ns_box = QGroupBox("Namespaces")
        ns_layout = QVBoxLayout(ns_box)
        ns_layout.addWidget(self.ns_table)
        ns_buttons = QHBoxLayout()
        ns_buttons.addWidget(add_ns)
        ns_buttons.addWidget(del_ns)
        ns_layout.addLayout(ns_buttons)

        # rules
        self.rule_list = QListWidget()
        new_rule, del_rule = QPushButton("New rule"), QPushButton("Delete rule")
        rules_box = QGroupBox("Rules")
        rules_layout = QVBoxLayout(rules_box)
        rules_layout.addWidget(self.rule_list)
        rule_buttons = QHBoxLayout()
        rule_buttons.addWidget(new_rule)
        rule_buttons.addWidget(del_rule)
        rules_layout.addLayout(rule_buttons)

        # rule form
        self.rule_id_edit = QLineEdit()
        self.element_combo = QComboBox()
        self.element_combo.setEditable(True)
        # optional exact attribute selector (the only supported condition)
        self.match_attribute, self.match_value = QLineEdit(), QLineEdit()
        self.match_attribute.setPlaceholderText("optional, e.g. type")
        self.match_value.setPlaceholderText("exact value, e.g. person")
        tip = ("Optional: the rule applies only to elements whose attribute has exactly this "
               "value (e.g. @type = person). Leave both empty to match every element. Every "
               "matching rule applies; rules are not ranked.")
        self.match_attribute.setToolTip(tip)
        self.match_value.setToolTip(tip)
        self.subject_source = QComboBox()
        self.subject_source.addItems(SUBJECT_SOURCES)
        self.subject_attribute = QLineEdit()
        self.types_edit = QLineEdit()
        self.types_edit.setPlaceholderText("CURIEs separated by spaces, e.g. schema:Person")
        self.prop_table = QTableWidget(0, len(PROPERTY_COLUMNS))
        self.prop_table.setHorizontalHeaderLabels(PROPERTY_COLUMNS)
        self.prop_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.prop_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        add_prop, del_prop = QPushButton("Add property"), QPushButton("Remove property")
        form_box = QGroupBox("Selected rule")
        form = QFormLayout(form_box)
        form.addRow("Rule id", self.rule_id_edit)
        form.addRow("TEI element", self.element_combo)
        match_row = QHBoxLayout()
        match_row.addWidget(QLabel("@"))
        match_row.addWidget(self.match_attribute, 1)
        match_row.addWidget(QLabel("equals"))
        match_row.addWidget(self.match_value, 1)
        form.addRow("Only if attribute", match_row)
        form.addRow("Subject from", self.subject_source)
        form.addRow("Subject attribute", self.subject_attribute)
        form.addRow("RDF types", self.types_edit)
        form.addRow(self.prop_table)
        prop_buttons = QHBoxLayout()
        prop_buttons.addWidget(add_prop)
        prop_buttons.addWidget(del_prop)
        form.addRow(prop_buttons)

        self.apply_button = QPushButton("Apply mapping to project")
        layout = QVBoxLayout(self)
        layout.addLayout(header)
        layout.addWidget(ns_box)
        layout.addWidget(rules_box)
        layout.addWidget(form_box, 1)
        layout.addWidget(self.apply_button)

        add_ns.clicked.connect(lambda: self._add_ns_row("", ""))
        del_ns.clicked.connect(lambda: self.ns_table.removeRow(self.ns_table.currentRow()))
        new_rule.clicked.connect(self.new_rule)
        del_rule.clicked.connect(self.delete_rule)
        add_prop.clicked.connect(lambda: self._add_prop_row(PropertyRule("prefix:property", "text")))
        del_prop.clicked.connect(lambda: self.prop_table.removeRow(self.prop_table.currentRow()))
        self.rule_list.currentRowChanged.connect(self._rule_changed)
        self.subject_source.currentTextChanged.connect(self._subject_source_changed)
        self.apply_button.clicked.connect(self._apply)
        self.set_mapping(None)

    # --- population ---------------------------------------------------------------
    def set_element_choices(self, elements: list[str]) -> None:
        current = self.element_combo.currentText()
        self.element_combo.clear()
        self.element_combo.addItems(elements)
        self.element_combo.setCurrentText(current)

    def set_mapping(self, mapping: SemanticMapping | None) -> None:
        self.id_edit.setText(mapping.id if mapping else "mapping")
        self.version_edit.setText(mapping.version if mapping else "1")
        self.base_edit.setText((mapping.base or "") if mapping else "https://example.org/id/")
        self.ns_table.setRowCount(0)
        for prefix, iri in (mapping.namespaces.items() if mapping else []):
            self._add_ns_row(prefix, iri)
        self._rules = list(mapping.rules) if mapping else []
        self._current = -1
        self.rule_list.blockSignals(True)
        self.rule_list.clear()
        self.rule_list.addItems([self._label(r) for r in self._rules])
        self.rule_list.blockSignals(False)
        if self._rules:
            self.rule_list.setCurrentRow(0)
        else:
            self._load_rule(None)

    def _add_ns_row(self, prefix: str, iri: str) -> None:
        row = self.ns_table.rowCount()
        self.ns_table.insertRow(row)
        self.ns_table.setItem(row, 0, QTableWidgetItem(prefix))
        self.ns_table.setItem(row, 1, QTableWidgetItem(iri))

    def _add_prop_row(self, prop: PropertyRule) -> None:
        row = self.prop_table.rowCount()
        self.prop_table.insertRow(row)
        self.prop_table.setItem(row, 0, QTableWidgetItem(prop.predicate))
        source = QComboBox()
        source.addItems(VALUE_SOURCES)
        source.setCurrentText(prop.source)
        self.prop_table.setCellWidget(row, 1, source)
        self.prop_table.setItem(row, 2, QTableWidgetItem(prop.attribute or prop.value or ""))
        term = QComboBox()
        term.addItems(TERM_KINDS)
        term.setCurrentText(prop.term)
        self.prop_table.setCellWidget(row, 3, term)
        self.prop_table.setItem(row, 4, QTableWidgetItem(prop.datatype or ""))
        inverse = QComboBox()
        inverse.addItems(("no", "yes"))
        inverse.setCurrentText("yes" if prop.inverse else "no")
        inverse.setToolTip("Reference source only: emit (target, predicate, this resource)")
        self.prop_table.setCellWidget(row, 5, inverse)
        targets = QTableWidgetItem(" ".join(prop.targets))
        targets.setToolTip("Reference source only: TEI element names a link may point to "
                           "(empty: any element with an RDF identity)")
        self.prop_table.setItem(row, 6, targets)
        fallback = QComboBox()
        fallback.addItems(("", "text"))
        fallback.setCurrentText(prop.fallback or "")
        fallback.setToolTip("Regularised source only: “text” takes the passage as written when "
                            "the annotation has no regularised form (empty: no value then)")
        self.prop_table.setCellWidget(row, 7, fallback)
        contained = QTableWidgetItem(prop.contained or "")
        contained.setToolTip("Text or attribute source only: read the TEI elements with this name "
                             "inside the selected element (e.g. num, for num/@value) instead of "
                             "the element itself")
        self.prop_table.setItem(row, 8, contained)

    @staticmethod
    def _label(rule: MappingRule) -> str:
        return f"{rule.id}: <{rule.selector}> → {' '.join(rule.types) or '(no type)'}"

    # --- rule form <-> MappingRule ------------------------------------------------
    def _load_rule(self, rule: MappingRule | None) -> None:
        self.rule_id_edit.setText(rule.id if rule else "")
        self.element_combo.setCurrentText(rule.element if rule else "")
        self.match_attribute.setText(rule.match.attribute if rule and rule.match else "")
        self.match_value.setText(rule.match.equals if rule and rule.match else "")
        self.subject_source.setCurrentText(rule.subject.source if rule else "attribute")
        self.subject_attribute.setText((rule.subject.attribute or "") if rule else "")
        self.types_edit.setText(" ".join(rule.types) if rule else "")
        self.prop_table.setRowCount(0)
        for prop in (rule.properties if rule else ()):
            self._add_prop_row(prop)
        self._subject_source_changed(self.subject_source.currentText())

    def _subject_source_changed(self, source: str) -> None:
        self.subject_attribute.setEnabled(source == "attribute")

    @staticmethod
    def _cell(table: QTableWidget, row: int, col: int) -> str:
        item = table.item(row, col)
        return item.text().strip() if item else ""

    def rule_from_form(self) -> MappingRule:
        """Build the domain rule from the form (domain validation applies)."""
        properties = []
        for row in range(self.prop_table.rowCount()):
            source = self.prop_table.cellWidget(row, 1).currentText()
            properties.append(PropertyRule(
                predicate=self._cell(self.prop_table, row, 0),
                source=source,
                attribute=((self._cell(self.prop_table, row, 2) or None)
                           if source in ("attribute", "reference") else None),
                value=(self._cell(self.prop_table, row, 2) or None) if source == "constant" else None,
                term=self.prop_table.cellWidget(row, 3).currentText(),
                datatype=self._cell(self.prop_table, row, 4) or None,
                inverse=self.prop_table.cellWidget(row, 5).currentText() == "yes",
                targets=tuple(self._cell(self.prop_table, row, 6).split()),
                fallback=self.prop_table.cellWidget(row, 7).currentText() or None,
                contained=self._cell(self.prop_table, row, 8) or None,
            ))
        subject_source = self.subject_source.currentText()
        attribute, value = self.match_attribute.text().strip(), self.match_value.text()
        match = None
        if attribute or value:
            if not attribute:
                raise MappingError("selector: enter the attribute to match, or clear the value")
            match = AttributeMatch(attribute.lstrip("@"), value)
        return MappingRule(
            id=self.rule_id_edit.text().strip(),
            element=self.element_combo.currentText().strip(),
            subject=SubjectRule(
                subject_source,
                (self.subject_attribute.text().strip() or None) if subject_source == "attribute" else None,
            ),
            types=tuple(self.types_edit.text().replace(",", " ").split()),
            properties=tuple(properties),
            match=match,
        )

    def commit_rule(self) -> None:
        """Store the form into the selected rule. Raises MappingError if invalid."""
        if self._current < 0:
            return
        rule = self.rule_from_form()
        if any(r.id == rule.id for i, r in enumerate(self._rules) if i != self._current):
            raise MappingError(f"duplicate rule id {rule.id!r}")
        self._rules[self._current] = rule
        self.rule_list.item(self._current).setText(self._label(rule))

    def _rule_changed(self, row: int) -> None:
        if self._current >= 0 and self._current != row and self._current < len(self._rules):
            try:
                self.commit_rule()
            except (MappingError, ValueError) as exc:
                self.rule_list.blockSignals(True)
                self.rule_list.setCurrentRow(self._current)
                self.rule_list.blockSignals(False)
                self.error.emit(f"Fix the current rule first: {exc}")
                return
        self._current = row
        self._load_rule(self._rules[row] if 0 <= row < len(self._rules) else None)

    def new_rule(self) -> None:
        if self._current >= 0:
            try:
                self.commit_rule()
            except (MappingError, ValueError) as exc:
                self.error.emit(f"Fix the current rule first: {exc}")
                return
        n = len(self._rules) + 1
        while any(r.id == f"rule{n}" for r in self._rules):
            n += 1
        rule = MappingRule(f"rule{n}", "persName", SubjectRule("xml_id"), ("prefix:Class",))
        self._rules.append(rule)
        self.rule_list.addItem(self._label(rule))
        self.rule_list.setCurrentRow(len(self._rules) - 1)

    def delete_rule(self) -> None:
        row = self._current
        if not 0 <= row < len(self._rules):
            return
        del self._rules[row]
        new_row = min(row, len(self._rules) - 1)
        self.rule_list.blockSignals(True)
        self.rule_list.takeItem(row)
        self.rule_list.setCurrentRow(new_row)
        self.rule_list.blockSignals(False)
        self._current = new_row
        self._load_rule(self._rules[new_row] if new_row >= 0 else None)

    # --- whole mapping ------------------------------------------------------------
    def to_mapping(self) -> SemanticMapping:
        """The immutable domain mapping described by the forms."""
        self.commit_rule()
        namespaces = {}
        for row in range(self.ns_table.rowCount()):
            prefix, iri = self._cell(self.ns_table, row, 0), self._cell(self.ns_table, row, 1)
            if prefix in namespaces:
                raise MappingError(f"duplicate namespace prefix {prefix!r}")
            namespaces[prefix] = iri
        return SemanticMapping(
            id=self.id_edit.text().strip(),
            version=self.version_edit.text().strip(),
            namespaces=namespaces,
            rules=tuple(self._rules),
            base=self.base_edit.text().strip() or None,
        )

    def _apply(self) -> None:
        try:
            mapping = self.to_mapping()
        except (MappingError, ValueError) as exc:
            self.error.emit(f"Invalid mapping: {exc}")
            return
        self.apply_requested.emit(mapping)
