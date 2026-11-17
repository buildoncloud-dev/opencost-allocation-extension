#!/usr/bin/env python3
"""Run the full offline verification suite for the extension pack.

No cluster and no AWS account are required. Terraform is only formatted and
optionally validated; this script never plans or applies.
"""

from __future__ import annotations

import argparse
import csv
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(command: list[str], cwd: Path = ROOT) -> tuple[int, str]:
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    process = subprocess.run(command, cwd=str(cwd), capture_output=True, text=True, env=env)
    return process.returncode, (process.stdout or "") + (process.stderr or "")


def tail(text: str, lines: int = 25) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--terraform", action="store_true", help="Also run terraform init -backend=false and validate.")
    args = parser.parse_args()

    steps: list[tuple[str, str, str]] = []

    def record(name: str, code: int, output: str, success_note: str = "") -> None:
        if code == 0:
            steps.append((name, "PASS", success_note or tail(output, 1)))
        else:
            steps.append((name, "FAIL", tail(output, 25)))

    code, output = run([sys.executable, "-m", "compileall", "-q", "scripts", "tests"])
    record("python compile", code, output, "scripts and tests compile")

    code, output = run([sys.executable, "scripts/check_baseline.py"])
    if output.strip().startswith("SKIP"):
        steps.append(("baseline unchanged", "SKIP", tail(output, 1)))
    else:
        record("baseline unchanged", code, output, tail(output, 1))

    code, output = run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"])
    record("unit tests", code, output, tail(output, 1))

    code, output = run([sys.executable, "scripts/render_budget_rules.py", "--check"])
    record("budget artifacts current", code, output, tail(output, 1))

    code, output = run([sys.executable, "scripts/validate_assets.py"])
    record("asset validation", code, output, tail(output, 1))

    with tempfile.TemporaryDirectory(prefix="opencost-ext-") as temp:
        out_csv = Path(temp) / "rightsize.csv"
        out_md = Path(temp) / "rightsize.md"
        code, output = run(
            [
                sys.executable,
                "scripts/rightsize_7d.py",
                "--usage",
                "data/synthetic/prom_usage_7d.json",
                "--requests",
                "data/synthetic/workloads_requests.json",
                "--prices",
                "pricing/price-list.yaml",
                "--out",
                str(out_csv),
                "--markdown",
                str(out_md),
            ]
        )
        note = tail(output, 1)
        if code == 0:
            try:
                with out_csv.open(encoding="utf-8", newline="") as handle:
                    rows = list(csv.DictReader(handle))
                note = f"{len(rows)} rows, {out_md.stat().st_size} bytes markdown"
            except OSError as exc:
                code = 1
                note = f"cannot read report output: {exc}"
        record("rightsizing on synthetic data", code, output, note)

    terraform = shutil.which("terraform")
    if not terraform:
        steps.append(("terraform fmt", "SKIP", "terraform not installed"))
    else:
        code, output = run([terraform, "fmt", "-check", "-recursive"], cwd=ROOT / "terraform" / "reconciliation")
        record("terraform fmt", code, output, "formatting clean")
        if args.terraform:
            code, output = run([terraform, "init", "-backend=false", "-input=false"], cwd=ROOT / "terraform" / "reconciliation")
            if code != 0:
                steps.append(("terraform validate", "SKIP", "init failed; provider may be unavailable offline"))
            else:
                code, output = run([terraform, "validate"], cwd=ROOT / "terraform" / "reconciliation")
                record("terraform validate", code, output, "configuration valid")

    width = max(len(name) for name, _, _ in steps)
    failed = 0
    print("\nVerification")
    print("-" * (width + 12))
    for name, status, note in steps:
        print(f"{name:<{width}}  {status:<4}  {note}")
        if status == "FAIL":
            failed += 1
    print("-" * (width + 12))
    print(f"{len(steps) - failed}/{len(steps)} steps passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
