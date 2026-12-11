"""Main window: wires widgets to the core ``Project`` and persistence APIs.

All transformation, validation, provenance and persistence happens in core;
this class only routes user actions, shows errors, and refreshes views.

View policy for derived artifacts: a view shows content only while its
artifact is CURRENT; otherwise it is cleared and shows the artifact state
(STALE / MISSING / ERROR) and what to run next. Stale results are never shown.

Feedback policy: a successful action reveals its result (tab switch) and a
short status message; validation verdicts are shown separately from report
freshness. Modal dialogs are reserved for failures (and destructive or
unsaved-changes confirmations).

Layout: two workspaces. **Annotate** has three resizable zones — the
entity explorer (collapsible), the source text and the contextual panel
(Entities | Properties | Relations, plus a separate *Advanced* editor for TEI
annotations, text markup and legacy profiles). **Export** holds TEI, mapping,
RDF and validation, with their states. Annotating never asks for a mapping.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtGui import QAction, QFontDatabase, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QSplitter,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtCore import Qt

from semquill.domain.artifacts import Artifact, ArtifactState, StaleArtifactError
from semquill.importers.txt import import_txt
from semquill.mapping.serialization import load_mapping, save_mapping
from semquill.profiles.capabilities import duplicate_profile
from semquill.profiles.loader import builtin_profile
from semquill.project import semantic as sem
from semquill.project.persistence import MissingProfileError
from semquill.profiles.package import collision, export_package, read_package
from semquill.project.persistence import open_project, save_project
from semquill.project.project import Project
from semquill.project import workflow as wf
from semquill.provenance.trace import traceability
from semquill.rdf.coverage import mapping_coverage
from semquill.rdf.executor import MappingExecutionError
from semquill.rdf.export import to_turtle, write_turtle
from semquill.project.repair import MISSING as REPAIR_MISSING
from semquill.validation.result import Layer, TraceTarget
from semquill.validation.shapes import load_shapes
from semquill.gui.annotation_panel import AnnotationPanel
from semquill.gui.branding import NAME, AboutDialog, app_icon
from semquill.gui.export_view import (
    BASIC,
    ERROR as LEVEL_ERROR,
    INFO as LEVEL_INFO,
    NOT_RUN,
    OK,
    RDF_ROUTE,
    STALE as LEVEL_STALE,
    WARNING as LEVEL_WARNING,
    ExportPanel,
    NewProjectDialog,
    TripleView,
    short,
)
from semquill.gui.workspace import (
    ENTITIES,
    PROPERTIES,
    RELATIONS,
    VALUE,
    ContextPanel,
    EntityExplorer,
)
from semquill.gui.mapping_editor import MappingEditor
from semquill.gui.profile_editor import ProfileEditor
from semquill.gui.source_view import SelectionError, SourceView
from semquill.gui.validation_panel import (
    COLORS as VERDICT_COLORS,
    ValidationPanel,
    Verdict,
    count_text,
    verdict_of,
)

STATE_COLORS = {
    ArtifactState.CURRENT: "#2b8a3e",
    ArtifactState.STALE: "#e67700",
    ArtifactState.MISSING: "#868e96",
    ArtifactState.ERROR: "#c92a2a",
}
SHOWN_STATES = (
    ("Annotations", Artifact.ANNOTATIONS),
    ("TEI", Artifact.TEI),
    ("Mapping", Artifact.MAPPING),
    ("RDF", Artifact.RDF),
    ("Prov", Artifact.PROVENANCE),
    ("Shapes", Artifact.SHAPES),
)
BLOCK_ELEMENTS = ["p", "head", "item"]
# Plain-language names used in precondition messages.
NAMES = {Artifact.TEI: "the TEI document", Artifact.RDF: "the RDF graph",
         Artifact.PROVENANCE: "the RDF provenance"}
FIRST = {Artifact.TEI: "Generate TEI first.", Artifact.RDF: "Regenerate RDF first.",
         Artifact.PROVENANCE: "Regenerate RDF first."}
FAILED = object()  # _run() result when the operation raised


def _read_only_text() -> QPlainTextEdit:
    view = QPlainTextEdit()
    view.setReadOnly(True)
    view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
    return view


class MainWindow(QMainWindow):
    def __init__(self, interactive: bool = True) -> None:
        super().__init__()
        self.interactive = interactive  # False: errors are recorded, no modal dialogs
        self.setWindowIcon(app_icon())
        self.messages: list[str] = []
        self.project: Project | None = None
        self.project_dir: Path | None = None
        self.dirty = False

        self.source_view = SourceView()
        self.annotation_panel = AnnotationPanel()  # advanced editor (TEI annotations)
        self.explorer = EntityExplorer()
        self.context = ContextPanel()
        self.context.set_advanced_editor(self.annotation_panel)
        self.work_split = QSplitter(Qt.Orientation.Horizontal)
        for widget in (self.explorer, self.source_view, self.context):
            self.work_split.addWidget(widget)
        self.work_split.setCollapsible(0, True)
        self.work_split.setCollapsible(1, False)
        self.work_split.setCollapsible(2, False)
        self.work_split.setStretchFactor(1, 1)
        self.work_split.setSizes([240, 560, 500])
        # discreet project status: saved, profile, integrity, TEI export, RDF mapping
        self.status_line = QLabel()
        self.status_line.setWordWrap(True)
        self.status_line.setAccessibleName("Project status")
        self.status_line.setStyleSheet("color: #495057;")
        self.status_line.linkActivated.connect(lambda _: self._integrity_dialog())
        annotate_page = QWidget()
        annotate_column = QVBoxLayout(annotate_page)
        annotate_column.setContentsMargins(2, 2, 2, 2)
        annotate_column.addWidget(self.work_split, 1)
        annotate_column.addWidget(self.status_line)
        # workspace state (in memory): selected entity, form being returned to
        self._entity_key: str | None = None
        self._return_to: str | None = None  # "relation" | "property" while creating an entity
        self._draft: dict | None = None
        self._context_by_dir: dict = {}

        self.tei_view = _read_only_text()
        self.mapping_editor = MappingEditor()
        self.rdf_view = _read_only_text()
        self.validation_panel = ValidationPanel()
        self.validation_panel.origin = self.origin_of
        self.validation_panel.diagnose = self.diagnose
        self.validation_panel.field_label = self.field_label
        self.last_status = ""
        # Verified-repair tracking (in memory only, never persisted):
        # the repair candidate the user was guided to, the single edit that
        # filled it, and the SHACL report in which that edit was verified.
        self._repair_context = None  # (RepairCandidate, ValidationResult)
        self._pending_repair = None  # (RepairCandidate, ValidationResult, value)
        self._verified = None  # (ValidationReport, VerifiedRepair)
        # Mapping coverage of the last RDF generation (None: not generated since the
        # last change); shown in the configuration strip, never as current when stale.
        self.coverage = None
        self.triple_view = TripleView()
        self.triple_view.origins = self.triple_origins
        # Results and previews of Export (the mapping editor is in Configuration)
        self.tabs = QTabWidget()
        for widget, name in ((self.tei_view, "TEI preview"), (self.triple_view, "RDF triples"),
                             (self.rdf_view, "RDF (Turtle)"),
                             (self.validation_panel, "Validation")):
            self.tabs.addTab(widget, name)

        # Artifact states live above the export area so that action feedback in
        # the status bar never hides them.
        self.state_label = QLabel()
        self.state_label.setWordWrap(True)
        self.state_label.setAccessibleName("Artifact states")
        # Configuration, separate from artifact freshness: profile, mapping (loaded or
        # absent), model integrity and mapping coverage.
        self.config_label = QLabel()
        self.config_label.setWordWrap(True)
        self.config_label.setAccessibleName("Configuration")
        # what a TEI export can represent (and, once generated, whether it conserves all)
        self.export_label = QLabel()
        self.export_label.setWordWrap(True)
        self.export_label.setAccessibleName("TEI export")
        self.tei_check = None  # (TEIDocument, Conservation) of the last “Generate and check”
        details = QWidget()
        column = QVBoxLayout(details)
        column.setContentsMargins(0, 0, 0, 0)
        self.technical_toggle = QToolButton()
        self.technical_toggle.setText("Technical status ▸")
        self.technical_toggle.setCheckable(True)
        self.technical_toggle.setAutoRaise(True)
        self.technical = QWidget()
        tech = QVBoxLayout(self.technical)
        tech.setContentsMargins(12, 0, 0, 0)
        for label in (self.config_label, self.state_label, self.export_label):
            tech.addWidget(label)
        self.technical.setVisible(False)
        self.technical_toggle.toggled.connect(self._toggle_technical)
        column.addWidget(self.technical_toggle)
        column.addWidget(self.technical)
        column.addWidget(self.tabs, 1)
        self.export_panel = ExportPanel(details)
        export_page = self.export_panel
        # Configuration: the technical RDF mapping editor (not part of Export)
        self.config_tabs = QTabWidget()
        self.config_tabs.addTab(self.mapping_editor, "RDF mapping")
        self.last_details = ""  # text of the last details shown (also for tests)
        self.workspace_tabs = QTabWidget()
        self.annotate_page, self.export_page = annotate_page, export_page
        self.config_page = self.config_tabs
        self.workspace_tabs.addTab(annotate_page, "Annotate")
        self.workspace_tabs.addTab(export_page, "Export")
        self.workspace_tabs.addTab(self.config_page, "Configuration")
        self.setCentralWidget(self.workspace_tabs)

        self.shapes_label = QLabel()
        self.statusBar().addPermanentWidget(self.shapes_label)

        self._build_actions()
        self.annotation_panel.create_requested.connect(self.annotate_selection)
        self.annotation_panel.modify_requested.connect(self.modify_annotation)
        self.annotation_panel.delete_requested.connect(self.delete_annotation)
        self.annotation_panel.rename_requested.connect(self._rename_dialog)
        self.annotation_panel.preview_provider = self.preview
        self.source_view.selectionChanged.connect(self._selection_changed)
        self.annotation_panel.annotation_selected.connect(self._annotation_selected)
        self.annotation_panel.confirm_discard = (
            lambda question: self.confirm("Properties not applied", question))
        self.mapping_editor.apply_requested.connect(self.apply_mapping)
        self.mapping_editor.error.connect(lambda msg: self.show_error("Mapping", msg))
        self.validation_panel.navigate_requested.connect(self.navigate)
        self.validation_panel.repair_requested.connect(self.show_repair)
        self.triple_view.navigate_requested.connect(self.navigate_to_annotation)
        self._connect_workspace()
        self._connect_export()
        self.resize(1300, 820)
        self.refresh()

    # --- actions ---------------------------------------------------------------
    def _action(self, menu, text: str, slot: Callable, shortcut=None, toolbar=None) -> QAction:
        action = QAction(text, self)
        action.triggered.connect(slot)
        if shortcut:
            action.setShortcut(shortcut)
        menu.addAction(action)
        if toolbar is not None:
            toolbar.addAction(action)
        return action

    def _build_actions(self) -> None:
        bar = self.menuBar()
        f = bar.addMenu("&File")
        self.new_action = self._action(f, "New project…", self._new_dialog, QKeySequence.StandardKey.New)
        self.open_action = self._action(f, "Open project…", self._open_dialog, QKeySequence.StandardKey.Open)
        self.save_action = self._action(f, "Save project", self.save, QKeySequence.StandardKey.Save)
        self.save_as_action = self._action(f, "Save project as…", self._save_as_dialog, QKeySequence.StandardKey.SaveAs)
        f.addSeparator()
        self._action(f, "Quit", self.close, QKeySequence.StandardKey.Quit)

        a = bar.addMenu("&Annotate")
        self.create_entity_action = self._action(a, "Create entity from selection…",
                                                 self.open_entity_form, "Ctrl+E")
        self.link_action = self._action(a, "Link selection to an existing entity…",
                                        self.open_link_form, "Ctrl+L")
        self.without_mention_action = self._action(a, "New entity without mention…",
                                                   self.open_entity_form_without_mention,
                                                   "Ctrl+Shift+E")
        # parameterless slots: triggered/clicked pass “checked” (see Decisions)
        self.property_action = self._action(a, "Add property…",
                                            lambda: self.open_property_form(), "Ctrl+Shift+P")
        self.relation_action = self._action(a, "Create relation…",
                                            lambda: self.open_relation_form(), "Ctrl+Shift+R")
        self.evidence_action = self._action(a, "Use selection as relation evidence",
                                            self.use_selection_as_evidence)
        a.addSeparator()
        for index, (label, key) in enumerate((("Entities", "Alt+1"), ("Properties", "Alt+2"),
                                              ("Relations", "Alt+3"))):
            self._action(a, f"Go to {label}", lambda i=index: self.show_operation(i), key)
        self.advanced_action = self._action(a, "Advanced editor (TEI annotations, text markup)",
                                            lambda: self.context.show_advanced(True), "Alt+4")
        self.explorer_action = self._action(a, "Show entity explorer", self._toggle_explorer,
                                            "F9")
        self.explorer_action.setCheckable(True)
        self.explorer_action.setChecked(True)
        a.addSeparator()
        self.integrity_action = self._action(a, "Check annotation model…", self._integrity_dialog)
        self.repair_action = self._action(a, "Repair visible names…", lambda: self.repair_labels())
        self.source_view.selection_actions = [self.create_entity_action, self.link_action,
                                              self.property_action, self.evidence_action]

        e = bar.addMenu("&Export")
        self.check_tei_action = self._action(e, "TEI: generate and check", self.check_tei_export)
        self.gen_tei_action = self._action(e, "TEI: generate only", self.generate_tei)
        self.val_tei_action = self._action(e, "TEI: validate against the schema", self.validate_tei)
        self.export_tei_action = self._action(e, "TEI: save file…", self._export_tei_dialog)
        e.addSeparator()
        self.load_mapping_action = self._action(e, "RDF: load mapping (JSON)…", self._load_mapping_dialog)
        self.save_mapping_action = self._action(e, "RDF: save mapping (JSON)…", self._save_mapping_dialog)
        self.coverage_action = self._action(e, "RDF: mapping coverage…", self._coverage_dialog)
        self.gen_rdf_action = self._action(e, "RDF: generate", self.generate_rdf)
        self.export_ttl_action = self._action(e, "RDF: save Turtle file…", self._export_turtle_dialog)
        e.addSeparator()
        self.load_shapes_action = self._action(e, "SHACL: load shapes (.ttl)…", self._load_shapes_dialog)
        self.val_shacl_action = self._action(e, "SHACL: validate RDF", self.validate_shacl)
        e.addSeparator()
        self.export_rdf_action = self._action(e, "RDF: generate and validate",
                                              lambda: self.export_rdf())
        c = bar.addMenu("&Configuration")
        self.config_mapping_action = self._action(c, "RDF mapping…",
                                                  lambda: self.show_configuration())

        profiles = bar.addMenu("&Profiles")
        self.customise_profile_action = self._action(
            profiles, "Duplicate and customise current profile…", self._customise_dialog)
        profiles.addSeparator()
        self.import_profile_action = self._action(
            profiles, "Import profile package…", self._import_profile_dialog)
        self.export_profile_action = self._action(
            profiles, "Export current profile package…", self._export_profile_dialog)

        help_menu = bar.addMenu("&Help")
        self.about_action = self._action(help_menu, f"About {NAME}…", self.show_about)

    def show_about(self) -> AboutDialog:
        dialog = AboutDialog(self)
        if self.interactive:
            dialog.exec()
        return dialog

    # --- error handling ---------------------------------------------------------
    def show_error(self, title: str, message: str) -> None:
        self.messages.append(f"{title}: {message}")
        if self.interactive:
            QMessageBox.warning(self, title, message)

    def _run(self, title: str, fn: Callable, *, mutates: bool = True):
        """Run a core operation; show failures instead of crashing."""
        try:
            result = fn()
        except Exception as exc:  # core errors become user-facing messages
            self.show_error(title, str(exc) or f"unexpected error ({type(exc).__name__})")
            result = FAILED
        else:
            if mutates:
                self.dirty = True
        self.refresh()
        return result

    def status(self, message: str) -> None:
        """Non-blocking feedback in the status bar (also kept for tests)."""
        self.last_status = message
        self.statusBar().showMessage(message, 15000)

    def _precondition(self, action: str, required: tuple[Artifact, ...]) -> str | None:
        """Plain-language reason why ``action`` cannot run yet, or None."""
        p = self._require_project()
        for artifact in required:
            state = p.state(artifact)
            if state is not ArtifactState.CURRENT:
                what = {ArtifactState.STALE: "is stale",
                        ArtifactState.MISSING: "has not been generated",
                        ArtifactState.ERROR: "failed to generate"}[state]
                return f"{action} could not run because {NAMES[artifact]} {what}. {FIRST[artifact]}"
        return None

    def _guarded(self, title: str, action: str, required: tuple[Artifact, ...],
                 extra: Callable[[Project], str | None], fn: Callable):
        """Run ``fn`` unless a precondition fails; failures are explained, not raised."""
        def run():
            p = self._require_project()
            problem = self._precondition(action, required) or extra(p)
            if problem:
                raise RuntimeError(problem)
            return fn()
        return self._run(title, run, mutates=False)

    def _require_project(self) -> Project:
        if self.project is None:
            raise RuntimeError("Create or open a project first.")
        return self.project

    # --- project lifecycle (path-based; dialogs are thin wrappers) ----------------
    def _forget_repair(self) -> None:
        """Any other input change makes a before/after comparison untrustworthy."""
        self._repair_context = self._pending_repair = self._verified = None

    def _set_project(self, project: Project, directory: Path | None) -> None:
        self._forget_repair()
        self.coverage = None
        self.tei_check = None
        self.project, self.project_dir, self.dirty = project, directory, False
        self._entity_key, self._return_to, self._draft = None, None, None
        self.source_view.set_source(project.source)
        self.annotation_panel.set_profile(project.profile)
        self.mapping_editor.set_element_choices(
            [r.element for r in project.profile.rules] + BLOCK_ELEMENTS)
        self.mapping_editor.set_mapping(project.mapping)
        self.workspace_tabs.setCurrentWidget(self.annotate_page)
        self.context.entity_stack.setCurrentWidget(self.context.empty)
        # a project with a categorised profile starts on the entities; a legacy one in
        # the advanced editor (after the notice)
        if project.profile.categorised:
            self.show_operation(ENTITIES)
        else:
            self.context.show_operation(ENTITIES)
            self.context.show_advanced(True)

    def new_project_from_txt(self, path: str | Path) -> None:
        """Internal compatibility only (no menu, dialog or action): a project with the
        built-in legacy TEI profile, to reproduce the legacy-profile scenarios in the
        regression tests. Researchers create projects with a semantic profile (New project…)."""
        def run():
            self._set_project(Project(import_txt(path), builtin_profile()), None)
        self._run("Import TXT", run, mutates=False)
        if self.project is not None:
            self.dirty = True
            self.refresh()

    def new_semantic_project(self, path: str | Path, profile: str | Path | None = None) -> bool:
        """New project: document + semantic profile, ready to annotate (no mapping).

        ``profile``: None for the bundled basic semantic profile, or a profile package /
        profile JSON path. Only semantic profiles (entities, properties, relations) start
        a new project; older projects with other profiles still open."""
        def run():
            if profile is None or profile == BASIC:
                chosen = builtin_profile("basic")
            else:
                chosen = read_package(profile)
            if not chosen.categorised:
                raise ValueError(
                    f"“{chosen.display_name}” is not a semantic profile: it declares no "
                    "entities, properties or relations. Choose a semantic profile (for "
                    "example the basic semantic profile).")
            self._set_project(Project(import_txt(path), chosen), None)
            return chosen
        chosen = self._run("New project", run, mutates=False)
        if chosen is FAILED:
            return False
        self.dirty = True
        self.refresh()
        self.status(f"New project with the profile “{chosen.display_name}”. "
                    "Select a passage and choose Create entity (Ctrl+E).")
        return True

    def open_project_dir(self, path: str | Path, profile_package: str | Path | None = None
                         ) -> bool:
        """Open a project; its own profile (id and version) is restored. If the profile
        files are missing, ``profile_package`` may supply exactly that profile."""
        def run():
            supplied = read_package(profile_package) if profile_package else None
            self._set_project(open_project(path, supplied), Path(path))
        before = len(self.messages)
        try:
            self._run_raw(run)
        except MissingProfileError as exc:
            self.refresh()
            self.show_error("Open project", f"{exc}.")
            if self.interactive:
                located, _ = QFileDialog.getOpenFileName(
                    self, f"Locate the profile “{exc.profile_id}” version {exc.version}", "",
                    "Profile (*.zip *.json)")
                if located:
                    return self.open_project_dir(path, located)
            return False
        except Exception as exc:  # noqa: BLE001 - shown to the user
            self.show_error("Open project", str(exc) or type(exc).__name__)
        self.refresh()
        if len(self.messages) != before or self.project is None:
            return False
        self._restore_context(Path(path))
        p = self.project
        kind = ("" if p.profile.categorised else " Its profile is a legacy profile without "
                "entities, properties or relations: see the notice.")
        self.status(f"Project opened with its profile “{p.profile.display_name}” version "
                    f"{p.profile.version}.{kind}")
        return True

    def _run_raw(self, fn):
        return fn()

    def _remember_context(self) -> None:
        if self.project_dir is not None:
            self._context_by_dir[self.project_dir.resolve()] = (self.context.operation(),
                                                                self._entity_key)

    def _restore_context(self, directory: Path) -> None:
        """Within a session, reopening a project returns to where the researcher was."""
        operation, key = self._context_by_dir.get(directory.resolve(), (ENTITIES, None))
        if self.project is None or not self.project.profile.categorised:
            return
        if key and any(e.key == key for e in sem.model(self.project).entities):
            self.select_entity(key)
        if operation in (ENTITIES, PROPERTIES, RELATIONS):
            self.show_operation(operation)

    def save_project_to(self, path: str | Path) -> bool:
        def run():
            save_project(self._require_project(), path)
            self.project_dir, self.dirty = Path(path), False
            self._remember_context()
        before = len(self.messages)
        self._run("Save project", run, mutates=False)
        return len(self.messages) == before

    def save(self) -> bool:
        if self.project_dir is None:
            return self._save_as_dialog()
        return self.save_project_to(self.project_dir)

    # --- annotations ---------------------------------------------------------------
    def _roles(self) -> dict:
        p = self.project
        return wf.classify(p.profile) if p is not None else {}

    def _complete(self, annotation_type: str, properties: dict, annotations) -> dict:
        """Properties with an entity identifier generated (profile policy, no mapping)."""
        p = self._require_project()
        return wf.complete_identity(annotation_type, properties, annotations, self._roles(),
                                    wf.policy_for(p.profile))

    def _relation_span(self, annotation_type: str, properties: dict):
        """Evidence passage for a relation chosen without selecting text: the
        smallest span covering a mention of the subject and the object."""
        p, roles = self.project, self._roles()
        role = roles.get(annotation_type)
        if p is None or role is None or role.kind != wf.RELATION:
            return None
        subject = properties.get(role.identity or "")
        objects = [t.lstrip("#") for t in properties.get(role.pointer or "", "").split()]
        if not subject or len(objects) != 1 or objects[0] not in {a.id for a in p.annotations}:
            return None
        entity = wf.entity_by_identity(subject, wf.entities(p.annotations, p.source, roles))
        if entity is None:
            return None
        mentions = [p.annotation(m) for m in entity.mentions]
        return wf.evidence_span(mentions, p.annotation(objects[0]), p.annotations)

    def target_for(self, annotation_type: str, properties: dict):
        """The selected passage; for a relation without one, a covering evidence span."""
        try:
            return self.source_view.selection_target()
        except SelectionError as exc:
            span = self._relation_span(annotation_type, properties)
            if span is not None:
                return span
            role = self._roles().get(annotation_type)
            if role is not None and role.kind == wf.RELATION:
                if not properties.get(role.identity or "") or not properties.get(
                        role.pointer or ""):
                    raise SelectionError(
                        "to create a relation, choose its subject and its object in the form "
                        "(or select in the text the passage that states it)") from exc
                raise SelectionError(
                    "the subject and the object are not mentioned in one paragraph without "
                    "crossing other annotations: select the passage that states the "
                    "relation") from exc
            raise

    def preview(self, annotation_type: str, properties: dict):
        """Dry-run preview for the annotation panel (selected annotation or new one)."""
        p = self.project
        if p is None:
            return None
        selected = self.annotation_panel.selected_id()
        roles = self._roles()
        if selected is not None:
            a = p.annotation(selected)
            base = [x for x in p.annotations if x.id != selected]
            copy = Project(p.source, p.profile, base, p.mapping)
            props = self._complete(annotation_type, properties, base)
            return wf.preview(copy, annotation_type, props, a.target)
        props = self._complete(annotation_type, properties, p.annotations)
        try:
            target = self.target_for(annotation_type, properties)
        except SelectionError:
            target = None
        return wf.preview(p, annotation_type, props, target)

    def _selection_changed(self) -> None:
        try:
            self.source_view.selection_target()
            usable = True
        except SelectionError:
            usable = False
        self.annotation_panel.set_text_selected(usable)
        self._suggest_from_selection()
        self._update_selection_bar()

    def _suggest_from_selection(self) -> None:
        """Preselect the owner / subject entity containing the selected text."""
        p, panel = self.project, self.annotation_panel
        if p is None or panel.mode != "create":
            return
        role = self._roles().get(panel.current_type() or "")
        if role is None or role.kind not in (wf.PROPERTY, wf.RELATION) \
                or panel.group() == panel.ALL:
            return
        try:
            target = self.source_view.selection_target()
        except SelectionError:
            return
        roles = self._roles()
        owner = wf.suggest_owner(target, p.annotations, roles,
                                 wf.entities(p.annotations, p.source, roles), role.allowed)
        if owner is not None:
            panel.suggest(owner.identity)

    def rename_entity(self, old: str, new: str) -> bool:
        """Rename an entity everywhere (mentions, attributes, relation subjects)."""
        result = self._run("Change identifier",
                           lambda: wf.rename_entity(self._require_project(), old, new))
        if result is FAILED:
            return False
        self._forget_repair()
        self.refresh()
        self.status(f"Identifier changed: {result.summary()}{self._stale_note()}")
        return True

    def _rename_dialog(self, old: str) -> None:
        if not self.interactive or self.project is None:
            return
        new, ok = QInputDialog.getText(self, "Change identifier",
                                       f"New identifier for the entity “{old}”:", text=old)
        if not ok or not new.strip() or new.strip() == old:
            return
        roles = self._roles()
        plan = wf.plan_rename(old, new.strip(), self.project.annotations, roles,
                              self.project.mapping)
        if plan.blockers:
            self.show_error("Change identifier", plan.summary())
            return
        if self.confirm("Change identifier", plan.summary() + " Continue?"):
            self.rename_entity(old, new.strip())

    def annotate_selection(self, annotation_type: str, properties: dict) -> None:
        if not self.annotation_panel.may_leave_selected():
            return  # the user kept unapplied edits of the selected annotation
        role = self._roles().get(annotation_type)
        what = role.kind_name if role is not None else "annotation"
        title = {wf.ENTITY: "Create entity", wf.PROPERTY: "Add property",
                 wf.RELATION: "Create relation", wf.MARKUP: "Add markup"}.get(
            role.kind if role is not None else None, "Annotate")

        def run():
            project = self._require_project()
            target = self.target_for(annotation_type, properties)
            props = self._complete(annotation_type, properties, project.annotations)
            if self.annotation_panel.group() != self.annotation_panel.ALL:
                # restrictions declared by the profile (the advanced view edits TEI only)
                errors = [i.message for i in wf.check_new(
                    annotation_type, props, target, project.annotations, project.source,
                    self._roles()) if i.severity == wf.ERROR]
                if errors:
                    raise RuntimeError(f"the {what} was not created: " + "; ".join(errors)
                                       + ".")
            return project.annotate(target, annotation_type, props)
        created = self._run(title, run)
        if created is not FAILED:
            self._forget_repair()
            self.annotation_panel.form_consumed()
            self.refresh()
            self.annotation_panel.select(created.id)
            label = role.label if role is not None else annotation_type
            ident = ""
            if role is not None and role.kind == wf.ENTITY and role.identity:
                ident = f" with identifier {created.properties.get(role.identity, '')}"
            self.status(f"{what.capitalize()} created: {label}{ident}.{self._stale_note()}")

    def modify_annotation(self, annotation_id: str, properties: dict) -> None:
        p = self.project
        before = (dict(p.annotation(annotation_id).properties)
                  if p is not None and annotation_id in {a.id for a in p.annotations} else None)
        if self._run("Edit annotation", lambda: self._require_project().modify_annotation(
                annotation_id, properties=properties)) is not FAILED:
            self._track_repair_edit(annotation_id, before, dict(properties))
            self.refresh()
            self.status(f"Annotation updated.{self._stale_note()}")

    def _track_repair_edit(self, annotation_id: str, before: dict | None, after: dict) -> None:
        """Remember an edit only if it exactly fills the guided repair field."""
        context, self._repair_context, self._verified = self._repair_context, None, None
        self._pending_repair = None
        if context is None or before is None:
            return
        candidate, result = context
        attr = candidate.attribute
        others = lambda d: {k: v for k, v in d.items() if k != attr}  # noqa: E731
        if (candidate.annotation_id == annotation_id and not before.get(attr)
                and after.get(attr) and others(before) == others(after)):
            self._pending_repair = (candidate, result, after[attr])

    def confirm(self, title: str, question: str) -> bool:
        """Ask before destructive steps; non-interactive windows proceed."""
        if not self.interactive:
            return True
        answer = QMessageBox.question(self, title, question)
        return answer == QMessageBox.StandardButton.Yes

    def _may_discard_changes(self, action: str) -> bool:
        if not self.dirty or self.project is None:
            return True
        return self.confirm("Unsaved changes",
                            f"The project has unsaved changes. {action} anyway?")

    def delete_annotation(self, annotation_id: str) -> None:
        p = self.project
        if p is not None and annotation_id in {a.id for a in p.annotations}:
            text = p.annotation(annotation_id).annotated_text(p.source)
            if not self.confirm("Delete annotation", f"Delete the annotation “{text}”?"):
                return
        if self._run("Delete annotation", lambda: self._require_project().delete_annotation(
                annotation_id)) is not FAILED:
            self._forget_repair()
            self.refresh()
            self.status(f"Annotation deleted.{self._stale_note()}")

    def _stale_note(self) -> str:
        """Which derived results the last change made out of date."""
        p = self.project
        shown = (("TEI", Artifact.TEI), ("TEI validation", Artifact.TEI_VALIDATION),
                 ("RDF", Artifact.RDF), ("SHACL validation", Artifact.SHACL_VALIDATION))
        stale = [name for name, a in shown
                 if p is not None and p.state(a) is ArtifactState.STALE]
        if not stale:
            return ""
        return f" Now stale: {', '.join(stale)} — regenerate and validate again."

    def _annotation_selected(self, annotation_id: str) -> None:
        if self.project is not None and annotation_id:
            annotation = self.project.annotation(annotation_id)
            self.annotation_panel.show_annotation(annotation)
            self.source_view.focus_target(annotation.target)

    # --- pipeline -------------------------------------------------------------------
    def generate_tei(self) -> None:
        if self._run("Generate TEI", lambda: self._require_project().generate_tei(),
                     mutates=False) is not FAILED:
            self._reveal(self.tei_view)
            self.status("TEI generated successfully.")

    def validate_tei(self) -> None:
        report = self._guarded("Validate TEI", "TEI validation", (Artifact.TEI,),
                               lambda p: None, lambda: self.project.validate_tei())
        if report is not FAILED:
            self._reveal_validation(Layer.TEI, report)

    def apply_mapping(self, mapping) -> None:
        if self._run("Mapping", lambda: self._require_project().set_mapping(mapping)) is not FAILED:
            self.coverage = None
            self._forget_repair()
            self.refresh()
            self.status(f"Mapping applied ({len(mapping.rules)} rules).{self._stale_rdf_note()}")

    def generate_rdf(self) -> None:
        def no_mapping(p):
            return None if p.mapping is not None else (
                "RDF generation could not run because no semantic mapping is loaded. "
                "Load or define a mapping first.")
        def run():
            try:
                result = self.project.generate_rdf()
            except MappingExecutionError as exc:
                self.coverage = mapping_coverage(self.project.tei, self.project.mapping,
                                                 None, str(exc))
                raise
            self.coverage = mapping_coverage(self.project.tei, self.project.mapping, result)
            return result
        self.coverage = None
        result = self._guarded("Generate RDF", "RDF generation", (Artifact.TEI,), no_mapping,
                               run)
        if result is not FAILED:
            self._reveal(self.rdf_view)
            self.status(f"RDF generated successfully ({len(result.graph)} triples). "
                        f"Coverage: {self.coverage.summary()}")
        self.refresh()

    def traceability(self):
        """Traceability of the current RDF (core: provenance.trace.traceability), or None."""
        p = self.project
        if p is None or p.state(Artifact.RDF) is not ArtifactState.CURRENT:
            return None
        rdf = self._current(lambda: p.rdf)
        provenance = self._current(lambda: p.provenance)
        if rdf is None or provenance is None:
            return None
        return traceability(rdf, provenance)

    def traceability_state(self) -> tuple[str, str]:
        """(level, text) of the Traceability result row."""
        p = self.project
        state = p.state(Artifact.RDF) if p is not None else None
        if state is ArtifactState.STALE:
            return LEVEL_STALE, "out of date: the RDF must be generated again"
        t = self.traceability()
        if t is None:
            return NOT_RUN, "not calculated: generate RDF first"
        if t.total == 0:
            return LEVEL_INFO, "not applicable: no triples were generated"
        summary = f"{t.traced}/{t.total} triples with recorded provenance ({t.percent:.0f}%)"
        if t.complete:
            return OK, summary
        return LEVEL_WARNING, f"{summary}; {len(t.untraced)} without recorded provenance"

    def traceability_text(self) -> str:
        """Details of the Traceability row: the figures and every untraced triple."""
        p = self.project
        if p is not None and p.state(Artifact.RDF) is ArtifactState.STALE:
            return ("The RDF is out of date, so its traceability is too. Use “Generate and "
                    "validate RDF” to compute it again.")
        t = self.traceability()
        if t is None:
            return "Not calculated: generate RDF first."
        if t.total == 0:
            return "Not applicable: the mapping generated no triples."
        lines = [
            f"{t.traced} of {t.total} distinct triples have at least one recorded derivation "
            f"(mapping rule and TEI node) — {t.percent:.1f}%.",
            f"{t.multiple} triple(s) have more than one derivation.",
            "Recorded provenance is counted, not textual evidence: triples derived from "
            "entities without mention are traceable through their annotation and rule.",
        ]
        if t.untraced:
            rdf = self._current(lambda: p.rdf)
            lines += ["", f"Triples without recorded provenance ({len(t.untraced)}):"]
            lines += ["  " + " ".join(short(x, rdf) for x in triple) for triple in t.untraced]
        else:
            lines += ["", "Every triple has recorded provenance. Select a triple in "
                      "“RDF triples” to see its annotation and evidence."]
        return "\n".join(lines)

    def coverage_text(self) -> str:
        """The mapping coverage of the last RDF generation, as readable lines."""
        p, c = self.project, self.coverage
        if p is None or c is None:
            return "Generate RDF to see what the mapping does with each annotation."
        lines = [c.summary(), ""]
        labels = {"transformed": "Transformed", "selected-without-output":
                  "Selected by a rule, nothing generated", "no-rule": "No mapping rule"}
        for status, title in labels.items():
            items = c.with_status(status)
            if not items:
                continue
            lines.append(f"{title} ({len(items)}):")
            records = {r.id: r for r in p.records}
            for item in items:
                rules = f" — rules: {', '.join(item.rules)}" if item.rules else ""
                if item.annotation_id in records:
                    r = records[item.annotation_id]
                    lines.append(f"  “{r.label}” ({r.type}, without mention): "
                                 f"{item.triples} triple(s){rules}")
                    continue
                if item.annotation_id not in {a.id for a in p.annotations}:
                    continue
                a = p.annotation(item.annotation_id)
                lines.append(f"  “{a.annotated_text(p.source)}” ({a.type}): "
                             f"{item.triples} triple(s){rules}")
            lines.append("")
        for item in c.unresolved:
            lines.append(f"Unresolved reference(s) in {item.annotation_id}: "
                         f"{', '.join(item.unresolved)}")
        lines.append("Annotations without a rule are kept in the project and in the TEI; "
                     "they produce no RDF.")
        return "\n".join(lines)

    def _coverage_dialog(self) -> None:
        if self.interactive:
            QMessageBox.information(self, "Mapping coverage", self.coverage_text())

    def integrity_issues(self) -> list:
        p = self.project
        return [] if p is None else wf.check_integrity(p.annotations, p.source, self._roles(),
                                                        p.records)

    def integrity_text(self) -> str:
        p, issues = self.project, self.integrity_issues()
        if p is None:
            return "Create or open a project."
        if not p.profile.categorised:
            return ("The active profile does not declare entities, properties or relations "
                    "(legacy profile): the annotation model cannot be checked.")
        if not issues:
            return "No problem: identities, owners, subjects, objects and values are consistent."
        errors = sum(1 for i in issues if i.severity == wf.ERROR)
        lines = [f"{errors} error(s), {len(issues) - errors} warning(s).", ""]
        records = {r.id: r for r in p.records}
        for i in issues:
            if i.annotation_id in records:
                r = records[i.annotation_id]
                where = f"“{r.label}” ({r.type}, entity without mention)"
                action = ("Action: select it in the entity list, then correct it or delete "
                          "it (Delete entity…).")
            else:
                a = p.annotation(i.annotation_id)
                where = f"“{a.annotated_text(p.source)}” ({a.type})"
                action = ("Action: open its entity, property or relation from the entity "
                          "list or the Properties/Relations tab, then correct or delete it.")
            lines += [f"[{i.severity}] {where}", f"  Reason: {i.message}", f"  {action}", ""]
        lines.append("Consequences: TEI is still generated and keeps these annotations as "
                     "they are; RDF generated from them may contain inconsistent or missing "
                     "statements. TEI validity and SHACL conformance do not check the "
                     "annotation model: they can conform while these problems remain.")
        return "\n".join(lines)

    def _integrity_dialog(self) -> None:
        issues = self.integrity_issues()
        self.status(f"Annotation model: {len(issues)} problem(s).")
        self._details("Annotation model", self.integrity_text())

    def validate_shacl(self) -> None:
        def no_shapes(p):
            return None if p.shapes is not None else (
                "SHACL validation could not run because no SHACL shapes are loaded. "
                "Load shapes first.")
        report = self._guarded("Validate SHACL", "SHACL validation",
                               (Artifact.RDF, Artifact.PROVENANCE), no_shapes,
                               lambda: self.project.validate_shacl())
        if report is not FAILED:
            self._verify_pending_repair(report)
            self._reveal_validation(Layer.SHACL, report)

    def _verify_pending_repair(self, report) -> None:
        """Re-check the tracked edit against this report (core decides)."""
        self._verified = None
        if self._pending_repair is not None:
            candidate, original, value = self._pending_repair
            try:
                verified = self.project.verify_repair(candidate, original, value)
            except (StaleArtifactError, ValueError):
                verified = None
            if verified is not None:
                self._verified = (report, verified)
        self.refresh()

    def _show_verified(self) -> None:
        """Only for the very report in which the edit was verified."""
        p = self.project
        report = self._current(lambda: p.shacl_report) if p is not None else None
        if self._verified is not None and report is not self._verified[0]:
            self._verified = None
        self.validation_panel.set_verified(self._verified[1] if self._verified else None)

    def _reveal_validation(self, layer: Layer, report) -> None:
        """Show a fresh verdict; for non-conformance, open the first result."""
        name = "TEI" if layer is Layer.TEI else "SHACL"
        verdict = "conforms" if report.conforms else count_text(report)
        self.status(f"{name} validation completed: {verdict}.")
        self.validation_panel.set_focus_layer(layer)
        self._reveal(self.validation_panel)
        if not report.conforms:
            rows = [i for i, r in enumerate(self.validation_panel.results) if r.layer is layer]
            if rows:
                self.validation_panel.select_result(rows[0])

    def _stale_rdf_note(self) -> str:
        p = self.project
        if p is not None and p.state(Artifact.RDF) is ArtifactState.STALE:
            return " RDF and SHACL results are now stale — regenerate RDF."
        return ""

    def load_mapping_file(self, path: str | Path) -> None:
        def run():
            mapping = load_mapping(path)
            self._require_project().set_mapping(mapping)
            self.mapping_editor.set_mapping(mapping)
            return mapping
        mapping = self._run("Load mapping", run)
        if mapping is not FAILED:
            self.coverage = None
            self._forget_repair()
            self.refresh()
            self.workspace_tabs.setCurrentWidget(self.export_page)
            self.export_panel.show_route(RDF_ROUTE)
            self.status(f"Mapping “{mapping.id}” loaded from {Path(path).name} "
                        f"({len(mapping.rules)} rules).{self._stale_rdf_note()}")

    def save_mapping_file(self, path: str | Path) -> None:
        self._run("Save mapping", lambda: save_mapping(self.mapping_editor.to_mapping(), path),
                  mutates=False)

    def load_shapes_file(self, path: str | Path) -> None:
        if self._run("Load shapes",
                     lambda: self._require_project().set_shapes(load_shapes(path))) is not FAILED:
            self._forget_repair()
            self.refresh()
            self.status(f"SHACL shapes loaded from {Path(path).name}. {self._shapes_readiness()}")

    def _shapes_readiness(self) -> str:
        p = self.project
        if p is None or p.shapes is None:
            return "No shapes loaded."
        if p.state(Artifact.RDF) is ArtifactState.CURRENT:
            return "Ready to validate."
        return "Generate RDF, then validate."

    def export_tei_to(self, path: str | Path) -> None:
        self._run("Export TEI", lambda: self._require_project().tei.write(path), mutates=False)

    def export_turtle_to(self, path: str | Path) -> None:
        self._run("Export Turtle", lambda: write_turtle(self._require_project().rdf, path),
                  mutates=False)

    # --- validation -> source ----------------------------------------------------------
    def navigate(self, trace: TraceTarget) -> None:
        """Highlight the source passage a validation trace points to."""
        if self.project is None:
            return
        target = self.project.locate(trace)
        if target is None:
            self.statusBar().showMessage("This result has no locatable source passage.", 8000)
            return
        self.source_view.focus_target(target)
        if trace.kind == "annotation" and trace.id in {a.id for a in self.project.annotations}:
            self.annotation_panel.select(trace.id)  # ready for repair
            self.source_view.focus_target(target)

    def show_repair(self, candidate) -> None:
        """Select the candidate's annotation and mark the responsible field.

        Guidance only: nothing is modified and no value is proposed."""
        p = self.project
        if p is None or candidate.annotation_id not in {a.id for a in p.annotations}:
            return
        annotation = p.annotation(candidate.annotation_id)
        if (self.annotation_panel.selected_id() != annotation.id
                and not self.annotation_panel.select(annotation.id)):
            return  # the user kept unapplied edits of another annotation
        self.source_view.focus_target(candidate.source_target or annotation.target)
        if candidate.kind == REPAIR_MISSING:
            self._repair_context = (candidate, self.validation_panel.current)
            message = (f"Repair candidate: empty, but the active mapping needs it to generate "
                       f"{candidate.predicate_curie}. Enter a value supported by the source.")
        else:
            message = (f"Supplied the reported {candidate.predicate_curie} value through rule "
                       f"“{candidate.mapping_rule_id}”. The value, or the mapping, may need "
                       "to change.")
        self.annotation_panel.highlight_field(candidate.attribute, message)

    def diagnose(self, result):
        """Core diagnosis for the inspector; None for TEI or non-current results."""
        if self.project is None or result.layer is not Layer.SHACL:
            return None
        try:
            return self.project.diagnose(result)
        except (StaleArtifactError, ValueError):
            return None

    def field_label(self, candidate) -> str:
        p = self.project
        try:
            annotation = p.annotation(candidate.annotation_id)
            spec = p.profile.rule_for_type(annotation.type).attribute(candidate.attribute)
            text = annotation.annotated_text(p.source)
        except Exception:  # annotation or rule no longer available
            return f"TEI @{candidate.attribute}"
        name = spec.label if spec is not None and spec.label else "TEI attribute"
        return f"{name} (TEI @{candidate.attribute}) on “{text}”"

    def origin_of(self, trace: TraceTarget):
        """Structured documentary origin from the core (None without a project)."""
        if self.project is None:
            return None
        try:
            return self.project.origin(trace)
        except Exception:  # never let a display helper break the panel
            return None

    # --- semantic workspace -------------------------------------------------------------
    def _connect_workspace(self) -> None:
        ex, c = self.explorer, self.context
        ex.entity_selected.connect(self.select_entity)
        ex.relation_dropped.connect(self.propose_relation)
        ex.without_mention_requested.connect(lambda: self.open_entity_form_without_mention())
        c.nav.currentChanged.connect(lambda _: self._refresh_workspace())
        c.import_button.clicked.connect(self._import_profile_dialog)
        c.continue_button.clicked.connect(lambda: c.show_advanced(True))
        bar = c.selection_bar
        bar.create_button.clicked.connect(lambda: self.open_entity_form())
        bar.link_button.clicked.connect(lambda: self.open_link_form())
        bar.property_button.clicked.connect(lambda: self.open_property_form())
        bar.relation_button.clicked.connect(lambda: self.use_selection_as_evidence())
        card = c.card
        card.rename_requested.connect(self.set_entity_name)
        card.identifier_requested.connect(self._identifier_dialog)
        card.delete_requested.connect(self.delete_entity)
        card.add_property_requested.connect(lambda key: self.open_property_form(key))
        card.add_relation_requested.connect(lambda key: self.open_relation_form(key))
        card.add_mention_requested.connect(self.link_selection_to_entity)
        card.navigate_requested.connect(self.navigate_to_annotation)
        card.open_property.connect(self._open_property_item)
        card.open_value.connect(lambda key, attribute: self.open_property_form(
            key, preferred_type=VALUE + attribute))
        card.open_relation.connect(self._open_relation_item)
        form = c.entity_form
        form.identifier_for = lambda t: (sem.new_identity(self.project, t)
                                         if self.project is not None and t else None)
        form.create_requested.connect(self.create_entity_from_selection)
        form.create_without_mention_requested.connect(self.create_entity_without_mention)
        form.cancelled.connect(self._entity_form_closed)
        form.link_instead.connect(lambda: self.open_link_form())
        link = c.link_form
        link.link_requested.connect(self.link_selection_to_entity)
        link.cancelled.connect(self._entity_form_closed)
        link.create_instead.connect(lambda: self.open_entity_form())
        props = c.properties
        props.types_for = self._property_types_for
        props.values_for = self._values_for
        props.entity_value_requested.connect(self.set_entity_value)
        props.value_requested.connect(self.set_property_value)
        props.edit_requested.connect(self._edit_property)
        props.create_requested.connect(self.add_property)
        props.delete_requested.connect(self.delete_assertion)
        props.create_owner_requested.connect(lambda: self._create_entity_for("property"))
        props.navigate_requested.connect(self.navigate_to_annotation)
        props.new_requested.connect(lambda: self.open_property_form())
        props.selection_wanted.connect(self._property_use_selection)
        rels = c.relations
        rels.types_for = self._relation_types_for
        rels.objects_for = self._objects_for
        rels.auto_evidence = self._auto_evidence
        rels.create_requested.connect(self.create_relation)
        rels.delete_requested.connect(self.delete_assertion)
        rels.create_object_requested.connect(lambda: self._create_entity_for("relation"))
        rels.navigate_requested.connect(self.navigate_to_annotation)
        rels.new_requested.connect(lambda: self.open_relation_form())
        rels.selection_wanted.connect(self._relation_use_selection)

    def _reveal(self, widget) -> None:
        """Show a result of the Export workspace (the mapping editor: Configuration)."""
        if widget is self.mapping_editor:
            self.show_configuration()
            return
        self.workspace_tabs.setCurrentWidget(self.export_page)
        self.export_panel.details_toggle.setChecked(True)
        self.tabs.setCurrentWidget(widget)

    def show_configuration(self) -> None:
        self.workspace_tabs.setCurrentWidget(self.config_page)
        self.config_tabs.setCurrentWidget(self.mapping_editor)

    def _toggle_technical(self, shown: bool) -> None:
        self.technical.setVisible(shown)
        self.technical_toggle.setText("Technical status ▾" if shown else "Technical status ▸")

    # --- Export: one route per format ----------------------------------------------------
    def _connect_export(self) -> None:
        x = self.export_panel
        x.tei_button.clicked.connect(lambda: self.check_tei_export())
        x.save_tei_button.clicked.connect(lambda: self._export_tei_dialog())
        x.choose_mapping_button.clicked.connect(lambda: self._load_mapping_dialog())
        x.configure_mapping_button.clicked.connect(lambda: self.show_configuration())
        x.choose_shapes_button.clicked.connect(lambda: self._load_shapes_dialog())
        x.rdf_button.clicked.connect(lambda: self.export_rdf())
        x.save_rdf_button.clicked.connect(lambda: self._export_turtle_dialog())
        x.integrity_button.clicked.connect(lambda: self._integrity_dialog())
        x.format_bar.currentChanged.connect(lambda _: self.refresh())
        t, r = x.tei_rows, x.rdf_rows
        t["generation"].details.clicked.connect(lambda: self._reveal(self.tei_view))
        t["validity"].details.clicked.connect(lambda: self._reveal_layer(Layer.TEI))
        t["conservation"].details.clicked.connect(
            lambda: self._details("TEI conservation", self.conservation_text()))
        t["representable"].details.clicked.connect(
            lambda: self._details("TEI export", self.representation_text()))
        t["warnings"].details.clicked.connect(
            lambda: self._details("TEI export", self.representation_text()))
        r["generation"].details.clicked.connect(lambda: self._reveal(self.triple_view))
        r["coverage"].details.clicked.connect(
            lambda: self._details("Mapping coverage", self.coverage_text()))
        r["shacl"].details.clicked.connect(lambda: self._reveal_layer(Layer.SHACL))
        r["trace"].details.clicked.connect(
            lambda: self._details("Traceability", self.traceability_text()))

    def _details(self, title: str, text: str) -> None:
        self.last_details = text
        if self.interactive:
            QMessageBox.information(self, title, text)

    def _reveal_layer(self, layer) -> None:
        self.validation_panel.set_focus_layer(layer)
        self._reveal(self.validation_panel)

    def conservation_text(self) -> str:
        p, check = self.project, self.tei_check
        tei = self._current(lambda: p.tei) if p is not None else None
        if check is None or tei is None or check[0] is not tei:
            return "Not checked for the current TEI: use “Generate and validate TEI”."
        _, conservation, error = check
        if error:
            return f"Conservation could not be checked: {error}"
        if conservation.conserved:
            counts = ", ".join(f"{n} {k}" for k, n in conservation.counts.items() if n)
            return f"Every association of the project is in the TEI ({counts})."
        return ("Missing from the TEI:\n" + "\n".join(conservation.missing)
                + ("\nUnexpected in the TEI:\n" + "\n".join(conservation.unexpected)
                   if conservation.unexpected else ""))

    def representation_text(self) -> str:
        return "\n".join(sem.tei_export_report(self._require_project()).lines())

    def export_rdf(self) -> None:
        """Generate and validate RDF in one action: (re)generate the TEI if it is not
        current, run the mapping, report coverage, validate with SHACL if shapes are
        configured. Each result is reported on its own. Integrity errors are not
        hidden: the researcher is warned and asked before generating."""
        p = self.project
        if p is None:
            return
        self.workspace_tabs.setCurrentWidget(self.export_page)
        self.export_panel.show_route(RDF_ROUTE)
        if p.mapping is None:
            self.show_error("Generate RDF", "No RDF mapping is selected: choose a mapping "
                            "first (Choose mapping…).")
            return
        errors = [i for i in self.integrity_issues() if i.severity == wf.ERROR]
        if errors and not self.confirm(
                "Annotation model", f"The annotation model has {len(errors)} error(s) "
                "(Integrity details…). The RDF may contain inconsistent or missing "
                "statements. Generate it anyway?"):
            return
        if p.state(Artifact.TEI) is not ArtifactState.CURRENT:
            self.check_tei_export()
            if p.state(Artifact.TEI) is not ArtifactState.CURRENT:
                return
        self.generate_rdf()
        if p.state(Artifact.RDF) is not ArtifactState.CURRENT:
            return
        if p.shapes is not None:
            self.validate_shacl()
        self.workspace_tabs.setCurrentWidget(self.export_page)
        self.export_panel.show_route(RDF_ROUTE)
        self._reveal(self.triple_view)
        shacl = ("SHACL validation not run: no shapes configured." if p.shapes is None else
                 "SHACL: " + ("conforms." if p.shacl_report.conforms else
                              f"{count_text(p.shacl_report)}."))
        self.status(f"RDF generated ({len(p.rdf)} triples). {self.coverage.summary()} "
                    f"{shacl}" + (f" Annotation model: {len(errors)} error(s)." if errors
                                  else ""))

    def _refresh_export(self) -> None:
        x, p = self.export_panel, self.project
        cur = (lambda a: p is not None and p.state(a) is ArtifactState.CURRENT)
        for button in (x.tei_button, x.rdf_button, x.choose_mapping_button,
                       x.choose_shapes_button, x.integrity_button):
            button.setEnabled(p is not None)
        x.save_tei_button.setEnabled(cur(Artifact.TEI))
        x.save_rdf_button.setEnabled(cur(Artifact.RDF))
        if p is None:
            x.header.setText("No project.")
            return
        issues = self.integrity_issues()
        errors = sum(1 for i in issues if i.severity == wf.ERROR)
        integrity = ("consistent" if not issues else
                     f"<span style='color:#c92a2a'>{errors} error(s)</span>, "
                     f"{len(issues) - errors} warning(s)") if p.profile.categorised else \
            "not checked (legacy profile)"
        name = self.project_dir.name if self.project_dir else Path(p.source.original_file).name
        x.header.setText(
            f"<b>{name}</b> · Annotations: {len(p.annotations) + len(p.records)} · "
            f"Integrity: {integrity} · Profile: {p.profile.display_name} v{p.profile.version}"
            + (f" · Mapping: {p.mapping.id} v{p.mapping.version}" if p.mapping else ""))
        x.integrity_button.setVisible(bool(issues))
        # TEI route
        report = sem.tei_export_report(p)
        x.tei_prep.setText(
            f"Schema of the profile: <b>{Path(p.profile.schema_path).name}</b>. "
            + " ".join(report.lines()))
        rows = x.tei_rows

        def state_row(row, artifact, ok_text, missing_text):
            state = p.state(artifact)
            if state is ArtifactState.CURRENT:
                row.set(OK, ok_text)
            elif state is ArtifactState.STALE:
                row.set(LEVEL_STALE, "out of date: the project changed since it was made")
            elif state is ArtifactState.ERROR:
                row.set(LEVEL_ERROR, "failed (see the message)")
            else:
                row.set(NOT_RUN, missing_text)

        state_row(rows["generation"], Artifact.TEI, "generated, up to date", "not generated")
        tei_report = self._current(lambda: p.tei_report)
        if tei_report is not None:
            rows["validity"].set(OK if tei_report.conforms else LEVEL_ERROR,
                                 "valid against the profile's schema" if tei_report.conforms
                                 else f"NOT valid: {count_text(tei_report)}")
        else:
            state_row(rows["validity"], Artifact.TEI_VALIDATION, "", "not validated")
        tei = self._current(lambda: p.tei)
        check = self.tei_check
        if check is not None and tei is not None and check[0] is tei and check[1] is not None:
            conserved = check[1].conserved
            rows["conservation"].set(OK if conserved else LEVEL_ERROR,
                                     "every annotation is in the TEI" if conserved else
                                     f"{len(check[1].missing)} association(s) missing")
        elif check is not None and tei is not None and check[0] is tei:
            rows["conservation"].set(LEVEL_ERROR, "could not be checked")
        else:
            rows["conservation"].set(LEVEL_STALE if check is not None else NOT_RUN,
                                     "out of date" if check is not None else "not checked")
        rows["representable"].set(
            OK if report.representable else LEVEL_WARNING,
            "none" if report.representable else
            "the profile's schema cannot represent everything (the TEI keeps it but will "
            "not be valid)")
        notes = []
        if report.overlapping:
            notes.append(f"{len(report.overlapping)} annotation(s) written after the text "
                         "(overlapping passages)")
        if report.register:
            notes.append(f"{len(report.register)} entity(ies) without mention")
        if errors:
            notes.append(f"annotation model: {errors} error(s)")
        rows["warnings"].set(LEVEL_WARNING if errors else LEVEL_INFO,
                             "; ".join(notes) if notes else "none")
        # RDF route
        x.mapping_label.setText(
            f"Mapping: <b>{p.mapping.id}</b> v{p.mapping.version} ({len(p.mapping.rules)} "
            "rules)" if p.mapping else "Mapping: <b>none selected</b> — choose a mapping to "
            "generate RDF")
        x.configure_mapping_button.setEnabled(p.mapping is not None)
        x.shapes_label.setText(f"SHACL shapes: <b>{p.shapes.origin}</b>" if p.shapes else
                               "SHACL shapes: none (RDF is generated without SHACL "
                               "validation)")
        x.rdf_warning.setText(
            f"The annotation model has {errors} error(s): RDF generated now may be "
            "inconsistent (Integrity details…)." if errors else "")
        x.rdf_warning.setVisible(bool(errors))
        x.rdf_button.setEnabled(p.mapping is not None)
        r = x.rdf_rows
        rdf = self._current(lambda: p.rdf)
        state_row(r["generation"], Artifact.RDF,
                  f"{len(rdf)} triple(s), up to date" if rdf is not None else "", "not generated")
        c = self.coverage
        if c is not None and rdf is not None:
            without = len(c.with_status("no-rule"))
            r["coverage"].set(LEVEL_WARNING if without or c.unresolved else OK,
                              f"{len(c.with_status('transformed'))} transformed, {without} "
                              f"without mapping rule, {len(c.unresolved)} with unresolved "
                              "references")
        else:
            r["coverage"].set(LEVEL_STALE if p.state(Artifact.RDF) is ArtifactState.STALE
                              else NOT_RUN, "out of date" if p.state(Artifact.RDF)
                              is ArtifactState.STALE else "not computed")
        shacl = self._current(lambda: p.shacl_report)
        if p.shapes is None:
            r["shacl"].set(NOT_RUN, "SHACL validation not run: no shapes configured.")
        elif shacl is not None:
            r["shacl"].set(OK if shacl.conforms else LEVEL_ERROR,
                           "conforms" if shacl.conforms else f"does not conform: "
                           f"{count_text(shacl)}")
        else:
            state_row(r["shacl"], Artifact.SHACL_VALIDATION, "", "not run")
        level, text = self.traceability_state()
        r["trace"].set(level, text)

    def show_operation(self, index: int) -> None:
        """Entities | Properties | Relations (also Alt+1/2/3)."""
        self.workspace_tabs.setCurrentWidget(self.annotate_page)
        self.context.show_operation(index)
        self._refresh_workspace()

    def _toggle_explorer(self) -> None:
        sizes = self.work_split.sizes()
        shown = self.explorer_action.isChecked()
        if shown and sizes[0] == 0:
            self.work_split.setSizes([240, max(sizes[1] - 240, 300), sizes[2]])
        elif not shown:
            self.work_split.setSizes([0, sizes[1] + sizes[0], sizes[2]])

    def _model(self):
        return sem.model(self.project) if self.project is not None else None

    def _semantic(self) -> bool:
        return self.project is not None and self.project.profile.categorised

    def _selection(self):
        """(target, passage) of the text selection, or (None, "")."""
        try:
            target = self.source_view.selection_target()
        except SelectionError:
            return None, ""
        return target, self.project.source.block(target.block_id).text[target.start:target.end]

    def _descriptions(self) -> dict:
        """Readable tooltip of every highlighted passage (no TEI names)."""
        p = self.project
        roles = self._roles()
        entity_list = wf.entities(p.annotations, p.source, roles, p.records)
        return {a.id: wf.reads_as(a, p.annotations, p.source, roles, entity_list)
                for a in p.annotations}

    def _update_selection_bar(self) -> None:
        bar = self.context.selection_bar
        target, passage = (self._selection() if self.project is not None else (None, ""))
        shown = target is not None and self._semantic()
        bar.setVisible(shown)
        if not shown:
            return
        m = self._model()
        short = passage if len(passage) <= 40 else passage[:37] + "…"
        bar.label.setText(f"Selected: <b>“{short}”</b>")
        bar.create_button.setEnabled(bool(wf.types_of_kind(m.roles, wf.ENTITY)))
        bar.link_button.setEnabled(any(e.identity for e in m.entities))
        bar.property_button.setEnabled(bool(wf.types_of_kind(m.roles, wf.PROPERTY)))
        bar.relation_button.setEnabled(bool(wf.types_of_kind(m.roles, wf.RELATION)))

    def _refresh_workspace(self) -> None:
        p, c = self.project, self.context
        semantic = self._semantic()
        c.nav.setEnabled(semantic)
        if p is None:
            self.explorer.set_entities([], {}, False)
            c.notice.setVisible(False)
            c.notice_buttons.setVisible(False)
            c.empty.setText("Create a project (File → New project…) or open one.")
            c.entity_stack.setCurrentWidget(c.empty)
            c.selection_bar.setVisible(False)
            return
        if not semantic:
            c.notice.setText(
                f"<b>“{p.profile.display_name}” is a legacy profile.</b> It does not declare "
                "entities, properties or relations, so the semantic workspace is not "
                "available. Import or choose a categorised profile, or continue with the "
                "advanced editor (TEI annotations). Existing annotations are never "
                "reinterpreted.")
            c.notice.setVisible(True)
            c.notice_buttons.setVisible(True)
            self.explorer.set_entities([], {}, False)
            c.empty.setText("Entities, properties and relations need a categorised profile.")
            c.entity_stack.setCurrentWidget(c.empty)
            c.selection_bar.setVisible(False)
            return
        c.notice.setVisible(False)
        c.notice_buttons.setVisible(False)
        m = self._model()
        unanchored = any(r.without_mention for r in m.roles.values())
        self.explorer.set_entities(m.entities, m.roles, unanchored)
        keys = {e.key for e in m.entities}
        if self._entity_key not in keys:
            self._entity_key = None
        self.explorer.select(self._entity_key, emit=False)
        entity = m.entity(self._entity_key) if self._entity_key else None
        stack = c.entity_stack
        if stack.currentWidget() not in (c.entity_form, c.link_form):
            if entity is not None:
                view = wf.overview(entity, p.annotations, p.source, m.roles, list(m.entities))
                c.card.show_entity(entity, view, m.roles[entity.annotation_type],
                                   self._selection()[0] is not None,
                                   sem.entity_values(p, entity.key),
                                   len(sem.property_types(m, entity)))
                stack.setCurrentWidget(c.card)
            else:
                c.empty.setText(self._empty_entities_text(m))
                stack.setCurrentWidget(c.empty)
        labels = sem.disambiguated(m.entities)
        props = sem.assertions(p, wf.PROPERTY)
        rels = sem.assertions(p, wf.RELATION)
        if entity is not None:
            props = [a for a in props if a.subject_key == entity.key]
            view = wf.overview(entity, p.annotations, p.source, m.roles, list(m.entities))
            related = {i.annotation_id for i in view.outgoing + view.incoming}
            rels = [a for a in rels if a.subject_key == entity.key or a.annotation_id in related]
        c.properties.roles = m.roles
        c.properties.set_assertions(props, entity.label if entity else None)
        c.relations.labels = labels
        c.relations.set_assertions(rels, entity.label if entity else None)
        self._update_selection_bar()

    @staticmethod
    def _empty_entities_text(m) -> str:
        if not m.entities:
            return ("<b>No entities yet.</b><br>Select a passage that mentions a person, a "
                    "place or another entity, then choose <b>Create entity</b> (Ctrl+E, or "
                    "right-click the selection).<br>An entity the text only implies: <b>New "
                    "entity without mention</b> (Ctrl+Shift+E), if the profile allows it.")
        return ("Select an entity in the list to see its card, or select a passage and choose "
                "<b>Create entity</b> or <b>Link to entity</b>.")

    # entity forms
    def open_entity_form(self) -> None:
        """Create an entity from the selected passage."""
        if not self._semantic():
            return
        target, passage = self._selection()
        if target is None:
            self.status("Select the passage that mentions the entity first (or use New entity "
                        "without mention).")
            return
        m = self._model()
        self._form_target = target
        note = self._return_note()
        self.context.show_operation(ENTITIES)
        self.workspace_tabs.setCurrentWidget(self.annotate_page)
        self.context.entity_form.open(wf.types_of_kind(m.roles, wf.ENTITY), passage,
                                      return_note=note)
        self.context.entity_stack.setCurrentWidget(self.context.entity_form)

    def open_entity_form_without_mention(self) -> None:
        if not self._semantic():
            return
        m = self._model()
        roles = [r for r in wf.types_of_kind(m.roles, wf.ENTITY) if r.without_mention]
        self._form_target = None
        note = self._return_note()
        self.context.show_operation(ENTITIES)
        self.workspace_tabs.setCurrentWidget(self.annotate_page)
        self.context.entity_form.open(roles, None, return_note=note)
        self.context.entity_stack.setCurrentWidget(self.context.entity_form)
        if not roles:
            self.status("The active profile allows no entity type without a mention in the "
                        "text.")

    def _return_note(self) -> str:
        if self._return_to == "relation":
            return "<i>After creating it you return to the relation you were editing.</i>"
        if self._return_to == "property":
            return "<i>After creating it you return to the property you were adding.</i>"
        return ""

    def open_link_form(self) -> None:
        if not self._semantic():
            return
        target, passage = self._selection()
        if target is None:
            self.status("Select the passage that mentions the entity first.")
            return
        m = self._model()
        self._form_target = target
        self.context.show_operation(ENTITIES)
        self.context.link_form.open(passage, m.entities, m.roles, sem.disambiguated(m.entities))
        self.context.entity_stack.setCurrentWidget(self.context.link_form)

    def _entity_form_closed(self) -> None:
        self._form_target = None
        back, self._return_to = self._return_to, None
        self.context.entity_stack.setCurrentWidget(self.context.empty)
        if back == "relation" and self._draft is not None:
            self._restore_relation_draft(None)
            return
        if back == "property" and self._draft is not None:
            self._restore_property_draft(None)
            return
        self._refresh_workspace()

    def _create_entity_for(self, form: str) -> None:
        """Create a missing owner/object without losing the property or relation."""
        editor = self.context.relations if form == "relation" else self.context.properties
        if form == "relation":
            self._draft = editor.draft()
        else:
            self._draft = {"owner": editor.owner.key(), "type": editor.current_type(),
                           "target": editor.target, "passage": editor.passage}
        self._return_to = form
        if self._selection()[0] is not None and (
                form == "property" or self._selection()[0] != (self._draft or {}).get("target")):
            self.open_entity_form()
        else:
            self.open_entity_form_without_mention()
            if self.context.entity_form.type_combo.count() == 0:
                self.context.entity_form.hint.setText(
                    "Select in the text the passage that mentions the entity, then press "
                    "“Create entity” in the selection bar (the form you were editing is kept).")

    def create_entity_from_selection(self, annotation_type: str, name: str | None = None) -> None:
        def run():
            target = getattr(self, "_form_target", None) or self.source_view.selection_target()
            return sem.create_entity(self._require_project(), target, annotation_type, name)
        entity = self._run("Create entity", run)
        if entity is not FAILED:
            self._entity_created(entity)

    def create_entity_without_mention(self, annotation_type: str, name: str) -> None:
        entity = self._run("New entity without mention", lambda: sem.create_entity_without_mention(
            self._require_project(), annotation_type, name))
        if entity is not FAILED:
            self._entity_created(entity)

    def _consume_selection(self) -> None:
        """A passage used to create something is not offered again for the next step."""
        cursor = self.source_view.textCursor()
        cursor.clearSelection()
        self.source_view.setTextCursor(cursor)

    def _entity_created(self, entity) -> None:
        self._forget_repair()
        self._form_target = None
        self._consume_selection()
        self.context.entity_stack.setCurrentWidget(self.context.empty)
        ident = f" (identifier {entity.identity})" if entity.identity else ""
        how = "" if entity.has_mention else ", without mention"
        message = f"Entity created: {entity.type_label} “{entity.label}”{ident}{how}."
        back, self._return_to = self._return_to, None
        if back == "relation" and self._draft is not None:
            self._restore_relation_draft(entity.key)
        elif back == "property" and self._draft is not None:
            self._restore_property_draft(entity.key)
        else:
            self.select_entity(entity.key)
            self.show_operation(ENTITIES)
        self.status(message + self._stale_note())

    def link_selection_to_entity(self, entity_key: str) -> None:
        def run():
            target = getattr(self, "_form_target", None) or self.source_view.selection_target()
            return sem.add_mention(self._require_project(), entity_key, target)
        mention = self._run("Add mention", run)
        if mention is not FAILED:
            self._forget_repair()
            self._form_target = None
            self._consume_selection()
            self.context.entity_stack.setCurrentWidget(self.context.empty)
            self.select_entity(entity_key)
            self.show_operation(ENTITIES)
            entity = self._model().entity(entity_key)
            self.status(f"Mention “{mention.annotated_text(self.project.source)}” linked to "
                        f"{entity.label} ({len(entity.mentions)} mentions).{self._stale_note()}")

    def set_entity_name(self, entity_key: str, name: str) -> None:
        entity = self._run("Rename entity",
                           lambda: sem.set_visible_name(self._require_project(), entity_key, name))
        if entity is not FAILED:
            self.select_entity(entity.key)
            self.status(f"The entity is now shown as “{entity.label}”.{self._stale_note()}")

    def _identifier_dialog(self, entity_key: str) -> None:
        entity = self._model().entity(entity_key)
        if entity.identity:
            self._rename_dialog(entity.identity)

    def delete_entity(self, entity_key: str) -> bool:
        p = self._require_project()
        plan = sem.plan_delete(p, entity_key)
        together = bool(plan.dependents)
        question = plan.summary() + (" Delete the entity and everything that depends on it?"
                                     if together else " Delete it?")
        if not self.confirm("Delete entity", question):
            return False
        if self._run("Delete entity", lambda: sem.delete_entity(p, entity_key,
                                                                with_dependents=together)) is FAILED:
            return False
        self._forget_repair()
        self._entity_key = None
        self.refresh()
        self.status(f"Entity “{plan.entity.label}” deleted"
                    + (f" with {len(plan.dependents)} dependent annotation(s)" if together else "")
                    + f".{self._stale_note()}")
        return True

    def select_entity(self, entity_key: str | None) -> None:
        """Select an entity: its card, its mentions marked in the text."""
        if self.project is None:
            return
        m = self._model()
        entity = next((e for e in m.entities if e.key == entity_key), None)
        self._entity_key = entity.key if entity else None
        if self.context.entity_stack.currentWidget() in (self.context.entity_form,
                                                         self.context.link_form)                 and self._return_to is None:
            self.context.entity_stack.setCurrentWidget(self.context.empty)
        self.source_view.mark_targets([self.project.annotation(i).target
                                       for i in entity.mentions] if entity else [])
        self._refresh_workspace()

    def navigate_to_annotation(self, annotation_id: str) -> None:
        p = self.project
        if p is not None and annotation_id in {a.id for a in p.annotations}:
            self.workspace_tabs.setCurrentWidget(self.annotate_page)
            self.source_view.focus_target(p.annotation(annotation_id).target)

    def _open_property_item(self, annotation_id: str | None) -> None:
        if annotation_id:
            self.show_operation(PROPERTIES)
            self.context.properties.editing = annotation_id
            self.context.properties.select(annotation_id)
            self.navigate_to_annotation(annotation_id)

    def _open_relation_item(self, annotation_id: str | None) -> None:
        if annotation_id:
            self.show_operation(RELATIONS)
            self.context.relations.editing = annotation_id
            self.context.relations.select(annotation_id)
            self.navigate_to_annotation(annotation_id)

    # properties
    def _property_types_for(self, owner_key: str | None) -> list:
        m = self._model()
        if m is None:
            return []
        owner = next((e for e in m.entities if e.key == owner_key), None)
        return sem.property_types(m, owner)

    def _values_for(self, entity_key: str | None) -> list:
        p = self.project
        if p is None or not entity_key or not any(e.key == entity_key
                                                  for e in self._model().entities):
            return []
        return sem.entity_values(p, entity_key)

    def set_entity_value(self, entity_key: str, attribute: str, value: str) -> None:
        """Enter, change or clear (empty) a value of the entity, as typed by the researcher."""
        if self._run("Set value", lambda: sem.set_entity_value(
                self._require_project(), entity_key, attribute, value or None)) is FAILED:
            return
        self._forget_repair()
        self.context.properties.close_form()
        self.select_entity(entity_key)
        self.show_operation(ENTITIES)
        item = next(v for v in sem.entity_values(self.project, entity_key)
                    if v.attribute == attribute)
        self.status((f"{item.label}: {item.value}." if item.value else
                     f"{item.label}: removed (not defined).") + self._stale_note())

    def set_property_value(self, annotation_id: str, value: str) -> None:
        """Change the normalised value (or the regularised form) of an existing property."""
        def run():
            p = self._require_project()
            role = self._roles().get(p.annotation(annotation_id).type)
            if role is not None and role.value_source != "attribute" and role.regularised:
                return sem.set_regularised_form(p, annotation_id, value)
            return sem.set_normalised_value(p, annotation_id, value)
        if self._run("Edit property", run) is FAILED:
            return
        self._forget_repair()
        self.context.properties.close_form()
        self.refresh()
        self.status(f"Property updated.{self._stale_note()}")

    def _edit_property(self, annotation_id: str) -> None:
        """Open the edit form for a property whose value is kept apart from its passage."""
        p, m = self.project, self._model()
        if p is None or annotation_id not in {a.id for a in p.annotations}:
            return
        a = p.annotation(annotation_id)
        role = m.roles.get(a.type)
        if role is None or role.kind != wf.PROPERTY or not (
                role.value_source == "attribute" or role.regularised):
            return
        owner = m.entity_with_identity(a.properties.get(role.identity or ""))
        if owner is None:
            return
        value = (a.properties.get(role.value_attribute, "") if role.value_source == "attribute"
                 else a.regularised or "")
        self.context.properties.roles = m.roles
        self.context.properties.open_edit(m.entities, sem.disambiguated(m.entities), owner.key,
                                          a.type, a.annotated_text(p.source), value, a.id)

    def repair_labels(self) -> int:
        """Visible names saved by an earlier version as register entries: preview, confirm, keep a
        backup copy of the saved project, apply. Never automatic."""
        p = self._require_project()
        plan = sem.plan_label_repair(p)
        if not plan:
            self.status("No visible name needs repairing.")
            return 0
        decided = [i for i in plan if i.entity_key is not None]
        text = "\n".join(f"• {i.description}" for i in plan)
        if not decided:
            self.show_error("Repair visible names", "Nothing can be repaired automatically:\n"
                            + text)
            return 0
        if not self.confirm("Repair visible names",
                            f"{text}\n\nApply the {len(decided)} decided change(s)?"
                            + (" A backup copy of the saved project is made first."
                               if self.project_dir else "")):
            return 0
        if self.project_dir is not None and self.project_dir.is_dir():
            import datetime
            import shutil
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            backup = self.project_dir.with_name(f"{self.project_dir.name}.backup-{stamp}")
            shutil.copytree(self.project_dir, backup)
            self.last_backup = backup
        done = self._run("Repair visible names", lambda: sem.apply_label_repair(p, plan))
        if done is FAILED:
            return 0
        self.refresh()
        self.status(f"{done} visible name(s) repaired; nothing else changed. Save the project "
                    "to keep it.")
        return done

    def open_property_form(self, owner_key: str | None = None,
                           preferred_type: str | None = None) -> None:
        """Entity → Add property. The owner is the selected entity, or the entity whose
        mention contains the selected passage; the passage is the value and evidence."""
        if not self._semantic():
            return
        p, m = self.project, self._model()
        target, passage = self._selection()
        candidates = [e.key for e in sem.owner_candidates(p, target)] if target else []
        if owner_key is None:
            owner_key = (candidates[0] if len(candidates) == 1 else
                         None if len(candidates) > 1 else self._entity_key)
        self.show_operation(PROPERTIES)
        self.context.properties.roles = m.roles
        self.context.properties.open_form(m.entities, sem.disambiguated(m.entities), owner_key,
                                          target, passage, candidates, preferred_type)

    def _property_use_selection(self) -> None:
        target, passage = self._selection()
        if target is None:
            self.status("Select in the text the passage that states the value.")
            return
        editor = self.context.properties
        editor.set_passage(target, passage)
        if editor.owner.key() is None:
            candidates = [e.key for e in sem.owner_candidates(self.project, target)]
            if len(candidates) == 1:
                editor.owner.choose(candidates[0])

    def _restore_property_draft(self, owner_key: str | None) -> None:
        draft, self._draft = self._draft, None
        m = self._model()
        self.show_operation(PROPERTIES)
        editor = self.context.properties
        editor.roles = m.roles
        editor.open_form(m.entities, sem.disambiguated(m.entities),
                         owner_key or draft.get("owner"), draft.get("target"),
                         draft.get("passage", ""), preferred_type=draft.get("type"))

    def add_property(self, owner_key: str, annotation_type: str, normalised: str = "") -> None:
        editor = self.context.properties

        def run():
            target = editor.target
            if target is None:
                raise RuntimeError("select the passage that states the value")
            role = self._roles()[annotation_type]
            if role.value_source != "attribute" and role.regularised:
                return sem.add_property(self._require_project(), owner_key, annotation_type,
                                        target, regularised=normalised or None)
            return sem.add_property(self._require_project(), owner_key, annotation_type, target,
                                    normalised or None)
        created = self._run("Add property", run)
        if created is not FAILED:
            self._forget_repair()
            self._consume_selection()
            editor.close_form()
            self._entity_key = owner_key
            self.select_entity(owner_key)
            self.show_operation(ENTITIES)
            role = self._roles()[annotation_type]
            self.status(f"Property added: {role.label} “"
                        f"{created.annotated_text(self.project.source)}” of "
                        f"{self._model().entity(owner_key).label}.{self._stale_note()}")

    def delete_assertion(self, annotation_id: str) -> None:
        p = self.project
        if p is None or annotation_id not in {a.id for a in p.annotations}:
            return
        roles = self._roles()
        line = wf.reads_as(p.annotation(annotation_id), p.annotations, p.source, roles,
                           wf.entities(p.annotations, p.source, roles, p.records))
        if not self.confirm("Delete", f"Delete “{line}”?"):
            return
        if self._run("Delete", lambda: p.delete_annotation(annotation_id)) is not FAILED:
            self._forget_repair()
            self.context.properties.editing = self.context.relations.editing = None
            self.refresh()
            self.status(f"Deleted: {line}.{self._stale_note()}")

    # relations
    def _relation_types_for(self, subject_key, object_key) -> list:
        m = self._model()
        if m is None:
            return []
        find = lambda k: next((e for e in m.entities if e.key == k), None)  # noqa: E731
        return sem.relation_types(m, find(subject_key), find(object_key))

    def _objects_for(self, annotation_type: str, subject_key: str | None) -> list:
        m = self._model()
        subject = next((e for e in m.entities if e.key == subject_key), None)
        return sem.object_candidates(m, m.roles[annotation_type], subject)

    def _auto_evidence(self, subject_key, object_key):
        if self.project is None or not subject_key or not object_key:
            return None
        target = sem.relation_evidence(self.project, subject_key, object_key)
        if target is None:
            return None
        return target, self.project.source.block(target.block_id).text[target.start:target.end]

    def open_relation_form(self, subject_key: str | None = None, object_key: str | None = None,
                           use_selection: bool = False) -> None:
        """Subject → relation → object; the subject is the selected entity. The evidence
        is the passage mentioning both participants, or the selected passage when asked
        (“Use selection as relation evidence”)."""
        if not self._semantic():
            return
        m = self._model()
        target, passage = self._selection() if use_selection else (None, "")
        subject_key = subject_key if subject_key is not None else self._entity_key
        self.show_operation(RELATIONS)
        self.context.relations.open_form(m.entities, sem.disambiguated(m.entities), subject_key,
                                         object_key, target, passage)

    def propose_relation(self, subject_key: str, object_key: str) -> None:
        """Drag A onto B: the relation editor opens with A as subject and B as object
        (the relation type is still to be chosen; nothing is created)."""
        self.open_relation_form(subject_key, object_key)
        m = self._model()
        self.status(f"Proposed relation: {m.entity(subject_key).label} → … → "
                    f"{m.entity(object_key).label}. Choose the relation and its evidence.")

    def use_selection_as_evidence(self) -> None:
        target, passage = self._selection()
        if target is None:
            self.status("Select in the text the passage that states the relation.")
            return
        if self.context.relations.form.isHidden() or self.context.operation() != RELATIONS:
            self.open_relation_form(use_selection=True)
        else:
            self.context.relations.set_passage(target, passage)

    def _relation_use_selection(self) -> None:
        target, passage = self._selection()
        if target is None:
            self.status("Select in the text the passage that states the relation.")
            return
        self.context.relations.set_passage(target, passage)

    def _restore_relation_draft(self, object_key: str | None) -> None:
        draft, self._draft = self._draft, None
        m = self._model()
        self.show_operation(RELATIONS)
        editor = self.context.relations
        editor.open_form(m.entities, sem.disambiguated(m.entities), draft.get("subject"),
                         object_key or draft.get("object"), draft.get("target"),
                         draft.get("passage", ""), annotation_type=draft.get("type"))

    def create_relation(self, subject_key: str, annotation_type: str, object_key: str) -> None:
        editor = self.context.relations
        created = self._run("Create relation", lambda: sem.create_relation(
            self._require_project(), subject_key, annotation_type, object_key, editor.target))
        if created is not FAILED:
            self._forget_repair()
            self._consume_selection()
            editor.close_form()
            self.select_entity(subject_key)
            self.show_operation(ENTITIES)
            m = self._model()
            self.status(f"Relation created: {m.entity(subject_key).label} → "
                        f"{m.roles[annotation_type].label} → {m.entity(object_key).label} "
                        f"(evidence “{created.annotated_text(self.project.source)}”)."
                        f"{self._stale_note()}")

    # TEI export
    def check_tei_export(self) -> None:
        """Generate the TEI, validate it against the profile's schema and check that it
        conserves every association; the three results are reported separately."""
        p = self.project
        if self._run("Generate TEI", lambda: self._require_project().generate_tei(),
                     mutates=False) is FAILED:
            return
        self.validate_tei()
        try:
            conservation = wf.tei_conservation(p, p.tei)
        except Exception as exc:  # noqa: BLE001 - reported, never hidden
            self.tei_check = (p.tei, None, str(exc))
        else:
            self.tei_check = (p.tei, conservation, None)
        self.refresh()
        self._reveal(self.tei_view)
        report = p.tei_report
        conserved = self.tei_check[1] is not None and self.tei_check[1].conserved
        self.status("TEI generated: " + ("valid" if report.conforms else "NOT valid")
                    + " against the profile's schema; "
                    + ("all annotations conserved." if conserved else
                       "some annotations are NOT conserved (see Export)."))

    def _export_html(self) -> str:
        p = self.project
        r = sem.tei_export_report(p)
        lines = r.lines()
        tei = self._current(lambda: p.tei)
        if self.tei_check is not None and tei is not None and self.tei_check[0] is tei:
            _, conservation, error = self.tei_check
            if error:
                lines.append(f"<b style='color:#c92a2a'>Conservation could not be checked: "
                             f"{error}</b>")
            elif conservation.conserved:
                lines.append("<b style='color:#2b8a3e'>Conservation: every entity, mention, "
                             "property, relation and register entry is in the TEI.</b>")
            else:
                lines.append(f"<b style='color:#c92a2a'>Conservation: {len(conservation.missing)} "
                             f"association(s) missing, {len(conservation.unexpected)} "
                             "unexpected.</b>")
        elif tei is None:
            lines.append("Use “Generate and check TEI” to generate, validate and check it.")
        return "<b>TEI export.</b> " + " ".join(lines)

    def _status_html(self) -> str:
        p = self.project
        saved = ("<span style='color:#e67700'>● unsaved changes</span>" if self.dirty
                 else "<span style='color:#2b8a3e'>● saved</span>")
        parts = [saved, f"Profile: {p.profile.display_name} v{p.profile.version}"
                 + ("" if p.profile.categorised else " (legacy)")]
        if p.profile.categorised:
            issues = self.integrity_issues()
            errors = sum(1 for i in issues if i.severity == wf.ERROR)
            parts.append("Annotations: consistent" if not issues else
                         f"Annotations: <span style='color:#c92a2a'>{errors} error(s)</span>, "
                         f"{len(issues) - errors} warning(s) "
                         "(<a href='integrity'>details</a>)")
        r = sem.tei_export_report(p)
        parts.append("TEI export: ready" if r.representable else
                     "TEI export: <span style='color:#e67700'>the profile's schema cannot "
                     "represent everything</span>")
        parts.append(f"RDF mapping: {p.mapping.id}" if p.mapping is not None else
                     "RDF mapping: not configured (Export)")
        return " · ".join(parts)

    def triple_origins(self, triple) -> list:
        p = self.project
        try:
            return sem.triple_origins(p, triple) if p is not None else []
        except StaleArtifactError:
            return []

    # --- refresh ---------------------------------------------------------------------
    def _current(self, getter: Callable):
        try:
            return getter()
        except StaleArtifactError:
            return None

    def refresh(self) -> None:
        p = self.project
        title = NAME
        if p is not None:
            title += f" — {self.project_dir or Path(p.source.original_file).name}"
            title += " *" if self.dirty else ""
        self.setWindowTitle(title)

        if p is None:
            self.tei_view.setPlainText("Create or open a project.")
            self.rdf_view.setPlainText("Create or open a project.")
            self.triple_view.set_graph(None, "Create or open a project.")
            self.state_label.setText("")
            self.config_label.setText("")
            self.export_label.setText("")
            self._refresh_export()
            self.status_line.setText("No project. File → New project… (Ctrl+N) or Open "
                                     "project… (Ctrl+O).")
            self._refresh_workspace()
            self.shapes_label.setText("")
            self.validation_panel.set_reports((ArtifactState.MISSING, None), (ArtifactState.MISSING, None))
            self.validation_panel.set_verified(None)
            self._enable(False)
            return

        self.source_view.set_annotations(p.annotations, self._descriptions())
        self.annotation_panel.set_mapping(p.mapping)
        self.annotation_panel.set_annotations(p.annotations, p.source)
        if (selected := self.annotation_panel.selected_id()) is not None:
            self.source_view.focus_target(p.annotation(selected).target)

        tei = self._current(lambda: p.tei)
        self.tei_view.setPlainText(tei.to_string() if tei else self._placeholder(
            "TEI", p.state(Artifact.TEI), "Generate TEI"))
        rdf = self._current(lambda: p.rdf)
        self.rdf_view.setPlainText(to_turtle(rdf) if rdf is not None else self._placeholder(
            "RDF", p.state(Artifact.RDF), "Generate RDF"))
        if rdf is None:
            self.triple_view.set_graph(None, self._placeholder("RDF", p.state(Artifact.RDF),
                                                               "Generate RDF"))
        elif self.triple_view.triples != sorted(rdf, key=lambda t: tuple(str(x) for x in t)):
            self.triple_view.set_graph(rdf)
        self.validation_panel.set_reports(
            (p.state(Artifact.TEI_VALIDATION), self._current(lambda: p.tei_report)),
            (p.state(Artifact.SHACL_VALIDATION), self._current(lambda: p.shacl_report)),
        )
        self._show_verified()
        parts = [f"{name} <b style='color:{STATE_COLORS[p.state(a)]}'>{p.state(a).value.upper()}</b>"
                 for name, a in SHOWN_STATES]
        for name, artifact, getter in (("TEI-val", Artifact.TEI_VALIDATION, lambda: p.tei_report),
                                       ("SHACL", Artifact.SHACL_VALIDATION, lambda: p.shacl_report)):
            parts.append(self._verdict_html(name, p.state(artifact), self._current(getter)))
        self.state_label.setText(" · ".join(parts))
        self.config_label.setText(self._configuration_html())
        self.export_label.setText(self._export_html())
        self._refresh_export()
        self.status_line.setText(self._status_html())
        self.shapes_label.setText(f"Shapes: {p.shapes.origin}" if p.shapes else "Shapes: none")
        self.shapes_label.setToolTip(self._shapes_readiness())
        self._enable(True)
        self._refresh_workspace()

    def _configuration_html(self) -> str:
        """Profile, mapping, model integrity and coverage, each stated on its own."""
        p = self.project
        kind = ("categorised" if p.profile.categorised else
                "legacy: types not classified, advanced view only")
        parts = [f"Profile: <b>{p.profile.display_name}</b> v{p.profile.version} ({kind})"]
        if p.mapping is None:
            parts.append("Mapping: <b>none</b> — you can keep annotating; load a compatible "
                         "mapping to generate RDF")
        else:
            parts.append(f"Mapping: <b>{p.mapping.id}</b> v{p.mapping.version} "
                         f"({len(p.mapping.rules)} rules)")
        if p.profile.categorised:
            issues = self.integrity_issues()
            errors = sum(1 for i in issues if i.severity == wf.ERROR)
            parts.append("Annotation model: " + ("<b style='color:#2b8a3e'>consistent</b>"
                                                 if not issues else
                                                 f"<b style='color:#c92a2a'>{errors} error(s)"
                                                 f"</b>, {len(issues) - errors} warning(s) "
                                                 "(Annotations → Check annotation model)"))
        if self.coverage is not None and p.state(Artifact.RDF) is ArtifactState.CURRENT:
            c = self.coverage
            parts.append(f"Coverage: {len(c.with_status('transformed'))} transformed, "
                         f"{len(c.with_status('no-rule'))} without rule "
                         "(RDF → Mapping coverage…)")
        elif p.mapping is not None:
            parts.append("Coverage: generate RDF to see it")
        return " · ".join(parts)

    @staticmethod
    def _verdict_html(name: str, state: ArtifactState, report) -> str:
        """Freshness and verdict side by side; colour follows the verdict."""
        v = verdict_of(state, report)
        if v is Verdict.CONFORMS:
            text = "CURRENT · CONFORMS"
        elif v is Verdict.DOES_NOT_CONFORM:
            text = f"CURRENT · {count_text(report).upper()}"
        elif v is Verdict.EXECUTION_ERROR:
            text = "ERROR · NOT EXECUTED"
        else:
            text = f"{state.value.upper()} · NOT RUN"
        return f"{name} <b style='color:{VERDICT_COLORS[v]}'>{text}</b>"

    @staticmethod
    def _placeholder(name: str, state: ArtifactState, action: str) -> str:
        what = {ArtifactState.STALE: f"{name} is STALE: its inputs changed.",
                ArtifactState.MISSING: f"{name} has not been generated.",
                ArtifactState.ERROR: f"{name} generation failed (see the error message)."}
        return f"{what.get(state, name)}\nRun “{action}” to (re)generate it."

    def _enable(self, has_project: bool) -> None:
        p = self.project
        cur = (lambda a: p is not None and p.state(a) is ArtifactState.CURRENT)
        for action in (self.customise_profile_action, self.import_profile_action,
                       self.export_profile_action):
            action.setEnabled(has_project)
        for action in (self.save_action, self.save_as_action, self.load_mapping_action,
                       self.save_mapping_action, self.load_shapes_action, self.gen_tei_action,
                       self.integrity_action, self.check_tei_action, self.repair_action):
            action.setEnabled(has_project)
        semantic = has_project and p.profile.categorised
        for action in (self.create_entity_action, self.link_action, self.without_mention_action,
                       self.property_action, self.relation_action, self.evidence_action):
            action.setEnabled(semantic)
        self.coverage_action.setEnabled(self.coverage is not None and cur(Artifact.RDF))
        self.val_tei_action.setEnabled(cur(Artifact.TEI))
        self.export_tei_action.setEnabled(cur(Artifact.TEI))
        self.gen_rdf_action.setEnabled(cur(Artifact.TEI) and cur(Artifact.MAPPING))
        self.export_ttl_action.setEnabled(cur(Artifact.RDF))
        self.val_shacl_action.setEnabled(
            cur(Artifact.RDF) and cur(Artifact.PROVENANCE) and cur(Artifact.SHAPES))

    # --- dialogs ---------------------------------------------------------------------
    def _new_dialog(self) -> None:
        if not self._may_discard_changes("Create a new project"):
            return
        dialog = NewProjectDialog(self)
        if dialog.exec():
            document, choice, package = dialog.result_paths()
            self.new_semantic_project(document, package if package else choice)

    def _open_dialog(self) -> None:
        if not self._may_discard_changes("Open another project"):
            return
        path = QFileDialog.getExistingDirectory(self, "Open project directory")
        if path:
            self.open_project_dir(path)

    def _save_as_dialog(self) -> bool:
        path = QFileDialog.getExistingDirectory(self, "Save project into (empty) directory")
        return self.save_project_to(path) if path else False

    def _export_tei_dialog(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export TEI", "document.tei.xml", "TEI XML (*.xml)")
        if path:
            self.export_tei_to(path)

    def _export_turtle_dialog(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export Turtle", "graph.ttl", "Turtle (*.ttl)")
        if path:
            self.export_turtle_to(path)

    def _load_mapping_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Load mapping", "", "Mapping JSON (*.json)")
        if path:
            self.load_mapping_file(path)

    def _save_mapping_dialog(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save mapping", "mapping.json", "Mapping JSON (*.json)")
        if path:
            self.save_mapping_file(path)

    # --- TEI profiles ---------------------------------------------------------------
    BUILTIN_PROFILE_IDS = frozenset({"tei-minimal", "basic-semantic"})

    def profile_editor(self) -> ProfileEditor:
        """An editor on a duplicate of the active profile (the project is untouched)."""
        p = self._require_project()
        active = p.profile
        base = duplicate_profile(active, f"{active.id}-custom",
                                 f"{active.display_name} (customised)", active.description)
        used: dict[str, set[str]] = {}
        for a in p.annotations:
            used.setdefault(a.type, set()).update(a.properties)
        return ProfileEditor(base, used, self.BUILTIN_PROFILE_IDS | {active.id},
                             interactive=self.interactive, parent=self)

    def apply_profile(self, profile) -> bool:
        """Activate a profile; refused (project unchanged) on collision or conflict."""
        def run():
            p = self._require_project()
            problem = collision(p.profile, profile, set(self.BUILTIN_PROFILE_IDS))
            if problem:
                raise RuntimeError(problem)
            if p.profile.categorised and not profile.categorised:
                raise RuntimeError(
                    f"“{profile.display_name}” is not a semantic profile (no entities, "
                    "properties or relations); a semantic project keeps a semantic profile.")
            p.set_profile(profile)
        if self._run("Apply profile", run) is FAILED:
            return False
        self._forget_repair()
        self.annotation_panel.set_profile(profile)
        self.mapping_editor.set_element_choices(
            [r.element for r in profile.rules] + BLOCK_ELEMENTS)
        self.refresh()
        if profile.categorised:
            self.show_operation(ENTITIES)
        self.status(f"Profile “{profile.display_name}” is now active.{self._stale_note()}")
        return True

    def import_profile_package(self, path: str | Path) -> bool:
        """Read, check and activate a package; on any failure nothing changes."""
        profile = self._run("Import profile package", lambda: read_package(path), mutates=False)
        if profile is FAILED:
            return False
        return self.apply_profile(profile)

    def export_profile_package(self, path: str | Path) -> bool:
        def run():
            profile = self._require_project().profile
            if profile.id in self.BUILTIN_PROFILE_IDS:
                raise RuntimeError("The built-in profile is already available everywhere; "
                                   "duplicate and customise it to create a package.")
            return export_package(profile, path)
        ok = self._run("Export profile package", run, mutates=False) is not FAILED
        if ok:
            self.status(f"Profile package written to {Path(path).name}.")
        return ok

    def _customise_dialog(self) -> None:
        try:
            editor = self.profile_editor()
        except RuntimeError as exc:
            self.show_error("Customise profile", str(exc))
            return
        if editor.exec() and editor.result_profile is not None:
            self.apply_profile(editor.result_profile)

    def _import_profile_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Import profile", "",
            "Profile (*.zip *.json *.rng);;Profile package (*.zip);;"
            "Profile JSON (*.json);;Relax NG schema of a profile (*.rng)")
        if path:
            self.import_profile_package(path)

    def _export_profile_dialog(self) -> None:
        name = f"{self.project.profile.id}.zip" if self.project else "profile.zip"
        path, _ = QFileDialog.getSaveFileName(self, "Export profile package", name,
                                              "Profile package (*.zip)")
        if path:
            self.export_profile_package(path)

    def _load_shapes_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Load SHACL shapes", "", "Turtle (*.ttl)")
        if path:
            self.load_shapes_file(path)

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt API)
        if not self._may_discard_changes("Quit"):
            event.ignore()
            return
        event.accept()
