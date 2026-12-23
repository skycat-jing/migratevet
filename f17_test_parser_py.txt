import unittest

from migratevet.parser import split_statements, top_level_words


class SplitTests(unittest.TestCase):
    def test_splits_on_semicolon(self):
        stmts = split_statements("SELECT 1; SELECT 2;")
        self.assertEqual([s.text for s in stmts], ["SELECT 1", "SELECT 2"])
        self.assertEqual([s.index for s in stmts], [0, 1])

    def test_keeps_line_numbers(self):
        sql = "-- header\n\nSELECT 1;\n\nSELECT 2;\n"
        stmts = split_statements(sql)
        self.assertEqual(stmts[0].line, 3)
        self.assertEqual(stmts[1].line, 5)

    def test_semicolon_in_string_is_not_a_split(self):
        stmts = split_statements("INSERT INTO t VALUES ('a;b'); SELECT 1;")
        self.assertEqual(len(stmts), 2)
        self.assertIn("'a;b'", stmts[0].text)

    def test_doubled_quote_inside_string(self):
        stmts = split_statements("SELECT 'it''s; fine'; SELECT 2;")
        self.assertEqual(len(stmts), 2)

    def test_dollar_quoted_body_is_one_statement(self):
        sql = (
            "CREATE FUNCTION f() RETURNS void AS $$\n"
            "BEGIN\n"
            "  PERFORM 1;\n"
            "END;\n"
            "$$ LANGUAGE plpgsql;\n"
            "SELECT 1;"
        )
        stmts = split_statements(sql)
        self.assertEqual(len(stmts), 2)
        self.assertIn("PERFORM 1", stmts[0].text)
        self.assertEqual(stmts[1].line, 6)

    def test_named_dollar_tag(self):
        sql = "SELECT $body$ a; b $body$; SELECT 2;"
        stmts = split_statements(sql)
        self.assertEqual(len(stmts), 2)

    def test_line_comment_with_semicolon(self):
        stmts = split_statements("SELECT 1; -- drop; this\nSELECT 2;")
        self.assertEqual(len(stmts), 2)

    def test_block_comment_with_semicolon(self):
        stmts = split_statements("SELECT 1; /* a; b */ SELECT 2;")
        self.assertEqual(len(stmts), 2)

    def test_unterminated_string_still_returns_statement(self):
        stmts = split_statements("SELECT 'abc")
        self.assertEqual(len(stmts), 1)

    def test_trailing_statement_without_semicolon(self):
        stmts = split_statements("SELECT 1;\nSELECT 2")
        self.assertEqual(len(stmts), 2)
        self.assertEqual(stmts[1].text, "SELECT 2")

    def test_empty_input(self):
        self.assertEqual(split_statements("  \n -- nothing\n"), [])

    def test_top_level_words_skip_subquery_words(self):
        words = top_level_words("DELETE FROM t WHERE id IN (SELECT id FROM x)")
        self.assertIn("WHERE", words)
        self.assertNotIn("SELECT", words)

    def test_top_level_words_skip_strings(self):
        words = top_level_words("UPDATE t SET note = 'WHERE clause'")
        self.assertNotIn("WHERE", words)


if __name__ == "__main__":
    unittest.main()
