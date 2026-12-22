"""Backward-compatible module entry point."""

from runpy import run_module

if __name__ == "__main__":
    run_module("dbpedians.publish.pages_preview", run_name="__main__")
