"""Controlled TEI profile editor.

The expert edits a *copy* of a profile through forms: identifier, name and
description; annotation types with display label, description, construction
and TEI element chosen from the verified catalogue; and, per type, which of
the element's catalogue attributes are offered and whether they are required.
Nothing outside the capability contract can be selected; unsupported
constructions and elements are listed as unavailable with the reason.

The editor never changes the project: on Apply it exposes ``result_profile``
and the main window activates it through ``Project.set_profile``. Types and
attributes used by existing annotations cannot be removed, and the element of
a used type cannot change. All checks are done by the core
(``profiles.capabilities``); this widget only collects input.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from semquill.domain.profile import AttributeSpec, ProfileError, ProfileRule, TEIProfile
from semquill.profiles.capabilities import (
    CATALOGUES,
    CONSTRUCTION_LABELS,
    UNSUPPORTED_CONSTRUCTIONS,
    UNSUPPORTED_ELEMENTS,
    ProfileIssue,
    catalogue_for_schema,
    check_profile,
    preview,
)
from semquill.profiles.package import PackageError, export_package

SCOPE_NOTE = ("Only TEI constructions supported by this application and compatible with the "
              "selected schema are available; custom profiles validate against that schema. "
              "This is not a general TEI P5 editor.")
ATTR_COLUMNS = ("Offer", "TEI attribute", "Required", "Fixed value", "Label", "Description")
OFFER, NAME, REQUIRED, FIXED, LABEL, DESCRIPTION = range(len(ATTR_COLUMNS))
ATTRIBUTE_ROWS = 4  # rows visible in the attribute table at its minimum height
PREFERRED_SIZE = (1100, 900)  # initial size when the screen allows it
MINIMUM_SIZE = (640, 480)
SCREEN_FRACTION = 0.9  # never open larger than this share of the available screen
COMBO_CHARS = 24  # minimum visible characters of a combobox (the popup shows full items)


def _fit_popup(combo: QComboBox) -> None:
    """The drop-down list shows complete items, however narrow the combobox is."""
    view = combo.view()
    view.setTextElideMode(Qt.TextElideMode.ElideNone)
    view.setMinimumWidth(view.sizeHintForColumn(0) + 2 * view.frameWidth()
                         + view.verticalScrollBar().sizeHint().width())


def _slug(text: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", text.strip().lower()).strip("-.")
    return slug if slug and (slug[0].isalpha() or slug[0] == "_") else f"type-{slug}".strip("-")


class ProfileEditor(QDialog):
    def __init__(self, base: TEIProfile, used: dict[str, set[str]] | None = None,
                 reserved_ids: set[str] | None = None, interactive: bool = True,
                 parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Customise TEI annotation profile")
        self.base = base
        self.used = {k: set(v) for k, v in (used or {}).items()}
        self.reserved_ids = set(reserved_ids or ())
        self.interactive = interactive
        self.messages: list[str] = []
        self.result_profile: TEIProfile | None = None
        self.rules: list[ProfileRule] = list(base.rules)
        self.catalogue = catalogue_for_schema(base.schema_path)
        self._row: int | None = None
        self._loading = False

        # --- profile header ------------------------------------------------------
        self.id_edit, self.label_edit = QLineEdit(), QLineEdit()
        self.description_edit, self.version_edit = QLineEdit(), QLineEdit()
        header = QGroupBox("Profile")
        # Only schemas with a verified catalogue can be selected.
        self.schema_combo = QComboBox()
        for catalogue in CATALOGUES:
            self.schema_combo.addItem(catalogue.name, catalogue.sha256)
        if self.catalogue is None:
            self.schema_combo.addItem(f"{Path(base.schema_path).name} (not verified)", None)
            self.schema_combo.setCurrentIndex(self.schema_combo.count() - 1)
        else:
            self.schema_combo.setCurrentIndex(self.schema_combo.findData(self.catalogue.sha256))
        self.schema_combo.setToolTip(
            "The Relax NG schema the profile validates against. It determines which TEI "
            "elements and attributes are available (e.g. <rs> with @type needs the schema "
            "with typed references). Custom profiles validate against this schema.")
        # two columns keep the header short, leaving height for the attribute table
        grid = QGridLayout(header)
        for row, col, text, widget, span in (
                (0, 0, "Identifier", self.id_edit, 1), (0, 2, "Version", self.version_edit, 1),
                (1, 0, "Name", self.label_edit, 1), (1, 2, "Schema", self.schema_combo, 1),
                (2, 0, "Description", self.description_edit, 3)):
            label = QLabel(text)
            label.setBuddy(widget)
            grid.addWidget(label, row, col)
            grid.addWidget(widget, row, col + 1, 1, span)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        self.id_edit.setToolTip("Unique identifier (letters, digits, '-', '_', '.'); "
                                "must differ from built-in profiles.")
        scope = QLabel(f"<i>{SCOPE_NOTE}</i>")
        scope.setWordWrap(True)

        # --- annotation types ------------------------------------------------------
        self.types = QListWidget()
        self.types.setAccessibleName("Annotation types")
        self.add_button, self.remove_button = QPushButton("Add type"), QPushButton("Remove type")
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(QLabel("Annotation types"))
        lv.addWidget(self.types, 1)
        buttons = QHBoxLayout()
        buttons.addWidget(self.add_button)
        buttons.addWidget(self.remove_button)
        lv.addLayout(buttons)

        self.type_id_edit, self.type_label_edit = QLineEdit(), QLineEdit()
        self.type_description_edit = QLineEdit()
        self.construction_combo, self.element_combo = QComboBox(), QComboBox()
        self.element_info = QLabel()
        self.element_info.setWordWrap(True)
        self.attributes = QTableWidget(0, len(ATTR_COLUMNS))
        self.attributes.setHorizontalHeaderLabels(ATTR_COLUMNS)
        self.attributes.verticalHeader().setVisible(False)
        self.attributes.horizontalHeader().setSectionResizeMode(
            DESCRIPTION, QHeaderView.ResizeMode.Stretch)
        self.attributes.setToolTip(
            "Offer: the attribute belongs to this type. A fixed value is set by the profile "
            "on every annotation of the type (researchers do not enter it); otherwise "
            "researchers fill the attribute in the annotation editor.")
        self.attributes.setAccessibleName("Attributes")
        # one line per attribute (rows stay short and easy to scan); the full
        # label and description are in the cell tooltips
        self.attributes.setWordWrap(False)
        self.attributes.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.attributes.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        header_view = self.attributes.horizontalHeader()
        for col, width in ((OFFER, 50), (NAME, 95), (REQUIRED, 70), (FIXED, 90), (LABEL, 130)):
            header_view.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            header_view.resizeSection(col, width)
        # Room for the header and ATTRIBUTE_ROWS rows before the table scrolls.
        self.attributes.setMinimumHeight(
            header_view.sizeHint().height()
            + ATTRIBUTE_ROWS * self.attributes.verticalHeader().defaultSectionSize()
            + 2 * self.attributes.frameWidth() + 4)
        self.type_box = QGroupBox("Annotation type")
        tf = QFormLayout()
        tf.addRow("Display label", self.type_label_edit)
        tf.addRow("Description", self.type_description_edit)
        tf.addRow("Identifier", self.type_id_edit)
        tf.addRow("Construction", self.construction_combo)
        tf.addRow("TEI element", self.element_combo)
        tf.addRow("", self.element_info)
        # The table sits outside the form layout so it receives the extra height.
        type_layout = QVBoxLayout(self.type_box)
        type_layout.addLayout(tf)
        attributes_label = QLabel("Attributes")
        attributes_label.setBuddy(self.attributes)
        type_layout.addWidget(attributes_label)
        type_layout.addWidget(self.attributes, 1)
        self.type_id_edit.setToolTip("Internal identifier of the annotation type, stored with "
                                     "each annotation. Fixed once annotations use it.")
        self._fill_constructions()
        self._fill_elements()
        # Items of unavailable choices carry long reasons; without a cap the
        # comboboxes would make the whole dialog wider than most screens.
        for combo in (self.schema_combo, self.construction_combo, self.element_combo):
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(COMBO_CHARS)
            combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            _fit_popup(combo)

        # --- preview and checks -------------------------------------------------------
        self.preview_view = QPlainTextEdit()
        self.preview_view.setReadOnly(True)
        self.preview_view.setMinimumHeight(48)
        self.preview_status = QLabel()
        self.preview_status.setWordWrap(True)
        self.issues = QListWidget()
        self.issues.setAccessibleName("Profile check results")
        self.issues.setMinimumHeight(48)
        self.check_status = QLabel()
        self.check_status.setWordWrap(True)
        self.validate_button = QPushButton("Check profile")
        self.export_button = QPushButton("Export package…")

        preview_box = QWidget()
        pv = QVBoxLayout(preview_box)
        pv.setContentsMargins(0, 0, 0, 0)
        preview_label = QLabel("TEI preview of a representative annotation:")
        preview_label.setWordWrap(True)
        pv.addWidget(preview_label)
        pv.addWidget(self.preview_view, 1)
        pv.addWidget(self.preview_status)
        # type form (with the attribute table) above the preview; the user can drag
        # the handle to give the table more room
        self.right_splitter = QSplitter(Qt.Orientation.Vertical)
        self.right_splitter.addWidget(self.type_box)
        self.right_splitter.addWidget(preview_box)
        self.right_splitter.setStretchFactor(0, 4)
        self.right_splitter.setStretchFactor(1, 1)
        self.right_splitter.setChildrenCollapsible(False)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(self.right_splitter)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([220, 640])
        splitter.setChildrenCollapsible(False)

        self.button_box = QDialogButtonBox()
        self.apply_button = self.button_box.addButton(
            "Apply to project", QDialogButtonBox.ButtonRole.AcceptRole)
        self.button_box.addButton(QDialogButtonBox.StandardButton.Cancel)
        # check and export sit with the dialog buttons: always visible, never scrolled
        bottom = QHBoxLayout()
        bottom.addWidget(self.validate_button)
        bottom.addWidget(self.export_button)
        bottom.addStretch(1)
        bottom.addWidget(self.button_box)
        checks_box = QWidget()
        cv = QVBoxLayout(checks_box)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.addWidget(self.check_status)
        cv.addWidget(self.issues, 1)
        # editing area above the check results (resizable)
        self.main_splitter = QSplitter(Qt.Orientation.Vertical)
        self.main_splitter.addWidget(splitter)
        self.main_splitter.addWidget(checks_box)
        self.main_splitter.setStretchFactor(0, 5)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setChildrenCollapsible(False)

        # Scrollable views ask for their minimum height only and share the extra
        # space by stretch; otherwise their default preferred heights would make
        # the content taller than the dialog and scroll even on large screens.
        for view in (self.types, self.attributes, self.preview_view, self.issues):
            view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.types.setMinimumHeight(self.attributes.minimumHeight())

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.addWidget(header)
        content_layout.addWidget(scope)
        content_layout.addWidget(self.main_splitter, 1)
        # On small screens the content scrolls; the action buttons stay visible.
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setWidget(content)

        layout = QVBoxLayout(self)
        layout.addWidget(self.scroll_area, 1)
        layout.addLayout(bottom)
        self._fit_to_screen()

        # --- wiring ------------------------------------------------------------------------
        self.id_edit.setText(base.id)
        self.label_edit.setText(base.label)
        self.description_edit.setText(base.description)
        self.version_edit.setText(base.version)
        self.types.currentRowChanged.connect(self._select)
        self.schema_combo.currentIndexChanged.connect(self._schema_changed)
        self.add_button.clicked.connect(self._add_clicked)
        self.remove_button.clicked.connect(self.remove_type)
        for edit in (self.type_label_edit, self.type_description_edit, self.type_id_edit):
            edit.editingFinished.connect(self._commit)
        self.type_label_edit.textEdited.connect(self._commit)
        self.element_combo.currentIndexChanged.connect(self._element_changed)
        self.attributes.itemChanged.connect(self._attribute_changed)
        self.validate_button.clicked.connect(self.check)
        self.export_button.clicked.connect(self._export_dialog)
        self.button_box.accepted.connect(self.apply)
        self.button_box.rejected.connect(self.reject)
        self._refresh_types(0)

    def _fit_to_screen(self) -> None:
        """Open at a comfortable size that never exceeds the available screen area.

        ``availableGeometry`` is in device-independent pixels, so Windows display
        scaling is already taken into account.
        """
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            self.resize(*PREFERRED_SIZE)
            return
        available = screen.availableGeometry()
        width = min(PREFERRED_SIZE[0], int(available.width() * SCREEN_FRACTION))
        height = min(PREFERRED_SIZE[1], int(available.height() * SCREEN_FRACTION))
        self.setMinimumSize(min(MINIMUM_SIZE[0], width), min(MINIMUM_SIZE[1], height))
        self.resize(width, height)
        self.move(available.center() - self.rect().center())

    # --- choices -------------------------------------------------------------------------
    def _fill_constructions(self) -> None:
        for key, label in CONSTRUCTION_LABELS.items():
            self.construction_combo.addItem(label, key)
        model: QStandardItemModel = self.construction_combo.model()
        for key, reason in UNSUPPORTED_CONSTRUCTIONS.items():
            self.construction_combo.addItem(f"{key} (not supported)", key)
            item = model.item(self.construction_combo.count() - 1)
            item.setEnabled(False)
            item.setToolTip(reason)

    def _schema_changed(self) -> None:
        sha = self.schema_combo.currentData()
        new = next((c for c in CATALOGUES if c.sha256 == sha), None)
        if new is None or new is self.catalogue:
            return
        self._commit()
        blocked = [f"“{r.display_label}” <{r.element}>" for r in self.rules
                   if new.element(r.element) is None
                   or any(a.name not in new.element(r.element).attributes for a in r.attributes)]
        if blocked:
            self.schema_combo.blockSignals(True)
            self.schema_combo.setCurrentIndex(self.schema_combo.findData(
                self.catalogue.sha256 if self.catalogue else None))
            self.schema_combo.blockSignals(False)
            self._message("Schema", "The schema cannot be changed: these types use elements "
                          "or attributes it does not allow: " + ", ".join(blocked))
            return
        self.catalogue = new
        self.base = replace(self.base, schema_path=new.schema_path)
        self._loading = True
        self.element_combo.clear()
        self._fill_elements()
        _fit_popup(self.element_combo)
        self._loading = False
        self._refresh_types(self._row or 0)
        self._after_change()
        self.check_status.setText(f"Schema: {new.name}. Available elements: "
                                  + ", ".join(f"<{e}>" for e in new.elements) + ".")

    def select_schema(self, catalogue) -> bool:
        """Programmatic equivalent of choosing a schema (also for tests)."""
        self.schema_combo.setCurrentIndex(self.schema_combo.findData(catalogue.sha256))
        return self.catalogue is catalogue

    def _fill_elements(self) -> None:
        if self.catalogue is not None:
            for name, cap in self.catalogue.elements.items():
                self.element_combo.addItem(f"<{name}>  {cap.description}", name)
                self.element_combo.setItemData(self.element_combo.count() - 1,
                                               cap.description, Qt.ItemDataRole.ToolTipRole)
        model: QStandardItemModel = self.element_combo.model()
        for name, kind in UNSUPPORTED_ELEMENTS.items():
            if kind in ("apparatus", "empty-element", "correspondence-metadata"):
                self.element_combo.addItem(f"<{name}>  (not supported)", name)
                item = model.item(self.element_combo.count() - 1)
                item.setEnabled(False)
                item.setToolTip(UNSUPPORTED_CONSTRUCTIONS[kind])

    def available_elements(self) -> list[str]:
        model: QStandardItemModel = self.element_combo.model()
        return [self.element_combo.itemData(i) for i in range(self.element_combo.count())
                if model.item(i).isEnabled()]

    def unavailable_elements(self) -> dict[str, str]:
        model: QStandardItemModel = self.element_combo.model()
        return {self.element_combo.itemData(i): model.item(i).toolTip()
                for i in range(self.element_combo.count()) if not model.item(i).isEnabled()}

    # --- type list -------------------------------------------------------------------------
    def _refresh_types(self, select: int | None) -> None:
        self.types.blockSignals(True)
        self.types.clear()
        for rule in self.rules:
            text = f"{rule.display_label}  <{rule.element}>"
            if rule.annotation_type in self.used:
                text += "  (in use)"
            item = QListWidgetItem(text)
            item.setToolTip(rule.display_description)
            self.types.addItem(item)
        self.types.blockSignals(False)
        self._row = None
        if self.rules:
            self.types.setCurrentRow(min(select or 0, len(self.rules) - 1))
            self._select(self.types.currentRow())
        else:
            self._show_rule(None)

    def _select(self, row: int) -> None:
        if self._row is not None and self._row != row:
            self._commit()
        self._row = row if 0 <= row < len(self.rules) else None
        self._show_rule(self.rules[self._row] if self._row is not None else None)

    def _show_rule(self, rule: ProfileRule | None) -> None:
        self._loading = True
        self.type_box.setEnabled(rule is not None)
        used = rule is not None and rule.annotation_type in self.used
        self.remove_button.setEnabled(rule is not None and not used)
        self.remove_button.setToolTip("Types used by existing annotations cannot be removed."
                                      if used else "")
        if rule is not None:
            self.type_label_edit.setText(rule.label)
            self.type_description_edit.setText(rule.description)
            self.type_id_edit.setText(rule.id)
            self.type_id_edit.setReadOnly(used or rule.id in {r.id for r in self.base.rules})
            self.construction_combo.setCurrentIndex(
                self.construction_combo.findData(rule.construction))
            index = self.element_combo.findData(rule.element)
            self.element_combo.setCurrentIndex(index)
            self.element_combo.setEnabled(not used)
            self.element_combo.setToolTip("The element of a type used by existing annotations "
                                          "cannot change." if used else "")
            self._show_attributes(rule)
        self._loading = False
        self._update_preview()

    def _show_attributes(self, rule: ProfileRule) -> None:
        cap = self.catalogue.element(rule.element) if self.catalogue else None
        used_attrs = self.used.get(rule.annotation_type, set())
        self.attributes.blockSignals(True)
        self.attributes.setRowCount(0)
        names = cap.attributes if cap else tuple(a.name for a in rule.attributes)
        self.element_info.setText(
            (f"{cap.description} {cap.restrictions} Allowed attributes: "
             + (", ".join(f"@{a}" for a in cap.attributes) or "none") + ".")
            if cap else f"<{rule.element}> is not in the catalogue for this schema.")
        for name in names:
            spec = rule.attribute(name)
            info = self.catalogue.attributes.get(name) if self.catalogue else None
            row = self.attributes.rowCount()
            self.attributes.insertRow(row)
            offer = QTableWidgetItem()
            flags = Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled
            if name in used_attrs:
                flags = Qt.ItemFlag.ItemIsUserCheckable  # locked: existing values use it
                offer.setToolTip("Existing annotations use this attribute.")
            offer.setFlags(flags)
            offer.setCheckState(Qt.CheckState.Checked if spec else Qt.CheckState.Unchecked)
            required = QTableWidgetItem()
            required.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            required.setCheckState(Qt.CheckState.Checked if spec and spec.required
                                   else Qt.CheckState.Unchecked)
            tei = QTableWidgetItem(f"@{name}")
            tei.setFlags(Qt.ItemFlag.ItemIsEnabled)
            tei.setToolTip(f"Schema datatype: {info.datatype}" if info else "")
            fixed = QTableWidgetItem(spec.fixed if spec and spec.fixed is not None else "")
            if info is not None and info.fixable:
                fixed.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsEditable
                               | Qt.ItemFlag.ItemIsSelectable)
                fixed.setToolTip(f"Optional: a value written on every annotation of this type "
                                 f"({info.datatype}). Leave empty to let researchers enter it.")
            else:
                fixed.setFlags(Qt.ItemFlag.ItemIsEnabled)
                fixed.setToolTip(f"@{name} cannot be fixed; researchers enter it per annotation.")
            label = QTableWidgetItem(spec.label if spec and spec.label else
                                     (info.label if info else ""))
            description = QTableWidgetItem(spec.description if spec and spec.description else
                                           (info.description if info else ""))
            for item in (label, description):
                item.setToolTip(item.text())  # full text where the cell is narrow
            for col, item in enumerate((offer, tei, required, fixed, label, description)):
                self.attributes.setItem(row, col, item)
        self.attributes.blockSignals(False)

    def _attribute_changed(self, item: QTableWidgetItem) -> None:
        if item.column() in (LABEL, DESCRIPTION) and item.toolTip() != item.text():
            self.attributes.blockSignals(True)  # a tooltip is not an edit
            item.setToolTip(item.text())
            self.attributes.blockSignals(False)
        self._commit()

    def _element_changed(self) -> None:
        if self._loading or self._row is None:
            return
        rule = self.rules[self._row]
        element = self.element_combo.currentData()
        cap = self.catalogue.element(element) if self.catalogue else None
        allowed = set(cap.attributes) if cap else set()
        # attributes the new element does not allow are dropped from the draft,
        # visibly (the table is rebuilt); used types cannot reach this point
        self.rules[self._row] = replace(rule, element=element, attributes=tuple(
            a for a in rule.attributes if a.name in allowed))
        self._show_attributes(self.rules[self._row])
        self._after_change()

    # --- editing ----------------------------------------------------------------------------
    def _commit(self) -> None:
        """Copy the form into the selected type (no-op while loading)."""
        if self._loading or self._row is None:
            return
        rule = self.rules[self._row]
        type_id = self.type_id_edit.text().strip() or rule.id
        try:
            attrs = []
            for row in range(self.attributes.rowCount()):
                if self.attributes.item(row, OFFER).checkState() != Qt.CheckState.Checked:
                    continue
                fixed = self.attributes.item(row, FIXED).text().strip()
                name = self.attributes.item(row, NAME).text().lstrip("@")
                previous = rule.attribute(name)  # keep what the editor does not show
                attrs.append(AttributeSpec(
                    name,
                    datatype=previous.datatype if previous is not None else None,
                    required=self.attributes.item(row, REQUIRED).checkState()
                    == Qt.CheckState.Checked,
                    label=self.attributes.item(row, LABEL).text().strip(),
                    description=self.attributes.item(row, DESCRIPTION).text().strip(),
                    fixed=fixed or None))
            updated = replace(rule, id=type_id, annotation_type=type_id,
                              label=self.type_label_edit.text(),
                              description=self.type_description_edit.text().strip(),
                              element=self.element_combo.currentData() or rule.element,
                              construction=self.construction_combo.currentData(),
                              attributes=tuple(attrs))
        except ProfileError as exc:
            self._show_issues([ProfileIssue("configuration", str(exc), rule.id)])
            return
        self.rules[self._row] = updated
        item = self.types.item(self._row)
        if item is not None:
            suffix = "  (in use)" if updated.annotation_type in self.used else ""
            item.setText(f"{updated.display_label}  <{updated.element}>{suffix}")
        self._after_change()

    def _after_change(self) -> None:
        self.result_profile = None
        self._update_preview()

    def _add_clicked(self) -> None:
        """Slot for the button. ``clicked`` passes ``checked`` (a bool), which
        must not reach ``add_type(label=...)``; failures are always shown."""
        try:
            rule = self.add_type()
        except (ProfileError, ValueError, TypeError) as exc:
            self._message("Add type", f"A new annotation type could not be added: {exc}")
            return
        self.check_status.setText(
            f"Added “{rule.display_label}” <{rule.element}>. Set its display label, description, "
            "TEI element and attributes on the right.")
        self.type_label_edit.setFocus()
        self.type_label_edit.selectAll()

    def add_type(self, label: str = "New type", element: str | None = None) -> ProfileRule:
        if not isinstance(label, str) or not label.strip():
            raise ProfileError("the display label of a new type must be non-empty text")
        available = self.available_elements()
        if not available:
            raise ProfileError("no TEI element is available: the profile's schema has no "
                               "verified catalogue of supported elements")
        element = element or available[0]
        if element not in available:
            raise ProfileError(f"<{element}> is not available for this schema")
        self._commit()
        existing = {r.id for r in self.rules}
        base_id, n = _slug(label) or "type", 1
        type_id = base_id
        while type_id in existing:
            n += 1
            type_id = f"{base_id}-{n}"
        rule = ProfileRule(type_id, type_id, element, label)
        self.rules.append(rule)
        self._refresh_types(len(self.rules) - 1)
        self._after_change()
        return rule

    def remove_type(self) -> bool:
        if self._row is None:
            return False
        rule = self.rules[self._row]
        if rule.annotation_type in self.used:
            self._message("Remove type", f"“{rule.display_label}” is used by existing "
                          "annotations and cannot be removed.")
            return False
        del self.rules[self._row]
        self._row = None
        self._refresh_types(0)
        self._after_change()
        return True

    def select_type(self, type_id: str) -> None:
        self.types.setCurrentRow([r.id for r in self.rules].index(type_id))

    def set_attribute(self, name: str, offered: bool, required: bool = False,
                      fixed: str | None = None) -> None:
        """Programmatic equivalent of editing the attribute table (also for tests)."""
        for row in range(self.attributes.rowCount()):
            if self.attributes.item(row, NAME).text() == f"@{name}":
                self.attributes.blockSignals(True)
                self.attributes.item(row, OFFER).setCheckState(
                    Qt.CheckState.Checked if offered else Qt.CheckState.Unchecked)
                self.attributes.item(row, REQUIRED).setCheckState(
                    Qt.CheckState.Checked if required else Qt.CheckState.Unchecked)
                self.attributes.item(row, FIXED).setText(fixed or "")
                self.attributes.blockSignals(False)
                self._commit()
                return
        raise KeyError(f"@{name} is not available for this element")

    def attribute_names(self) -> list[str]:
        return [self.attributes.item(r, 1).text().lstrip("@")
                for r in range(self.attributes.rowCount())]

    def attribute_editable(self, name: str) -> bool:
        for row in range(self.attributes.rowCount()):
            if self.attributes.item(row, 1).text() == f"@{name}":
                return bool(self.attributes.item(row, 0).flags() & Qt.ItemFlag.ItemIsEnabled)
        return False

    # --- checks -------------------------------------------------------------------------------
    def profile(self) -> TEIProfile:
        """The draft as a profile (raises ProfileError if it cannot be built)."""
        self._commit()
        return replace(self.base, id=self.id_edit.text().strip(),
                       label=self.label_edit.text().strip(),
                       description=self.description_edit.text().strip(),
                       version=self.version_edit.text().strip(), rules=tuple(self.rules))

    def check(self) -> list[ProfileIssue]:
        """Run all core checks on the draft and show the result."""
        try:
            profile = self.profile()
        except ProfileError as exc:
            issues = [ProfileIssue("configuration", str(exc))]
        else:
            issues = check_profile(profile)
            if profile.id in self.reserved_ids:
                issues.insert(0, ProfileIssue(
                    "configuration", f"identifier {profile.id!r} is already used by the "
                    "built-in or the active profile; a customised profile needs its own"))
        self._show_issues(issues)
        return issues

    def _show_issues(self, issues: list[ProfileIssue]) -> None:
        self.issues.clear()
        for issue in issues:
            self.issues.addItem(str(issue))
        if issues:
            self.check_status.setText(f"⚠ {len(issues)} problem(s); nothing is saved until "
                                      "they are fixed.")
        else:
            self.check_status.setText(
                "✔ Configuration, constructions and schema compatibility checked; a "
                "representative annotation of every type validates against the schema. "
                "Actual documents are still validated when you run Validate TEI.")

    def _update_preview(self) -> None:
        if self._row is None:
            self.preview_view.setPlainText("")
            self.preview_status.setText("")
            return
        try:
            draft = replace(self.base, rules=tuple(self.rules))
            result = preview(draft, self.rules[self._row])
        except ProfileError as exc:
            self.preview_view.setPlainText("")
            self.preview_status.setText(f"⚠ No preview: {exc}")
            return
        self.preview_view.setPlainText(result.fragment)
        self.preview_status.setText(
            "✔ This fragment is valid against the profile's schema." if result.conforms else
            "⚠ Not valid against the schema: " + "; ".join(result.messages))

    # --- results -------------------------------------------------------------------------------
    def apply(self) -> bool:
        """Accept the dialog only if every check passes."""
        if self.check():
            return False
        self.result_profile = self.profile()
        self.accept()
        return True

    def export_to(self, path: str | Path) -> bool:
        if self.check():
            return False
        try:
            export_package(self.profile(), path)
        except (PackageError, OSError) as exc:
            self._message("Export package", str(exc))
            return False
        self.check_status.setText(f"✔ Exported to {Path(path).name}. Import it with "
                                  "Profiles → Import profile package….")
        return True

    def _export_dialog(self) -> None:
        name = f"{self.id_edit.text().strip() or 'profile'}.zip"
        path, _ = QFileDialog.getSaveFileName(self, "Export profile package", name,
                                              "Profile package (*.zip)")
        if path:
            self.export_to(path)

    def _message(self, title: str, text: str) -> None:
        self.messages.append(f"{title}: {text}")
        if self.interactive:
            QMessageBox.warning(self, title, text)
        else:
            self.check_status.setText(f"⚠ {text}")
