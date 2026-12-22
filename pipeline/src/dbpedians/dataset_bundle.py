"""Backward-compatible module entry point."""

from runpy import run_module

if __name__ == "__main__":
    run_module("dbpedians.publish.dataset_bundle", run_name="__main__")
