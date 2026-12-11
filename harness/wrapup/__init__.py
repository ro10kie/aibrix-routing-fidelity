"""Summaries of the experiments whose run files are not committed, and the
README's results table (docs/design.md, section 5.21, RD-A (a) and RD-B (a)).

`uv run python -m harness.wrapup summary <experiment> [--force]` writes
results/<experiment>/summary.{json,md} from the run files under runs/;
`uv run python -m harness.wrapup readme [--check]` writes (or checks) the
README's results table from committed files only.

The harness's own modules are called, never changed. Each experiment's
module is imported only when its command runs, so one missing or broken
module does not stop the others.
"""
