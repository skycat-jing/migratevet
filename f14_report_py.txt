"""Text and JSON rendering for migratevet."""

from __future__ import annotations

import json
from typing import Dict, List

from .model import Finding, Report, severity_rank

SEVERITY_TAG = {"high": "HIGH", "medium": "MED", "low": "LOW"}


def render_text(report: Report, findings: List[Finding]) -> str:
    lines: List[str] = []
    if not findings:
        lines.append(f"migratevet: no findings in {report.files_scanned} file(s)")
        return "\n".join(lines)

    by_path: Dict[str, List[Finding]] = {}
    for finding in findings:
        by_path.setdefault(finding.path, []).append(finding)

    for path in sorted(by_path):
        lines.append("")
        lines.append(path)
        for finding in by_path[path]:
            tag = SEVERITY_TAG.get(finding.severity, finding.severity.upper())
            where = f"stmt {finding.statement}" if finding.statement else "file"
            lines.append(f"  {tag:<4} line {finding.line:<5} {where:<10} {finding.rule}")
            lines.append(f"       {finding.message}")

    lines.append("")
    lines.append(
        f"summary: {report.count('high')} high, {report.count('medium')} medium, "
        f"{report.count('low')} low in {report.files_scanned} file(s)"
    )
    return "\n".join(lines)


def render_json(report: Report, findings: List[Finding]) -> str:
    payload = {
        "files_scanned": report.files_scanned,
        "dialect": report.dialect,
        "summary": {
            "high": report.count("high"),
            "medium": report.count("medium"),
            "low": report.count("low"),
        },
        "findings": [f.as_dict() for f in findings],
    }
    return json.dumps(payload, indent=2)


def exit_code(report: Report, fail_on: str) -> int:
    ranks = {"low": 1, "medium": 2, "high": 3}
    threshold = ranks.get(fail_on, 3)
    for finding in report.findings:
        if ranks.get(finding.severity, 0) >= threshold:
            return 1
    return 0
