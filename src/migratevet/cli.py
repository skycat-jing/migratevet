"""Command line entry point for migratevet."""

from __future__ import annotations

import argparse
import glob
import os
import sys
from typing import List

from .model import Report
from .report import exit_code, render_json, render_text
from .rules import RULE_IDS, RULE_SEVERITY, analyse

DEFAULT_PATTERNS = (
    "*.sql",
    "migrations/*.sql",
    "migrations/**/*.sql",
    "db/migrate/*.sql",
    "db/migrations/*.sql",
)


def expand_targets(targets: List[str]) -> List[str]:
    paths: List[str] = []
    for target in targets:
        if os.path.isdir(target):
            for pattern in DEFAULT_PATTERNS:
                paths.extend(glob.glob(os.path.join(target, pattern), recursive=True))
            continue
        matched = glob.glob(target)
        paths.extend(matched if matched else [target])
    unique: List[str] = []
    for path in paths:
        if path not in unique:
            unique.append(path)
    return sorted(unique)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="migratevet",
        description=(
            "Static review of SQL migration files: destructive statements, "
            "locking DDL, unsafe column changes and overly broad grants."
        ),
    )
    parser.add_argument(
        "targets",
        nargs="*",
        default=["."],
        help="SQL files or directories to scan (default: current directory)",
    )
    parser.add_argument(
        "--dialect",
        choices=("auto", "postgres", "mysql", "sqlite"),
        default="auto",
        help="SQL dialect (default: auto)",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="output format (default: text)",
    )
    parser.add_argument(
        "--fail-on",
        choices=("low", "medium", "high", "never"),
        default="high",
        help="lowest severity that makes the exit code 1 (default: high)",
    )
    parser.add_argument(
        "--list-rules",
        action="store_true",
        help="print every rule id and its severity, then exit",
    )
    return parser


def main(argv: List[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.list_rules:
        for rule in RULE_IDS:
            print(f"{rule:<28} {RULE_SEVERITY[rule]}")
        return 0

    paths = expand_targets(args.targets)
    if not paths:
        print("migratevet: no SQL files found", file=sys.stderr)
        return 2

    all_findings = []
    scanned = 0
    dialects: List[str] = []
    for path in paths:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                sql = handle.read()
        except OSError as exc:
            print(f"migratevet: cannot read {path}: {exc}", file=sys.stderr)
            continue
        scanned += 1
        analysis = analyse(sql, path, args.dialect)
        all_findings.extend(analysis.findings)
        dialects.append(analysis.dialect)

    if scanned == 0:
        print("migratevet: no readable SQL files", file=sys.stderr)
        return 2

    report = Report(findings=all_findings, files_scanned=scanned)
    report.dialect = dialects[0] if len(set(dialects)) == 1 else "mixed"
    findings = report.sorted_findings()

    if args.format == "json":
        print(render_json(report, findings))
    else:
        print(render_text(report, findings))

    if args.fail_on == "never":
        return 0
    return exit_code(report, args.fail_on)


if __name__ == "__main__":
    raise SystemExit(main())
