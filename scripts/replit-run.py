"""Compatibility entry point; the Run workflow uses the root launcher."""

from pathlib import Path
import runpy

runpy.run_path(str(Path(__file__).resolve().parent.parent / "run_stack.py"),
               run_name="__main__")
