"""Rules migratevet applies to each SQL statement."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from .model import Finding
from .parser import Statement, top_level_words

RULE_IDS = (
    "drop-table",
    "truncate",
    "drop-column",
    "drop-constraint",
    "drop-index",
    "delete-without-where",
    "update-without-where",
    "not-null-no-default",
    "volatile-default",
    "set-not-null",
    "alter-column-type",
    "rename-column",
    "fk-not-valid",
    "disable-rls",
    "create-index-not-concurrent",
    "create-index-blocking",
    "grant-all",
    "insert-without-columns",
    "dml-without-transaction",
    "no-lock-timeout",
)

RULE_SEVERITY: Dict[str, str] = {
    "drop-table": "high",
    "truncate": "high",
    "drop-column": "high",
    "drop-constraint": "medium",
    "drop-index": "low",
    "delete-without-where": "high",
    "update-without-where": "high",
    "not-null-no-default": "high",
    "volatile-default": "medium",
    "set-not-null": "medium",
    "alter-column-type": "medium",
    "rename-column": "medium",
    "fk-not-valid": "medium",
    "disable-rls": "medium",
    "create-index-not-concurrent": "medium",
    "create-index-blocking": "medium",
    "grant-all": "medium",
    "insert-without-columns": "low",
    "dml-without-transaction": "low",
    "no-lock-timeout": "low",
}

_DDL_START = re.compile(
    r"^\s*(ALTER|CREATE|DROP|TRUNCATE|RENAME|GRANT|REVOKE)\b", re.IGNORECASE
)
_DML_START = re.compile(r"^\s*(INSERT|UPDATE|DELETE|MERGE)\b", re.IGNORECASE)
_TX_WORD = re.compile(
    r"^\s*(BEGIN|COMMIT|ROLLBACK|START\s+TRANSACTION|END)\b", re.IGNORECASE
)
_VOLATILE = re.compile(
    r"\bDEFAULT\s+(?:\(?\s*)?(now\s*\(|current_timestamp|clock_timestamp\s*\(|"
    r"statement_timestamp\s*\(|random\s*\(|uuid_generate_v\d\s*\(|"
    r"gen_random_uuid\s*\(|timeofday\s*\()",
    re.IGNORECASE,
)
_NOT_NULL = re.compile(r"\bNOT\s+NULL\b", re.IGNORECASE)
_DEFAULT = re.compile(r"\bDEFAULT\b", re.IGNORECASE)
_IF_NOT_EXISTS = re.compile(r"\bIF\s+NOT\s+EXISTS\b", re.IGNORECASE)


@dataclass(frozen=True)
class Analysis:
    dialect: str
    has_dml: bool
    has_ddl: bool
    has_transaction: bool
    has_lock_timeout: bool
    findings: List[Finding]


def mask_strings(text: str) -> str:
    """Blank out single-quoted string literals so keywords inside them do not match."""
    out: List[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "'":
            j = i + 1
            while j < n:
                if text[j] == "'":
                    if j + 1 < n and text[j + 1] == "'":
                        j += 2
                        continue
                    break
                j += 1
            out.append("''")
            i = j + 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def detect_dialect(sql: str) -> str:
    upper = sql.upper()
    if "AUTO_INCREMENT" in upper or "ENGINE=" in upper or "ALGORITHM=" in upper:
        return "mysql"
    if "PRAGMA " in upper or "AUTOINCREMENT" in upper:
        return "sqlite"
    return "postgres"


def _finding(
    rule: str, message: str, stmt: Statement, path: str, subject: str = ""
) -> Finding:
    return Finding(
        rule=rule,
        severity=RULE_SEVERITY[rule],
        message=message,
        path=path,
        line=stmt.line,
        statement=stmt.index + 1,
        subject=subject,
    )


def _split_alter(text: str) -> Tuple[str, str]:
    """Return (table name, remainder after the table name)."""
    rest = re.sub(r"^\s*ALTER\s+TABLE\s+", "", text, flags=re.IGNORECASE)
    rest = re.sub(r"^\s*IF\s+EXISTS\s+", "", rest, flags=re.IGNORECASE)
    rest = re.sub(r"^\s*ONLY\s+", "", rest, flags=re.IGNORECASE)
    match = re.match(r'(\S+)', rest)
    if not match:
        return "", ""
    name = match.group(1)
    return name, rest[match.end():]


def _alter_findings(
    stmt: Statement, path: str, dialect: str
) -> List[Finding]:
    findings: List[Finding] = []
    text = mask_strings(stmt.text)
    table, rest = _split_alter(text)
    subject = table.strip('"`[]')

    def add(rule: str, message: str) -> None:
        findings.append(_finding(rule, message, stmt, path, subject))

    if re.search(r"\bDROP\s+COLUMN\b", rest, re.IGNORECASE):
        add(
            "drop-column",
            f"ALTER TABLE {subject} drops a column; old application code and "
            "rollback will break once the data is gone",
        )
    elif re.search(
        r"(?:^|,)\s*DROP\s+(?!CONSTRAINT\b|DEFAULT\b|NOT\s+NULL\b)[\"`\[\w]",
        rest,
        re.IGNORECASE,
    ):
        add(
            "drop-column",
            f"ALTER TABLE {subject} drops a column; old application code and "
            "rollback will break once the data is gone",
        )

    if re.search(r"\bDROP\s+CONSTRAINT\b", rest, re.IGNORECASE):
        add(
            "drop-constraint",
            f"ALTER TABLE {subject} drops a constraint; data that breaks the "
            "invariant can no longer be stopped at the database",
        )

    if re.search(r"\bDISABLE\s+ROW\s+LEVEL\s+SECURITY\b", rest, re.IGNORECASE):
        add(
            "disable-rls",
            f"ALTER TABLE {subject} disables row level security; every row "
            "becomes readable by any role with table access",
        )

    if re.search(r"\bADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?", rest, re.IGNORECASE):
        # Look only at the ADD ... action chunks so DEFAULTs of other actions
        # are not mixed in.
        for chunk in re.split(r",(?![^(]*\))", rest):
            if not re.match(r"\s*ADD\b", chunk, re.IGNORECASE):
                continue
            if re.search(r"\b(CONSTRAINT|PRIMARY\s+KEY|UNIQUE|FOREIGN\s+KEY|CHECK|INDEX)\b", chunk, re.IGNORECASE):
                continue
            if _NOT_NULL.search(chunk) and not _DEFAULT.search(chunk):
                add(
                    "not-null-no-default",
                    f"ADD COLUMN ... NOT NULL without a DEFAULT on {subject} "
                    "fails on any table that already has rows",
                )
            if dialect in ("postgres", "auto") and _VOLATILE.search(chunk):
                add(
                    "volatile-default",
                    f"ADD COLUMN on {subject} uses a volatile DEFAULT; on older "
                    "PostgreSQL this rewrites the whole table under an ACCESS EXCLUSIVE lock",
                )

    if re.search(
        r"\bALTER\s+(?:COLUMN\s+)?[\"`\[\w]+\s+SET\s+NOT\s+NULL\b", rest, re.IGNORECASE
    ):
        add(
            "set-not-null",
            f"ALTER COLUMN ... SET NOT NULL on {subject} scans the whole table "
            "while holding an ACCESS EXCLUSIVE lock; validate a CHECK first",
        )

    if re.search(
        r"\bALTER\s+(?:COLUMN\s+)?[\"`\[\w]+\s+(?:SET\s+DATA\s+)?TYPE\b", rest, re.IGNORECASE
    ) or re.search(r"\bMODIFY\s+(?:COLUMN\s+)?[\"`\[\w]+", rest, re.IGNORECASE):
        add(
            "alter-column-type",
            f"changing a column type on {subject} rewrites the table and blocks "
            "reads and writes for the duration",
        )

    renames_column = re.search(
        r"\bRENAME\s+(?:COLUMN\s+)?(?!TO\b)[\"`\[\w]+\s+TO\b", rest, re.IGNORECASE
    ) or re.search(
        r"\bCHANGE\s+(?:COLUMN\s+)?[\"`\[\w]+\s+[\"`\[\w]+", rest, re.IGNORECASE
    )
    if renames_column:
        add(
            "rename-column",
            f"renaming a column on {subject} breaks the previous release that "
            "is still running during the deploy",
        )

    if re.search(r"\bFOREIGN\s+KEY\b", rest, re.IGNORECASE) and not re.search(
        r"\bNOT\s+VALID\b", rest, re.IGNORECASE
    ):
        if dialect in ("postgres", "auto"):
            add(
                "fk-not-valid",
                f"ADD FOREIGN KEY on {subject} validates every existing row while "
                "locking both tables; add it NOT VALID and VALIDATE CONSTRAINT later",
            )

    return findings


def analyse_statement(stmt: Statement, path: str, dialect: str) -> List[Finding]:
    findings: List[Finding] = []
    text = mask_strings(stmt.text)
    words = top_level_words(text)
    head = words[0] if words else ""
    flat = " ".join(text.split())
    subject = ""

    def add(rule: str, message: str, subj: str = "") -> None:
        findings.append(_finding(rule, message, stmt, path, subj or subject))

    if head == "DROP" and len(words) > 1 and words[1] == "TABLE":
        name = _object_name(flat, r"DROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?")
        add(
            "drop-table",
            f"DROP TABLE {name} permanently deletes the table and its rows; "
            "check that a backup exists and the rollback path is written down",
            name,
        )
    elif head == "DROP" and len(words) > 1 and words[1] == "INDEX":
        name = _object_name(flat, r"DROP\s+INDEX\s+(?:CONCURRENTLY\s+)?(?:IF\s+EXISTS\s+)?")
        add(
            "drop-index",
            f"DROP INDEX {name} removes an index; queries and constraints that "
            "relied on it may turn into sequential scans",
            name,
        )
    elif head == "TRUNCATE":
        name = _object_name(flat, r"TRUNCATE\s+(?:TABLE\s+)?(?:ONLY\s+)?")
        add(
            "truncate",
            f"TRUNCATE {name} empties the table and cannot be rolled back once committed",
            name,
        )
    elif head == "DELETE":
        if "WHERE" not in words:
            name = _object_name(flat, r"DELETE\s+FROM\s+(?:ONLY\s+)?")
            add(
                "delete-without-where",
                f"DELETE FROM {name} has no WHERE clause; every row in the table is removed",
                name,
            )
    elif head == "UPDATE":
        if "WHERE" not in words:
            name = _object_name(flat, r"UPDATE\s+(?:ONLY\s+)?")
            add(
                "update-without-where",
                f"UPDATE {name} has no WHERE clause; every row in the table is overwritten",
                name,
            )
    elif head == "ALTER" and len(words) > 1 and words[1] == "TABLE":
        findings.extend(_alter_findings(stmt, path, dialect))
    elif head == "CREATE":
        is_index = "INDEX" in words[:3]
        unique = len(words) > 1 and words[1] == "UNIQUE"
        idx = words.index("INDEX") if is_index else -1
        if is_index and idx != -1:
            name = _object_name(flat, r"CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:CONCURRENTLY\s+)?(?:IF\s+NOT\s+EXISTS\s+)?")
            concurrent = "CONCURRENTLY" in words
            if dialect in ("postgres", "auto") and not concurrent:
                add(
                    "create-index-not-concurrent",
                    f"CREATE INDEX {name} blocks writes to the table until it "
                    "finishes; use CREATE INDEX CONCURRENTLY",
                    name,
                )
            if dialect == "mysql":
                has_algorithm = "ALGORITHM" in words
                has_lock = "LOCK" in words
                if not (has_algorithm and has_lock):
                    add(
                        "create-index-blocking",
                        f"CREATE INDEX {name} takes a metadata lock in MySQL; "
                        "add ALGORITHM=INPLACE, LOCK=NONE",
                        name,
                    )
        _ = unique
    elif head == "GRANT" and len(words) > 1 and words[1] == "ALL":
        add(
            "grant-all",
            "GRANT ALL gives every privilege on the object, including ownership-level "
            "rights the role does not need",
        )
    elif head == "INSERT":
        if re.match(r"^\s*INSERT\s+(?:OR\s+\w+\s+)?INTO\s+\S+\s*(?:\([^)]*\)\s*)?VALUES\b", text, re.IGNORECASE):
            if not re.match(r"^\s*INSERT\s+(?:OR\s+\w+\s+)?INTO\s+\S+\s*\(", text, re.IGNORECASE):
                name = _object_name(flat, r"INSERT\s+(?:OR\s+\w+\s+)?INTO\s+")
                add(
                    "insert-without-columns",
                    f"INSERT INTO {name} without a column list breaks when the "
                    "table's column order changes",
                    name,
                )

    return findings


def _object_name(flat: str, prefix_pattern: str) -> str:
    match = re.match(prefix_pattern, flat, re.IGNORECASE)
    if not match:
        return ""
    rest = flat[match.end():]
    name = rest.split()[0] if rest.split() else ""
    return name.strip('"`[];')


def analyse(sql: str, path: str, dialect: str = "auto") -> Analysis:
    from .parser import split_statements

    if dialect == "auto":
        dialect = detect_dialect(sql)

    statements = split_statements(sql)
    findings: List[Finding] = []
    has_dml = False
    has_ddl = False
    has_tx = False
    has_lock_timeout = False

    for stmt in statements:
        masked = mask_strings(stmt.text)
        if _DML_START.match(masked):
            has_dml = True
        if _DDL_START.match(masked):
            has_ddl = True
        if _TX_WORD.match(masked):
            has_tx = True
        if re.search(r"\bSET\s+(?:LOCAL\s+)?lock_timeout\b", masked, re.IGNORECASE):
            has_lock_timeout = True
        findings.extend(analyse_statement(stmt, path, dialect))

    if has_dml and not has_tx:
        findings.append(
            Finding(
                rule="dml-without-transaction",
                severity=RULE_SEVERITY["dml-without-transaction"],
                message="the file changes data without BEGIN/COMMIT; a failure "
                "halfway leaves the data partially migrated",
                path=path,
                line=1,
                statement=0,
                subject=path,
            )
        )

    if dialect in ("postgres", "auto") and (has_ddl or has_dml) and not has_lock_timeout:
        findings.append(
            Finding(
                rule="no-lock-timeout",
                severity=RULE_SEVERITY["no-lock-timeout"],
                message="no SET lock_timeout before the migration; a waiting DDL "
                "statement queues every query behind it",
                path=path,
                line=1,
                statement=0,
                subject=path,
            )
        )

    return Analysis(
        dialect=dialect,
        has_dml=has_dml,
        has_ddl=has_ddl,
        has_transaction=has_tx,
        has_lock_timeout=has_lock_timeout,
        findings=findings,
    )


def run_rules(
    sql: str, path: str, dialect: str = "auto"
) -> Tuple[List[Finding], Analysis]:
    analysis = analyse(sql, path, dialect)
    return analysis.findings, analysis


def sort_findings(findings: Sequence[Finding]) -> List[Finding]:
    from .model import severity_rank

    return sorted(
        findings,
        key=lambda f: (-severity_rank(f.severity), f.path, f.line, f.rule),
    )
