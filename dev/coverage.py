#!/usr/bin/env python3
"""Maintainer-only line coverage for jochi/*.py using the stdlib `trace` module.

Usage:
    python3 -B dev/coverage.py                  # report
    python3 -B dev/coverage.py --save PATH      # report and write JSON baseline
    python3 -B dev/coverage.py --compare PATH   # report; exit 1 on any regression (see compare())

Code run in subprocesses (for example main() via tools/jochi-loop) is not traced and
appears uncovered.
"""
import argparse
import json
import sys
import tempfile
import threading
import trace
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def measure():
    """Run the unittest suite under trace; return {module: {executed, missing}}."""
    sys.path.insert(0, str(ROOT))
    tracer = trace.Trace(count=1, trace=0, ignoredirs=[sys.prefix, sys.exec_prefix])
    # Keep the test run's own output off stdout so the report stays readable.
    runner = unittest.TextTestRunner(stream=sys.stderr, verbosity=0)

    def run_suite():
        # Discover inside the trace so module-level lines (imports, defs) count.
        suite = unittest.defaultTestLoader.discover(str(ROOT), top_level_dir=str(ROOT))
        return runner.run(suite)

    # `runfunc` traces only this thread; the concurrent runner's worker threads need the tracer too.
    threading.settrace(tracer.globaltrace)
    result = tracer.runfunc(run_suite)
    if not result.wasSuccessful():
        sys.exit("dev/coverage: test suite failed; coverage is not meaningful")

    executed_by_file = {}
    for (filename, lineno), count in tracer.results().counts.items():
        if count:
            executed_by_file.setdefault(str(Path(filename).resolve()), set()).add(lineno)

    report = {}
    for path in sorted((ROOT / "jochi").glob("*.py")):
        # Private helper, but it is the same executable-line set `trace --missing` uses.
        executable = {n for n in trace._find_executable_linenos(str(path)) if n}
        executed = executed_by_file.get(str(path), set()) & executable
        report[f"jochi/{path.name}"] = {
            "executed": sorted(executed),
            "missing": sorted(executable - executed),
        }
    return report


def ranges(lines):
    out, start, prev = [], None, None
    for n in lines:
        if start is None:
            start = prev = n
        elif n == prev + 1:
            prev = n
        else:
            out.append((start, prev))
            start = prev = n
    if start is not None:
        out.append((start, prev))
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def percent(entry):
    total = len(entry["executed"]) + len(entry["missing"])
    return 100.0 * len(entry["executed"]) / total if total else 100.0


def print_report(report):
    for name, entry in report.items():
        total = len(entry["executed"]) + len(entry["missing"])
        print(f"{name}: {len(entry['executed'])}/{total} lines, {percent(entry):.1f}%")
        if entry["missing"]:
            print(f"  never executed: {ranges(entry['missing'])}")
    print("\nNote: code run in subprocesses (for example main() via tools/jochi-loop) is not "
          "traced and appears uncovered.")


def totals(report):
    executed = sum(len(entry["executed"]) for entry in report.values())
    missing = sum(len(entry["missing"]) for entry in report.values())
    return executed, missing


def compare(report, baseline):
    """Regressions vs a saved baseline, tolerant of code moving between modules.

    Line numbers shift when code is extracted, so the exact-line and per-module checks apply
    only to modules whose executable-line count is unchanged. Package-wide, the percentage
    must not drop and the number of never-executed lines must not grow.
    """
    regressions = []
    for name, old in baseline.items():
        new = report.get(name)
        if new is None:
            continue
        if len(old["executed"]) + len(old["missing"]) != len(new["executed"]) + len(new["missing"]):
            continue
        if percent(new) < percent(old):
            regressions.append(f"{name}: {percent(old):.1f}% -> {percent(new):.1f}%")
        lost = sorted(set(old["executed"]) & set(new["missing"]))
        if lost:
            regressions.append(f"{name}: no longer executed: {ranges(lost)}")

    old_exec, old_missing = totals(baseline)
    new_exec, new_missing = totals(report)
    old_pct = 100.0 * old_exec / (old_exec + old_missing) if old_exec + old_missing else 100.0
    new_pct = 100.0 * new_exec / (new_exec + new_missing) if new_exec + new_missing else 100.0
    if new_pct < old_pct:
        regressions.append(f"package: {old_pct:.1f}% -> {new_pct:.1f}%")
    if new_missing > old_missing:
        regressions.append(f"package: never-executed lines grew {old_missing} -> {new_missing}")
    return regressions


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--save", metavar="PATH", help="write per-module results as JSON")
    parser.add_argument("--compare", metavar="PATH", help="exit non-zero if coverage regressed vs. saved JSON")
    args = parser.parse_args()
    # Resolve before chdir into the scratch directory so relative paths mean what the caller typed.
    save_path = Path(args.save).resolve() if args.save else None
    compare_path = Path(args.compare).resolve() if args.compare else None

    baseline = None
    if compare_path:
        try:
            baseline = json.loads(compare_path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            sys.exit(f"dev/coverage: cannot read baseline {args.compare}: {exc}")

    # Run from a scratch directory so stray output cannot land in the repo.
    with tempfile.TemporaryDirectory(prefix="jochi-coverage-") as scratch:
        import os
        os.chdir(scratch)
        report = measure()

    print_report(report)
    if save_path:
        save_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        print(f"saved {args.save}")
    if baseline is not None:
        regressions = compare(report, baseline)
        if regressions:
            print("\nCoverage regressions:")
            for line in regressions:
                print(f"  {line}")
            return 1
        print("\nNo coverage regressions.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
