"""Inspect and choose between the two bound fits from a guided screen."""

import numpy as np
from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)

from diffeoforge.desktop.calibration_comparison_widget import CalibrationComparisonCanvas3D
from diffeoforge.desktop.preview_mesh_loader import PreviewMeshLoader
from diffeoforge.guided_progress import iteration_limited


def _load_pair(root, candidate, subject):
    from diffeoforge.desktop.pilot_preview import load_study_preview
    from diffeoforge.desktop.reference_calibration_dialog import collect_calibration_qc_pairs
    from diffeoforge.reference_calibration_study import calibration_verification_scope

    with calibration_verification_scope():
        pairs = collect_calibration_qc_pairs(root, candidate)
        pair = next((p for p in pairs if p.required and p.pair_id == f"subject:{subject}"), None)
        if pair is None:
            raise ValueError("This result has no matching specimen.")
        models = tuple(load_study_preview(path, root / "display-cache")
                       for path in (pair.original_path, pair.reconstruction_path))
        if tuple(model.sha256 for model in models) != (pair.original_sha256,
                                                       pair.reconstruction_sha256):
            raise ValueError("The saved comparison has changed.")
        return models


class MethodPreview(QWidget):
    modelsReady = Signal()

    def __init__(self, root, candidate, subject, parent):
        super().__init__(parent)
        self.identifier = candidate.candidate_id
        self.models = None
        self.stack = QStackedLayout(self)
        self.stack.setContentsMargins(0, 0, 0, 0)
        placeholder = QWidget()
        loading = QVBoxLayout(placeholder)
        loading.addStretch()
        self.message = QLabel("Loading saved fit")
        self.message.setWordWrap(True)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        loading.addWidget(self.message)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setMaximumWidth(110)
        self.progress.setFixedHeight(5)
        loading.addWidget(self.progress, alignment=Qt.AlignmentFlag.AlignHCenter)
        loading.addStretch()
        self.stack.addWidget(placeholder)
        self.canvas = CalibrationComparisonCanvas3D(show_inspection_hints=False,
                                                    fit_review_viewport=True)
        self.canvas.setMinimumHeight(248)
        self.canvas.original_detail.hide()
        self.stack.addWidget(self.canvas)
        self.loader = PreviewMeshLoader(self)
        self.loader.loaded.connect(self._loaded)
        self.loader.failed.connect(self._failed)
        self.loader.request_operation(candidate.candidate_id,
                                     lambda: _load_pair(root, candidate, subject))

    @Slot(object, object)
    def _loaded(self, key, models):
        if key != self.identifier:
            return
        self.models = models
        self.canvas.set_models(*models)
        self.stack.setCurrentWidget(self.canvas)
        self.modelsReady.emit()

    @Slot(object, str)
    def _failed(self, _key, error):
        self.progress.hide()
        self.message.setText("Preview unavailable\n" + error)

    def display_scope(self):
        if (self.models is None or self.stack.currentWidget() is not self.canvas
                or not self.canvas.comparison_ready
                or self.canvas.original_model is not self.models[0]
                or self.canvas.reconstruction_model is not self.models[1]):
            return None
        return "original" if self.canvas.full_resolution_ready else "preview"


def render(window, prepared, info, *, choose, inspect):
    snapshot, guidance = prepared.snapshot, prepared.guidance
    window._method_comparison_view = prepared
    methods = snapshot.attachment_comparison["methods"]
    candidates = sorted(snapshot.candidates, key=lambda c: methods[c.candidate_id])
    window._clear_content()
    window.pilot_title.setText("Method comparison")
    identity = QLabel(info["target"])
    identity.setObjectName("pilotScope")
    identity.setTextFormat(Qt.TextFormat.PlainText)
    identity.setWordWrap(True)
    window.content_layout.addWidget(identity)
    layout = window.content_layout
    grid = QGridLayout()
    layout.addLayout(grid)
    detail = [f"{guidance['total']} selected specimens", "", "Elapsed time"]
    previews = []
    direct_buttons = []
    references = guidance.get("screen_references")
    for column, candidate in enumerate(candidates):
        method = methods[candidate.candidate_id].title()
        card = QFrame()
        card.setObjectName("card")
        card.setProperty("pilotMethod", methods[candidate.candidate_id])
        card.setProperty("pilotCandidate", candidate.candidate_id)
        grid.addWidget(card, 0, column)
        grid.setColumnStretch(column, 1)
        box = QVBoxLayout(card)
        top = QHBoxLayout()
        top.addWidget(QLabel(method, objectName="sectionTitle"), 1)
        inspect_button = QPushButton("Inspect")
        inspect_button.setObjectName("actionLink")
        inspect_button.setAccessibleName(f"Inspect {method} fit")
        inspect_button.clicked.connect(lambda _checked=False, c=candidate: inspect(c))
        top.addWidget(inspect_button)
        box.addLayout(top)
        preview = MethodPreview(snapshot.study_directory, candidate, info["target"], card)
        previews.append(preview)
        box.addWidget(preview, 1)
        decision = snapshot.visual_reviews.get(candidate.candidate_id)
        usable = guidance.get("allowed", {}).get(candidate.candidate_id, False)
        state = ("Suitable fit" if decision is True else "Needs improvement"
                 if decision is False else "Not rated" if references else "Awaiting review")
        if decision is not None and not usable:
            state += " · checks failed"
        bottom = QHBoxLayout()
        status = QLabel(state)
        status.setWordWrap(True)
        bottom.addWidget(status, 1)
        use = QPushButton("Use " + method)
        if references and decision is not True:
            use.setEnabled(False)
            use.setObjectName("primary")
            use.setToolTip("Choose a starting method once both previews are ready. "
                           "This leaves ratings unchanged and starts no fit.")
            direct_buttons.append((use, candidate.candidate_id))
        else:
            use.setEnabled(decision is not None and usable)
            use.setObjectName("primary" if use.isEnabled() and not guidance.get(
                "method_choice_pending") else "secondary")
            use.setToolTip("Inspect and rate the fit first." if decision is None else
                           "This result failed its required checks." if not usable else
                           "Use this reviewed fit as the starting method.")
            use.clicked.connect(lambda _checked=False, c=candidate, approved=decision:
                                choose("confirm" if approved else "prefer", c.candidate_id))
        bottom.addWidget(use)
        box.addLayout(bottom)
        metrics = candidate.metrics or {}
        seconds = metrics.get("pipeline_wall_seconds", metrics.get("runtime_seconds"))
        detail.append(f"{method}   {seconds / 60:.1f} min" if seconds is not None
                      else f"{method}   —")
        if iteration_limited(candidate):
            detail.append(method + " reached its iteration limit.")
    window.pilot_details.setText("\n".join(detail))
    left, right = (preview.canvas for preview in previews)
    left.cameraChanged.connect(right.set_linked_camera)
    right.cameraChanged.connect(left.set_linked_camera)

    def paired_evidence():
        scopes = {p.identifier: p.display_scope() for p in previews}
        if not all(scopes.values()) or left.original_model.sha256 != right.original_model.sha256:
            return None
        return dict(references=references, display_scopes=scopes)

    def refresh_buttons():
        ready = paired_evidence() is not None
        for button, _ in direct_buttons:
            button.setEnabled(ready)

    def choose_displayed(identifier):
        # A camera change can precede the next repaint. Recheck at the click itself.
        evidence = paired_evidence()
        if evidence is not None:
            choose("prefer", identifier, evidence)

    for button, identifier in direct_buttons:
        button.clicked.connect(lambda _checked=False, key=identifier: choose_displayed(key))
    if direct_buttons:
        for canvas in (left, right):
            canvas.fullResolutionReadyChanged.connect(refresh_buttons)
            canvas.cameraChanged.connect(refresh_buttons)

    def share_bounds():
        if not (left.original_model and left.reconstruction_model and right.reconstruction_model):
            return
        # A single physical frame preserves differences in extent between the fitted shapes.
        points = np.vstack([model.vertices for model in (
            left.original_model, left.reconstruction_model, right.reconstruction_model)])
        minimum, maximum = points.min(axis=0), points.max(axis=0)
        center = (minimum + maximum) / 2
        scale = np.max(maximum - minimum)
        projected = ((points - center) / scale) @ left.view_rotation().T
        span = tuple(2 * np.max(np.abs(projected[:, :2]), axis=0))
        for canvas in (left, right):
            canvas.set_comparison_extent(center, scale, projected_span=span)

    for preview in previews:
        preview.modelsReady.connect(share_bounds)
    legend = QHBoxLayout()
    for name, color in (("Original", "#c1572a"), ("Reconstruction", "#4387c1")):
        swatch = QFrame()
        swatch.setFixedSize(14, 3)
        swatch.setStyleSheet(f"background: {color};")
        legend.addWidget(swatch)
        legend.addWidget(QLabel(name))
        legend.addSpacing(9)
    legend.addStretch()
    layout.addLayout(legend)
    comparison = guidance.get("provisional_comparison") or {}
    both_approved = all(snapshot.visual_reviews.get(c.candidate_id) is True for c in candidates)
    covered = {row["filename"] for row in info["approved"]} | {info["target"]}
    tie = both_approved and bool(set(info["pilot_order"]) - covered)
    if tie or comparison.get("available"):
        decision_row = QHBoxLayout()
        decision_row.addWidget(QLabel("No clear winner"), 1)
        another = QPushButton("Compare another specimen")
        another.setObjectName("actionLink")
        another.setToolTip("Prepare both methods on the next specimen.")
        another.clicked.connect(lambda: choose("tie" if tie else "compare_unresolved", None))
        decision_row.addWidget(another)
        layout.addLayout(decision_row)
    elif comparison.get("explanation") and (
        guidance.get("method_choice_pending") or comparison.get("eligible")
    ):
        note = QLabel(comparison["explanation"])
        note.setWordWrap(True)
        layout.addWidget(note)
