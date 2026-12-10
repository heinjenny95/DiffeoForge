"""Verify archived provenance data without loading the retired compute engine."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from numbers import Integral
from typing import Any, Literal


@dataclass(frozen=True)
class PairwiseEvaluationPlan:
    """Declare dense or exact blockwise all-pairs kernel evaluation."""

    mode: Literal["dense", "blockwise"] = "dense"
    query_tile_size: int | None = None
    source_tile_size: int | None = None
    autograd_strategy: Literal["standard", "recompute"] = "standard"
    varifold_backward: Literal["analytical"] | None = None

    def __post_init__(self) -> None:
        if self.mode not in {"dense", "blockwise"}:
            raise ValueError("mode must be 'dense' or 'blockwise'")
        if self.varifold_backward is not None:
            if (
                not isinstance(self.varifold_backward, str)
                or self.varifold_backward != "analytical"
            ):
                raise ValueError("varifold_backward must be 'analytical' or None")
            if self.mode != "blockwise" or self.autograd_strategy != "recompute":
                raise ValueError("analytical Varifold backward requires blockwise recompute")
        if self.mode == "dense":
            if self.query_tile_size is not None or self.source_tile_size is not None:
                raise ValueError("dense mode requires null query/source tile sizes")
            if self.autograd_strategy != "standard":
                raise ValueError("dense mode requires the standard autograd strategy")
            return
        if self.autograd_strategy not in {"standard", "recompute"}:
            raise ValueError("autograd_strategy must be 'standard' or 'recompute'")
        for name in ("query_tile_size", "source_tile_size"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, Integral):
                raise TypeError(f"blockwise {name} must be an integer")
            if int(value) < 1:
                raise ValueError(f"blockwise {name} must be at least 1")
            object.__setattr__(self, name, int(value))

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> PairwiseEvaluationPlan:
        """Construct a strict plan from the public configuration shape."""

        if not isinstance(value, Mapping):
            raise TypeError("pairwise_evaluation must be a mapping")
        required = {"mode", "query_tile_size", "source_tile_size"}
        optional = {"autograd_strategy", "varifold_backward"}
        if not required <= set(value) or not set(value) <= required | optional:
            raise ValueError(
                "pairwise_evaluation must contain exactly mode, query_tile_size, "
                "source_tile_size, and optionally autograd_strategy and varifold_backward"
            )
        if "varifold_backward" in value and value["varifold_backward"] is None:
            raise ValueError("varifold_backward must be omitted or set to 'analytical'")
        return cls(
            mode=value["mode"],
            query_tile_size=value["query_tile_size"],
            source_tile_size=value["source_tile_size"],
            autograd_strategy=value.get("autograd_strategy", "standard"),
            varifold_backward=value.get("varifold_backward"),
        )

    @property
    def engine_id(self) -> str:
        """Return the immutable engine identifier for this evaluation mode."""

        if self.varifold_backward == "analytical":
            return "diffeoforge_modern_blockwise_recompute_varifold_analytical"
        suffix = (
            "_recompute"
            if self.mode == "blockwise" and self.autograd_strategy == "recompute"
            else ""
        )
        return f"diffeoforge_modern_{self.mode}{suffix}"

    def as_manifest(self) -> dict[str, str | int | None]:
        """Return the exact JSON-compatible provenance record."""

        manifest: dict[str, str | int | None] = {
            "mode": self.mode,
            "query_tile_size": self.query_tile_size,
            "source_tile_size": self.source_tile_size,
        }
        if self.autograd_strategy != "standard":
            manifest["autograd_strategy"] = self.autograd_strategy
        if self.varifold_backward is not None:
            manifest["varifold_backward"] = self.varifold_backward
        return manifest
