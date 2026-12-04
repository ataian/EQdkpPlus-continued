"""Dispatch the installed launcher command from the isolated helper directory."""

import sys

root = __file__.rpartition("/")[0]
sys.path[:] = [root + "/stressfrei", *(path for path in sys.path if path not in {"", root})]

from runpy import run_module

run_module("boundary", run_name="__main__", alter_sys=True)
