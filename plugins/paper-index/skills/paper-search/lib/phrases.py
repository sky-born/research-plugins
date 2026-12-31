# -*- coding: utf-8 -*-
"""Phrase table — in how many papers, and how often, each 1–5 word phrase of the library is used.

    corpus      the indexed papers, minus those the config's `phrases` block leaves out (tags, short or
                non-English text, the papers of a list that are counted apart); `core` only marks papers,
                it does not change the corpus
    table       `phrases.sqlite` — one row per phrase found in at least `min_df` papers
    live count  `count_live` scans the full text as it is now, so it also answers for phrases below the threshold

Counts — df = papers the phrase appears in (the first sort key), count = occurrences; the section columns are
occurrences, the core column is papers.
Preprocessing — repeated running heads removed → section headings recognised (a short heading-shaped line; a
top-level numbered heading without a keyword switches the section) → front matter before the abstract dropped →
cut at the references → acknowledgements left out → words hyphenated across lines joined → sentences split
(`Fig.`, `et al.` and `wt.` are no boundaries) → publisher boilerplate removed (patterns, and sentences that are
identical in three or more papers) → numbers become `#` → table and equation lines dropped.
A chemical formula (two or more element symbols and a digit, such as Ni3Sn4) is counted as written and once more
with `<f>` in its place (`has_f` rows). Full text and queries go through `textnorm.norm_text` first.
Building the table needs numpy; nothing else here does.
"""
import csv, datetime, hashlib, json, os, re, sqlite3, sys, time
from collections import Counter, defaultdict

from . import textio
from .textnorm import norm_text

DEFAULT = {
    "out": "_phrases",          # output folder, relative to index_dir
    "seeds": "",                # seed folder of the phrasebook, relative to the config file (empty: table only)
    "exclude_tags": [],         # papers with one of these tags are left out
    "papers_apart": "",         # a list file, relative to the config file: the papers whose DOIs it names are counted apart from the corpus
    "core_tags": [],            # papers with one of these tags are counted in the `df_core` column
    "min_chars": 5000,          # shorter full text is a scan or a cover page — left out
    "max_cjk": 200,             # more Hangul, kana or Han characters than this is not an English paper — left out
    "min_df": 3,                # a phrase is kept when it appears in at least this many papers
    "formulas": True,           # also count each phrase with chemical formulas replaced by <f>
    "abbreviations": [],        # more abbreviations whose period does not end a sentence
    "boilerplate": [],          # more patterns of publisher text (regular expressions, case ignored); a sentence matching one is left out
    "avoid_lists": [],          # avoid lists `phrase-check` looks a phrase up in, relative to the config file; a new row goes into the first
    "rebuild_hint_percent": 20, # suggest a rebuild once the index has grown or shrunk by this share since the table was built (0: never)
}
SECS = ("abs", "intro", "exp", "res", "disc", "concl", "unk")
NMIN, NMAX = 1, 5
BOILER_DF = 3                   # a sentence identical in this many papers is publisher boilerplate or an affiliation
TABLE, DOCUMENTS, SUMMARY = "phrases.sqlite", "documents.csv", "build_summary.md"
TRIAL_SUFFIX = "_trial"         # a `--limit` run writes beside the real output folder, never into it
HINT_FILE, HINT_EVERY_DAYS = "rebuild_hint.json", 30    # when the rebuild suggestion was last shown; it is shown at most this often
COUNTED_BY = ("exclude_tags", "papers_apart", "core_tags", "min_chars", "max_cjk", "min_df", "formulas", "abbreviations", "boilerplate")
RULES = 2                       # raised when the built-in counting rules change, so a table built before reads as stale
NUMPY_HINT = ("Building the phrase table needs numpy, which this Python does not have. Install it with\n"
              "    \"%s\" -m pip install numpy\n"
              "`phrase-check` still counts a phrase in the full text without it, and `phrases --only book` builds the "
              "phrasebook without the candidate list.")

STOP = set('''a an the of in on at to for from by with without as and or nor so is are was were be been being
has have had do does did this that these those it its their there here which who whom whose what when where
than then into onto upon over under between among within through during after before above below about against
along across per via each both all any some most more less many much few several other another same own very
can could may might shall should will would must because if we our us they them he she his her i you your
one two three four five six seven eight nine ten first second third et al'''.split()) | set("abcdefghijklmnopqrstuvwxyz")

# Section keywords — the earlier entry wins ("Results and discussion" is res)
KEY_ORDER = [
    ("refs",  re.compile(r"^(?:references?|literature cited|bibliography)\b")),
    ("ack",   re.compile(r"^acknowledg")),
    ("abs",   re.compile(r"^abstract\b")),
    ("intro", re.compile(r"^introduction\b")),
    ("res",   re.compile(r"\bresults?\b")),
    ("disc",  re.compile(r"\bdiscussions?\b")),
    ("concl", re.compile(r"\bconclu|^summary\b|\bconcluding remarks")),
    ("exp",   re.compile(r"\bexperiment|\bmethod|\bmaterials?\b|\bprocedure|\bmethodology")),
]
NUMBER_RE = re.compile(r"^\s*(?P<num>\d{1,2}(?:\.\d+)*\.?|[IVX]{1,4}\.)?\s*(?P<rest>.*?)\s*$")
STOPTAIL = {"of", "the", "and", "to", "in", "for", "a", "an", "with", "by", "on", "at", "from", "or", "is", "are",
            "was", "were", "that", "which", "as", "be", "this", "these", "than", "their", "its", "it", "not"}
NOT_HEAD_START = {"figure", "fig", "figs", "table", "scheme", "eq", "equation", "keywords", "received", "accepted"}
PAGE_RE = re.compile(r"^\s*(?:page\s*)?\d+\s*(?:of\s*\d+)?\s*$|^\s*\d+\s*page\s*\d+\s*of\s*\d+\s*$"
                     r"|downloaded (?:from|by)|all rights reserved|©|author.s personal copy", re.I)
BOILER_RE = re.compile(
    r"ieee xplore|authorized licensed use|downloaded on|received in revised form|contents lists available|"
    r"sciencedirect|journal homepage|https?://|www\.|\bdoi\b|©|all rights reserved|\belsevier\b|\bspringer\b|"
    r"\bwiley\b|creative ?commons|corresponding author|"
    r"e-?mail|article info|article history|\bkeywords?\b\s*[:.]|available online|crossmark|\baccepted\b\s*\d|"
    r"\breceived\b\s*\d|\btel\.|\bfax\b|department of|\buniversity\b|institute of|school of|\bltd\b|\binc\.|"
    r"published by|open access|licen[cs]e|permission|copyright|cite this|proceedings of|\bvol\.\s*\d|"
    r"\bpp\.\s*\d|open access|\bissn\b|\bisbn\b|reprinted|all rights|rights reserved|\bhttp\b|"
    r"conflicts? of interest|authors? declare|data availability|author contributions|credit authorship|"
    r"funding|supplementary (?:material|data|information)", re.I)
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_REFSHAPE = re.compile(r"^\s*(?:\[\d+\]|\d{1,3}\.)\s|\b[A-Z]\.\s?[A-Z]?\.?\s?[A-Z][a-z]+|\bpp?\.\s?\d|\bvol\.|\d+\s*\(\d{4}\)|\(\d{4}\)\s*\d")

ABBR = ["Fig", "Figs", "fig", "figs", "et al", "vs", "i.e", "e.g", "wt", "at", "vol", "approx", "ca", "Ref",
        "Refs", "Eq", "Eqs", "No", "Nos", "Vol", "Dr", "cf", "Sec", "Prof", "Inc", "Ltd", "Co", "Jr", "St",
        "etc", "Tab", "J", "Appl", "Phys", "Mater", "Sci", "Lett", "Electron", "Technol", "Trans", "Int",
        "Res", "Soc", "Am", "Rev", "Proc", "Conf", "Symp", "Alloy", "Compd", "Eng", "Chem", "Metall"]
SPLIT_RE = re.compile(r'(?<=[.!?])\s+(?=[A-Z("\[])')

ELEMS = set('''H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br
Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf
Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U'''.split())
_SYM = re.compile(r"[A-Z][a-z]?")
STRIP = '.,;:!?()[]{}"\'<>=+*/\\|«»'
NUM_RE = re.compile(r"^[+\-]?\d+(?:[.,]\d+)*%?$")
CJK_RE = re.compile("[\u3040-\u30ff\u3400-\u9fff%s]" % textio.HANGUL)
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s`|<>\"']+")
MASK = (1 << 63) - 1


# ---- settings ----------------------------------------------------------------------------------

def settings(cfg):
    """The config's `phrases` block over the defaults → (settings, warnings). Adds `out_dir`, `seeds_dir` and `set`
    (whether the config has the block at all)."""
    raw, warns = cfg.get("phrases"), []
    if raw is not None and not isinstance(raw, dict):
        warns.append("Config `phrases` is not an object (%s) — ignored." % type(raw).__name__)
        raw = None
    raw = raw or {}
    for k in sorted(set(raw) - set(DEFAULT)):
        warns.append("Config `phrases.%s` is not a known key — ignored." % k)
    s = dict(DEFAULT)
    for k, default in DEFAULT.items():
        if k not in raw:
            continue
        v = raw[k]
        if isinstance(default, list):
            ok = isinstance(v, list) and all(isinstance(x, str) for x in v)
        elif isinstance(default, bool):
            ok = isinstance(v, bool)
        elif isinstance(default, int):
            ok = isinstance(v, int) and not isinstance(v, bool)
        else:
            ok = isinstance(v, str)
        if ok:
            s[k] = v
        else:
            warns.append("Config `phrases.%s` has the wrong type (%s) — the default is used." % (k, type(v).__name__))
    good = []
    for pat in s["boilerplate"]:
        try:
            re.compile(pat)
            good.append(pat)
        except re.error as e:
            warns.append("Config `phrases.boilerplate`: %r is not a valid pattern (%s) — ignored." % (pat, e))
    s["boilerplate"] = good
    s["avoid_paths"] = [(p, p if os.path.isabs(p) else textio.resolve(cfg["_base"], p)) for p in s["avoid_lists"] if p.strip()]
    s["apart_dois"] = []
    if s["papers_apart"].strip():
        given = s["papers_apart"]
        s["apart_dois"], more = read_dois(given if os.path.isabs(given) else textio.resolve(cfg["_base"], given), given)
        warns += more
    out = s["out"] or DEFAULT["out"]
    s["out_dir"] = out if os.path.isabs(out) else os.path.join(cfg["index_dir"], out)
    seeds = s["seeds"]
    s["seeds_dir"] = "" if not seeds else seeds if os.path.isabs(seeds) else os.path.join(cfg["_base"], seeds)
    s["set"] = bool(raw)
    return s, warns


def _inside(path, root):
    try:
        a, b = (os.path.normcase(os.path.realpath(p)) for p in (path, root))
        return os.path.commonpath([a, b]) == b
    except ValueError:              # different drives
        return False


def doi_of(text):
    m = DOI_RE.search(text or "")
    return m.group(0).rstrip(".,;:)]}").lower() if m else ""


def read_dois(path, given):
    """The DOIs a list file names → (DOIs in lower case, sorted; warnings). Any text file: every DOI in it names a paper."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as e:
        return [], ["Config `phrases.papers_apart`: `%s` could not be read (%s) — no paper is counted apart." % (given, type(e).__name__)]
    dois = sorted({doi_of(m) for m in DOI_RE.findall(text)} - {""})
    return dois, ([] if dois else ["Config `phrases.papers_apart`: `%s` names no DOI — no paper is counted apart." % given])


def refuse_out_dir(s, cfg, P, tool_root):
    """A reason the output folder cannot be used, or None. Generated files hold sentences from the papers, so they
    stay out of the source library, the full-text cache and the tool's own (installed or cloned) folder."""
    plugin = os.path.dirname(os.path.dirname(tool_root))
    for root, what in ((cfg.get("library"), "the source library"), (P["fulltext"], "the full-text cache"),
                       (plugin, "the plugin's own folder")):
        if root and _inside(s["out_dir"], root):
            return "The phrase output folder %s is inside %s (%s). Set `phrases.out` to another folder." % (
                s["out_dir"], what, root)
    return None


# ---- corpus ------------------------------------------------------------------------------------

def read_fulltext(path):
    """One cached full text with characters normalized — '' if the file is missing."""
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8", errors="ignore") as f:
        return norm_text(f.read())


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def year_of(d):
    return _int(d["year"])


def settings_fingerprint(s):
    """A short hash of what decides the table's figures — the settings in COUNTED_BY (the order of a list does not
    matter; for `papers_apart` the DOIs the list names, not its path) and the tool's own counting rules (RULES)."""
    value = lambda k: (s.get("apart_dois") or []) if k == "papers_apart" else s[k]          # noqa: E731
    body = json.dumps(dict({k: sorted(value(k)) if isinstance(value(k), list) else value(k) for k in COUNTED_BY}, rules=RULES),
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def load_docs(rows, P, s, aliases=None):
    """Index rows → (documents, warnings). Each document carries `included`, the `reason` it was left out,
    `core`, `apart` (named in the `papers_apart` list) and its normalized full text (`_text`). Tag names compare
    by their current name (`aliases`)."""
    aliases = aliases or {}
    canon = lambda t: aliases.get(t, t)                                         # noqa: E731
    exclude = {canon(t) for t in s["exclude_tags"]}
    core = {canon(t) for t in s["core_tags"]}
    apart, seen_dois = set(s.get("apart_dois") or []), set()
    seen_tags, missing, docs = set(), 0, []
    for r in rows:
        tags = {canon(t) for t in (r.get("tags") or []) if isinstance(t, str)}
        seen_tags |= tags
        d = {"id": r.get("id", ""), "year": r.get("year") or "", "author": r.get("author") or "",
             "title": (r.get("title") or "")[:90], "journal": r.get("journal") or "", "txt": r.get("txt") or "",
             "chars": _int(r.get("chars"))}
        d["core"] = bool(tags & core)
        doi = doi_of(r.get("doi")) if apart else ""
        d["apart"] = doi in apart
        seen_dois.add(doi)
        reason = "apart" if d["apart"] else "tag" if tags & exclude else "short" if d["chars"] < s["min_chars"] else ""
        path = textio.resolve(P["fulltext"], d["txt"]) if d["txt"] else ""
        text = read_fulltext(path) if path else ""
        if not path or not os.path.isfile(path):
            missing += 1
            reason = reason or "missing"
        elif not reason and len(CJK_RE.findall(text)) > s["max_cjk"]:
            reason = "cjk"
        d["reason"], d["included"], d["_text"] = reason, not reason, text
        docs.append(d)
    warns = []
    for key, wanted in (("exclude_tags", exclude), ("core_tags", core)):
        for t in sorted(wanted - seen_tags):
            warns.append("Config `phrases.%s`: no paper carries the tag %r." % (key, t))
    for doi in sorted(apart - seen_dois):
        warns.append("Config `phrases.papers_apart`: no indexed paper has the DOI %s." % doi)
    if missing:
        warns.append("%d paper(s) have no full-text cache and are not counted — run `doctor`." % missing)
    if not s["set"]:
        warns.append("The config has no `phrases` block: no paper is left out by tag, and none is marked core.")
    if rows and not any(d["included"] for d in docs):
        warns.append("No paper is left in the corpus — check `phrases.exclude_tags`, `min_chars` and the cache.")
    return docs, warns


# ---- preprocessing -----------------------------------------------------------------------------

def abbr_regex(extra=()):
    words = sorted(set(ABBR) | {a.strip().rstrip(".") for a in extra if a.strip()}, key=len, reverse=True)
    return re.compile(r"\b(" + "|".join(re.escape(a) for a in words) + r")\.")


ABBR_RE = abbr_regex()


def boiler_regex(extra=()):
    """The built-in boilerplate patterns plus the config's own (already checked by `settings`)."""
    return re.compile("|".join([BOILER_RE.pattern] + ["(?:%s)" % p for p in extra]), re.I) if extra else BOILER_RE


def ref_like(line):
    return bool(_YEAR.search(line) and _REFSHAPE.search(line))


def clean_chars(t):
    t = norm_text(t)
    # "A B S T R A C T", "a r t i c l e i n f o" (letter-spaced front matter) → one word
    t = re.sub(r"\b(?:[A-Z] ){3,}[A-Z]\b", lambda m: m.group(0).replace(" ", ""), t)
    t = re.sub(r"(?<![A-Za-z])(?:[a-z] ){4,}[a-z](?![A-Za-z])", lambda m: m.group(0).replace(" ", ""), t)
    return t.replace("\r\n", "\n").replace("\r", "\n")


def is_formula(tok):
    """Two or more element symbols and a digit, nothing else — Ni3Sn4, Cu6Sn5, (Cu,Ni)6Sn5. Not an alloy composition with a decimal point."""
    if "." in tok or not any(ch.isdigit() for ch in tok):
        return False
    syms = _SYM.findall(tok)
    if len(syms) < 2 or any(x not in ELEMS for x in syms):
        return False
    return re.sub(r"[A-Z][a-z]?|\d|[(),]", "", tok) == ""


def tokenize(sent, formulas=True):
    """(tokens as written, the same with formulas as <f> — or None when there is no formula). Lower case, numbers → '#',
    tokens without a letter dropped."""
    raw, tpl, hasf = [], [], False
    for w in sent.split():
        w = w.strip(STRIP)
        if not w:
            continue
        if NUM_RE.match(w):
            raw.append("#"); tpl.append("#"); continue
        if not any(ch.isalpha() for ch in w):
            continue
        if formulas and is_formula(w):
            tpl.append("<f>"); hasf = True
        else:
            tpl.append(w.lower())
        raw.append(w.lower())
    return raw, (tpl if hasf else None)


def good_sentence(raw):
    n = len(raw)
    if n < 4 or n > 150:
        return False
    if raw.count("#") / n > 0.4:                            # a table or equation line
        return False
    if sum(1 for t in raw if len(t) == 1) / n > 0.5:        # letter-spaced text
        return False
    return sum(1 for t in raw if t != "#" and len(t) > 1) >= 3


def sentences(para, abbr_re=ABBR_RE):
    p = abbr_re.sub(lambda m: m.group(1) + "\x00", para)
    for x in SPLIT_RE.split(p):
        x = x.replace("\x00", ".").strip()
        if x:
            yield x


def paragraphs(lines):
    txt = "\n".join(lines)
    txt = re.sub(r"(?<=[a-z])-\n[ \t]*(?=[a-z])", "", txt)      # inter-\nmetallic → intermetallic
    txt = re.sub(r"-\n[ \t]*(?=[A-Z0-9(])", "-", txt)            # Sn-\nBi → Sn-Bi
    for para in re.split(r"\n\s*\n", txt):
        para = " ".join(para.split())
        if para:
            yield para


def head_of(line):
    """The section a short heading-shaped line opens, 'break' for a top-level numbered heading without a keyword, else None."""
    if not line or len(line) > 70:
        return None
    m = NUMBER_RE.match(line)
    num, rest = (m.group("num") or ""), m.group("rest")
    if not rest or not rest[0].isupper() or ". " in rest:      # a sentence boundary after the number means body text
        return None
    words = rest.rstrip(":").split()
    if not words or len(words) > 8 or rest[-1] in ".,;":
        return None
    if words[0].lower().rstrip(".") in NOT_HEAD_START or words[-1].lower() in STOPTAIL:
        return None
    caps = sum(1 for w in words if w[0].isupper())
    if not (rest.isupper() or caps / len(words) >= 0.5 or len(words) <= 3):
        return None
    low = rest.lower()
    for k, rx in KEY_ORDER:
        if rx.search(low):
            return k
    toplevel = bool(num) and not re.search(r"\d\.\d", num)
    return "break" if toplevel else None


def preprocess(text, abbr_re=ABBR_RE, formulas=True, boiler_re=BOILER_RE):
    """→ (sentences [(section, sentence, tokens, tokens with <f>)], info). Boilerplate is removed here by pattern only;
    the caller drops the sentences shared across papers."""
    lines = clean_chars(text).split("\n")
    stripped = [x.strip() for x in lines]
    n = len(lines) or 1
    cnt = Counter(x for x in stripped if 3 <= len(x) <= 120)
    repeated = {x for x, c in cnt.items() if c >= 3}

    cands = [(i, k) for i, k in ((i, head_of(x)) for i, x in enumerate(stripped)) if k]
    intro_pos = next((i for i, k in cands if k == "intro" and i / n <= 0.5), None)
    heads = []
    for i, k in cands:
        pos = i / n
        if k == "abs" and pos > 0.3:
            continue
        if k == "intro" and pos > 0.5:
            continue
        if k == "refs" and pos < 0.4:
            continue
        if k in ("exp", "res", "disc", "concl", "ack", "break"):
            if intro_pos is not None and i < intro_pos:
                continue                                    # a word in the title block or the abstract
            if intro_pos is None and pos < 0.08:
                continue
            if k in ("concl", "ack") and pos < 0.3:
                continue
        heads.append((i, k))
    refs_idx = [i for i, k in heads if k == "refs"]
    cut = refs_idx[-1] if refs_idx else n
    if not refs_idx:                                        # a reference list without a heading — 6 of 10 lines look like references
        for i in range(n // 2, n - 10):
            if sum(1 for x in stripped[i:i + 10] if ref_like(x)) >= 6:
                cut = i; refs_idx = [i]
                break
    abs_idx = next((i for i, k in heads if k == "abs"), None)
    start = abs_idx if abs_idx is not None else 0           # with an Abstract heading, what precedes it (title, authors) is dropped
    switch = {i: k for i, k in heads if start <= i < cut and k != "refs"}
    body_heads = {k for k in switch.values() if k not in ("break", "ack")}
    cur = "abs" if body_heads else "unk"

    per_sec = defaultdict(list)
    for i in range(start, cut):
        if i in switch:
            k = switch[i]
            if k == "break":
                # after Experimental it is the results (IMRaD order); before that unknown; later sections stay
                cur = "res" if cur == "exp" else ("unk" if cur in ("abs", "intro", "unk") else cur)
            else:
                cur = k
            continue
        x = stripped[i]
        if x in repeated or PAGE_RE.match(x):
            continue
        per_sec[cur].append(lines[i])

    out, n_boiler = [], 0
    for sec, ls in per_sec.items():
        if sec == "ack":
            continue
        for para in paragraphs(ls):
            for sent in sentences(para, abbr_re):
                if boiler_re.search(sent):
                    n_boiler += 1
                    continue
                raw, tpl = tokenize(sent, formulas)
                if good_sentence(raw):
                    out.append((sec, sent, raw, tpl))
    info = {"sections": ",".join(k for k in SECS if k in body_heads),
            "refs_cut": "Y" if refs_idx else "N", "n_sent": len(out), "n_boiler": n_boiler}
    return out, info


def prepared(docs, s):
    """Preprocess the included documents and drop the sentences shared across papers.
    → ({id: sentences}, {id: info}, number of shared sentence kinds, sentences dropped as shared)."""
    abbr_re, boiler_re = abbr_regex(s["abbreviations"]), boiler_regex(s["boilerplate"])
    sents_of, infos, sent_df = {}, {}, Counter()
    for d in docs:
        sents, info = preprocess(d["_text"], abbr_re, s["formulas"], boiler_re)
        sents_of[d["id"]], infos[d["id"]] = sents, info
        sent_df.update({x.lower() for _, x, raw, _ in sents if len(raw) >= 5})
    boiler = {x for x, c in sent_df.items() if c >= BOILER_DF}
    n_cross = 0
    for d in docs:
        kept = [t for t in sents_of[d["id"]] if t[1].lower() not in boiler]
        n_cross += len(sents_of[d["id"]]) - len(kept)
        sents_of[d["id"]] = kept
        infos[d["id"]]["n_sent"] = len(kept)
    return sents_of, infos, len(boiler), n_cross


# ---- phrases -----------------------------------------------------------------------------------

def grams_of(raw, tpl):
    n_tok = len(raw)
    for n in range(NMIN, NMAX + 1):
        for i in range(n_tok - n + 1):
            yield " ".join(raw[i:i + n])
    if tpl:
        cum = [0]
        for t in tpl:
            cum.append(cum[-1] + (t == "<f>"))
        for n in range(NMIN, NMAX + 1):
            for i in range(n_tok - n + 1):
                if cum[i + n] - cum[i]:
                    yield " ".join(tpl[i:i + n])


def content_words(phrase):
    return sum(1 for t in phrase.split() if t not in STOP and t not in ("#", "<f>"))


def phrase_regex(p):
    """A query phrase → regex: words joined by spaces or hyphens, a boundary in front only (so inflected forms count)."""
    words = re.split(r"[\s\-]+", norm_text(p).strip().lower())
    return re.compile(r"(?<![A-Za-z])" + r"[\s\-]+".join(re.escape(w) for w in words), re.I)


def table_key(phrase):
    """The form a phrase has in the table — its tokens as the table counts them."""
    return " ".join(tokenize(norm_text(phrase))[0])


def build_table(docs, rows, s, limit=None, say=print):
    """Count the phrases of the included documents and write the table, the document list and the build summary
    into `s["out_dir"]`. `rows` are the index rows the documents came from — their number is kept, for `rebuild_hint`."""
    try:
        import numpy as np
    except ImportError:
        sys.exit(NUMPY_HINT % sys.executable)
    t0 = time.time()
    h = lambda x: hash(x) & MASK                                                # noqa: E731
    inc = [d for d in docs if d["included"]]
    if limit:
        inc = inc[:limit]
    if not inc:
        sys.exit("No paper is left in the corpus, so there is nothing to count.")
    min_df = s["min_df"]
    sents_of, infos, n_boiler_kinds, n_cross = prepared(inc, s)
    say("Preprocessed %d papers in %.0f s — %s sentences shared across papers removed (%s kinds)" % (
        len(inc), time.time() - t0, format(n_cross, ","), format(n_boiler_kinds, ",")))

    # pass 1 — hashes and counts of each paper's distinct phrases
    hs, cs = [], []
    for d in inc:
        cnt = Counter()
        for _, _, raw, tpl in sents_of[d["id"]]:
            cnt.update(grams_of(raw, tpl))
        keys = list(cnt)
        hs.append(np.fromiter((h(k) for k in keys), dtype=np.int64, count=len(keys)))
        cs.append(np.fromiter(cnt.values(), dtype=np.int32, count=len(keys)))
    hs = np.concatenate(hs); cs = np.concatenate(cs)
    order = np.argsort(hs, kind="stable")
    hs, cs = hs[order], cs[order]
    uniq, starts, df = np.unique(hs, return_index=True, return_counts=True)
    keep = df >= min_df
    kept_h, kept_df = uniq[keep], df[keep]
    nk = len(kept_h)
    say("Pass 1 in %.0f s — %s phrase instances, %s distinct, %s kept (in ≥ %d papers)" % (
        time.time() - t0, format(int(cs.sum()), ","), format(len(uniq), ","), format(nk, ","), min_df))
    del hs, cs, order, uniq, starts, df, keep

    # pass 2 — the strings of the kept phrases, their sections, core papers and the median year
    # (papers are walked in year order, so the paper at the middle of a phrase's df gives the median)
    strings = [None] * nk
    sec_cnt = np.zeros((nk, len(SECS)), dtype=np.int32)
    df_core = np.zeros(nk, np.int32)
    seen = np.zeros(nk, np.int32); ymed = np.zeros(nk, np.int32)
    sec_col = {x: i for i, x in enumerate(SECS)}
    mid = (kept_df + 1) // 2
    for d in sorted(inc, key=lambda d: (year_of(d) == 0, year_of(d))):
        per = defaultdict(Counter)
        for sec, _, raw, tpl in sents_of[d["id"]]:
            col = sec_col.get(sec, sec_col["unk"])
            for g in grams_of(raw, tpl):
                per[g][col] += 1
        keys = list(per)
        hh = np.fromiter((h(k) for k in keys), dtype=np.int64, count=len(keys))
        idx = np.searchsorted(kept_h, hh)
        idx[idx >= nk] = 0
        ok = kept_h[idx] == hh if nk else np.zeros(len(keys), bool)
        yr = year_of(d)
        for k, gid, good in zip(keys, idx, ok):
            if not good:
                continue
            gid = int(gid)
            if strings[gid] is None:
                strings[gid] = k
            for col, c in per[k].items():
                sec_cnt[gid, col] += c
            seen[gid] += 1
            df_core[gid] += d["core"]
            if seen[gid] == mid[gid] and yr:
                ymed[gid] = yr
    say("Pass 2 in %.0f s" % (time.time() - t0))

    cols = ["phrase", "n", "df", "count", "df_core"] + ["s_" + x for x in SECS] + ["year_med", "content_words", "has_f"]
    table = []
    for gid in range(nk):
        ph = strings[gid]
        if ph is None:
            continue
        table.append([ph, ph.count(" ") + 1, int(kept_df[gid]), int(sec_cnt[gid].sum()), int(df_core[gid])]
                     + [int(x) for x in sec_cnt[gid]] + [int(ymed[gid]), content_words(ph), int("<f>" in ph)])
    table.sort(key=lambda r: (-r[2], -r[3], r[0]))          # the phrase last, so a rerun gives the same order

    out = s["out_dir"]
    os.makedirs(out, exist_ok=True)
    db, tmp = os.path.join(out, TABLE), os.path.join(out, TABLE + ".tmp")
    if os.path.exists(tmp):
        os.remove(tmp)
    con = sqlite3.connect(tmp)
    con.execute("CREATE TABLE phrases (%s)" % ", ".join(
        c + (" TEXT PRIMARY KEY" if c == "phrase" else " INTEGER") for c in cols))
    con.execute("CREATE TABLE meta (key TEXT, value TEXT)")
    con.executemany("INSERT INTO phrases VALUES (%s)" % ",".join("?" * len(cols)), table)
    n_core = sum(d["core"] for d in inc)
    generated = time.strftime("%Y-%m-%d %H:%M")
    con.executemany("INSERT INTO meta VALUES (?,?)", [
        ("generated", generated), ("n_docs", str(len(inc))), ("n_core", str(n_core)),
        ("min_df", str(min_df)), ("nmin", str(NMIN)), ("nmax", str(NMAX)),
        ("index_rows", str(len(rows))), ("settings_fingerprint", settings_fingerprint(s)), ("limit", str(limit or ""))])
    con.commit(); con.close()
    os.replace(tmp, db)

    lim_ids = {d["id"] for d in inc}
    with open(os.path.join(out, DOCUMENTS), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "year", "author", "title", "journal", "included", "reason", "core", "chars",
                    "n_sent", "sections", "refs_cut", "txt"])
        yn = lambda b: "Y" if b else "N"                                        # noqa: E731
        for d in docs:
            info = infos.get(d["id"], {})
            incl = "Y" if d["id"] in lim_ids else ("N" if not d["included"] else "N(limit)")
            w.writerow([d["id"], d["year"], d["author"], d["title"], d["journal"], incl, d["reason"], yn(d["core"]),
                        d["chars"], info.get("n_sent", ""), info.get("sections", ""),
                        info.get("refs_cut", ""), d["txt"]])

    reasons = Counter(d["reason"] for d in docs if d["reason"])
    per_n = Counter(r[1] for r in table)
    sec_found = Counter(x for info in infos.values() for x in info["sections"].split(",") if x)
    sec_sent = Counter(sec for sents in sents_of.values() for sec, _, _, _ in sents)
    n_sent = sum(info["n_sent"] for info in infos.values())
    lines = ["# Phrase table — build summary (%s)" % generated, "",
             "Written by `papertool.py phrases`. Do not edit by hand.", "",
             "| Item | Value |", "|---|---|",
             "| Papers in the index | %d |" % len(docs),
             "| In the corpus | **%d** (core %d)%s |" % (len(inc), n_core, " — trial run with `--limit`" if limit else ""),
             "| Left out | %s |" % (", ".join("%s %d" % kv for kv in sorted(reasons.items())) or "none"),
             "| Sentences | %s (%s) |" % (format(n_sent, ","), ", ".join("%s %s" % (x, format(sec_sent[x], ",")) for x in SECS)),
             "| Boilerplate removed | %s sentences by pattern, %s sentences shared across papers (%s kinds) |" % (
                 format(sum(info["n_boiler"] for info in infos.values()), ","), format(n_cross, ","), format(n_boiler_kinds, ",")),
             "| Papers with a recognised heading | %s |" % (", ".join("%s %d" % (x, sec_found[x]) for x in SECS if sec_found[x]) or "none"),
             "| Cut at the references | %d of %d papers |" % (sum(1 for info in infos.values() if info["refs_cut"] == "Y"), len(inc)),
             "| Phrases (in ≥ %d papers) | %s — %s |" % (min_df, format(len(table), ","),
                                                         ", ".join("%d-word %s" % (n, format(per_n[n], ",")) for n in sorted(per_n))),
             "| Time | %.0f s |" % (time.time() - t0), "",
             "Left out: `tag` an excluded tag, `apart` named in the `papers_apart` list, `short` full text under `min_chars`, "
             "`cjk` not an English paper, `missing` no full-text cache. Which papers: `%s`. Paper IDs in the generated files are those of this "
             "build — the index renumbers them when it is regenerated." % DOCUMENTS]
    with open(os.path.join(out, SUMMARY), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    if not table:
        say("※ No phrase appears in %d or more papers — the table is empty. A small library needs a lower `phrases.min_df`." % min_df)
    return {"lines": lines[4:], "n_docs": len(inc), "n_phrases": len(table)}


# ---- avoid lists -------------------------------------------------------------------------------

_SEP_ROW = re.compile(r"^\|\s*:?-{3,}")
_CELL_END = re.compile(r"(?<!\\)\|")
_CODE_SPAN = re.compile(r"`([^`]+)`")


def avoid_expression(line):
    """The expression of one line of an avoid list, or '' — the first code span in the first cell of a table row; code
    spans in a note after it are not expressions. The rule is the one research-writing's `grammar_baseline.py` reads
    the same lists by."""
    if not line.startswith("|") or _SEP_ROW.match(line):
        return ""
    cells = _CELL_END.split(line.strip()[1:])
    m = _CODE_SPAN.search(cells[0])
    return textio.nfc(m.group(1).replace("\\|", "|")).strip() if m else ""


def load_avoid(paths):
    """Avoid lists [(as given, path)] → ([(expression, row, list as given)], warnings)."""
    rows, warns = [], []
    for given, path in paths:
        try:
            with open(path, encoding="utf-8-sig", newline="") as f:
                lines = f.read().replace("\r\n", "\n").replace("\r", "\n").split("\n")
        except (OSError, UnicodeDecodeError) as e:
            warns.append("Avoid list `%s` could not be read (%s) — check `phrases.avoid_lists`." % (given, type(e).__name__))
            continue
        n0 = len(rows)
        rows += [(ex, " ".join(line.split()), given) for line in lines for ex in [avoid_expression(line)] if ex]
        if len(rows) == n0:
            warns.append("Avoid list `%s`: no code span found in the first column of its table." % given)
    return rows, warns


def _forms(text):
    """The spellings an expression is compared by: lower case, hyphens as spaces, and an optional part such as `(s)`
    both left out and written out."""
    t = norm_text(text).lower()
    forms = (" ".join(re.split(r"[\s\-]+", v.strip())) for v in (re.sub(r"\([^)]*\)", "", t), re.sub(r"[()]", "", t)))
    return {" %s " % f for f in forms if f}


def avoid_hits(phrase, rows):
    """The rows whose expression contains the phrase, or is contained in it, as whole words."""
    ps = _forms(phrase)
    return [r for r in rows if any(p in e or e in p for p in ps for e in _forms(r[0]))]


# ---- checking a phrase -------------------------------------------------------------------------

def open_table(s):
    """(connection or None, meta) of the phrase table — opened read-only."""
    db = os.path.join(s["out_dir"], TABLE)
    if not os.path.isfile(db):
        return None, {}
    con = sqlite3.connect("file:%s?mode=ro" % db.replace("\\", "/").replace("?", "%3f").replace("#", "%23"), uri=True)
    return con, dict(con.execute("SELECT key, value FROM meta").fetchall())


def stale_notes(meta, s):
    """Lines saying the table counts something else than a live count does: other `phrases` settings, or a trial run
    on part of the corpus. Papers added since the build are no reason for a line here — see `rebuild_hint`."""
    notes = []
    if not meta:
        return notes
    if meta.get("settings_fingerprint") != settings_fingerprint(s):
        notes.append("What the phrase table counts has changed since it was built %s — the `phrases` settings (%s) or the "
                     "tool's own counting rules. Table figures follow the old ones — rebuild with `phrases`."
                     % (meta.get("generated", "?"), ", ".join(COUNTED_BY)))
    if meta.get("limit"):
        notes.append("This phrase table is a trial on the first %s papers of the corpus, not the whole corpus." % meta["limit"])
    return notes


def rebuild_hint(meta, rows, s):
    """One line suggesting a rebuild, or None. Adding papers is routine and a live count is always current, so nothing
    is said until the index has grown or shrunk by `rebuild_hint_percent` since the table was built — and then at most
    once every HINT_EVERY_DAYS days for that table. When it was last shown is kept in HINT_FILE of the output folder;
    where that file cannot be written, nothing is shown."""
    built, pct = _int(meta.get("index_rows")), s["rebuild_hint_percent"]
    if not built or pct <= 0 or abs(len(rows) - built) * 100 < pct * built:
        return None
    path, today = os.path.join(s["out_dir"], HINT_FILE), datetime.date.today()
    try:
        with open(path, encoding="utf-8") as f:
            seen = json.load(f)
        if seen.get("table") == meta.get("generated") and (
                today - datetime.date.fromisoformat(seen.get("shown", ""))).days < HINT_EVERY_DAYS:
            return None
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    try:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"table": meta.get("generated"), "shown": today.isoformat()}, f)
    except OSError:
        return None
    return ("The index has gone from %d to %d papers since the phrase table was built (%s). The `now` line is always "
            "current; the table line and the phrasebook date from then. When convenient, `phrases` brings them up to date."
            % (built, len(rows), (meta.get("generated") or "?")[:10]))


def table_row(con, phrase):
    key = table_key(phrase)
    cur = con.execute("SELECT * FROM phrases WHERE phrase = ?", (key,))
    r = cur.fetchone()
    return key, (dict(zip([c[0] for c in cur.description], r)) if r else None)


def format_row(row):
    secs = [(x, row["s_" + x]) for x in SECS]
    tot = sum(c for _, c in secs) or 1
    dist = " ".join("%s %d%%" % (x, round(100 * c / tot)) for x, c in secs if c)
    return "%d papers, %d occurrences, core %d, sections %s, median year %s" % (
        row["df"], row["count"], row["df_core"], dist, row["year_med"] or "-")


def snippet(text, m, width=220):
    """The sentence around a match — the period of an abbreviation such as Fig. or et al. is no boundary."""
    a, b = max(0, m.start() - width), min(len(text), m.end() + width)
    before = re.sub(r"\s+", " ", text[a:m.start()])
    seg = before + re.sub(r"\s+", " ", text[m.start():b])
    pos = len(before)
    prot = ABBR_RE.sub(lambda mm: mm.group(1) + "\x00", seg)
    left = max(prot.rfind(". ", 0, pos), prot.rfind("? ", 0, pos), prot.rfind("! ", 0, pos))
    right = min(x for x in (prot.find(". ", pos), prot.find("? ", pos), prot.find("! ", pos), len(prot)) if x >= 0)
    out = prot[left + 2 if left >= 0 else 0: right + 1 if right < len(prot) else len(prot)]
    return out.replace("\x00", ".").strip()


def count_live(phrase, docs, n=3):
    """Count a phrase in the documents' full text → (papers, occurrences, examples). Examples show current use in
    the field: core papers first, the newest first."""
    rx = phrase_regex(phrase)
    df = cnt = 0
    examples = []
    for d in sorted(docs, key=lambda d: (not d["core"], -year_of(d))):
        ms = list(rx.finditer(d["_text"]))
        if not ms:
            continue
        df += 1; cnt += len(ms)
        if len(examples) < n:
            marks = (" core" if d["core"] else "") + (" apart" if d.get("apart") else "")
            examples.append("[%s %s %s%s] %s" % (d["id"], d["year"] or "----", d["author"], marks, snippet(d["_text"], ms[0])))
    return df, cnt, examples
