"""Run the isolated mesh filters from a packaged desktop application."""

import sys

from diffeoforge.mesh_filter_worker import main

if __name__ == "__main__":
    if sys.argv[1:2] == ["--mesh-filter-probe"]:
        from diffeoforge.mesh_filter_probe import main as probe

        raise SystemExit(probe(sys.argv[2:]))
    if sys.argv[1:2] != ["--mesh-filter-worker"]:
        raise SystemExit("Expected --mesh-filter-worker")
    raise SystemExit(main(sys.argv[2:]))
