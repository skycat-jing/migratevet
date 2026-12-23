"""Split a SQL migration file into statements, keeping line numbers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List

_DOLLAR_RE = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*\$|\$\$")


@dataclass(frozen=True)
class Statement:
    text: str
    line: int
    index: int


def _quote_end(sql: str, start: int, quote: str) -> int:
    """Return the index just past the closing quote, or len(sql)."""
    i = start + 1
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "\\" and quote == "'" and i + 1 < n:
            i += 2
            continue
        if ch == quote:
            if i + 1 < n and sql[i + 1] == quote:
                i += 2
                continue
            return i + 1
        i += 1
    return n


def split_statements(sql: str) -> List[Statement]:
    """Split SQL on top-level semicolons.

    Comments are dropped, quoted strings and identifiers are copied through
    verbatim, and PostgreSQL dollar-quoted bodies (``$$ ... $$``) are kept
    together as part of the statement that contains them.
    """
    statements: List[Statement] = []
    buf: List[str] = []
    line = 1
    start_line = 1
    started = False
    i = 0
    n = len(sql)

    def begin() -> None:
        nonlocal started, start_line
        if not started:
            started = True
            start_line = line

    while i < n:
        ch = sql[i]

        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            newline = sql.find("\n", i)
            if newline == -1:
                break
            buf.append(" ")
            i = newline
            continue

        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            end = sql.find("*/", i + 2)
            if end == -1:
                line += sql[i:].count("\n")
                i = n
            else:
                line += sql[i:end + 2].count("\n")
                i = end + 2
            buf.append(" ")
            continue

        if ch in ("'", '"', "`"):
            begin()
            end = _quote_end(sql, i, ch)
            chunk = sql[i:end]
            line += chunk.count("\n")
            buf.append(chunk)
            i = end
            continue

        if ch == "$":
            match = _DOLLAR_RE.match(sql, i)
            if match:
                tag = match.group(0)
                end = sql.find(tag, match.end())
                if end == -1:
                    chunk = sql[i:]
                    i = n
                else:
                    chunk = sql[i:end + len(tag)]
                    i = end + len(tag)
                begin()
                line += chunk.count("\n")
                buf.append(chunk)
                continue

        if ch == ";":
            text = "".join(buf).strip()
            if text:
                statements.append(
                    Statement(text=text, line=start_line, index=len(statements))
                )
            buf = []
            started = False
            i += 1
            continue

        if ch == "\n":
            line += 1
            buf.append(ch)
            i += 1
            continue

        if not ch.isspace():
            begin()
        buf.append(ch)
        i += 1

    text = "".join(buf).strip()
    if text:
        statements.append(
            Statement(text=text, line=start_line, index=len(statements))
        )
    return statements


def top_level_words(text: str) -> List[str]:
    """Upper-cased words at parenthesis depth zero, ignoring quoted text."""
    words: List[str] = []
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in ("'", '"', "`"):
            i = _quote_end(text, i, ch)
            continue
        if ch == "(":
            depth += 1
            i += 1
            continue
        if ch == ")":
            depth = max(0, depth - 1)
            i += 1
            continue
        if ch.isalpha() or ch == "_":
            j = i
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            if depth == 0:
                words.append(text[i:j].upper())
            i = j
            continue
        i += 1
    return words
