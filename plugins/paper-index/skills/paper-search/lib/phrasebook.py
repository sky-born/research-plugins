# -*- coding: utf-8 -*-
"""Phrasebook — hand-written seed phrases counted against the corpus, and the short digest read while writing.

A seed folder holds one JSON file per phrasebook file; the format is in `references/phrasebook.md`.
People decide what goes into the seeds; every number, surface form and example here is generated.

    seeds  →  phrasebook/<name>.md   each seed with papers, occurrences, sections, surface forms and examples
              phrasebook/verb_collocations.md, candidates.md, summary.md, results.json
           →  digest/<name>.md       per leaf, the most used surface forms and what not to use
              digest/verb_collocations.md, README.md

Seed grammar — `{a|b|c}` is a group of alternatives (an empty one is allowed), `#` a number, a space matches spaces,
hyphens and line breaks, `-` may be present or not. Both ends are word boundaries.
"""
import bisect, json, os, re, sqlite3, statistics, time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

from . import legacy, phrases, textio

FLAGS_FILE, COLLOCATIONS_FILE = "_flags.json", "_collocations.json"
BOOK_DIR, DIGEST_DIR, RESULTS = "phrasebook", "digest", "results.json"
LEVELS = ("avoid", "caution")
SEED_KEYS = {"file", "title", "section", "note", "use", "digest_bytes", "leaves"}
LEAF_KEYS = {"leaf", "seeds", "kind"}
VOCABULARY = "vocabulary"       # a leaf of single words (terms): the digest lists more of them, as written in the seed

MAX_PAT, MAX_ALT = 6000, 300    # a longer regex, or a group with more alternatives, is skipped as too wide
WIDE_ALT, WIDE_PAT = 25, 800    # wider than this is shown apart as a "wide pattern" — surface forms only
EX_WORDS = 32                   # words of an example sentence
TOP, TOP_VOCAB, MIN_DF, MIN_DF_VOCAB, MIN_TOP = 10, 20, 10, 5, 6
WIDE_FORMS, VERB_TOP, DIGEST_BYTES = 10, 6, 6144
ARTICLES = {"the", "a", "an"}


# ---- seeds -------------------------------------------------------------------------------------

def _read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_seeds(folder):
    """→ (specs, flags, collocations, warnings). A spec is one seed file: `file` (its name without .json), `title`,
    `section`, `note`, `use`, `digest_bytes` and `leaves` [{leaf, seeds, kind}]."""
    names = dict(textio.listdir(folder))
    specs, warns = [], []
    for key in sorted(names):
        if not key.lower().endswith(".json") or key.startswith("_"):
            continue
        stem = key[:-5]
        try:
            data = _read_json(os.path.join(folder, names[key]))
        except (OSError, ValueError) as e:
            warns.append("Seed file %s could not be read (%s) — skipped." % (key, e))
            continue
        if not isinstance(data, dict) or not isinstance(data.get("leaves"), list):
            warns.append("Seed file %s has no `leaves` list — skipped." % key)
            continue
        for k in sorted(set(data) - SEED_KEYS):
            warns.append("Seed file %s: `%s` is not a known key — ignored." % (key, k))
        if data.get("file") not in (None, stem):
            warns.append("Seed file %s: its `file` value %r differs from the file name — the file name is used." % (key, data["file"]))
        section = data.get("section")
        if section is not None and section not in phrases.SECS:
            warns.append("Seed file %s: section %r is not one of %s — ignored." % (key, section, ", ".join(phrases.SECS)))
            section = None
        budget = data.get("digest_bytes")
        if budget is not None and (not isinstance(budget, int) or isinstance(budget, bool) or budget <= 0):
            warns.append("Seed file %s: `digest_bytes` is not a positive number — the default is used." % key)
            budget = None
        leaves = []
        for leaf in data["leaves"]:
            if not isinstance(leaf, dict) or not isinstance(leaf.get("leaf"), str) or not isinstance(leaf.get("seeds"), list):
                warns.append("Seed file %s: a leaf without a `leaf` name and a `seeds` list — skipped." % key)
                continue
            for k in sorted(set(leaf) - LEAF_KEYS):
                warns.append("Seed file %s, leaf %r: `%s` is not a known key — ignored." % (key, leaf["leaf"], k))
            kind = leaf.get("kind")
            if kind not in (None, VOCABULARY):
                warns.append("Seed file %s, leaf %r: kind %r is not known — ignored." % (key, leaf["leaf"], kind))
                kind = None
            seeds = []
            for x in leaf["seeds"]:
                if isinstance(x, str) and x.strip() and x not in seeds:
                    seeds.append(x)
            if len(seeds) != len(leaf["seeds"]):
                warns.append("Seed file %s, leaf %r: %d empty, repeated or non-text seed(s) dropped." % (
                    key, leaf["leaf"], len(leaf["seeds"]) - len(seeds)))
            leaves.append({"leaf": leaf["leaf"], "seeds": seeds, "kind": kind})
        specs.append({"file": stem, "title": data.get("title") or stem, "section": section, "note": data.get("note") or "",
                      "use": data.get("use") or "", "digest_bytes": budget, "leaves": leaves})
    flags = {}
    name = names.get(FLAGS_FILE) or names.get(textio.nfc(legacy.LEGACY_FLAGS_FILE))
    if name:
        try:
            items = _read_json(os.path.join(folder, name)).get("items") or {}
        except (OSError, ValueError, AttributeError) as e:
            items = {}
            warns.append("Flags file %s could not be read (%s) — no flags." % (name, e))
        for phrase, value in items.items():
            level, why = (list(value) + ["", ""])[:2] if isinstance(value, (list, tuple)) else (value, "")
            level = legacy.LEGACY_FLAG_LEVELS.get(level, level)
            if level not in LEVELS:
                warns.append("Flags file: level %r of %r is not one of %s — read as caution." % (level, phrase, ", ".join(LEVELS)))
                level = "caution"
            flags[phrase.lower()] = [level, why or ""]
    colloc = None
    name = names.get(COLLOCATIONS_FILE) or names.get(textio.nfc(legacy.LEGACY_COLLOCATIONS_FILE))
    if name:
        try:
            colloc = _read_json(os.path.join(folder, name))
            if not isinstance(colloc.get("subjects"), dict) or not isinstance(colloc.get("verbs"), list):
                raise ValueError("it needs a `subjects` object and a `verbs` list")
        except (OSError, ValueError, AttributeError) as e:
            colloc = None
            warns.append("Collocations file %s could not be read (%s) — no verb collocations." % (name, e))
    if not specs:
        warns.append("No seed file in %s — the phrasebook is empty." % folder)
    elif not any(leaf["seeds"] for spec in specs for leaf in spec["leaves"]):
        warns.append("The seed files in %s hold no seed — the phrasebook is empty." % folder)
    return specs, flags, colloc, warns


def _frag(t):
    out = []
    for ch in t:
        if ch == " ":
            out.append(r"\.?[\s\-]+")           # "Fig. 3", "et al. reported" — a period after an abbreviation
        elif ch == "#":
            out.append(r"\d+(?:[.,]\d+)?")
        elif ch == "-":
            out.append(r"[\-\s]?")
        else:
            out.append(re.escape(ch))
    return "".join(out)


def seed_pattern(seed):
    """→ (regex source, the largest number of alternatives in one group)."""
    x = seed.strip().lower()
    out, i, widest = [], 0, 0
    while i < len(x):
        if x[i] == "{":
            j = x.index("}", i)
            alts = x[i + 1:j].split("|")
            widest = max(widest, len(alts))
            out.append("(?:" + "|".join(_frag(a) for a in alts) + ")")
            i = j + 1
        else:
            j = x.find("{", i)
            j = len(x) if j < 0 else j
            out.append(_frag(x[i:j]))
            i = j
    return r"(?<![a-z0-9])" + "".join(out) + r"(?![a-z])", widest


def is_wide(seed):
    pat, widest = seed_pattern(seed)
    return widest >= WIDE_ALT or len(pat) > WIDE_PAT


def literal_hint(seed):
    """The longest word outside the alternative groups — a paper without it is not scanned with the regex."""
    plain = re.sub(r"\{[^}]*\}", " ", seed.lower())
    words = [w for w in re.split(r"[^a-z]+", plain) if len(w) >= 4]
    return max(words, key=len) if words else ""


def compile_seeds(specs):
    """→ ({(file, leaf, seed): regex}, tasks for `scan`, skipped [(file, leaf, seed start, pattern length or -1, why)])."""
    compiled, tasks, skipped = {}, [], []
    for spec in specs:
        for leaf in spec["leaves"]:
            for seed in leaf["seeds"]:
                key = (spec["file"], leaf["leaf"], seed)
                try:
                    pat, widest = seed_pattern(seed)
                except ValueError:
                    skipped.append((spec["file"], leaf["leaf"], seed[:80], -1, "a `{` without its `}`"))
                    continue
                if len(pat) > MAX_PAT or widest > MAX_ALT:
                    skipped.append((spec["file"], leaf["leaf"], seed[:80], len(pat), "%d alternatives" % widest))
                    continue
                try:
                    compiled[key] = re.compile(pat, re.I)
                except re.error as e:
                    skipped.append((spec["file"], leaf["leaf"], seed[:80], -1, str(e)))
                    continue
                tasks.append((key, pat, literal_hint(seed)))
    return compiled, tasks, skipped


# ---- scanning ----------------------------------------------------------------------------------

def build_corpus(docs, s):
    """The included documents as scan units: the preprocessed sentences joined by line breaks, with the start
    offset and the section of each sentence."""
    sents_of, _infos, _kinds, _n = phrases.prepared(docs, s)
    corpus = []
    for d in docs:
        text, starts, secs, pos = [], [], [], 0
        for sec, sent, _raw, _tpl in sents_of[d["id"]]:
            starts.append(pos); secs.append(sec); text.append(sent)
            pos += len(sent) + 1
        corpus.append({"id": d["id"], "year": phrases.year_of(d), "author": d["author"], "core": d["core"],
                       "text": "\n".join(text), "starts": starts, "secs": secs, "sents": text})
    return corpus


_CORPUS, _APART = None, ()


def _init(corpus, apart=()):
    global _CORPUS, _APART
    _CORPUS, _APART = corpus, apart


def _norm_form(x):
    return re.sub(r"\d+(?:[.,]\d+)?", "#", re.sub(r"\s+", " ", x.lower())).strip()


def _mark(d):
    return " core" if d["core"] else ""


def _clip(sent, a, b, words=45):
    """The sentence with the match in bold, cut to about `words` words around it."""
    marked = sent[:a] + "**" + sent[a:b] + "**" + sent[b:]
    toks = marked.split()
    if len(toks) <= words:
        return marked
    hit = next((i for i, t in enumerate(toks) if "**" in t), 0)
    lo = max(0, hit - words // 2); hi = min(len(toks), lo + words)
    lo = max(0, hi - words)
    return ("… " if lo else "") + " ".join(toks[lo:hi]) + (" …" if hi < len(toks) else "")


def scan(task):
    """(key, regex source, hint) → (key, statistics of one seed). Runs in a worker process. `apart` is the number of
    papers counted apart that have the seed — a count only: their forms and sentences stay out of the results."""
    key, pat, hint = task
    rx = re.compile(pat, re.I)
    df = count = core = 0
    sec = Counter(); forms = Counter(); years = []
    cands = []                                  # (priority, example)
    for d in _CORPUS:
        if hint and hint not in d["text"].lower():
            continue
        first, n = None, 0
        for m in rx.finditer(d["text"]):
            n += 1
            forms[_norm_form(m.group(0))] += 1
            k = bisect.bisect_right(d["starts"], m.start()) - 1
            sec[d["secs"][k]] += 1
            if first is None:
                first = (k, m.start() - d["starts"][k], m.end() - d["starts"][k])
        if not n:
            continue
        df += 1; count += n
        core += d["core"]
        if d["year"]:
            years.append(d["year"])
        k, a, b = first
        pr = (not d["core"], -d["year"])        # examples show current use in the field: core papers first, the newest first
        cands.append((pr, "[%s %s %s%s] %s" % (d["id"], d["year"] or "----", d["author"], _mark(d),
                                              _clip(d["sents"][k], a, b, EX_WORDS))))
    cands.sort()
    apart = sum(1 for d in _APART if not (hint and hint not in d["text"].lower()) and rx.search(d["text"]))
    return key, {"df": df, "count": count, "core": core, "sec": dict(sec),
                 "forms": forms.most_common(3), "year_med": int(statistics.median(years)) if years else 0,
                 "examples": [c[1] for c in cands[:2]], "apart": apart}


def scan_all(tasks, corpus, jobs, say=print, apart=()):
    """Scan every seed, in `jobs` worker processes; one process when a pool cannot be started."""
    results, t0 = {}, time.time()

    def collect(pairs):
        for i, (key, r) in enumerate(pairs, 1):
            results[key] = r
            if i % 200 == 0:
                say("  %d of %d seeds, %.0f s" % (i, len(tasks), time.time() - t0))

    if jobs > 1 and len(tasks) > 1:
        try:
            with ProcessPoolExecutor(max_workers=jobs, initializer=_init, initargs=(corpus, apart)) as ex:
                collect(ex.map(scan, tasks, chunksize=8))
            return results
        except (OSError, RuntimeError) as e:        # no worker processes here (BrokenProcessPool is a RuntimeError)
            say("※ Worker processes could not be used (%s) — scanning in one process." % e)
            results.clear()
    _init(corpus, apart)
    collect(map(scan, tasks))
    return results


# ---- flags -------------------------------------------------------------------------------------

def flag_note(seed, forms, flags):
    """' — **level**: why' for a seed whose text or surface forms hit the flags, else ''."""
    for k in [seed.lower()] + [f for f, _ in forms]:
        bare = re.sub(r"[{}|]", " ", k)
        for phrase, (level, why) in flags.items():
            if phrase == k or phrase in bare:
                return " — **%s**%s" % (level, ": " + why if why else "")
    return ""


def flag_of(form, flags):
    for phrase, (level, _why) in flags.items():
        if phrase == form or (" " in phrase and phrase in form) or (
                " " not in phrase and re.search(r"(?<![a-z])%s(?![a-z])" % re.escape(phrase), form)):
            return level
    return None


# ---- phrasebook --------------------------------------------------------------------------------

def _sections(sec):
    tot = sum(sec.values()) or 1
    top = sorted(sec.items(), key=lambda kv: -kv[1])[:2]
    return " / ".join("%s %d %%" % (x, round(100 * c / tot)) for x, c in top)


def _forms(forms):
    return ", ".join("`%s` %d" % (f, c) for f, c in forms)


def book_file(spec, results, flags, n_docs):
    lines = ["# %s" % spec["title"], "",
             "> **Generated — do not edit by hand.** Seeds `%s.json` → `papertool.py phrases` → this file. Counts are over "
             "the %d papers of the corpus (`../%s`). Examples are for checking the meaning and are never copied into a "
             "manuscript; the paper IDs in them are those of this build (`../%s`)." % (
                 spec["file"], n_docs, phrases.SUMMARY, phrases.DOCUMENTS), ""]
    if spec["note"]:
        lines += ["> " + spec["note"], ""]
    lines += ["**How to read** — an entry is `seed` — papers, occurrences, core papers, main sections, median "
              "year. `forms` are the three most frequent surface forms (numbers as #). **avoid** and **caution** come from "
              "the flags file of the seed folder. \"Rare\" and \"Absent\" at the end of a leaf are expressions the "
              "literature does not use — **do not use them.** Both leave out an expression that the papers counted "
              "apart use (`papers_apart` in the config): `phrase-check` gives its counts, and the writer decides.", ""]
    stats = {"seeds": 0, "zero": 0, "rare": 0}
    for li, leaf in enumerate(spec["leaves"], 1):
        lines += ["## %d. %s" % (li, leaf["leaf"]), ""]
        rows = [(seed, results[(spec["file"], leaf["leaf"], seed)]) for seed in leaf["seeds"]
                if (spec["file"], leaf["leaf"], seed) in results]
        stats["seeds"] += len(rows)
        rows.sort(key=lambda x: (-x[1]["df"], -x[1]["count"]))
        wide = [(x, r) for x, r in rows if r["df"] >= 3 and is_wide(x)]
        main = [(x, r) for x, r in rows if r["df"] >= 3 and not is_wide(x)]
        rare = [(x, r) for x, r in rows if 1 <= r["df"] <= 2]
        zero = [(x, r) for x, r in rows if r["df"] == 0]
        stats["rare"] += len(rare); stats["zero"] += len(zero)
        rare = [(x, r) for x, r in rare if not r.get("apart")]      # the summary counts every seed; the two lists
        zero = [x for x, r in zero if not r.get("apart")]           # leave out what the papers counted apart use
        for seed, r in main:
            lines.append("- **`%s`** — %d papers, %s occurrences, core %d, %s, ~%s%s" % (
                seed, r["df"], format(r["count"], ","), r["core"], _sections(r["sec"]),
                r["year_med"] or "?", flag_note(seed, r["forms"], flags)))
            if r["forms"]:
                lines.append("  forms: " + _forms(r["forms"]))
            for ex in r["examples"]:
                lines.append("  ↳ " + ex)
        if wide:
            lines += ["", "**Wide patterns (for reference) — many alternatives, so read the surface forms, not the paper count**", ""]
            for seed, r in wide:
                lines.append("- `%s` — %d papers, %s occurrences, forms %s%s" % (
                    seed[:90] + ("…" if len(seed) > 90 else ""), r["df"], format(r["count"], ","),
                    _forms(r["forms"]), flag_note(seed, r["forms"], flags)))
        if rare:
            lines += ["", "**Rare (1–2 papers) — not a standard expression**", ""]
            for seed, r in rare:
                lines.append("- `%s` — %d papers, %s" % (seed, r["df"], ", ".join("`%s`" % f for f, _ in r["forms"])))
        if zero:
            lines += ["", "**Absent from the corpus (0 papers) — do not use**", "", ", ".join("`%s`" % x for x in zero)]
        lines.append("")
    return lines, stats


def verb_collocations(colloc, corpus):
    """→ (lines of the file, {subject: [(verb, papers, occurrences), …]}) — the digest uses the second value."""
    verbs = sorted(set(colloc["verbs"]), key=len, reverse=True)
    valt = "|".join(_frag(v) for v in verbs)
    lines = ["# Verb collocations — verbs within three words after a subject noun", "",
             "> **Generated — do not edit by hand.** From the collocations file of the seed folder. Only a verb within three "
             "words after the subject is counted, so passives and relative clauses are caught in part. Values are papers and "
             "occurrences; examples are for checking only.", ""]
    data = {}
    for name, srx in colloc["subjects"].items():
        try:
            rx = re.compile(r"(?<![a-z])(?:%s)(?:\s+[a-z\-]+){0,3}?\s+(%s)(?![a-z])" % (srx, valt), re.I)
        except re.error as e:
            lines += ["## %s" % name, "", "The subject pattern is not a valid regex (%s)." % e, ""]
            continue
        df, cnt, ex, best = Counter(), Counter(), {}, {}
        for d in corpus:
            seen, pr = set(), (not d["core"], -d["year"])
            for m in rx.finditer(d["text"]):
                v = _norm_form(m.group(1))
                cnt[v] += 1; seen.add(v)
                if v not in best or pr < best[v]:           # the example comes from a core paper if there is one, the newest
                    k = bisect.bisect_right(d["starts"], m.start()) - 1
                    a, b = m.start() - d["starts"][k], m.end() - d["starts"][k]
                    ex[v] = "[%s %s %s%s] %s" % (d["id"], d["year"] or "----", d["author"], _mark(d), _clip(d["sents"][k], a, b, 24))
                    best[v] = pr
            df.update(seen)
        if not cnt:
            continue
        top = sorted(cnt.items(), key=lambda kv: (-df[kv[0]], -kv[1]))[:25]
        data[name] = [(v, df[v], c) for v, c in top]
        lines += ["## %s" % name, "", "| Verb | Papers | Occurrences | Example |", "|---|---|---|---|"]
        lines += ["| `%s` | %d | %d | %s |" % (v, df[v], c, ex[v].replace("|", "¦")) for v, c in top]
        lines.append("")
    return lines, data


def candidates(specs, compiled, s):
    """Frequent phrases of a section that no seed of that section's file covers — None without a phrase table."""
    db = os.path.join(s["out_dir"], phrases.TABLE)
    if not os.path.isfile(db):
        return None
    con, _meta = phrases.open_table(s)
    lines = ["# Candidates — frequent phrases no seed covers", "",
             "> **Generated.** 3–5 word phrases of the phrase table with half or more of their occurrences in one section "
             "(in 8 or more papers, two or more content words) that **no seed of that section's file matches**. Copy the ones "
             "worth keeping into a seed file and build again.", ""]
    for spec in specs:
        sec = spec["section"]
        if not sec:
            continue
        rxs = [rx for (f, _, _), rx in compiled.items() if f == spec["file"]]
        rows = con.execute("SELECT phrase, df, count, s_%s FROM phrases WHERE n BETWEEN 3 AND 5 AND content_words>=2 "
                           "AND has_f=0 AND df>=8 AND s_%s*1.0/count>=0.5 ORDER BY df DESC, count DESC, phrase LIMIT 400" % (sec, sec)).fetchall()
        picked = []
        for ph, df, c, sc in rows:
            if any(rx.search(ph) for rx in rxs):
                continue
            picked.append("- `%s` — %d papers, %d occurrences, %s %d %%" % (ph, df, c, sec, round(100 * sc / c)))
            if len(picked) >= 30:
                break
        lines += ["## %s (%s)" % (spec["file"], sec), ""] + picked + [""]
    con.close()
    return lines


def _write(path, lines):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


def _stale_files(folder, wanted):
    """Markdown files of a generated folder that this build did not write — left from a seed file since renamed or removed."""
    if not os.path.isdir(folder):
        return []
    return [key for key, _name in textio.listdir(folder) if key.lower().endswith(".md") and key not in wanted]


def build_book(docs, s, jobs=1, limit=None, say=print):
    """Scan the seeds against the corpus and write the phrasebook folder. Returns the warnings."""
    t0 = time.time()
    specs, flags, colloc, warns = load_seeds(s["seeds_dir"])
    compiled, tasks, skipped = compile_seeds(specs)
    say("Seed files %d, seeds %d, skipped %d" % (len(specs), len(tasks), len(skipped)))
    for w in skipped:
        say("  ! %s / %s / %s (pattern length %s, %s)" % w)
    inc = [d for d in docs if d["included"]]
    if limit:
        inc = inc[:limit]
    corpus = build_corpus(inc, s)
    apart = build_corpus([d for d in docs if d.get("apart") and d["_text"]], s)      # prepared on their own
    n_docs = len(corpus)
    say("Corpus of %d papers ready in %.0f s%s" % (n_docs, time.time() - t0, ", %d counted apart" % len(apart) if apart else ""))
    results = scan_all(tasks, corpus, jobs, say, apart)
    say("Seeds scanned in %.0f s" % (time.time() - t0))

    out = os.path.join(s["out_dir"], BOOK_DIR)
    os.makedirs(out, exist_ok=True)
    generated = time.strftime("%Y-%m-%d %H:%M")
    summary = ["# Phrasebook — build summary (%s)" % generated, "",
               "Written by `papertool.py phrases`. Corpus of %d papers (`../%s`), %d seeds, %d skipped." % (
                   n_docs, phrases.SUMMARY, len(tasks), len(skipped)), "",
               "| File | Leaves | Seeds | In 0 papers | In 1–2 papers |", "|---|---|---|---|---|"]
    written = {"summary.md"}
    for spec in specs:
        lines, st = book_file(spec, results, flags, n_docs)
        _write(os.path.join(out, spec["file"] + ".md"), lines)
        written.add(spec["file"] + ".md")
        summary.append("| `%s.md` | %d | %d | %d | %d |" % (spec["file"], len(spec["leaves"]), st["seeds"], st["zero"], st["rare"]))
    if skipped:
        summary += ["", "## Skipped seeds — too wide or not a valid pattern (fix them and build again)", ""]
        summary += ["- `%s` / %s / `%s…` (pattern length %s, %s)" % w for w in skipped]
    verb_data = {}
    if colloc:
        lines, verb_data = verb_collocations(colloc, corpus)
        _write(os.path.join(out, "verb_collocations.md"), lines)
        written.add("verb_collocations.md")
    lines = candidates(specs, compiled, s)
    if lines:
        _write(os.path.join(out, "candidates.md"), lines)
        written.add("candidates.md")
    else:
        summary += ["", "No `candidates.md`: there is no phrase table (`phrases --only table` builds it)."]
    dump = {"generated": generated, "n_docs": n_docs, "flags": flags,
            "files": [{"file": x["file"], "title": x["title"], "section": x["section"], "note": x["note"], "use": x["use"],
                       "digest_bytes": x["digest_bytes"],
                       "leaves": [{"leaf": leaf["leaf"], "kind": leaf["kind"]} for leaf in x["leaves"]]} for x in specs],
            "seeds": [dict(file=f, leaf=leaf, seed=seed, wide=is_wide(seed), **r) for (f, leaf, seed), r in results.items()],
            "verbs": verb_data}
    with open(os.path.join(out, RESULTS), "w", encoding="utf-8", newline="\n") as f:
        json.dump(dump, f, ensure_ascii=False)
    summary += ["", "Time %.0f s" % (time.time() - t0)]
    _write(os.path.join(out, "summary.md"), summary)
    say("\n".join(summary[4:]))
    for key in _stale_files(out, written):
        warns.append("%s/%s was not written by this build (its seed file is gone?) — delete it if it is no longer wanted." % (BOOK_DIR, key))
    return warns


# ---- digest ------------------------------------------------------------------------------------

def good_form(form):
    """A surface form worth listing: it has a content word and does not end in an article."""
    toks = form.split()
    if not toks or toks[-1] in ARTICLES:
        return False
    return any(t not in phrases.STOP and t != "#" for t in toks)


def _pick_form(row):
    return next((f for f, _ in row["forms"] if good_form(f)), None)


def _short(seed, n=44):
    return seed if len(seed) <= n else seed[:n - 1] + "…"


def digest_file(spec, seeds, flags, top, n_docs):
    lines = ["# %s — digest" % spec["title"], "",
             "> Generated (`papertool.py phrases`). Paper counts are over the %d papers of the corpus; a surface form is the "
             "form used most often (numbers as #). Evidence, examples and patterns: `../%s/%s.md`. Check a new expression "
             "with `papertool.py phrase-check`. \"Wide patterns\" lists surface forms of seeds with many alternatives, with "
             "occurrences (not papers)." % (n_docs, BOOK_DIR, spec["file"]), ""]
    for li, leaf in enumerate(spec["leaves"], 1):
        rows = [x for x in seeds if x["leaf"] == leaf["leaf"]]
        vocab = leaf.get("kind") == VOCABULARY
        k, floor = (TOP_VOCAB, MIN_DF_VOCAB) if vocab else (top, MIN_DF)
        cand = [x for x in rows if not x["wide"] and x["df"] >= 3]
        if vocab:
            cand = [x for x in cand if "{" not in x["seed"] and " " not in x["seed"].strip()]
        cand.sort(key=lambda x: (-x["df"], -x["count"]))
        picked, seen = [], set()
        for x in cand:
            form = x["seed"].lower() if vocab else _pick_form(x)
            if not form or form in seen:
                continue
            level = flag_of(form, flags)
            if level == "avoid":
                continue
            if x["df"] < floor and len(picked) >= 3:
                break
            seen.add(form)
            picked.append("`%s` %d%s" % (form, x["df"], " (caution)" if level == "caution" else ""))
            if len(picked) >= k:
                break
        lines.append("**%d. %s** — %s" % (li, leaf["leaf"], ", ".join(picked) or "(none above the threshold)"))
        wide_forms = {}
        for x in rows:
            if x["wide"] and x["df"] >= 3:
                for f, c in x["forms"]:
                    if good_form(f) and f not in seen and flag_of(f, flags) != "avoid":
                        wide_forms[f] = max(wide_forms.get(f, 0), c)
        if wide_forms:
            topw = sorted(wide_forms.items(), key=lambda kv: -kv[1])[:WIDE_FORMS]
            lines.append("  wide patterns (occurrences): " + ", ".join("`%s` %d" % (f, c) for f, c in topw))
        unused = [_short(x["seed"]) for x in sorted(rows, key=lambda x: x["df"]) if x["df"] <= 2 and not x.get("apart")]
        if unused:
            lines.append("  not used (0–2 papers): " + ", ".join("`%s`" % a for a in unused))
        lines.append("")
    return "\n".join(lines) + "\n"


def build_digest(s, say=print):
    """Write the digest folder from `phrasebook/results.json` — seconds, no scan of the corpus. Returns the warnings."""
    src = os.path.join(s["out_dir"], BOOK_DIR, RESULTS)
    if not os.path.isfile(src):
        raise SystemExit("No %s/%s in %s. Build the phrasebook first (`phrases --only book`)." % (BOOK_DIR, RESULTS, s["out_dir"]))
    data = _read_json(src)
    flags = {k: tuple(v) for k, v in (data.get("flags") or {}).items()}
    out = os.path.join(s["out_dir"], DIGEST_DIR)
    os.makedirs(out, exist_ok=True)
    n_docs, report, written = data["n_docs"], [], {"README.md"}
    for spec in data["files"]:
        seeds = [x for x in data["seeds"] if x["file"] == spec["file"]]
        budget, top = spec.get("digest_bytes") or DIGEST_BYTES, TOP
        while True:
            text = digest_file(spec, seeds, flags, top, n_docs)
            size = len(text.encode("utf-8"))
            if size <= budget or top <= MIN_TOP:
                break
            top -= 1
        with open(os.path.join(out, spec["file"] + ".md"), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        written.add(spec["file"] + ".md")
        report.append((spec["file"], spec.get("use") or spec["title"], size, top, size > budget))
    if data.get("verbs"):
        lines = ["# Verb collocations — digest (verbs within three words after the subject, papers)", "",
                 "> Generated. The full table and examples: `../%s/verb_collocations.md`." % BOOK_DIR, ""]
        lines += ["- **%s** — %s" % (subj, ", ".join("`%s` %d" % (verb, df) for verb, df, _ in rows[:VERB_TOP]))
                  for subj, rows in data["verbs"].items()]
        _write(os.path.join(out, "verb_collocations.md"), lines)
        written.add("verb_collocations.md")
        size = os.path.getsize(os.path.join(out, "verb_collocations.md"))
        report.append(("verb_collocations", "the verb that goes with a subject noun", size, VERB_TOP, False))
    idx = ["# Digest — start here when writing a sentence", "",
           "Generated (`papertool.py phrases`, results of %s). The full phrasebook and the evidence are in `../%s/`; the "
           "corpus and its limits in `../%s`." % (data["generated"], BOOK_DIR, phrases.SUMMARY), "",
           "| File | Read for | Bytes | Forms per leaf |", "|---|---|---|---|"]
    idx += ["| `%s.md` | %s | %s%s | %d |" % (f, use.replace("|", "¦"), format(size, ","), " (over its budget)" if over else "", top)
            for f, use, size, top, over in report]
    idx += ["", "## Procedure — when asked to write a sentence", "",
            "1. Decide which section and which leaf the sentence belongs to.",
            "2. Read only the one to three digest files that cover it. Open the full phrasebook only for evidence or examples.",
            "3. Draft with the surface forms listed there. Do not use what a leaf lists as not used, nor an expression of "
            "the project's avoid list.",
            "4. Check a phrase the digest does not have with `papertool.py phrase-check \"<phrase>\"`. With 0–1 papers, or when "
            "the examples show another meaning, do not use it and add it to the avoid list. The exception is an expression "
            "the papers counted apart use (the `apart:` line, where the config has `papers_apart`): the count alone does not "
            "rule it out, and the writer decides. A leaf's not-used list leaves such an expression out.", "",
            "Frequency is not a recommendation: a **caution** mark and the project's style rules come first, and a paper "
            "count shows that an expression is used, not that its grammar is right."]
    _write(os.path.join(out, "README.md"), idx)
    for f, _use, size, top, over in report:
        say("  %-28s %6s B, %d per leaf%s" % (f, format(size, ","), top, "  ! over its budget" if over else ""))
    say("→ %s" % out)
    return ["%s/%s was not written by this build (its seed file is gone?) — delete it if it is no longer wanted." % (DIGEST_DIR, key)
            for key in _stale_files(out, written)]
