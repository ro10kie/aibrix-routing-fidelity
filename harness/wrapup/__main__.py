"""Command line of harness.wrapup (docs/design.md 5.21).

  uv run python -m harness.wrapup summary <experiment> [--force]
      results/<experiment>/summary.{json,md} from the experiment's run files
  uv run python -m harness.wrapup readme
      writes the README's results table between its markers
  uv run python -m harness.wrapup readme --check
      exit 1 when the README's block differs from the table

Each experiment's module, and the README module, is imported only when its
command runs: a missing one stops that command alone.

Exit status: 0 done; 1 the README differs (--check), or a module is missing;
2 a check failed (a run file missing, the privacy check, an existing
directory, the README's markers).
"""

from __future__ import annotations

import argparse
import importlib
import sys

from harness.wrapup import common
from harness.wrapup.common import EXPERIMENTS, MODULES, Stop


def _load(name: str):
    try:
        return importlib.import_module(f"harness.wrapup.{name}")
    except ModuleNotFoundError as e:
        if e.name == f"harness.wrapup.{name}":
            raise Stop(1, f"harness/wrapup/{name}.py is not there") from None
        raise  # the module is there but one of its own imports is missing


def summary(experiment: str, force: bool) -> int:
    module = _load(MODULES[experiment])
    data = module.summarize()
    out = common.results_dir(experiment)
    for path in common.write_summary(experiment, data, out, force=force):
        print(common._display(path))
    return 0


def readme(check: bool) -> int:
    module = _load("readme")
    path = common.REPO / "README.md"
    if check:
        if module.check_readme(path):
            print("README.md: the results table matches the script")
            return 0
        print("README.md: the results table differs from the script; run "
              "`uv run python -m harness.wrapup readme`", file=sys.stderr)
        return 1
    module.write_readme(path)
    print("README.md: results table written")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m harness.wrapup", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    s = sub.add_parser("summary", help="write results/<experiment>/summary.{json,md}")
    s.add_argument("experiment", choices=EXPERIMENTS)
    s.add_argument("--force", action="store_true", help="write over an existing summary")
    r = sub.add_parser("readme", help="write or check the README's results table")
    r.add_argument("--check", action="store_true", help="exit 1 when README.md differs")
    args = ap.parse_args(argv)
    try:
        if args.command == "summary":
            return summary(args.experiment, args.force)
        return readme(args.check)
    except Stop as e:
        print(str(e), file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
