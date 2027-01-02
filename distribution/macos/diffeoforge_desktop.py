"""PyInstaller entry point for the windowed DiffeoForge desktop process."""
from macos_bootstrap import configure_runtime_path, offer_compiler_setup

from diffeoforge.desktop.app import main

configure_runtime_path()

if __name__ == "__main__":
    offer_compiler_setup()
    raise SystemExit(main())
