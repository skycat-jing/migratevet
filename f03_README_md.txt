# migratevet

Static review for SQL migration files. It reads the SQL you are about to run
and flags the statements that delete data, block a production table or break
the previous release of the application. No database connection, no SQL
engine, standard library only.

## What it looks for

| Rule id | Severity | Meaning |
| --- | --- | --- |
| `drop-table` | high | `DROP TABLE` deletes the table and every row in it. |
| `truncate` | high | `TRUNCATE` empties the table and cannot be rolled back after commit. |
| `drop-column` | high | `ALTER TABLE ... DROP COLUMN` removes data the old release still reads. |
| `delete-without-where` | high | `DELETE` with no top-level `WHERE` removes every row. |
| `update-without-where` | high | `UPDATE` with no top-level `WHERE` overwrites every row. |
| `not-null-no-default` | high | `ADD COLUMN ... NOT NULL` without a `DEFAULT` fails on a table that has rows. |
| `drop-constraint` | medium | `DROP CONSTRAINT` removes an invariant the database was enforcing. |
| `volatile-default` | medium | `ADD COLUMN` with a volatile `DEFAULT` (`now()`, `random()`, `gen_random_uuid()`): full rewrite on older PostgreSQL. |
| `set-not-null` | medium | `SET NOT NULL` scans the whole table under an `ACCESS EXCLUSIVE` lock. |
| `alter-column-type` | medium | Changing a column type rewrites the table and blocks reads and writes. |
| `rename-column` | medium | A renamed column breaks the release that is still running. |
| `fk-not-valid` | medium | `ADD FOREIGN KEY` without `NOT VALID` validates every row while locking both tables. |
| `disable-rls` | medium | `DISABLE ROW LEVEL SECURITY` opens every row to any role with table access. |
| `create-index-not-concurrent` | medium | `CREATE INDEX` without `CONCURRENTLY` blocks writes (PostgreSQL). |
| `create-index-blocking` | medium | MySQL `CREATE INDEX` without `ALGORITHM=INPLACE, LOCK=NONE` takes a metadata lock. |
| `grant-all` | medium | `GRANT ALL` hands over every privilege on the object. |
| `drop-index` | low | `DROP INDEX` may turn queries into sequential scans. |
| `insert-without-columns` | low | `INSERT ... VALUES` without a column list breaks when column order changes. |
| `dml-without-transaction` | low | The file changes data without `BEGIN`/`COMMIT`. |
| `no-lock-timeout` | low | No `SET lock_timeout` before the migration (PostgreSQL). |

The parser splits statements on top-level semicolons, skips comments, and keeps
quoted strings, quoted identifiers and PostgreSQL dollar-quoted bodies
(`$$ ... $$`, `$tag$ ... $tag$`) intact. Keywords inside string literals do not
count, so `SET note = 'WHERE clause'` is still an `UPDATE` without a `WHERE`.

## Install

```console
$ pip install .
```

or run it straight from the source tree:

```console
$ PYTHONPATH=src python3 -m migratevet --help
```

## Usage

```console
$ migratevet                      # scan the current directory
$ migratevet migrations/          # a directory
$ migratevet db/migrations/001_add_orders.sql
$ migratevet . --format json
$ migratevet . --fail-on medium
$ migratevet . --dialect mysql
```

A directory target is expanded with these patterns:

```
*.sql
migrations/*.sql
migrations/**/*.sql
db/migrate/*.sql
db/migrations/*.sql
```

Options:

- `--dialect auto|postgres|mysql|sqlite` — default `auto`, guessed from the SQL.
- `--format text|json` — default `text`.
- `--fail-on low|medium|high|never` — lowest severity that makes the exit code 1.
  Default `high`, so advisory findings alone do not break a build.
- `--list-rules` — print every rule id with its severity and exit.

Exit codes: `0` clean or below threshold, `1` a finding at or above the
threshold, `2` no readable file.

## Example

`examples/001_add_orders.sql`:

```sql
CREATE TABLE orders (
    id serial PRIMARY KEY,
    user_id integer NOT NULL,
    total numeric(10, 2) NOT NULL DEFAULT 0
);

ALTER TABLE users ADD COLUMN last_seen timestamptz NOT NULL DEFAULT now();

CREATE INDEX idx_orders_user ON orders (user_id);

ALTER TABLE orders ADD CONSTRAINT orders_user_fk
    FOREIGN KEY (user_id) REFERENCES users (id);
```

`examples/002_cleanup.sql`:

```sql
DELETE FROM sessions;
UPDATE users SET active = false;
DROP TABLE legacy_events;
GRANT ALL ON orders TO app;
```

```console
$ PYTHONPATH=src python3 -m migratevet examples --fail-on never
```

```

examples/001_add_orders.sql
  MED  line 8     stmt 2     volatile-default
       ADD COLUMN on users uses a volatile DEFAULT; on older PostgreSQL this rewrites the whole table under an ACCESS EXCLUSIVE lock
  MED  line 10    stmt 3     create-index-not-concurrent
       CREATE INDEX idx_orders_user blocks writes to the table until it finishes; use CREATE INDEX CONCURRENTLY
  MED  line 12    stmt 4     fk-not-valid
       ADD FOREIGN KEY on orders validates every existing row while locking both tables; add it NOT VALID and VALIDATE CONSTRAINT later
  LOW  line 1     file       no-lock-timeout
       no SET lock_timeout before the migration; a waiting DDL statement queues every query behind it

examples/002_cleanup.sql
  HIGH line 1     stmt 1     delete-without-where
       DELETE FROM sessions has no WHERE clause; every row in the table is removed
  HIGH line 2     stmt 2     update-without-where
       UPDATE users has no WHERE clause; every row in the table is overwritten
  HIGH line 3     stmt 3     drop-table
       DROP TABLE legacy_events permanently deletes the table and its rows; check that a backup exists and the rollback path is written down
  MED  line 4     stmt 4     grant-all
       GRANT ALL gives every privilege on the object, including ownership-level rights the role does not need
  LOW  line 1     file       dml-without-transaction
       the file changes data without BEGIN/COMMIT; a failure halfway leaves the data partially migrated
  LOW  line 1     file       no-lock-timeout
       no SET lock_timeout before the migration; a waiting DDL statement queues every query behind it

summary: 3 high, 4 medium, 3 low in 3 file(s)
```

The run without `--fail-on never` exits `1` because of the `high` findings.

`examples/003_good.sql` is the same work done in a safe order and produces no
findings:

```sql
BEGIN;
SET LOCAL lock_timeout = '5s';
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_seen timestamptz;
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_orders_user ON orders (user_id);
ALTER TABLE orders
    ADD CONSTRAINT orders_user_fk FOREIGN KEY (user_id) REFERENCES users (id) NOT VALID;
COMMIT;
```

JSON output:

```json
{
  "files_scanned": 3,
  "dialect": "postgres",
  "summary": {
    "high": 3,
    "medium": 4,
    "low": 3
  },
  "findings": [
    {
      "rule": "delete-without-where",
      "severity": "high",
      "message": "DELETE FROM sessions has no WHERE clause; every row in the table is removed",
      "path": "examples/002_cleanup.sql",
      "line": 1,
      "statement": 1,
      "subject": "sessions"
    }
  ]
}
```

## In CI

```yaml
- name: Review migrations
  run: |
    pip install .
    migratevet db/migrations --fail-on high
```

## What it does not do

- It does not connect to a database or check that the SQL is valid. It matches
  statement shapes.
- It does not know your table sizes or row counts. A finding is a policy
  warning, not a measurement of lock time.
- It does not parse every dialect feature; triggers, stored procedure bodies
  and vendor-specific `ALTER` forms outside the rules above pass through.
- It does not replace a backup or a rollback plan.

## Layout

```
src/migratevet/
  model.py    Finding, Report
  parser.py   statement splitting, quotes, dollar quotes, top-level words
  rules.py    the rule functions and per-file analysis
  report.py   text and JSON rendering, exit codes
  cli.py      argument parsing and file discovery
tests/
  test_parser.py  test_rules.py  test_cli.py
```

## Development

```console
$ PYTHONPATH=src python3 -m unittest discover -s tests
```

## License

MIT. See `LICENSE`.
