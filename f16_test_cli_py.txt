import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from migratevet.cli import main


class CliTests(unittest.TestCase):
    def run_cli(self, args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(args)
        return code, out.getvalue(), err.getvalue()

    def write(self, text, name="001.sql"):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        self.addCleanup(os.unlink, path)
        return path

    def test_clean_file_exits_zero(self):
        path = self.write(
            "BEGIN;\nSET LOCAL lock_timeout = '5s';\n"
            "ALTER TABLE users ADD COLUMN a int;\nCOMMIT;\n"
        )
        code, out, _ = self.run_cli([path])
        self.assertEqual(code, 0)
        self.assertIn("no findings", out)

    def test_high_finding_exits_one(self):
        path = self.write("DROP TABLE users;")
        code, out, _ = self.run_cli([path])
        self.assertEqual(code, 1)
        self.assertIn("drop-table", out)

    def test_fail_on_never(self):
        path = self.write("DROP TABLE users;")
        code, _, _ = self.run_cli([path, "--fail-on", "never"])
        self.assertEqual(code, 0)

    def test_fail_on_low(self):
        path = self.write("BEGIN;\nSET LOCAL lock_timeout = '5s';\n"
                          "UPDATE users SET a = 1 WHERE id = 1;\nCOMMIT;\n")
        code, _, _ = self.run_cli([path, "--fail-on", "low"])
        self.assertEqual(code, 0)

    def test_json_format(self):
        path = self.write("DROP TABLE users;")
        code, out, _ = self.run_cli([path, "--format", "json"])
        payload = json.loads(out)
        self.assertEqual(payload["files_scanned"], 1)
        self.assertEqual(payload["dialect"], "postgres")
        self.assertTrue(any(f["rule"] == "drop-table" for f in payload["findings"]))

    def test_missing_file_exits_two(self):
        code, _, err = self.run_cli(["/nonexistent/nope.sql"])
        self.assertEqual(code, 2)
        self.assertIn("cannot read", err)

    def test_directory_scan(self):
        path = self.write("DROP TABLE users;", "002_drop.sql")
        code, out, _ = self.run_cli([os.path.dirname(path), "--fail-on", "never"])
        self.assertEqual(code, 0)
        self.assertIn("drop-table", out)

    def test_list_rules(self):
        code, out, _ = self.run_cli(["--list-rules"])
        self.assertEqual(code, 0)
        self.assertIn("drop-table", out)
        self.assertIn("high", out)

    def test_dialect_flag(self):
        path = self.write("ALTER TABLE t ADD COLUMN a int;")
        code, out, _ = self.run_cli([path, "--dialect", "mysql", "--fail-on", "never"])
        self.assertNotIn("no-lock-timeout", out)

    def test_statement_number_in_output(self):
        path = self.write("SELECT 1;\nDROP TABLE users;")
        _, out, _ = self.run_cli([path, "--fail-on", "never"])
        self.assertIn("stmt 2", out)


if __name__ == "__main__":
    unittest.main()
