"""Backward-compatible module entry point."""

from runpy import run_module

if __name__ == "__main__":
    run_module("dbpedians.publish.release_check", run_name="__main__")
