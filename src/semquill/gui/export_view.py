"""Export view helpers: RDF triples with their origin, new-project dialog."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)
from rdflib import RDF, URIRef

TRIPLE = Qt.ItemDataRole.UserRole


def short(term, graph) -> str:
    if term == RDF.type:
        return "a"
    if isinstance(term, URIRef):
        try:
            return graph.namespace_manager.normalizeUri(term)
        except Exception:  # noqa: BLE001 - fall back to the full IRI
            return f"<{term}>"
    return term.n3()


class TripleView(QWidget):
    """The generated triples; selecting one shows the annotations it was derived from."""

    navigate_requested = Signal(str)  # annotation id

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Subject", "Predicate", "Object"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.origin = QTextBrowser()
        self.origin.setOpenLinks(False)
        self.origin.anchorClicked.connect(lambda url: self.navigate_requested.emit(url.toString()))
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.table)
        split.addWidget(self.origin)
        split.setSizes([300, 160])
        layout.addWidget(self.summary)
        layout.addWidget(split, 1)
        self.origins = lambda triple: []  # set by the window (core: semantic.triple_origins)
        self.table.itemSelectionChanged.connect(self._selected)
        self.triples: list = []

    def set_graph(self, graph, message: str = "") -> None:
        self.table.setRowCount(0)
        self.triples = []
        self.origin.clear()
        if graph is None:
            self.summary.setText(message)
            return
        self.triples = sorted(graph, key=lambda t: tuple(str(x) for x in t))
        self.table.setRowCount(len(self.triples))
        for row, triple in enumerate(self.triples):
            for col, term in enumerate(triple):
                item = QTableWidgetItem(short(term, graph))
                item.setToolTip(str(term))
                self.table.setItem(row, col, item)
        self.summary.setText(f"{len(self.triples)} triple(s). Select a triple to see the "
                             "annotation and evidence it comes from.")

    def select_triple(self, row: int) -> None:
        self.table.selectRow(row)

    def _selected(self) -> None:
        rows = {i.row() for i in self.table.selectedItems()}
        if not rows:
            self.origin.clear()
            return
        triple = self.triples[rows.pop()]
        origins = self.origins(triple)
        if not origins:
            self.origin.setHtml("<i>No recorded origin for this triple.</i>")
            return
        parts = [f"<b>{len(origins)} derivation(s)</b>" + (
            " — the triple is produced from several sources" if len(origins) > 1 else "")]
        for o in origins:
            evidence = (f"evidence: <a href='{o.annotation_id}'>“{o.evidence}”</a>"
                        if o.evidence is not None and o.annotation_id else
                        "recorded provenance; no textual evidence (entity without mention)")
            line = f"<li>{o.statement}<br><small>{evidence} · rule “{o.mapping_rule_id}”"
            if o.target_statement:
                line += f" · object: {o.target_statement}"
            parts.append(line + "</small></li>")
        self.origin.setHtml(parts[0] + "<ul>" + "".join(parts[1:]) + "</ul>")


BASIC, PACKAGE = "basic", "package"


class NewProjectDialog(QDialog):
    """1. Choose the document · 2. Choose the semantic profile · 3. Start annotating."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("New project")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<b>1. Document</b> (plain text)"))
        row = QHBoxLayout()
        self.document = QLineEdit()
        browse = QPushButton("Choose…")
        row.addWidget(self.document, 1)
        row.addWidget(browse)
        layout.addLayout(row)
        layout.addWidget(QLabel("<b>2. Annotation profile</b> — what you can annotate"))
        self.group = QButtonGroup(self)
        self.basic = QRadioButton("Basic semantic profile (example: people, places, "
                                  "organisations, events, names, dates, relations)")
        self.package = QRadioButton("A profile prepared for the project (package .zip or "
                                    "profile .json)…")
        for b in (self.basic, self.package):
            self.group.addButton(b)
            layout.addWidget(b)
        self.basic.setChecked(True)
        prow = QHBoxLayout()
        self.profile_path = QLineEdit()
        self.profile_path.setPlaceholderText("profile package")
        pbrowse = QPushButton("Choose…")
        prow.addWidget(self.profile_path, 1)
        prow.addWidget(pbrowse)
        layout.addLayout(prow)
        layout.addWidget(QLabel("<b>3. Start annotating.</b> <small>No RDF mapping is needed "
                                "to annotate; load one later, in Export.</small>"))
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                        | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Start annotating")
        layout.addWidget(self.buttons)
        browse.clicked.connect(self._browse_document)
        pbrowse.clicked.connect(self._browse_profile)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.document.textChanged.connect(self._update)
        self.profile_path.textChanged.connect(self._update)
        self.group.buttonToggled.connect(lambda *_: self._update())
        self._update()

    def choice(self) -> str:
        return PACKAGE if self.package.isChecked() else BASIC

    def _update(self) -> None:
        ok = bool(self.document.text().strip()) and (
            self.choice() != PACKAGE or bool(self.profile_path.text().strip()))
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ok)
        self.profile_path.setEnabled(self.choice() == PACKAGE)

    def _browse_document(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose the document", "", "Text (*.txt)")
        if path:
            self.document.setText(path)

    def _browse_profile(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose the profile", "",
                                              "Profile (*.zip *.json)")
        if path:
            self.profile_path.setText(path)
            self.package.setChecked(True)

    def result_paths(self) -> tuple[Path, str, Path | None]:
        profile = Path(self.profile_path.text()) if self.choice() == PACKAGE else None
        return Path(self.document.text()), self.choice(), profile


# --- the Export view: one route per output format ---------------------------------------------
# State levels of a result row. "current" alone never means "correct": a result that
# is up to date may still report problems.
OK, WARNING, ERROR, STALE, NOT_RUN, INFO = "ok", "warning", "error", "stale", "not-run", "info"
LEVEL_COLORS = {OK: "#2b8a3e", WARNING: "#e67700", ERROR: "#c92a2a", STALE: "#e67700",
                NOT_RUN: "#868e96", INFO: "#495057"}
LEVEL_MARKS = {OK: "✔", WARNING: "⚠", ERROR: "✖", STALE: "↻", NOT_RUN: "○", INFO: "•"}
TEI_ROUTE, RDF_ROUTE = 0, 1


class ResultRow(QWidget):
    """One result: what it is, its state in words, and a way to open its details."""

    def __init__(self, name: str, details: bool = True) -> None:
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 1, 0, 1)
        self.name = QLabel(f"<b>{name}</b>")
        self.name.setMinimumWidth(170)
        self.state = QLabel()
        self.state.setWordWrap(True)
        self.details = QPushButton("Details…")
        self.details.setVisible(details)
        layout.addWidget(self.name)
        layout.addWidget(self.state, 1)
        layout.addWidget(self.details)
        self.level = NOT_RUN

    def set(self, level: str, text: str) -> None:
        self.level = level
        self.state.setText(f"<span style='color:{LEVEL_COLORS[level]}'>{LEVEL_MARKS[level]} "
                           f"{text}</span>")


class ExportPanel(QWidget):
    """Export: choose TEI XML or RDF / Turtle, see what is needed, run one main action,
    read the results (each with its own state and details), save the file."""

    def __init__(self, details: QWidget) -> None:
        super().__init__()
        from PySide6.QtWidgets import QFrame, QStackedWidget, QTabBar
        layout = QVBoxLayout(self)
        self.header = QLabel()
        self.header.setWordWrap(True)
        self.header.setTextFormat(Qt.TextFormat.RichText)
        self.integrity_button = QPushButton("Integrity details…")
        top = QHBoxLayout()
        top.addWidget(self.header, 1)
        top.addWidget(self.integrity_button)
        layout.addLayout(top)
        self.format_bar = QTabBar()
        self.format_bar.addTab("TEI XML")
        self.format_bar.addTab("RDF / Turtle")
        self.format_bar.setStyleSheet(
            "QTabBar::tab { padding: 8px 28px; font-weight: bold; }"
            "QTabBar::tab:selected { background: #1971c2; color: white; }")
        layout.addWidget(self.format_bar)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages)

        # TEI route
        tei = QWidget()
        t = QVBoxLayout(tei)
        self.tei_prep = QLabel()
        self.tei_prep.setWordWrap(True)
        self.tei_button = QPushButton("Generate and validate TEI")
        self.tei_button.setMinimumHeight(36)
        self.tei_rows = {key: ResultRow(name) for key, name in (
            ("generation", "Generation"), ("validity", "Validity (schema)"),
            ("conservation", "Conservation"), ("representable", "Not representable"),
            ("warnings", "Warnings"))}
        self.save_tei_button = QPushButton("Save TEI XML…")
        t.addWidget(self.tei_prep)
        t.addWidget(self.tei_button)
        for row in self.tei_rows.values():
            t.addWidget(row)
        t.addWidget(self.save_tei_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.pages.addWidget(tei)

        # RDF route
        rdf = QWidget()
        r = QVBoxLayout(rdf)
        prep = QFrame()
        prep.setFrameShape(QFrame.Shape.StyledPanel)
        pl = QVBoxLayout(prep)
        mapping_row = QHBoxLayout()
        self.mapping_label = QLabel()
        self.mapping_label.setWordWrap(True)
        self.choose_mapping_button = QPushButton("Choose mapping…")
        self.configure_mapping_button = QPushButton("View or edit mapping…")
        mapping_row.addWidget(self.mapping_label, 1)
        mapping_row.addWidget(self.choose_mapping_button)
        mapping_row.addWidget(self.configure_mapping_button)
        shapes_row = QHBoxLayout()
        self.shapes_label = QLabel()
        self.shapes_label.setWordWrap(True)
        self.choose_shapes_button = QPushButton("Choose shapes…")
        shapes_row.addWidget(self.shapes_label, 1)
        shapes_row.addWidget(self.choose_shapes_button)
        self.rdf_warning = QLabel()
        self.rdf_warning.setWordWrap(True)
        self.rdf_warning.setStyleSheet("color: #c92a2a;")
        pl.addLayout(mapping_row)
        pl.addLayout(shapes_row)
        pl.addWidget(self.rdf_warning)
        self.rdf_button = QPushButton("Generate and validate RDF")
        self.rdf_button.setMinimumHeight(36)
        self.rdf_rows = {key: ResultRow(name) for key, name in (
            ("generation", "Generation"), ("coverage", "Mapping coverage"),
            ("shacl", "SHACL validation"), ("trace", "Traceability"))}
        self.save_rdf_button = QPushButton("Save Turtle…")
        r.addWidget(prep)
        r.addWidget(self.rdf_button)
        for row in self.rdf_rows.values():
            r.addWidget(row)
        r.addWidget(self.save_rdf_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.pages.addWidget(rdf)

        self.details_toggle = QPushButton("Show results and preview ▾")
        self.details_toggle.setCheckable(True)
        self.details_toggle.setChecked(True)
        layout.addWidget(self.details_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.details = details
        layout.addWidget(details, 1)
        self.format_bar.currentChanged.connect(self.pages.setCurrentIndex)
        self.details_toggle.toggled.connect(self._toggle)

    def _toggle(self, shown: bool) -> None:
        self.details.setVisible(shown)
        self.details_toggle.setText("Show results and preview ▾" if shown else
                                    "Show results and preview ▸")

    def route(self) -> int:
        return self.format_bar.currentIndex()

    def show_route(self, route: int) -> None:
        self.format_bar.setCurrentIndex(route)
        self.pages.setCurrentIndex(route)
