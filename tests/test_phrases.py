"""Phrase table, phrase check, phrasebook and digest (`papertool.py phrases` and `phrase-check`).

Every library here is made up at run time in the OS temp folder: invented sentences, ASCII names except where a
test needs a Korean or NFD name. The table tests need numpy and are skipped, visibly, where it is not installed;
the message a missing numpy gives is tested everywhere by hiding the module.
"""
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unicodedata
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "plugins" / "paper-index" / "skills" / "paper-search"
TOOL = SKILL / "papertool.py"
HAS_NUMPY = importlib.util.find_spec("numpy") is not None
needs_numpy = unittest.skipUnless(HAS_NUMPY, "numpy is not installed — the phrase table is not built here")

FILLER = " ".join("Filler sentence number %d keeps this made-up paper above the length threshold of the corpus." % i
                  for i in range(70))


def paper(body, headings=True):
    """A made-up paper: title block, sections and a reference list (or plain paragraphs without headings)."""
    if not headings:
        return body + "\n\n" + FILLER + "\n"
    return ("A made-up title for a test\nA. Author\n\nAbstract\n\nThe abstract of this made-up paper is short.\n\n"
            "1. Introduction\n\nThe introduction opens the made-up paper with general remarks.\n\n"
            "2. Experimental\n\nThe samples were prepared in the usual way for this test.\n\n"
            "3. Results and discussion\n\n" + body + "\n\n" + FILLER + "\n\n"
            "4. Conclusions\n\nThe conclusions close the made-up paper.\n\n"
            "References\n\n[1] A. Author, B. Writer, J. Test. 12 (2001) 345.\n[2] C. Third, Proc. Conf. 3 (2002) 67.\n")


BODIES = {
    "alpha.pdf": "As shown in Fig. 2, the grey layer grew thicker after the long hold. The Zr2Xe5 layer was needle-like in shape.",
    "beta.pdf": "As shown in Fig. 5, the grey layer grew thicker with time. The Hf3Kr2 layer was needle like near the edge.",
    "gamma.pdf": "As shown in Figure 1, the grey layer grew thicker at the corner. This differs from the earlier report. "
                 "The Zr2Xe5 layer was absent there.",
    "delta.pdf": "The grey layer grew thicker in every sample. The reﬂow profile was kept the same.",
    "offtopic.pdf": "As shown in Fig. 9, the grey layer grew thicker here too, in a paper about something else.",
}
ROWS = [
    ("alpha.pdf", "2019", "Alpha", ["Main topic"], "10.1234/alpha.1"),
    ("beta.pdf", "2021", "Beta", ["Main topic", "Side topic"], ""),
    ("gamma.pdf", "2023", "Gamma", ["Side topic"], "10.1234/gamma.3"),
    ("delta.pdf", "2017", "Delta", ["Side topic"], ""),
    ("offtopic.pdf", "2020", "Other", ["Off topic"], ""),
]
PHRASES = {"exclude_tags": ["Off topic"], "core_tags": ["Main topic"]}
AVOID = """# Avoid list — made up

| Expression | Papers | Why | Instead | Record |
|---|---|---|---|---|
| `needle like` (shape; not `of`) | 0 | different meaning | `acicular` | test |
| `a \\| b` | 0 | grammar error | `c` | test |
| no span in this cell | 0 | x | `later span` | test |
  | `indented, so not a row` | 0 | x | y | test |
| `a ladder of (small) steps` | 0 | not in the literature | `a series of steps` | test |
|`tight`|0|x|y|z|
"""


def run(*args, cwd, env=None):
    return subprocess.run([sys.executable, "-X", "utf8", "-B", str(TOOL)] + [str(a) for a in args], cwd=str(cwd),
                          capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                          timeout=600, env=env)


class Library:
    """A config, an index and a full-text cache in a temp folder; `phrases` is the config block (None: no block)."""

    def __init__(self, phrases=PHRASES, bodies=BODIES, rows=ROWS, preset=None, headings=True):
        self.temp = tempfile.TemporaryDirectory(prefix="phrases-")
        self.root = Path(self.temp.name)
        self.index = self.root / "index"
        (self.index / "_fulltext").mkdir(parents=True)
        (self.root / "library").mkdir()
        index = []
        for i, (rel, year, author, tags, doi) in enumerate(rows, 1):
            txt = rel[:-4] + ".txt"
            text = paper(bodies[rel], headings)
            (self.index / "_fulltext" / txt).write_text(text, encoding="utf-8")
            index.append({"id": "P%03d" % i, "rel": rel, "file": rel, "folder": "(root)", "txt": txt, "year": year, "author": author,
                          "title": "Paper " + rel, "journal": "", "doi": doi, "chars": len(text), "note": "", "tags": tags})
        self.rows = index
        self.write_index()
        cfg = {"name": "made-up", "library": "library", "index_dir": "index", "preset": ""}
        if preset is not None:
            (self.root / "preset.json").write_text(json.dumps(preset), encoding="utf-8")
            cfg["preset"] = "preset.json"
        if phrases is not None:
            cfg["phrases"] = dict(phrases)
        self.cfg = cfg
        self.write_config()
        self.out = self.index / "_phrases"

    def add(self, rel):
        """One more paper in the cache and the index."""
        text = paper("The grey layer grew thicker in the added paper %s." % rel)
        (self.index / "_fulltext" / (rel[:-4] + ".txt")).write_text(text, encoding="utf-8")
        self.rows.append({"id": "P%03d" % (len(self.rows) + 1), "rel": rel, "file": rel, "folder": "(root)", "txt": rel[:-4] + ".txt",
                          "year": "2024", "author": "Added", "title": "Paper " + rel, "journal": "", "doi": "", "chars": len(text),
                          "note": "", "tags": ["Side topic"]})
        self.write_index()

    def write_index(self):
        (self.index / "papers_index.json").write_text(json.dumps(self.rows, ensure_ascii=False), encoding="utf-8")

    def write_config(self):
        (self.root / "paperindex.config.json").write_text(json.dumps(self.cfg, ensure_ascii=False), encoding="utf-8")

    def tool(self, *args, env=None):
        return run("--config", self.root / "paperindex.config.json", *args, cwd=self.root, env=env)

    def table(self, phrase):
        con = sqlite3.connect(self.out / "phrases.sqlite")
        cur = con.execute("SELECT * FROM phrases WHERE phrase = ?", (phrase,))
        row = cur.fetchone()
        out = dict(zip([c[0] for c in cur.description], row)) if row else None
        con.close()
        return out

    def close(self):
        self.temp.cleanup()


class Case(unittest.TestCase):
    def library(self, **kw):
        lib = Library(**kw)
        self.addCleanup(lib.close)
        return lib

    def ok(self, r):
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr, r.stderr)
        return r


@needs_numpy
class Table(Case):
    def test_counts_sections_and_core(self):
        lib = self.library()
        r = self.ok(lib.tool("phrases"))
        self.assertIn("In the corpus | **4** (core 2)", r.stdout)
        self.assertIn("tag 1", r.stdout)
        row = lib.table("grey layer grew thicker")
        self.assertEqual((row["df"], row["count"], row["df_core"], row["n"]), (4, 4, 2, 4))
        self.assertEqual((row["s_res"], row["s_unk"], row["year_med"]), (4, 0, 2019))
        self.assertEqual(lib.table("as shown in")["df"], 3)
        self.assertIsNone(lib.table("as shown in fig #"), "two papers only — `Figure 1` is another token")
        self.assertIsNone(lib.table("differs from"), "a phrase of one paper stays below the threshold")
        self.assertIsNone(lib.table("a. author"), "the reference list and the title block are cut")
        self.assertEqual((lib.table("the <f> layer was")["has_f"], lib.table("the <f> layer was")["df"]), (1, 3))
        self.assertIsNone(lib.table("the zr2xe5 layer was"), "as written, it is in two papers only")
        docs = (lib.out / "documents.csv").read_text(encoding="utf-8-sig")
        self.assertIn("P005,2020,Other,Paper offtopic.pdf,,N,tag,N,7", docs)
        self.assertIn('"abs,intro,exp,res,concl",Y,alpha.txt', docs)

    def test_a_rerun_writes_the_same_rows_in_the_same_order(self):
        lib = self.library()
        self.ok(lib.tool("phrases"))
        con = sqlite3.connect(lib.out / "phrases.sqlite")
        first = con.execute("SELECT * FROM phrases ORDER BY rowid").fetchall()
        con.close()
        self.ok(lib.tool("phrases"))
        con = sqlite3.connect(lib.out / "phrases.sqlite")
        second = con.execute("SELECT * FROM phrases ORDER BY rowid").fetchall()
        con.close()
        self.assertEqual(first, second)
        self.assertEqual(first, sorted(first, key=lambda r: (-r[2], -r[3], r[0])))

    def test_formulas_can_be_switched_off(self):
        lib = self.library(phrases=dict(PHRASES, formulas=False))
        self.ok(lib.tool("phrases"))
        self.assertIsNone(lib.table("the <f> layer was"))

    def test_an_added_abbreviation_does_not_end_a_sentence(self):
        bodies = dict(BODIES, **{"alpha.pdf": "The plate was held at 150 deg. Celsius for a long time in this made-up run."})
        for extra, found in (([], False), (["deg"], True)):
            with self.subTest(abbreviations=extra):
                lib = self.library(bodies=bodies, phrases=dict(PHRASES, min_df=1, abbreviations=extra))
                self.ok(lib.tool("phrases"))
                self.assertEqual(lib.table("deg celsius") is not None, found)

    def test_without_headings_everything_is_unknown_section(self):
        lib = self.library(headings=False)
        self.ok(lib.tool("phrases"))
        row = lib.table("grey layer grew thicker")
        self.assertEqual((row["df"], row["s_unk"], row["s_res"]), (4, 4, 0))

    def test_no_phrases_block_counts_the_whole_library_and_says_so(self):
        lib = self.library(phrases=None)
        r = self.ok(lib.tool("phrases"))
        self.assertIn("no `phrases` block", r.stderr)
        self.assertIn("In the corpus | **5** (core 0)", r.stdout)
        self.assertIn("No seed folder is set", r.stdout)

    def test_an_old_tag_name_in_the_index_matches_the_current_name_in_the_config(self):
        rows = [(rel, y, a, ["비주제" if t == "Off topic" else t for t in tags], doi) for rel, y, a, tags, doi in ROWS]
        preset = {"name": "t", "tags": {"Main topic": ["x"], "Side topic": ["y"], "Off topic": ["z"]}, "renamed": {"비주제": "Off topic"}}
        lib = self.library(rows=rows, preset=preset)
        r = self.ok(lib.tool("phrases"))
        self.assertIn("In the corpus | **4**", r.stdout)
        self.assertNotIn("no paper carries", r.stderr)

    def test_unknown_values_are_warned_about(self):
        lib = self.library(phrases=dict(PHRASES, exclude_tags=["Off topic", "No such tag"], extra=1, min_df="3",
                                        spot_checks=["a key of 0.13.0"]))
        r = self.ok(lib.tool("phrases"))
        for text in ("no paper carries the tag 'No such tag'", "`phrases.extra` is not a known key",
                     "`phrases.spot_checks` is not a known key", "`phrases.min_df` has the wrong type"):
            self.assertIn(text, r.stderr)

    def test_a_small_library_with_an_empty_table_is_warned_about(self):
        two = {k: BODIES[k] for k in ("alpha.pdf", "beta.pdf")}
        lib = self.library(bodies=two, rows=ROWS[:2])
        r = self.ok(lib.tool("phrases"))
        self.assertIn("the table is empty", r.stdout)

    def test_short_missing_and_non_english_papers_are_left_out_with_a_reason(self):
        lib = self.library()
        (lib.index / "_fulltext" / "alpha.txt").unlink()
        lib.rows[1]["chars"] = 100
        (lib.index / "_fulltext" / "gamma.txt").write_text(paper("한글 문장입니다. " * 60), encoding="utf-8")
        lib.write_index()
        r = self.ok(lib.tool("phrases", "--limit", "5"))
        self.assertIn("1 paper(s) have no full-text cache", r.stderr)
        docs = (lib.index / "_phrases_trial" / "documents.csv").read_text(encoding="utf-8-sig")
        for line in ("P001,2019,Alpha,Paper alpha.pdf,,N,missing", "P002,2021,Beta,Paper beta.pdf,,N,short",
                     "P003,2023,Gamma,Paper gamma.pdf,,N,cjk"):
            self.assertIn(line, docs)

    def test_names_in_nfd_and_korean_are_found(self):
        lib = self.library()
        name = unicodedata.normalize("NFD", "한글 논문.txt")
        os.replace(lib.index / "_fulltext" / "delta.txt", lib.index / "_fulltext" / name)
        lib.rows[3]["txt"] = unicodedata.normalize("NFC", name)
        lib.write_index()
        r = self.ok(lib.tool("phrases"))
        self.assertIn("In the corpus | **4** (core 2)", r.stdout)
        self.assertNotIn("no full-text cache", r.stderr)

    def test_output_inside_the_library_the_cache_or_the_plugin_is_refused(self):
        for out in ("../library/phrases", "_fulltext/phrases", str(SKILL / "phrases-out")):
            with self.subTest(out=out):
                lib = self.library(phrases=dict(PHRASES, out=out))
                r = lib.tool("phrases")
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("phrase output folder", r.stderr)
                self.assertFalse((SKILL / "phrases-out").exists())

    def test_papers_named_in_a_list_are_counted_apart(self):
        lib = self.library(phrases=dict(PHRASES, papers_apart="lists/mine.md"))
        (lib.root / "lists").mkdir()
        mine = lib.root / "lists" / "mine.md"
        mine.write_text("# Papers counted apart\n\n| DOI | Note |\n|---|---|\n| `10.1234/ALPHA.1` | the first. |\n\n"
                        "Not indexed yet: https://doi.org/10.1234/none.9.\n", encoding="utf-8")
        r = self.ok(lib.tool("phrases"))
        self.assertIn("`phrases.papers_apart`: no indexed paper has the DOI 10.1234/none.9.", r.stderr)
        self.assertEqual(3, lib.table("grey layer grew thicker")["df"], "alpha is out of the corpus")
        self.assertEqual(1, lib.table("grey layer grew thicker")["df_core"])
        docs = (lib.out / "documents.csv").read_text(encoding="utf-8-sig").splitlines()
        self.assertEqual(["P001", "N", "apart"], [docs[1].split(",")[i] for i in (0, 5, 6)])
        self.assertIn("apart 1, tag 1", (lib.out / "build_summary.md").read_text(encoding="utf-8"))

        r = self.ok(lib.tool("phrase-check", "grey layer grew thicker", "long hold", "no such words"))
        out = r.stdout.split('"')
        shown = {out[i]: out[i + 1] for i in range(1, len(out) - 1, 2)}
        self.assertIn("now  : 3 papers, 3 occurrences (corpus of 3 papers)\n  apart: 1 of 1 papers, 1 occurrences", shown["grey layer grew thicker"])
        self.assertNotIn("Alpha", shown["grey layer grew thicker"], "no example comes from a paper counted apart")
        self.assertIn("now  : 0 papers, 0 occurrences (corpus of 3 papers) — not used in these papers\n", shown["long hold"])
        self.assertNotIn("do not use it", shown["long hold"])
        self.assertIn("apart: 1 of 1 papers, 1 occurrences", shown["long hold"])
        self.assertIn("these papers use it and the corpus hardly does: the writer decides", shown["long hold"])
        self.assertNotIn("the writer decides", shown["grey layer grew thicker"])
        self.assertIn("do not use it", shown["no such words"])
        self.assertIn("apart: 0 of 1 papers, 0 occurrences", shown["no such words"])

        r = self.ok(lib.tool("phrase-check", "needle-like", "no such words", "--scope", "apart"))
        self.assertIn("now  : 1 papers, 1 occurrences (the 1 papers counted apart)", r.stdout)
        self.assertIn("e.g. : [P001 2019 Alpha core apart] The Zr2Xe5 layer was needle-like in shape.", r.stdout)
        self.assertNotIn("do not use it", r.stdout)
        self.assertNotIn("apart:", r.stdout)
        r = self.ok(lib.tool("phrase-check", "needle-like", "--scope", "library"))
        self.assertIn("(every cached paper, 5)", r.stdout)

        self.assertNotIn("has changed since it was built", r.stderr)
        mine.write_text(mine.read_text(encoding="utf-8") + "| 10.1234/gamma.3 | one more |\n", encoding="utf-8")
        r = self.ok(lib.tool("phrase-check", "needle-like"))
        self.assertIn("What the phrase table counts has changed since it was built", r.stderr)
        self.assertIn("apart: 1 of 2 papers", r.stdout)

    def test_a_boilerplate_pattern_of_the_config_leaves_its_sentences_out(self):
        lib = self.library()
        self.ok(lib.tool("phrases"))
        self.assertEqual(4, lib.table("grey layer grew thicker")["df"])
        lib.cfg["phrases"]["boilerplate"] = ["GREY LAYER grew thicker (?:after|with)", "("]
        lib.write_config()
        r = self.ok(lib.tool("phrase-check", "grey layer grew thicker"))
        self.assertIn("What the phrase table counts has changed", r.stderr)
        r = self.ok(lib.tool("phrases"))
        self.assertIn("`phrases.boilerplate`: '(' is not a valid pattern", r.stderr)
        self.assertIsNone(lib.table("grey layer grew thicker"), "two of its four sentences are left out — below min_df")
        self.assertIn("2 sentences by pattern", (lib.out / "build_summary.md").read_text(encoding="utf-8"))

    def test_the_fingerprint_follows_the_counting_rules_of_the_tool(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); from lib import phrases as p; s = dict(p.DEFAULT); "
                "a = p.settings_fingerprint(s); p.RULES += 1; print(a != p.settings_fingerprint(s))")
        r = subprocess.run([sys.executable, "-X", "utf8", "-B", "-c", code, str(SKILL)], capture_output=True, text=True)
        self.assertEqual("True", r.stdout.strip(), r.stderr)


class Check(Case):
    def test_counts_live_without_a_table(self):
        lib = self.library()
        r = self.ok(lib.tool("phrase-check", "needle-like", "differs markedly", "reflow profile", "-n", "1"))
        self.assertIn("No phrase table yet", r.stderr)
        self.assertIn("now  : 2 papers, 2 occurrences (corpus of 4 papers)", r.stdout)
        self.assertIn("now  : 0 papers, 0 occurrences (corpus of 4 papers) — not used in these papers", r.stdout)
        self.assertIn("now  : 1 papers, 1 occurrences", r.stdout, "the query finds the ligature spelling in the cache")
        self.assertIn("e.g. : [P002 2021 Beta core] The Hf3Kr2 layer was needle like near the edge.", r.stdout)

    def test_scope_library_counts_excluded_papers_too(self):
        lib = self.library()
        r = self.ok(lib.tool("phrase-check", "as shown in", "--scope", "library"))
        self.assertIn("now  : 4 papers, 4 occurrences (every cached paper, 5)", r.stdout)

    def test_avoid_lists_are_looked_up_with_the_phrase(self):
        lib = self.library(phrases=dict(PHRASES, avoid_lists=["lists/avoid.md", "lists/older.md", "lists/missing.md", "lists/empty.md"]))
        (lib.root / "lists").mkdir()
        (lib.root / "lists" / "avoid.md").write_text(AVOID, encoding="utf-8")
        (lib.root / "lists" / "older.md").write_bytes("| Phrase | Note |\r\n|---|---|\r\n| `Differs Markedly` | not found |\r\n".encode("utf-8"))
        (lib.root / "lists" / "empty.md").write_text("| Expression | Why |\n|---|---|\n| no span here | x |\n", encoding="utf-8")
        r = self.ok(lib.tool("phrase-check", "needle-like", "differs markedly from", "grey layer", "ladder"))
        out = r.stdout.split('"')
        shown = {out[i]: out[i + 1] for i in range(1, len(out) - 1, 2)}
        self.assertIn("avoid: | `needle like` (shape; not `of`) | 0 | different meaning | `acicular` | test | — lists/avoid.md", shown["needle-like"])
        self.assertIn("avoid: | `Differs Markedly` | not found | — lists/older.md", shown["differs markedly from"])
        self.assertIn("add it to the avoid list `lists/avoid.md`", shown["differs markedly from"])
        self.assertIn("avoid: no row in 4 list(s)", shown["grey layer"])
        self.assertIn("avoid: | `a ladder of (small) steps` | 0 |", shown["ladder"], "part of a listed expression")
        self.assertNotIn("avoid: | `needle like`", shown["ladder"])
        self.assertIn("Avoid list `lists/missing.md` could not be read", r.stderr)
        self.assertIn("Avoid list `lists/empty.md`: no code span found in the first column", r.stderr)
        self.assertNotIn("avoid:", self.ok(self.library().tool("phrase-check", "needle-like")).stdout)

    def test_an_avoid_list_is_read_by_the_rule_of_the_grammar_tool(self):
        lib = self.library()
        (lib.root / "avoid.md").write_text(AVOID, encoding="utf-8")
        tools = ROOT / "plugins" / "research-writing" / "skills" / "new-manuscript" / "tools"
        code = ("import json, sys; sys.path.insert(0, sys.argv[1]); import grammar_baseline as g; "
                "print(json.dumps([s for s, _ in g.load_avoid(sys.argv[2], ['avoid.md'], print)]))")
        theirs = subprocess.run([sys.executable, "-X", "utf8", "-B", "-c", code, str(tools), str(lib.root)],
                                capture_output=True, text=True, encoding="utf-8")
        code = ("import json, sys; sys.path.insert(0, sys.argv[1]); from lib import phrases as p; "
                "print(json.dumps([r[0] for r in p.load_avoid([('avoid.md', sys.argv[2])])[0]]))")
        ours = subprocess.run([sys.executable, "-X", "utf8", "-B", "-c", code, str(SKILL), str(lib.root / "avoid.md")],
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(["needle like", "a | b", "a ladder of (small) steps", "tight"], json.loads(ours.stdout), ours.stderr)
        self.assertEqual(json.loads(theirs.stdout), json.loads(ours.stdout), theirs.stderr)

    def test_a_list_of_papers_apart_that_is_missing_or_names_no_doi_is_reported(self):
        lib = self.library(phrases=dict(PHRASES, papers_apart="mine.md"))
        r = self.ok(lib.tool("phrase-check", "needle-like"))
        self.assertIn("`phrases.papers_apart`: `mine.md` could not be read", r.stderr)
        self.assertIn("corpus of 4 papers", r.stdout)
        self.assertIn("apart: 0 of 0 papers", r.stdout)
        (lib.root / "mine.md").write_text("no identifier here\n", encoding="utf-8")
        self.assertIn("`phrases.papers_apart`: `mine.md` names no DOI", self.ok(lib.tool("phrase-check", "needle-like")).stderr)
        r = self.library().tool("phrase-check", "needle-like", "--scope", "apart")
        self.assertNotEqual(0, r.returncode)
        self.assertIn("`--scope apart` needs `phrases.papers_apart`", r.stderr)
        self.assertNotIn("apart:", self.ok(self.library().tool("phrase-check", "needle-like")).stdout)

    def test_table_only_without_a_table_stops(self):
        lib = self.library()
        r = lib.tool("phrase-check", "needle-like", "--table-only")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("No phrase table", r.stderr)

    def test_an_empty_index_stops(self):
        lib = self.library()
        lib.rows = []
        lib.write_index()
        r = lib.tool("phrase-check", "needle-like")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("index is empty or missing", r.stderr)

    @needs_numpy
    def test_table_row_and_its_build_date(self):
        lib = self.library()
        self.ok(lib.tool("phrases"))
        r = self.ok(lib.tool("phrase-check", "Grey layer grew thicker", "differs from"))
        self.assertIn("table: 4 papers, 4 occurrences, core 2, sections res 100%, median year 2019 (as of 20", r.stdout)
        self.assertIn("table: no row for `differs from` — in fewer than 3 papers (as of 20", r.stdout)
        self.assertEqual(r.stderr.strip(), "")

    @needs_numpy
    def test_added_papers_bring_no_warning_and_a_big_change_one_rare_hint(self):
        lib = self.library(phrases=dict(PHRASES, rebuild_hint_percent=50))
        self.ok(lib.tool("phrases"))
        check = lambda: self.ok(lib.tool("phrase-check", "grew thicker"))                 # noqa: E731
        lib.add("extra1.pdf")                                   # 5 → 6 indexed papers: 20 %, under the threshold
        r = check()
        self.assertEqual(r.stderr.strip(), "")
        self.assertIn("now  : 5 papers, 5 occurrences (corpus of 5 papers)", r.stdout, "the live count sees the new paper")
        lib.add("extra2.pdf")
        lib.add("extra3.pdf")                                   # 8 papers: 60 %
        self.assertIn("The index has gone from 5 to 8 papers since the phrase table was built", check().stderr)
        self.assertEqual(check().stderr.strip(), "", "said once, not at every call")
        state = lib.out / "rebuild_hint.json"
        seen = json.loads(state.read_text(encoding="utf-8"))
        state.write_text(json.dumps(dict(seen, shown="2000-01-01")), encoding="utf-8")
        self.assertIn("The index has gone from 5 to 8", check().stderr, "and again once the interval has passed")
        state.unlink()
        lib.cfg["phrases"]["rebuild_hint_percent"] = 0
        lib.write_config()
        self.assertEqual(check().stderr.strip(), "", "0 turns the suggestion off")
        lib.cfg["phrases"]["rebuild_hint_percent"] = 50
        lib.write_config()
        self.ok(lib.tool("phrases"))
        self.assertEqual(check().stderr.strip(), "", "a rebuilt table has nothing to suggest")

    @needs_numpy
    def test_changed_settings_make_the_table_stale(self):
        lib = self.library(phrases=dict(PHRASES, core_tags=["Main topic", "Side topic"]))
        self.ok(lib.tool("phrases"))
        lib.cfg["phrases"]["core_tags"] = ["Side topic", "Main topic"]             # another order is not a change
        lib.write_config()
        self.assertNotIn("has changed since it was built", self.ok(lib.tool("phrase-check", "needle-like")).stderr)
        lib.cfg["phrases"]["avoid_lists"] = []                                     # nor is a key that counts nothing
        lib.write_config()
        self.assertNotIn("has changed since it was built", self.ok(lib.tool("phrase-check", "needle-like")).stderr)
        lib.cfg["phrases"]["exclude_tags"] = []
        lib.write_config()
        r = self.ok(lib.tool("phrase-check", "needle-like"))
        self.assertIn("What the phrase table counts has changed since it was built", r.stderr)
        self.assertIn("corpus of 5 papers", r.stdout)

    @needs_numpy
    def test_a_trial_run_leaves_the_real_table_alone(self):
        lib = self.library()
        self.ok(lib.tool("phrases"))
        before = (lib.out / "phrases.sqlite").read_bytes()
        r = self.ok(lib.tool("phrases", "--limit", "3"))
        self.assertIn("Trial run on 3 papers", r.stdout)
        self.assertEqual(before, (lib.out / "phrases.sqlite").read_bytes())
        trial = lib.index / "_phrases_trial"
        self.assertTrue((trial / "phrases.sqlite").is_file())
        self.assertIn("trial run with `--limit`", (trial / "build_summary.md").read_text(encoding="utf-8"))
        self.assertNotIn("trial on the first", self.ok(lib.tool("phrase-check", "needle-like", "--table-only")).stderr)

    def test_missing_numpy_gives_the_install_hint_and_leaves_the_check_working(self):
        lib = self.library()
        hide = lib.root / "hide"
        hide.mkdir()
        (hide / "numpy.py").write_text("raise ImportError('hidden for the test')\n", encoding="utf-8")
        env = dict(os.environ, PYTHONPATH=str(hide))
        r = lib.tool("phrases", env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("needs numpy", r.stderr)
        self.assertIn("-m pip install numpy", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertFalse((lib.out / "phrases.sqlite").exists())
        self.ok(lib.tool("phrase-check", "needle-like", env=env))


SEEDS = {
    "1_results.json": {"title": "Results", "section": "res", "use": "Results prose", "digest_bytes": 4096, "leaves": [
        {"leaf": "Referring to a figure", "seeds": ["as shown in {fig|figure} #", "as depicted in {fig|figure} #", "as shown in {fig|figure} #"]},
        {"leaf": "Reporting a change", "seeds": ["grew {thicker|thinner}", "differs from", "shrank markedly"]}]},
    "3_field.json": {"title": "Field terms", "section": None, "leaves": [
        {"leaf": "Shapes", "kind": "vocabulary", "seeds": ["needle-like", "scallop"]}]},
    "_flags.json": {"items": {"grew thicker": ["caution", "say by how much"], "as depicted in": ["avoid", "use shown"]}},
    "_collocations.json": {"subjects": {"layer": "layers?"}, "verbs": ["grew", "was", "formed"]},
}


class Book(Case):
    def seeded(self, seeds=SEEDS, phrases=PHRASES, **kw):
        lib = self.library(phrases=dict(phrases, seeds="seeds"), **kw)
        (lib.root / "seeds").mkdir()
        for name, data in seeds.items():
            (lib.root / "seeds" / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return lib

    def test_phrasebook_and_digest_without_a_table(self):
        lib = self.seeded()
        r = self.ok(lib.tool("phrases", "--only", "book", "--jobs", "1"))
        self.assertIn("1 empty, repeated or non-text seed(s) dropped", r.stderr)
        book = (lib.out / "phrasebook" / "1_results.md").read_text(encoding="utf-8")
        self.assertIn("- **`grew {thicker|thinner}`** — 4 papers, 4 occurrences, core 2, res 100 %, ~2020 — **caution**: say by how much", book)
        self.assertIn("  forms: `grew thicker` 4", book)
        self.assertIn("  ↳ [P002 2021 Beta core] As shown in Fig. 5, the grey layer **grew thicker** with time.", book,
                      "the first example is from a core paper, the newest")
        self.assertIn("- **`as shown in {fig|figure} #`** — 3 papers", book)
        self.assertIn("**Rare (1–2 papers) — not a standard expression**", book)
        self.assertIn("- `differs from` — 1 papers, `differs from`", book)
        self.assertIn("**Absent from the corpus (0 papers) — do not use**\n\n`as depicted in {fig|figure} #`", book)
        self.assertIn("`shrank markedly`", book)
        verbs = (lib.out / "phrasebook" / "verb_collocations.md").read_text(encoding="utf-8")
        self.assertIn("| `grew` | 4 | 4 |", verbs)
        self.assertFalse((lib.out / "phrasebook" / "candidates.md").exists())
        self.assertIn("No `candidates.md`", (lib.out / "phrasebook" / "summary.md").read_text(encoding="utf-8"))

        self.ok(lib.tool("phrases", "--only", "digest"))
        digest = (lib.out / "digest" / "1_results.md").read_text(encoding="utf-8")
        self.assertIn("**1. Referring to a figure** — `as shown in fig. #` 3", digest)
        self.assertIn("**2. Reporting a change** — `grew thicker` 4 (caution)", digest)
        self.assertIn("  not used (0–2 papers): `shrank markedly`, `differs from`", digest)
        field = (lib.out / "digest" / "3_field.md").read_text(encoding="utf-8")
        self.assertIn("**1. Shapes** — (none above the threshold)", field)     # needle-like is in two papers only
        index = (lib.out / "digest" / "README.md").read_text(encoding="utf-8")
        self.assertIn("| `1_results.md` | Results prose |", index)
        self.assertIn("| `3_field.md` | Field terms |", index)
        self.assertIn("- **layer** — `grew` 4, `was` 3", (lib.out / "digest" / "verb_collocations.md").read_text(encoding="utf-8"))

    def test_papers_counted_apart_are_out_of_the_phrasebook_and_the_digest(self):
        lib = self.seeded(phrases=dict(PHRASES, papers_apart="mine.md"))
        (lib.root / "mine.md").write_text("10.1234/gamma.3\n", encoding="utf-8")
        self.ok(lib.tool("phrases", "--only", "book", "--jobs", "1"))
        book = (lib.out / "phrasebook" / "1_results.md").read_text(encoding="utf-8")
        self.assertIn("- **`grew {thicker|thinner}`** — 3 papers, 3 occurrences", book)
        self.assertNotIn("Gamma", book)
        self.assertNotIn("P003", (lib.out / "phrasebook" / "results.json").read_text(encoding="utf-8"))
        self.assertNotIn("`as shown in {fig|figure} #`", book)     # in 2 papers of the corpus, and gamma has it: not listed as rare
        self.assertNotIn("**Rare (1–2 papers)", book)
        self.assertNotIn("`differs from`", book)                   # in no paper of the corpus, and gamma has it: not listed as absent
        self.assertTrue(book.rstrip().endswith("**Absent from the corpus (0 papers) — do not use**\n\n`shrank markedly`"), book[-200:])
        self.assertIn("**Absent from the corpus (0 papers) — do not use**\n\n`as depicted in {fig|figure} #`\n", book)
        self.assertIn("| `1_results.md` | 2 | 5 | 3 | 1 |", (lib.out / "phrasebook" / "summary.md").read_text(encoding="utf-8"),
                      "the summary counts every seed by its papers in the corpus")
        field = (lib.out / "phrasebook" / "3_field.md").read_text(encoding="utf-8")
        self.assertIn("**Rare (1–2 papers) — not a standard expression**\n\n- `needle-like` — 2 papers, ", field)     # gamma does not have it
        self.ok(lib.tool("phrases", "--only", "digest"))
        self.assertIn("`papers_apart`", (lib.out / "digest" / "README.md").read_text(encoding="utf-8"))
        digest = (lib.out / "digest" / "1_results.md").read_text(encoding="utf-8")
        self.assertIn("  not used (0–2 papers): `as depicted in {fig|figure} #`\n", digest)     # `as shown in …` is in gamma
        self.assertIn("  not used (0–2 papers): `shrank markedly`\n", digest)                    # `differs from` is in gamma
        self.assertNotIn("Gamma", digest)

    def test_a_phrasebook_built_before_papers_were_counted_apart_still_gives_a_digest(self):
        lib = self.seeded(phrases=dict(PHRASES, papers_apart="mine.md"))
        (lib.root / "mine.md").write_text("10.1234/gamma.3\n", encoding="utf-8")
        self.ok(lib.tool("phrases", "--only", "book", "--jobs", "1"))
        path = lib.out / "phrasebook" / "results.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual({"differs from": 1, "shrank markedly": 0},
                         {x["seed"]: x.pop("apart") for x in data["seeds"] if x["leaf"] == "Reporting a change" and x["df"] == 0})
        for x in data["seeds"]:
            x.pop("apart", None)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        self.ok(lib.tool("phrases", "--only", "digest"))
        self.assertIn("  not used (0–2 papers): `differs from`, `shrank markedly`\n",
                      (lib.out / "digest" / "1_results.md").read_text(encoding="utf-8"))

    def test_worker_processes_give_the_same_results(self):
        one, two = (self.seeded(phrases=dict(PHRASES, papers_apart="mine.md")) for _ in range(2))
        for lib in (one, two):
            (lib.root / "mine.md").write_text("10.1234/gamma.3\n", encoding="utf-8")
        self.ok(one.tool("phrases", "--only", "book", "--jobs", "1"))
        self.ok(two.tool("phrases", "--only", "book", "--jobs", "2"))
        seeds = lambda lib: sorted(json.loads((lib.out / "phrasebook" / "results.json").read_text(encoding="utf-8"))["seeds"],     # noqa: E731
                                   key=lambda x: (x["file"], x["leaf"], x["seed"]))
        self.assertEqual(seeds(one), seeds(two))

    @needs_numpy
    def test_the_whole_run_adds_candidates_the_seeds_miss(self):
        lib = self.seeded(phrases=dict(PHRASES, min_df=2))
        r = self.ok(lib.tool("phrases", "--jobs", "1"))
        self.assertIn("→ ", r.stdout)
        for name in ("phrases.sqlite", "documents.csv", "build_summary.md", "phrasebook/results.json", "digest/README.md"):
            self.assertTrue((lib.out / name).is_file(), name)
        self.assertIn("# Candidates", (lib.out / "phrasebook" / "candidates.md").read_text(encoding="utf-8"))

    def test_seed_files_in_the_old_spelling_are_read(self):
        old = {"1_결과.json": {"file": "1_결과", "title": "결과", "section": "res", "note": "옛 형식", "leaves": [
                   {"leaf": "변화 보고", "seeds": ["grew {thicker|thinner}", "as depicted in {fig|figure} #"]}]},
               "_금지.json": {"note": "", "items": {"grew thicker": ["주의", "얼마나"], "as depicted in": ["금지", "shown"]}},
               "_연어.json": {"note": "", "subjects": {"layer": "layers?"}, "verbs": ["grew", "was"]}}
        lib = self.seeded(seeds=old)
        name = unicodedata.normalize("NFD", "1_결과.json")
        os.replace(lib.root / "seeds" / "1_결과.json", lib.root / "seeds" / name)
        r = self.ok(lib.tool("phrases", "--only", "book", "--jobs", "1"))
        self.assertNotIn("is not a known key", r.stderr)
        self.assertNotIn("differs from the file name", r.stderr)
        book = (lib.out / "phrasebook" / "1_결과.md").read_text(encoding="utf-8")
        self.assertIn("— **caution**: 얼마나", book)
        self.assertTrue((lib.out / "phrasebook" / "verb_collocations.md").is_file())
        self.ok(lib.tool("phrases", "--only", "digest"))
        self.assertIn("**1. 변화 보고** — `grew thicker` 4 (caution)", (lib.out / "digest" / "1_결과.md").read_text(encoding="utf-8"))

    def test_problems_in_the_seeds_are_reported(self):
        bad = {"1_results.json": {"title": "Results", "section": "middle", "color": "red", "leaves": [
                   {"leaf": "Broken", "kind": "odd", "seeds": ["grew {thicker", "grew thicker"]}, {"seeds": ["x"]}]},
               "_flags.json": {"items": {"grew thicker": ["forbidden", ""]}},
               "2_broken.json": ["not", "an", "object"]}
        lib = self.seeded(seeds=bad)
        r = self.ok(lib.tool("phrases", "--only", "book", "--jobs", "1"))
        for text in ("section 'middle' is not one of", "`color` is not a known key", "kind 'odd' is not known", "a leaf without a `leaf` name",
                     "level 'forbidden' of 'grew thicker'", "2_broken.json has no `leaves` list"):
            self.assertIn(text, r.stderr)
        self.assertIn("seeds 1, skipped 1", r.stdout)
        self.assertIn("a `{` without its `}`", r.stdout)

    def test_no_seed_folder_and_a_missing_one(self):
        lib = self.library()
        r = lib.tool("phrases", "--only", "book")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("No seed folder is set", r.stderr)
        lib.cfg["phrases"]["seeds"] = "no-such-folder"
        lib.write_config()
        r = lib.tool("phrases", "--only", "digest")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Seed folder not found", r.stderr)

    def test_an_empty_seed_folder_and_a_leftover_file_are_warned_about(self):
        lib = self.seeded(seeds={})
        (lib.out / "phrasebook").mkdir(parents=True)
        (lib.out / "phrasebook" / "old_name.md").write_text("left over\n", encoding="utf-8")
        r = self.ok(lib.tool("phrases", "--only", "book", "--jobs", "1"))
        self.assertIn("No seed file in", r.stderr)
        self.assertIn("phrasebook/old_name.md was not written by this build", r.stderr)

    def test_the_example_seed_folder_of_the_skill_builds(self):
        lib = self.library(phrases=dict(PHRASES, seeds=str(SKILL / "templates" / "phrasebook")))
        r = self.ok(lib.tool("phrases", "--only", "book", "--jobs", "1"))
        self.assertNotIn("※", r.stderr, r.stderr)
        self.ok(lib.tool("phrases", "--only", "digest"))


if __name__ == "__main__":
    unittest.main()
