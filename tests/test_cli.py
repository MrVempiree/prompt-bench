"""Tests for the prompt-bench CLI (flag handling, env-only API key)."""

import unittest

from prompt_bench.cli import main


class TestCliApiKey(unittest.TestCase):
    def test_api_key_flag_is_rejected(self):
        """There is deliberately no --api-key flag: keys on the command
        line land in shell history, so argparse must reject it."""
        with self.assertRaises(SystemExit) as ctx:
            main(["run", "cases.yaml", "--provider", "openai",
                  "--api-key", "sk-test"])
        self.assertEqual(ctx.exception.code, 2)

    def test_list_scorers_runs(self):
        self.assertEqual(main(["list-scorers"]), 0)


if __name__ == "__main__":
    unittest.main()
