#!/usr/bin/env python3
"""Verify that the baseline finops-eks-poc files were not modified.

The hashes were captured when the extension was built. If the baseline changes,
this fails loudly instead of silently invalidating the compatibility notes in
BASELINE.md. A missing baseline is reported as SKIP, not a failure, so the pack
can be reviewed standalone.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT.parent / "finops-eks-poc"

HASHES = {
    "README.md": "3629ca0e00af4ff4506936ebf2dd2c686270fb03e8ea0c36e877aaecd4733f96",
    "STATUS.md": "308201d8803a9e1f7661f7b8b9586d032cfa6654d6d02e2814851d274ebb3e78",
    "docs/01-cost-allocation.md": "b968e20e94e8e948c98f4985411b9b9cfa312403401cf2223638565373cafbec",
    "docs/assumptions.md": "2ff05b748b180785d5a96945cf5641d70c3444934ff5f6d0575376e462bab9a9",
    "kubernetes/opencost/helm-values.yaml": "b4dd0bec6533f086784a1c48d233c26ccc7cc832eb1600542141be3bffe73121",
    "kubernetes/opencost/recording-rules.yaml": "5a5dab27ed3afaa5ff1ea6815131a2c3e8c18472224271f975036b334ceeda70",
    "kubernetes/opencost/servicemonitor.yaml": "5514e3b71d7c4e137de861f5e0fecaefa2ee3672383b8677c62034974073c859",
    "kubernetes/labels/namespaces.yaml": "ab301a9bec14e4f2f653922f65ef271de5bdec4680c05732eaa14509d4e94531",
    "dashboards/README.md": "25ca1f4a321de17a7519785824cedd53404d37261a21b0a10362dfc4be1c3248",
    "dashboards/namespace-showback.json": "d2560ba3f48a532d1297877febc25d4600c6c776b0cec6019c07927789de2435",
    "scripts/rightsize_report.py": "b51208ae1a2d03b13b749e1d801a62130bcf219919fd0608a91e1b3c7b584121",
    "scripts/savings_estimate.py": "f76125cbd1c9fad774a2c935102ab3451f2c4d7f3af94e8fa2025fbb83a4029d",
    "terraform/modules/cur-athena/main.tf": "6301cbe2c1e2c0ec2026392cb1665e37e936b5df214f8f95ace612d5b9c59e9b",
    "terraform/modules/cur-athena/variables.tf": "514d771bf4d33c64ffcbe0a362071eb291c3f5119630b00999b95bcd0bfb71de",
    "Makefile": "b3a604271bf04c0e85a121be42a761da639a3531f5b635f0e98a774adcb341ff",
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    if not BASELINE.exists():
        print(f"SKIP: baseline not present at {BASELINE}")
        return 0

    missing = []
    changed = []
    for relative, expected in HASHES.items():
        path = BASELINE / relative
        if not path.exists():
            missing.append(relative)
        elif digest(path) != expected:
            changed.append(relative)

    if missing or changed:
        print("FAIL: baseline drift detected")
        for relative in missing:
            print(f"  missing: {relative}")
        for relative in changed:
            print(f"  changed: {relative}")
        print("Update BASELINE.md and the compatibility notes before relying on this pack.")
        return 1

    print(f"PASS: {len(HASHES)} baseline files unchanged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
