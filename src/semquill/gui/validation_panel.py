"""Validation results: verdict summary, compact result table and inspector.

Two independent facts are shown for each layer:

* freshness of the report (artifact state CURRENT / STALE / MISSING / ERROR);
* the validation verdict (CONFORMS / DOES NOT CONFORM / NOT RUN /
  EXECUTION ERROR), available only for a CURRENT report.

Only CURRENT reports are listed. Selecting a result fills the inspector,
organised by progressive disclosure: (1) plain-language explanation,
(2) affected RDF resource and property, (3) documentary origins as a
structured tree whose technical identifiers are an expandable child,
(4) repair guidance computed by the core (``Project.diagnose``), and
(5) collapsible technical details (original message, SHACL terms, shape
triples). Trace candidates come from ``ValidationResult.trace_targets``:
0 -> stated, 1 -> navigate directly, N -> the user picks one. Repair
candidates are a separate list: a unique, causally established candidate
is requested automatically, several are offered for choice, none is stated.
"""

from __future__ import annotations

from enum import StrEnum
from html import escape
from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from semquill.domain.artifacts import ArtifactState
from semquill.validation.result import (
    Layer,
    Severity,
    TraceTarget,
    ValidationReport,
    ValidationResult,
)
from semquill.validation.shape_inspect import GRAPH_DERIVED_NOTE

COLUMNS = ("Layer", "Severity", "Constraint", "Resource / target", "Path", "Source")
NO_SOURCE = "No documentary source location could be resolved."
NO_REPAIR = "No specific editable field could be identified."
LAYER_NAMES = {Layer.TEI: "TEI (Relax NG)", Layer.SHACL: "RDF (SHACL)"}


class Verdict(StrEnum):
    CONFORMS = "conforms"
    DOES_NOT_CONFORM = "does not conform"
    NOT_RUN = "not run"
    EXECUTION_ERROR = "execution error"


def verdict_of(state: ArtifactState, report: ValidationReport | None) -> Verdict:
    """Verdict of the report that describes the *current* inputs, if any."""
    if state is ArtifactState.CURRENT and report is not None:
        return Verdict.CONFORMS if report.conforms else Verdict.DOES_NOT_CONFORM
    if state is ArtifactState.ERROR:
        return Verdict.EXECUTION_ERROR
    return Verdict.NOT_RUN  # missing, or stale: the old verdict no longer applies


def count_text(report: ValidationReport) -> str:
    counts = {s: sum(r.severity is s for r in report.results) for s in Severity}
    parts = [f"{n} {s.value}{'s' if n != 1 else ''}" for s, n in counts.items() if n]
    return ", ".join(parts) or "no results"


ICONS = {Verdict.CONFORMS: "✔", Verdict.DOES_NOT_CONFORM: "✖",
         Verdict.NOT_RUN: "○", Verdict.EXECUTION_ERROR: "⚠"}
COLORS = {Verdict.CONFORMS: "#2b8a3e", Verdict.DOES_NOT_CONFORM: "#c92a2a",
          Verdict.NOT_RUN: "#868e96", Verdict.EXECUTION_ERROR: "#862e9c"}


def status_line(layer: Layer, state: ArtifactState, report: ValidationReport | None) -> str:
    """Plain-text line: verdict and freshness, never one implied by the other."""
    v = verdict_of(state, report)
    name = LAYER_NAMES[layer]
    if v is Verdict.CONFORMS:
        return f"{ICONS[v]} {name}: CONFORMS · report CURRENT"
    if v is Verdict.DOES_NOT_CONFORM:
        return f"{ICONS[v]} {name}: DOES NOT CONFORM · {count_text(report)} · report CURRENT"
    if v is Verdict.EXECUTION_ERROR:
        return f"{ICONS[v]} {name}: EXECUTION ERROR · validation could not be executed"
    if state is ArtifactState.STALE:
        return (f"{ICONS[v]} {name}: NOT RUN on the current inputs · previous report STALE "
                "(inputs changed; regenerate and validate again)")
    return f"{ICONS[v]} {name}: NOT RUN"


def headline(layer: Layer, state: ArtifactState,
             report: ValidationReport | None) -> tuple[str, str]:
    v = verdict_of(state, report)
    subject = ("The document", "the selected Relax NG schema") if layer is Layer.TEI else \
              ("The RDF graph", "the loaded shapes")
    kind = "TEI" if layer is Layer.TEI else "SHACL"
    if v is Verdict.CONFORMS:
        extra = "" if layer is Layer.TEI else "\nNo validation violations were reported."
        return f"{kind} validation passed", f"{subject[0]} conforms to {subject[1]}.{extra}"
    if v is Verdict.DOES_NOT_CONFORM:
        return (f"{kind} validation: {count_text(report)}",
                f"{subject[0]} does not conform to {subject[1]}. Select a result for details.")
    if v is Verdict.EXECUTION_ERROR:
        return (f"{kind} validation could not run",
                "This is an execution problem, not a conformance verdict.")
    if state is ArtifactState.STALE:
        return (f"{kind} validation is out of date",
                "Inputs changed since the last validation; its results are hidden. "
                "Regenerate the artifacts and validate again.")
    return f"{kind} validation has not been run", ""


def _local(iri: str | None) -> str:
    if not iri:
        return ""
    local = iri.rsplit("#", 1)[-1].rsplit("/", 1)[-1]
    return local.removesuffix("ConstraintComponent") or iri


def _term(node) -> str:
    return "" if node is None else str(node)


ORIGIN_COLUMNS = ("Source passage", "Annotation", "TEI element", "Mapping rule")
MECHANISMS = {
    "resource": "resource provenance (the RDF resource was generated from this TEI node)",
    "triple": "triple provenance (the reported RDF triple was generated from this TEI node)",
}


def _short_passage(text: str, limit: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def origin_details(origin) -> list[tuple[str, str]]:
    """Secondary, technical fields of a documentary origin (only those known)."""
    rows = []
    if origin.annotation_id:
        rows.append(("Annotation ID", origin.annotation_id))
    if origin.tei_node_id:
        rows.append(("TEI node ID (xml:id)", origin.tei_node_id))
    if origin.source_target is not None:
        t = origin.source_target
        rows.append(("Source location", f"block {t.block_id}, characters {t.start}–{t.end}"))
    if origin.mapping_rule_id:
        rows.append(("Mapping rule ID", origin.mapping_rule_id))
    if origin.mapping_selector:
        rows.append(("Mapping rule selects", origin.mapping_selector))
    trace = origin.trace
    if origin.via:
        rows.append(("Trace mechanism", MECHANISMS.get(origin.via, origin.via)))
    elif trace.mapping_rule_id is None:
        rows.append(("Trace mechanism", "validation error location in the TEI document"))
    rows.append(("Provenance record", f"{trace.kind} {trace.id}"))
    return rows


class ValidationPanel(QWidget):
    navigate_requested = Signal(object)  # TraceTarget
    repair_requested = Signal(object)  # RepairCandidate

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        # Callbacks provided by the main window (core access stays there).
        self.origin: Callable[[TraceTarget], object | None] = lambda t: None
        self.diagnose: Callable[[ValidationResult], object | None] = lambda r: None
        self.field_label: Callable[[object], str] = lambda c: f"TEI @{c.attribute}"
        self.results: list[ValidationResult] = []
        self.current: ValidationResult | None = None
        self.diagnosis = None
        self.focus_layer = Layer.TEI
        self._states: dict[Layer, tuple[ArtifactState, ValidationReport | None]] = {}

        self.summary_title, self.summary_text = QLabel(), QLabel()
        self.summary_text.setWordWrap(True)
        self.tei_label, self.shacl_label = QLabel(), QLabel()
        self.verified_label = QLabel()
        self.verified_label.setWordWrap(True)
        self.verified_label.setVisible(False)
        self.verified_label.setAccessibleName("Verified change")
        summary = QFrame()
        summary.setFrameShape(QFrame.Shape.StyledPanel)
        box = QVBoxLayout(summary)
        for w in (self.summary_title, self.summary_text, self.verified_label,
                  self.tei_label, self.shacl_label):
            w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            box.addWidget(w)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(60)
        for col in (0, 1, 2, 5):  # short values
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(4, 160)
        self.table.setAccessibleName("Validation results")

        # 1-2: plain-language explanation and affected resource/property
        self.inspector = QTextBrowser()
        self.inspector.setOpenLinks(False)
        self.inspector.setAccessibleName("Validation result explanation")
        # 3: documentary origins (primary columns; technical details expandable)
        self.origins_label = QLabel("Documentary origin:")
        self.origins_label.setWordWrap(True)
        self.origins = QTreeWidget()
        self.origins.setColumnCount(len(ORIGIN_COLUMNS))
        self.origins.setHeaderLabels(ORIGIN_COLUMNS)
        self.origins.setAccessibleName("Documentary origins")
        self.origins.setMaximumHeight(96)
        self.origins.setRootIsDecorated(True)
        self.origins.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3):
            self.origins.header().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.origins.header().setStretchLastSection(False)
        # 4: repair guidance
        self.repair_label = QLabel("Repair guidance:")
        self.repair_label.setWordWrap(True)
        self.repair_list = QListWidget()
        self.repair_list.setMaximumHeight(64)
        self.repair_list.setWordWrap(True)
        self.repair_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.repair_list.setAccessibleName("Repair candidates")
        # 5: technical details, collapsed by default
        self.technical_toggle = QToolButton()
        self.technical_toggle.setCheckable(True)
        self.technical_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.technical_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.technical_toggle.setText("Technical details")
        self.technical_toggle.setAccessibleName("Show technical validation details")
        self.technical = QTextBrowser()
        self.technical.setOpenLinks(False)
        self.technical.setAccessibleName("Technical validation details")
        self.technical.setVisible(False)

        details = QWidget()
        lower = QVBoxLayout(details)
        lower.setContentsMargins(0, 0, 0, 0)
        lower.addWidget(self.inspector, 2)
        lower.addWidget(self.origins_label)
        lower.addWidget(self.origins)
        lower.addWidget(self.repair_label)
        lower.addWidget(self.repair_list)
        lower.addWidget(self.technical_toggle)
        lower.addWidget(self.technical, 3)
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.table)
        splitter.addWidget(details)
        splitter.setSizes([110, 490])

        layout = QVBoxLayout(self)
        layout.addWidget(summary)
        layout.addWidget(splitter, 1)

        self.table.itemSelectionChanged.connect(self._result_selected)
        # Enter / double-click on the selected result navigates to it again.
        self.table.activated.connect(lambda index: self.select_result(index.row()))
        self.origins.itemActivated.connect(self._origin_clicked)
        self.origins.itemClicked.connect(self._origin_clicked)
        self.repair_list.itemActivated.connect(self._repair_clicked)
        self.repair_list.itemClicked.connect(self._repair_clicked)
        self.technical_toggle.toggled.connect(self.show_technical)
        self.set_reports((ArtifactState.MISSING, None), (ArtifactState.MISSING, None))

    # --- summary -------------------------------------------------------------------
    def set_reports(self, tei: tuple[ArtifactState, ValidationReport | None],
                    shacl: tuple[ArtifactState, ValidationReport | None]) -> None:
        """Show current reports only; stale ones are never listed as current."""
        self._states = {Layer.TEI: tei, Layer.SHACL: shacl}
        for label, layer in ((self.tei_label, Layer.TEI), (self.shacl_label, Layer.SHACL)):
            state, report = self._states[layer]
            label.setText(status_line(layer, state, report))
            label.setStyleSheet(f"color: {COLORS[verdict_of(state, report)]}")
        self._update_headline()

        previous = self.current
        self.results = []
        for state, report in (tei, shacl):
            if state is ArtifactState.CURRENT and report is not None:
                self.results.extend(report.results)
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for r in self.results:
            self._add_row(r)
        self.table.blockSignals(False)
        if previous is not None and previous in self.results:
            # Same result in the current report: keep it selected and rebuild
            # its details from the current report (no navigation side effects).
            index = self.results.index(previous)
            self.table.blockSignals(True)
            self.table.selectRow(index)
            self.table.blockSignals(False)
            self._show(self.results[index])
        else:
            self._show(None)

    def set_focus_layer(self, layer: Layer) -> None:
        """Make the headline describe ``layer`` (e.g. the one just validated)."""
        self.focus_layer = layer
        self._update_headline()

    def set_verified(self, verified) -> None:
        """Show a verified change (``VerifiedRepair``) or hide the section."""
        if verified is None:
            self.verified_label.setVisible(False)
            self.verified_label.setText("")
            return
        rows = [("Source annotation", f"“{verified.passage}”"),
                ("TEI attribute", f"@{verified.attribute} = {verified.value}"),
                ("RDF property", verified.predicate_curie),
                ("Generated value", verified.rdf_value),
                ("Mapping rule", verified.mapping_rule_id),
                ("Validation result", "conforms" if verified.conforms else
                 f"the addressed violation is gone; {verified.remaining_results} "
                 "other result(s) remain")]
        self.verified_label.setText(
            "<b>Verified change</b><table cellspacing='0' cellpadding='1'>" + "".join(
                f"<tr><td>{escape(k)}:&nbsp;</td><td>{escape(v)}</td></tr>" for k, v in rows)
            + "</table><small><i>Checked in the regenerated RDF: this edit produced the value, "
            "and the violation it addressed is no longer reported. This does not by itself "
            "prove it was the only cause of conformance.</i></small>")
        self.verified_label.setVisible(True)

    def _update_headline(self) -> None:
        state, report = self._states.get(self.focus_layer, (ArtifactState.MISSING, None))
        title, text = headline(self.focus_layer, state, report)
        v = verdict_of(state, report)
        self.summary_title.setText(f"<b style='font-size:13pt; color:{COLORS[v]}'>"
                                   f"{ICONS[v]} {escape(title)}</b>")
        self.summary_text.setText(text)
        self.summary_text.setVisible(bool(text))

    def _add_row(self, r: ValidationResult) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        n = len(r.trace_targets)
        constraint = _local(r.constraint) if r.layer is Layer.SHACL else (r.constraint or "")
        cells = (r.layer.value.upper(), r.severity.value.capitalize(), constraint,
                 r.target or "", _term(r.result_path),
                 "none" if n == 0 else ("1 location" if n == 1 else f"{n} candidates"))
        tips = (None, _term(r.severity_term) or None, r.constraint, r.target,
                _term(r.result_path) or None, None)
        for col, text in enumerate(cells):
            item = QTableWidgetItem(text)
            item.setToolTip(f"{tips[col] or text}\n\n{r.message}")
            self.table.setItem(row, col, item)

    # --- selection / inspector -----------------------------------------------------
    def select_result(self, index: int) -> None:
        """Select a result; re-selecting the current one navigates again."""
        rows = self.table.selectionModel().selectedRows()
        if rows and rows[0].row() == index:
            self._result_selected()
        else:
            self.table.selectRow(index)

    def _result_selected(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        result = self.results[rows[0].row()] if rows else None
        self._show(result)
        if result is None:
            return
        if len(result.trace_targets) == 1:
            self.navigate_requested.emit(result.trace_targets[0])
        repair = getattr(self.diagnosis, "repair", None)
        if repair is not None and repair.unique is not None:
            self.repair_requested.emit(repair.unique)

    def show_technical(self, visible: bool) -> None:
        if self.technical_toggle.isChecked() != visible:
            self.technical_toggle.setChecked(visible)  # re-enters via toggled
            return
        self.technical.setVisible(visible)
        self.technical_toggle.setArrowType(
            Qt.ArrowType.DownArrow if visible else Qt.ArrowType.RightArrow)

    def _show(self, result: ValidationResult | None) -> None:
        self.current = result
        self.diagnosis = self.diagnose(result) if result is not None else None
        self._show_origins(result)
        self._show_repair(result)
        self.technical_toggle.setEnabled(result is not None)
        if result is None:
            self.inspector.setHtml("<p><i>Select a result to see its details.</i></p>"
                                   if self.results else "")
            self.technical.setHtml("")
            return
        self.inspector.setHtml(self._plain_html(result, self.diagnosis))
        self.technical.setHtml(self._technical_html(result, self.diagnosis))

    def _plain_html(self, r: ValidationResult, d) -> str:
        explanation = getattr(d, "explanation", None)
        title = explanation.title if explanation else f"{LAYER_NAMES[r.layer]} {r.severity.value}"
        parts = [f"<h3>{escape(title)}</h3>"]
        if explanation:
            parts.append("".join(f"<p>{escape(line)}</p>" for line in explanation.text.splitlines()))
        else:  # no supported explanation: the validator's own message is the plain text
            source = "SHACL" if r.layer is Layer.SHACL else "The Relax NG validator"
            parts.append(f"<p>{source} reports: {escape(r.message)}</p>")
        if r.layer is Layer.SHACL:
            rows = [("Resource", _term(r.focus_node)), ("Property", _term(r.result_path))]
            if r.value is not None:
                rows.append(("Reported value", _term(r.value)))
            heading = "Affected RDF resource and property"
        else:
            rows = [("TEI node", r.target or "")]
            heading = "Affected TEI node"
        parts.append(f"<h4>{heading}</h4><table cellspacing='0' cellpadding='2'>" + "".join(
            f"<tr><td valign='top'><b>{k}</b>&nbsp;</td><td>{escape(v) or 'not reported'}</td></tr>"
            for k, v in rows) + "</table>")
        return "".join(parts)

    def _technical_html(self, r: ValidationResult, d) -> str:
        label = "Original SHACL message" if r.layer is Layer.SHACL else "Relax NG message"
        rows = [(label, r.message), ("Severity", _term(r.severity_term) or r.severity.value)]
        if r.layer is Layer.SHACL:
            shape = getattr(d, "shape", None)
            shape_text = shape.identifier if shape is not None else _term(r.source_shape)
            if shape is not None and not shape.resolved:
                shape_text += " (could not be resolved in the loaded shapes graph)"
            rows += [("Focus node", _term(r.focus_node)), ("Result path", _term(r.result_path)),
                     ("Reported value", _term(r.value)),
                     ("Constraint component", r.constraint or ""), ("Source shape", shape_text)]
            if shape is not None and shape.parents:
                rows.append(("Referenced from", ", ".join(shape.parents)))
        else:
            rows += [("TEI node", r.target or ""), ("Error type", r.constraint or "")]
        parts = ["<table cellspacing='0' cellpadding='2'>" + "".join(
            f"<tr><td valign='top'><b>{escape(k)}</b>&nbsp;</td><td>{escape(v) or 'none'}</td></tr>"
            for k, v in rows) + "</table>"]
        shape = getattr(d, "shape", None)
        if shape is not None and shape.resolved:
            parts.append("<h4>Responsible SHACL constraint (shape triples)</h4>"
                         f"<pre style='white-space: pre-wrap'>{escape(shape.turtle)}</pre>"
                         f"<p><small><i>{escape(GRAPH_DERIVED_NOTE)}</i></small></p>")
        return "".join(parts)

    def _show_origins(self, result: ValidationResult | None) -> None:
        self.origins.clear()
        if result is None:
            self.origins_label.setText("Documentary origin: select a result")
            return
        if not result.trace_targets:
            self.origins_label.setText("Documentary origin:")
            item = QTreeWidgetItem([NO_SOURCE])
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.origins.addTopLevelItem(item)
            item.setFirstColumnSpanned(True)
            return
        n = len(result.trace_targets)
        self.origins_label.setText(
            "Documentary origin (selected in the source view):" if n == 1 else
            f"Documentary origins: {n} candidate derivations. Each is listed separately and "
            "none is assumed to be the cause; select one to inspect it.")
        for trace in result.trace_targets:
            self.origins.addTopLevelItem(self._origin_item(trace))

    def _origin_item(self, trace: TraceTarget) -> QTreeWidgetItem:
        origin = self.origin(trace)
        if origin is None:  # no project context: show only the raw record
            item = QTreeWidgetItem(["", "", "", trace.mapping_rule_id or ""])
            item.setData(0, Qt.ItemDataRole.UserRole, trace)
            item.addChild(QTreeWidgetItem(["Provenance record", f"{trace.kind} {trace.id}"]))
            return item
        annotation = origin.annotation_label or ""
        cells = [_short_passage(origin.passage) if origin.passage else "",
                 annotation, origin.tei_element or "", origin.mapping_rule_id or ""]
        item = QTreeWidgetItem(cells)
        item.setData(0, Qt.ItemDataRole.UserRole, trace)
        if origin.passage:
            item.setToolTip(0, origin.passage)
        details = QTreeWidgetItem(["Technical details"])
        for key, value in origin_details(origin):
            child = QTreeWidgetItem([key, value])
            child.setToolTip(1, value)
            child.setFirstColumnSpanned(False)
            details.addChild(child)
        item.addChild(details)
        return item

    def _show_repair(self, result: ValidationResult | None) -> None:
        self.repair_list.clear()
        repair = getattr(self.diagnosis, "repair", None)
        visible = result is not None and result.layer is Layer.SHACL
        self.repair_label.setVisible(visible)
        self.repair_list.setVisible(visible)
        if not visible:
            return
        if repair is None or not repair.candidates:
            note = f" {repair.note}" if repair is not None and repair.note else ""
            self.repair_label.setText(f"Repair guidance: {NO_REPAIR}{note}")
            item = QListWidgetItem(NO_REPAIR)
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.repair_list.addItem(item)
            return
        n = len(repair.candidates)
        if repair.unique is not None:
            c = repair.unique
            text = (f"Repair guidance: the active mapping (rule “{c.mapping_rule_id}”) generates "
                    f"{c.predicate_curie} from {self.field_label(c)}, which is empty. The field is "
                    "highlighted in the annotation editor; enter a value supported by the source. "
                    "Nothing is filled in automatically.")
        elif repair.establishes_cause:
            text = (f"Repair guidance: {n} candidate fields could supply the missing value; "
                    "choose one to inspect it.")
        else:
            text = (f"Repair guidance: {n} field{'s' if n != 1 else ''} supplied the reported "
                    "value. This is not necessarily the cause (the mapping may be); choose one "
                    "to inspect it.")
        self.repair_label.setText(text + (f" {repair.note}" if repair.note else ""))
        for c in repair.candidates:
            if c.current_value is None:
                summary = f"generates {c.predicate_curie} (rule “{c.mapping_rule_id}”); currently empty"
            else:
                summary = (f"supplied {c.predicate_curie} = “{c.current_value}” "
                           f"(rule “{c.mapping_rule_id}”)")
            item = QListWidgetItem(f"{self.field_label(c)}: {summary}")
            item.setData(Qt.ItemDataRole.UserRole, c)
            item.setToolTip(c.reason)
            self.repair_list.addItem(item)

    # --- user choices --------------------------------------------------------------
    def candidate_traces(self) -> list[TraceTarget]:
        return [self.origins.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole)
                for i in range(self.origins.topLevelItemCount())
                if self.origins.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) is not None]

    def repair_candidates(self) -> list:
        return [self.repair_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.repair_list.count())
                if self.repair_list.item(i).data(Qt.ItemDataRole.UserRole) is not None]

    def origin_details(self, index: int) -> dict[str, str]:
        """Technical details shown for the ``index``-th origin."""
        item = self.origins.topLevelItem(index)
        details = item.child(0) if item is not None and item.childCount() else None
        if details is None:
            return {}
        if details.childCount() == 0:  # raw-record fallback
            return {details.text(0): details.text(1)}
        return {details.child(i).text(0): details.child(i).text(1)
                for i in range(details.childCount())}

    def choose_candidate(self, index: int) -> None:
        self._origin_clicked(self.origins.topLevelItem(index))

    def choose_repair(self, index: int) -> None:
        self._repair_clicked(self.repair_list.item(index))

    def _origin_clicked(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        while item is not None and item.parent() is not None:
            item = item.parent()  # details belong to their origin
        trace = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        if trace is not None:
            self.navigate_requested.emit(trace)

    def _repair_clicked(self, item: QListWidgetItem) -> None:
        candidate = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if candidate is not None:
            self.repair_requested.emit(candidate)
