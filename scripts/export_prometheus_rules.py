#!/usr/bin/env python3
"""Export PrometheusRule CRDs to plain rule files for promtool.

`promtool check rules` expects a top-level `groups:` key. A Kubernetes
PrometheusRule puts the same content under `spec.groups`, so promtool rejects the
CRD as-is. This script unwraps it without changing the rules.

    python scripts/export_prometheus_rules.py --out-dir .verify-tmp/promtool
    promtool check rules .verify-tmp/promtool/*.yaml
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "kubernetes")
    parser.add_argument("--out-dir", type=Path, default=ROOT / ".verify-tmp" / "promtool")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    exported = 0
    for path in sorted(args.source.glob("**/*.yaml")):
        try:
            docs = [doc for doc in yaml.safe_load_all(path.read_text(encoding="utf-8")) if doc]
        except yaml.YAMLError as exc:
            print(f"error: {path}: {exc}", file=sys.stderr)
            return 2
        for doc in docs:
            if doc.get("kind") != "PrometheusRule":
                continue
            groups = (doc.get("spec") or {}).get("groups")
            if not groups:
                print(f"error: {path}: PrometheusRule has no spec.groups", file=sys.stderr)
                return 2
            name = (doc.get("metadata") or {}).get("name", f"rules-{exported}")
            out = args.out_dir / f"{name}.yaml"
            out.write_text(
                yaml.safe_dump({"groups": groups}, sort_keys=False, width=1000),
                encoding="utf-8",
                newline="\n",
            )
            print(f"Wrote {out} ({len(groups)} groups)")
            exported += 1

    if not exported:
        print("error: no PrometheusRule documents found", file=sys.stderr)
        return 2
    print(f"Exported {exported} rule file(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
