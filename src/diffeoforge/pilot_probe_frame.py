"""Use the baseline's prepared material throughout a controlled comparison."""

from dataclasses import dataclass
from pathlib import Path

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge.mesh import sha256_file


@dataclass(frozen=True)
class ComparisonFrame:
    automatic: dict
    retained: dict
    objective: dict

    def verify(self, record, plan):
        # Ordering and full-precision input bytes matter. Compare every term,
        # including the protected material and provenance. Only the control
        # placement receipt may differ between these regional declarations.
        residual = dict(plan["residual"], control_coverage=None)
        if (record["refinement"]["parent_evaluation"] != self.automatic
                or record["refinement"]["residual"] != plan["residual"]
                or dict(plan, residual=residual) != self.objective):
            raise ValueError("The controlled comparison changed its starting material or objective")


def baseline(record):
    """Resolve the actual first arm from its reservation, never from later QC."""
    from diffeoforge import pilot_adaptive_run as adaptive
    from diffeoforge import reference_calibration_study as study
    from diffeoforge.regional_fit import read_plan
    from diffeoforge.regional_frame import compatible, verify_source

    mark = adaptive.marker(record)
    if (not mark or mark["contract"].get("probe_profile") != policy.STABLE_PROBES
            or mark["plan"]["purpose"] not in {"cp_probe", "motion_probe"}):
        return None
    ledger, state, _ = adaptive._context(mark)
    arms = [s for s in state.stages if s["plan"]["purpose"] == "baseline_probe"]
    if (len(arms) != 1 or arms[0]["status"] != "completed"
            or arms[0]["plan"]["seed"] != mark["plan"]["seed"]):
        raise ValueError("A controlled comparison requires the same completed baseline")
    arm = arms[0]
    root = Path(arm["binding"]["study_directory"])
    if (root.parent != ledger.parent or root.resolve() != root
            or sha256_file(root / study.STUDY_MANIFEST) != arm["binding"]["child_manifest_sha256"]):
        raise ValueError("The controlled baseline study changed")
    original = study._verify_manifest(root)["attachment_comparison"]
    first = adaptive.marker(original)
    if (not first or first["plan"] != arm["plan"] or first["ledger"] != mark["ledger"]
            or first["contract"] != mark["contract"]
            or first["seed_reference"] != mark["seed_reference"]
            or original["refinement"]["reference"] != record["refinement"]["reference"]
            or original["guided"]["feedback"]["regions"]
            != record["guided"]["feedback"]["regions"]):
        raise ValueError("The controlled baseline field, marks or action changed")
    declaration = original["regional_objective"]
    plan = read_plan(dict(project=dict(parameter_provenance=dict(regional_fit=declaration))))
    automatic = original["refinement"]["parent_evaluation"]
    retained = plan["numerical_protocol"]["retained_comparison"]
    grid = plan["residual"]["original_source_grid"]["sha256"]
    for frame, key in ((automatic, "automatic_reference_run"), (retained, "retained_run")):
        if (not compatible(frame) or frame["reference_source"]["sha256"] != grid
                or Path(frame["source_run"]).resolve() != Path(plan[key]["path"]).resolve()):
            raise ValueError("The controlled baseline no longer has matching qualified frames")
        verify_source(frame)
    return ComparisonFrame(automatic, retained, plan)
