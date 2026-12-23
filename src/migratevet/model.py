"""Data structures shared by the parser, rules and reporters."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

SEVERITY_ORDER = {"low": 1, "medium": 2, "high": 3}


def severity_rank(name: str) -> int:
    return SEVERITY_ORDER.get(name, 0)


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str
    message: str
    path: str
    line: int
    statement: int = 0
    subject: str = ""

    def as_dict(self) -> dict:
        return {
            "rule": self.rule,
            "severity": self.severity,
            "message": self.message,
            "path": self.path,
            "line": self.line,
            "statement": self.statement,
            "subject": self.subject,
        }


@dataclass
class Report:
    findings: List[Finding]
    files_scanned: int
    dialect: str = "auto"

    def sorted_findings(self) -> List[Finding]:
        return sorted(
            self.findings,
            key=lambda f: (-severity_rank(f.severity), f.path, f.line, f.rule),
        )

    def count(self, severity: str) -> int:
        return sum(1 for f in self.findings if f.severity == severity)

    @property
    def worst(self) -> Optional[str]:
        if not self.findings:
            return None
        return max((f.severity for f in self.findings), key=severity_rank)
