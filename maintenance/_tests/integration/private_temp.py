"""Loads hooks/tests/private_temp.py (see there), so tests in this folder can import it by name."""
import importlib.util
import os

_REAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, os.pardir, "hooks", "tests", "private_temp.py")
if os.path.isfile(_REAL):  # absent only when this folder was copied somewhere without hooks/
    _spec = importlib.util.spec_from_file_location("_private_temp_real", _REAL)
    _spec.loader.exec_module(importlib.util.module_from_spec(_spec))
