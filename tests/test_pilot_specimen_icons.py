import hashlib
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")


def test_pilot_specimen_icons_only_load_visible_verified_sources(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

    from diffeoforge.desktop import pilot_specimen_list as module

    app = QApplication.instance() or QApplication([])
    top = QWidget()
    layout = QVBoxLayout(top)
    specimens = module.PilotSpecimenList()
    layout.addWidget(specimens)
    data = (
        Path(__file__).parents[1] / "examples" / "synthetic" / "meshes" / "subject-01.vtk"
    ).read_bytes()
    calls = []
    load = module.load_mesh_preview

    def observe(path, **kwargs):
        calls.append((path.name, threading.get_ident()))
        return load(path, **kwargs)

    monkeypatch.setattr(module, "load_mesh_preview", observe)
    subjects = []
    for i, digest in enumerate((hashlib.sha256(data).hexdigest(), "0" * 64)):
        name = f"mesh-{i}.vtk"
        (tmp_path / name).write_bytes(data)
        subjects.append(SimpleNamespace(filename=name, selection_role="test", sha256=digest))
    plan = SimpleNamespace(fingerprint="test", selected_pilot_subjects=subjects)
    specimens.show_plan(plan, [tmp_path])
    app.processEvents()
    assert not calls
    top.show()
    try:
        deadline = time.monotonic() + 8
        while len(specimens._attempted) < 2 and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.005)
        assert [name for name, _ in calls] == [s.filename for s in subjects]
        assert all(thread != threading.get_ident() for _, thread in calls)
        assert not specimens.topLevelItem(0).icon(0).isNull()
        assert specimens.topLevelItem(1).icon(0).isNull()
        specimens.show_plan(None)
        assert specimens.topLevelItemCount() == 0
    finally:
        top.close()
