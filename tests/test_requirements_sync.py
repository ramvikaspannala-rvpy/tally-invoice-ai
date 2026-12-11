"""requirements.txt and pyproject.toml must list the same pinned packages (Vercel reads one, pip reads the other)."""
import sys
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class SyncTests(unittest.TestCase):
    def test_dependency_lists_match(self):
        req = {l.strip() for l in (ROOT / "requirements.txt").read_text().splitlines() if l.strip() and not l.startswith("#")}
        deps = set(tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["dependencies"])
        self.assertEqual(req, deps)

    def test_all_pinned(self):
        for line in (ROOT / "requirements.txt").read_text().splitlines():
            if line.strip():
                self.assertIn("==", line, f"{line} is not pinned")

    def test_vercel_entrypoint_and_function_key_agree(self):
        import json
        entry = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["vercel"]["entrypoint"]
        module = entry.split(":")[0].replace(".", "/") + ".py"
        cfg = json.loads((ROOT / "vercel.json").read_text())
        self.assertIn(module, cfg["functions"])
        self.assertTrue((ROOT / module).exists())
        self.assertTrue((ROOT / "public" / "index.html").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
