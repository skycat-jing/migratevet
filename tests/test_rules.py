import unittest

from migratevet.rules import RULE_IDS, analyse, detect_dialect, mask_strings, run_rules


def rules_of(sql, dialect="postgres", path="m.sql"):
    analysis = analyse(sql, path, dialect)
    return [f.rule for f in analysis.findings]


class DestructiveTests(unittest.TestCase):
    def test_drop_table(self):
        self.assertIn("drop-table", rules_of("DROP TABLE users;"))

    def test_drop_table_if_exists(self):
        self.assertIn("drop-table", rules_of('DROP TABLE IF EXISTS "users";'))

    def test_truncate(self):
        self.assertIn("truncate", rules_of("TRUNCATE TABLE sessions;"))

    def test_delete_with_where_is_fine(self):
        found = rules_of("DELETE FROM sessions WHERE expired_at < now();")
        self.assertNotIn("delete-without-where", found)

    def test_delete_without_where(self):
        self.assertIn("delete-without-where", rules_of("DELETE FROM sessions;"))

    def test_delete_where_in_subquery_only_is_flagged(self):
        sql = "DELETE FROM t WHERE id IN (SELECT id FROM old)"
        self.assertNotIn("delete-without-where", rules_of(sql))
        sql2 = "DELETE FROM t USING (SELECT id FROM old) o"
        self.assertIn("delete-without-where", rules_of(sql2))

    def test_update_without_where(self):
        self.assertIn("update-without-where", rules_of("UPDATE users SET active = false;"))

    def test_update_with_where_is_fine(self):
        self.assertNotIn(
            "update-without-where", rules_of("UPDATE users SET active = false WHERE id = 1;")
        )

    def test_where_word_in_string_does_not_count(self):
        sql = "UPDATE users SET note = 'WHERE clause'"
        self.assertIn("update-without-where", rules_of(sql))

    def test_drop_index(self):
        self.assertIn("drop-index", rules_of("DROP INDEX idx_old;"))


class AlterTests(unittest.TestCase):
    def test_drop_column(self):
        self.assertIn("drop-column", rules_of("ALTER TABLE users DROP COLUMN legacy;"))

    def test_drop_column_without_column_keyword(self):
        self.assertIn("drop-column", rules_of("ALTER TABLE users DROP legacy;"))

    def test_drop_constraint_is_not_drop_column(self):
        found = rules_of("ALTER TABLE users DROP CONSTRAINT users_pk;")
        self.assertIn("drop-constraint", found)
        self.assertNotIn("drop-column", found)

    def test_drop_default_is_not_drop_column(self):
        found = rules_of("ALTER TABLE users ALTER COLUMN a DROP DEFAULT;")
        self.assertNotIn("drop-column", found)

    def test_add_not_null_without_default(self):
        found = rules_of("ALTER TABLE users ADD COLUMN phone text NOT NULL;")
        self.assertIn("not-null-no-default", found)

    def test_add_not_null_with_default_is_fine(self):
        found = rules_of("ALTER TABLE users ADD COLUMN phone text NOT NULL DEFAULT '';")
        self.assertNotIn("not-null-no-default", found)

    def test_add_nullable_column_is_fine(self):
        self.assertNotIn(
            "not-null-no-default", rules_of("ALTER TABLE users ADD COLUMN phone text;")
        )

    def test_volatile_default(self):
        found = rules_of(
            "ALTER TABLE users ADD COLUMN created_at timestamptz NOT NULL DEFAULT now();"
        )
        self.assertIn("volatile-default", found)

    def test_random_default(self):
        found = rules_of("ALTER TABLE users ADD COLUMN token uuid DEFAULT gen_random_uuid();")
        self.assertIn("volatile-default", found)

    def test_constant_default_is_fine(self):
        found = rules_of("ALTER TABLE users ADD COLUMN score int DEFAULT 0;")
        self.assertNotIn("volatile-default", found)

    def test_set_not_null(self):
        found = rules_of("ALTER TABLE users ALTER COLUMN phone SET NOT NULL;")
        self.assertIn("set-not-null", found)

    def test_drop_not_null_is_fine(self):
        found = rules_of("ALTER TABLE users ALTER COLUMN phone DROP NOT NULL;")
        self.assertNotIn("set-not-null", found)

    def test_alter_column_type(self):
        found = rules_of("ALTER TABLE users ALTER COLUMN age TYPE bigint;")
        self.assertIn("alter-column-type", found)

    def test_alter_column_type_using(self):
        found = rules_of(
            "ALTER TABLE users ALTER COLUMN age TYPE bigint USING age::bigint;"
        )
        self.assertIn("alter-column-type", found)

    def test_mysql_modify_column(self):
        found = rules_of(
            "ALTER TABLE users MODIFY COLUMN age bigint;", dialect="mysql"
        )
        self.assertIn("alter-column-type", found)

    def test_rename_column(self):
        found = rules_of("ALTER TABLE users RENAME COLUMN name TO full_name;")
        self.assertIn("rename-column", found)

    def test_mysql_change_column(self):
        found = rules_of(
            "ALTER TABLE users CHANGE COLUMN name full_name varchar(80);", dialect="mysql"
        )
        self.assertIn("rename-column", found)

    def test_rename_table_is_not_rename_column(self):
        found = rules_of("ALTER TABLE users RENAME TO accounts;")
        self.assertNotIn("rename-column", found)

    def test_fk_without_not_valid(self):
        found = rules_of(
            "ALTER TABLE orders ADD CONSTRAINT fk FOREIGN KEY (user_id) REFERENCES users (id);"
        )
        self.assertIn("fk-not-valid", found)

    def test_fk_not_valid_is_fine(self):
        found = rules_of(
            "ALTER TABLE orders ADD CONSTRAINT fk FOREIGN KEY (user_id) "
            "REFERENCES users (id) NOT VALID;"
        )
        self.assertNotIn("fk-not-valid", found)

    def test_disable_rls(self):
        found = rules_of("ALTER TABLE users DISABLE ROW LEVEL SECURITY;")
        self.assertIn("disable-rls", found)

    def test_multiple_actions_in_one_statement(self):
        sql = (
            "ALTER TABLE users "
            "ADD COLUMN a int, "
            "DROP COLUMN b, "
            "ALTER COLUMN c SET NOT NULL;"
        )
        found = rules_of(sql)
        self.assertIn("drop-column", found)
        self.assertIn("set-not-null", found)

    def test_not_null_on_added_column_with_constant_default(self):
        sql = "ALTER TABLE users ADD COLUMN flag boolean NOT NULL DEFAULT false;"
        found = rules_of(sql)
        self.assertNotIn("not-null-no-default", found)
        self.assertNotIn("volatile-default", found)


class IndexAndGrantTests(unittest.TestCase):
    def test_create_index_not_concurrent(self):
        found = rules_of("CREATE INDEX idx ON users (email);")
        self.assertIn("create-index-not-concurrent", found)

    def test_create_index_concurrently_is_fine(self):
        found = rules_of("CREATE INDEX CONCURRENTLY idx ON users (email);")
        self.assertNotIn("create-index-not-concurrent", found)

    def test_unique_index_concurrently(self):
        found = rules_of("CREATE UNIQUE INDEX CONCURRENTLY idx ON users (email);")
        self.assertNotIn("create-index-not-concurrent", found)

    def test_mysql_index_needs_algorithm_and_lock(self):
        found = rules_of("CREATE INDEX idx ON users (email);", dialect="mysql")
        self.assertIn("create-index-blocking", found)
        found = rules_of(
            "CREATE INDEX idx ON users (email) ALGORITHM=INPLACE LOCK=NONE;",
            dialect="mysql",
        )
        self.assertNotIn("create-index-blocking", found)

    def test_grant_all(self):
        self.assertIn("grant-all", rules_of("GRANT ALL ON orders TO app;"))
        self.assertIn("grant-all", rules_of("GRANT ALL PRIVILEGES ON orders TO app;"))

    def test_grant_select_is_fine(self):
        self.assertNotIn("grant-all", rules_of("GRANT SELECT ON orders TO app;"))

    def test_insert_without_columns(self):
        found = rules_of("INSERT INTO users VALUES (1, 'a');")
        self.assertIn("insert-without-columns", found)

    def test_insert_with_columns_is_fine(self):
        found = rules_of("INSERT INTO users (id, name) VALUES (1, 'a');")
        self.assertNotIn("insert-without-columns", found)


class FileLevelTests(unittest.TestCase):
    def test_dml_without_transaction(self):
        found = rules_of("UPDATE users SET a = 1 WHERE id = 2;")
        self.assertIn("dml-without-transaction", found)

    def test_dml_inside_transaction_is_fine(self):
        found = rules_of("BEGIN; UPDATE users SET a = 1 WHERE id = 2; COMMIT;")
        self.assertNotIn("dml-without-transaction", found)

    def test_no_lock_timeout(self):
        found = rules_of("ALTER TABLE users ADD COLUMN a int;")
        self.assertIn("no-lock-timeout", found)

    def test_lock_timeout_set_is_fine(self):
        found = rules_of("SET LOCAL lock_timeout = '5s'; ALTER TABLE users ADD COLUMN a int;")
        self.assertNotIn("no-lock-timeout", found)

    def test_mysql_has_no_lock_timeout_rule(self):
        found = rules_of("ALTER TABLE users ADD COLUMN a int;", dialect="mysql")
        self.assertNotIn("no-lock-timeout", found)

    def test_clean_file_has_no_findings(self):
        sql = (
            "BEGIN;\n"
            "SET LOCAL lock_timeout = '5s';\n"
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_seen timestamptz;\n"
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx ON users (last_seen);\n"
            "COMMIT;\n"
        )
        self.assertEqual(rules_of(sql), [])

    def test_severity_is_set_for_every_rule(self):
        from migratevet.rules import RULE_SEVERITY

        self.assertEqual(set(RULE_SEVERITY), set(RULE_IDS))


class HelperTests(unittest.TestCase):
    def test_mask_strings(self):
        self.assertEqual(mask_strings("a 'x' b"), "a '' b")
        self.assertEqual(mask_strings("'it''s'"), "''")

    def test_detect_dialect(self):
        self.assertEqual(detect_dialect("CREATE TABLE t (id INT AUTO_INCREMENT)"), "mysql")
        self.assertEqual(detect_dialect("PRAGMA journal_mode"), "sqlite")
        self.assertEqual(detect_dialect("SELECT 1"), "postgres")

    def test_run_rules_returns_analysis(self):
        findings, analysis = run_rules("DROP TABLE x;", "a.sql", "postgres")
        self.assertTrue(analysis.has_ddl)
        self.assertFalse(analysis.has_transaction)
        self.assertTrue(any(f.rule == "drop-table" for f in findings))

    def test_statement_index_and_line(self):
        sql = "SELECT 1;\nDROP TABLE x;"
        analysis = analyse(sql, "a.sql", "postgres")
        hit = [f for f in analysis.findings if f.rule == "drop-table"][0]
        self.assertEqual(hit.line, 2)
        self.assertEqual(hit.statement, 2)
        self.assertEqual(hit.subject, "x")


if __name__ == "__main__":
    unittest.main()

