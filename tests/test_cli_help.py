"""Every command-line entry point answers `--help` with a short usage and writes nothing, and refuses an option it does not know.

Entry points are found by walking `plugins/`, `scripts/` and `bootstrap/` (a file with a `__main__` guard, `argparse` or `sys.argv`),
so a new script is covered without being listed here. A managed tool (`managed_files.json`) runs from its copy in a new-format
project, in a project turned back into the pre-0.14 format, and outside any project; every other script runs in place from an
empty folder. A write is a file or folder whose size or modification time changed, so a rewrite with the same bytes counts.
"Short" is checked in the source: a one-line literal description, one line of help per option and subcommand, no epilog.
Fixtures live in the OS temp folder and the per-computer sync state in a temp `SYNC_STATE_HOME`; no research files are touched.
"""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "plugins" / "research-writing" / "skills" / "new-manuscript"
PY = [sys.executable, "-X", "utf8", "-B"]
SOURCE_ROOTS = ("plugins", "scripts", "bootstrap")

os.environ.setdefault("SYNC_STATE_HOME", tempfile.mkdtemp(prefix="cli-help-state-"))   # shared with suites imported earlier
STATE = Path(os.environ["SYNC_STATE_HOME"])

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_format_migration import fmt, to_legacy  # noqa: E402

MANAGED = {m["src"]: m["dst"].replace("{tools_dir}", "tools")
           for m in json.loads((SKILL / "managed_files.json").read_text(encoding="utf-8"))["files"]}
ARG_ERROR = {"check_sync.py": 3, "new_pending.py": 1, "new_record.py": 1, "guard_write.py": 1}   # tools where 2 has another meaning; the rest exit 2
HELP_MAX, DESCRIPTION_MAX = 100, 200
SUBCOMMANDS = re.compile(r"\{([^{}\s]+)\}\s+\.\.\.")


def entry_points():
    found = []
    for top in SOURCE_ROOTS:
        for f in sorted((ROOT / top).rglob("*.py")):
            if "__pycache__" not in f.parts:
                text = f.read_text(encoding="utf-8")
                if "__main__" in text or "argparse" in text or "sys.argv" in text:
                    found.append(f)
    return found


def run(script, *args, cwd):
    return subprocess.run(PY + [str(script)] + [str(a) for a in args], cwd=str(cwd), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=120)


def snapshot(*roots):
    out = {}
    for root in roots:
        for d, dirs, files in os.walk(root):
            dirs[:] = [x for x in dirs if x not in ("__pycache__", ".git")]
            for name in dirs + files:
                st = os.stat(os.path.join(d, name))
                out[os.path.join(d, name)] = (st.st_size if name in files else -1, st.st_mtime_ns)
    return out


def project(scratch: Path, name: str) -> Path:
    """A new project with one completion record."""
    p = scratch / name
    r = run(SKILL / "init_manuscript.py", p, "--name", "Help sample " + name, cwd=scratch)
    assert r.returncode == 0, r.stdout + r.stderr
    body = scratch / (name + "_record.md")
    body.write_text("# E? — sample\n\n**Completed** 2026-01-01\n**Target** `manuscript_src/ch1.md`\n**Status** confirmed\n\nBody.\n",
                    encoding="utf-8")
    r = run(p / "tools" / "new_record.py", body, cwd=p)
    assert r.returncode == 0, r.stdout + r.stderr
    return p


class CliHelp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = Path(tempfile.mkdtemp(prefix="cli-help-"))
        cls.empty = cls.scratch / "empty"
        cls.empty.mkdir()
        cls.new = project(cls.scratch, "new")
        cls.old = project(cls.scratch, "old")
        to_legacy(cls.old)
        assert fmt(cls.new) == "en" and fmt(cls.old) == "ko", (fmt(cls.new), fmt(cls.old))
        cls.bare = cls.scratch / "bare"
        for part in ("tools", "hooks"):
            shutil.copytree(SKILL / part, cls.bare / part, ignore=shutil.ignore_patterns("__pycache__"))
        cls.entries = entry_points()
        cls.watched = [cls.scratch, STATE] + [ROOT / top for top in SOURCE_ROOTS]

    def places(self, f: Path):
        """[(label, script to run, working folder)]"""
        rel = f.relative_to(SKILL).as_posix() if SKILL in f.parents else None
        if rel in MANAGED:
            return [("new project", self.new / MANAGED[rel], self.new), ("old-format project", self.old / MANAGED[rel], self.old),
                    ("outside a project", self.bare / rel, self.empty)]
        return [("in place", f, self.empty)]

    def quiet(self, script, *args, cwd):
        """Runs the script and fails when it left a traceback or changed any watched file or folder."""
        before = snapshot(*self.watched)
        r = run(script, *args, cwd=cwd)
        after = snapshot(*self.watched)
        self.assertNotIn("Traceback", r.stderr, r.stderr)
        self.assertEqual(sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k)), [], "it wrote")
        return r

    def help_of(self, script, prefix, cwd):
        r = self.quiet(script, *prefix, "--help", cwd=cwd)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.lstrip().lower().startswith("usage:"), r.stdout[:300] + r.stderr[:300])
        for names in SUBCOMMANDS.findall(r.stdout.split("\n\n")[0]):
            for name in names.split(","):
                with self.subTest(subcommand=" ".join(prefix + [name])):
                    self.help_of(script, prefix + [name], cwd)

    def test_entry_points_are_found(self):
        names = {f.name for f in self.entries}
        self.assertTrue(self.entries, "no entry point found")
        self.assertTrue({Path(src).name for src in MANAGED if not Path(src).name.startswith("_")} <= names, names)

    def test_help_is_a_usage_and_writes_nothing(self):
        for f in self.entries:
            for label, script, cwd in self.places(f):
                with self.subTest(script=f.name, where=label):
                    self.help_of(script, [], cwd)

    def test_an_unknown_option_is_refused_and_writes_nothing(self):
        for f in self.entries:
            for label, script, cwd in self.places(f):
                with self.subTest(script=f.name, where=label):
                    r = self.quiet(script, "--no-such-option", cwd=cwd)
                    self.assertEqual(r.returncode, ARG_ERROR.get(f.name, 2), r.stdout + r.stderr)

    def literal(self, node, limit, where):
        """A string written in place, on one line — an f-string counts by its literal parts."""
        if isinstance(node, ast.Attribute) and node.attr == "SUPPRESS":
            return
        parts = node.values if isinstance(node, ast.JoinedStr) else [node]
        self.assertTrue(all(isinstance(p, ast.FormattedValue) or (isinstance(p, ast.Constant) and isinstance(p.value, str))
                            for p in parts), where + " — not a string written in place")
        text = "".join(p.value for p in parts if isinstance(p, ast.Constant))
        self.assertTrue(text.strip(), where + " — empty")
        self.assertNotIn("\n", text, where)
        self.assertLessEqual(len(text), limit, where + " — %d characters" % len(text))

    def test_help_text_is_short(self):
        for f in self.entries:
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call):
                    continue
                name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
                kw = {k.arg: k.value for k in node.keywords}
                where = "%s:%d" % (f.relative_to(ROOT).as_posix(), node.lineno)
                with self.subTest(where=where):
                    if name in ("add_argument", "add_parser"):
                        self.assertIn("help", kw, where + " — no help")
                        self.literal(kw["help"], HELP_MAX, where)
                    if name in ("ArgumentParser", "add_parser"):
                        self.assertNotIn("epilog", kw, where)
                        hidden = isinstance(kw.get("add_help"), ast.Constant) and kw["add_help"].value is False
                        if name == "ArgumentParser" and not hidden:
                            self.assertIn("description", kw, where + " — no description")
                        if "description" in kw:
                            self.literal(kw["description"], DESCRIPTION_MAX, where)


class CheckTargets(unittest.TestCase):
    def test_an_empty_list_ends_with_its_count(self):
        p = project(Path(tempfile.mkdtemp(prefix="cli-help-targets-")), "targets")
        r = run(p / "tools" / "index_records.py", "--check-targets", cwd=p)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(": 0", r.stdout)
        for line in r.stdout.splitlines():
            self.assertFalse(line.rstrip().endswith("—"), line)


if __name__ == "__main__":
    unittest.main()
