"""Use the baseline's prepared material throughout a controlled comparison."""

import math
from dataclasses import dataclass
from pathlib import Path

from diffeoforge import pilot_adaptive_fit as policy
from diffeoforge.mesh import sha256_file


def _weight(value):
    if type(value) not in (int, float) or value not in policy.SEARCH_WEIGHTS:
        raise ValueError("Invalid red surface weight")
    return float(value)


def _declared_weight(record):
    from diffeoforge.pilot_adaptive_run import marker

    mark = marker(record)
    if not mark or not policy.search_enabled(mark["contract"]):
        return 1.0
    decision = mark["plan"]
    weight = _weight(decision.get("red_weight"))
    if weight != 1 and decision["purpose"] not in {"weight_probe", "refine_probe", "continue"}:
        raise ValueError("This controlled comparison cannot change the red surface weight")
    return weight


def _scaled(noise, weight):
    value = noise / math.sqrt(weight)
    if not math.isfinite(value) or value <= 0:
        raise ValueError("Invalid scaled red surface noise")
    return value


def weighted_plan(record, plan):
    """Scale only the marked surface terms after their original area normalization."""
    weight = _declared_weight(record)
    if weight == 1:
        return plan
    # The native attachment coefficient is proportional to 1 / noise_std**2.
    # The global surface and the retained/automatic constraints stay unchanged.
    objects = [
        dict(obj, noise_std=_scaled(obj["noise_std"], weight))
        if obj["kind"] == "SurfaceMesh" and obj["id"].startswith("focus") else obj
        for obj in plan["objects"]
    ]
    result = dict(plan, objects=objects, red_weight=weight)
    joint = plan.get("joint_surface")
    if joint:
        result["joint_surface"] = dict(joint, nominal_noise=_scaled(joint["nominal_noise"], weight))
    return result


def verified_weight(record, plan):
    """Check actual staged noise, including copies of an accepted weighted objective."""
    from diffeoforge.pilot_adaptive_run import marker
    from diffeoforge.regional_continuation import marker as continuation

    actual = _weight(plan.get("red_weight", 1.0))
    expected = _declared_weight(record)
    # Outside the search, only an exact sealed same-objective successor
    # can inherit this weight. Its plan digest is checked by continuation.verify.
    if not marker(record) and continuation(record):
        expected = actual
    if actual != expected:
        raise ValueError("The regional plan changed the declared red surface weight")
    if actual != 1:
        nominal = record["guided"]["strategy"]["regional_recipe"]["focus_noise"]
        terms = [obj for obj in plan["objects"] if obj["kind"] == "SurfaceMesh"]
        joint = plan.get("joint_surface")
        if joint:
            sizes = [term["target_area"] for term in terms]
            if (not sizes or any(not math.isfinite(s) or s <= 0 for s in sizes)
                    or joint["nominal_noise"] != _scaled(nominal, actual)):
                raise ValueError("Invalid weighted joint surface terms")
            scale = sum(sizes) / math.sqrt(len(sizes))
            noises = [nominal * size / scale for size in sizes]
        else:
            noises = [nominal]
        if len(terms) != len(noises) or any(
            term["id"] != ("focus" if i == 0 else f"focus{i + 1}")
            or term["noise_std"] != _scaled(noise, actual)
            for i, (term, noise) in enumerate(zip(terms, noises, strict=True))
        ):
            raise ValueError("The applied red surface noise differs from the declared weight")
    return actual


@dataclass(frozen=True)
class ComparisonFrame:
    automatic: dict
    retained: dict
    objective: dict

    def verify(self, record, plan):
        # Ordering and full-precision input bytes matter. Compare every term,
        # including the protected material and provenance. Recompute the
        # exact permitted weight change from the unmodified baseline.
        residual = dict(plan["residual"], control_coverage=None)
        if (record["refinement"]["parent_evaluation"] != self.automatic
                or record["refinement"]["residual"] != plan["residual"]
                or dict(plan, residual=residual) != weighted_plan(record, self.objective)):
            raise ValueError("The controlled comparison changed its starting material or objective")


def baseline(record):
    """Resolve the actual first arm from its reservation, never from later QC."""
    from diffeoforge import pilot_adaptive_run as adaptive
    from diffeoforge import reference_calibration_study as study
    from diffeoforge.regional_fit import read_plan
    from diffeoforge.regional_frame import compatible, verify_source

    mark = adaptive.marker(record)
    if not mark:
        return None
    profile = mark["contract"].get("probe_profile")
    purposes = {"cp_probe", "motion_probe"}
    if profile == policy.SEARCH_PROBES:
        purposes.update(policy.EXTRA_PROBES)
    elif profile != policy.STABLE_PROBES:
        return None
    if mark["plan"]["purpose"] not in purposes:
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
