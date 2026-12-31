# Phrase table and phrasebook

<!-- toc -->
**Contents**

- Config — the `phrases` block of `paperindex.config.json`
- What is written
- Seed folder
- Using it while writing
- Limits
<!-- /toc -->

For writing with the expressions the held literature actually uses, instead of plausible ones nobody wrote: `phrases` counts every 1–5 word phrase of the library once, and `phrase-check` answers for one expression while writing.

```bash
python -X utf8 "<tool>/papertool.py" phrases                       # the table; with seeds, also the phrasebook and its digest
python -X utf8 "<tool>/papertool.py" phrases --only digest          # one step: table, book or digest
python -X utf8 "<tool>/papertool.py" phrases --limit 30             # trial run on 30 papers, written to <out>_trial
python -X utf8 "<tool>/papertool.py" phrase-check "differs markedly" "in contrast to"
```

**numpy is needed for the table only** — `"<python>" -m pip install numpy`, for the interpreter that runs the tool.
Without it `phrases` stops and says so; `phrase-check` still counts in the full text, and `phrases --only book` and
`--only digest` still run (without `candidates.md`). Nothing else in paper-index uses a package.

## Config — the `phrases` block of `paperindex.config.json`

| Key | Default | Meaning |
|---|---|---|
| `out` | `_phrases` | Output folder, relative to `index_dir`. Refused inside the library, the full-text cache or the plugin |
| `seeds` | (none) | Seed folder of the phrasebook, relative to the config file. Without it only the table is built |
| `exclude_tags` | `[]` | Papers with one of these tags are left out of the corpus |
| `papers_apart` | (none) | A list file, relative to the config file. The papers whose DOIs it names are left out of the corpus and counted apart — any papers that should not shape what the corpus shows, your own for example |
| `core_tags` | `[]` | Papers with one of these tags are counted in the `df_core` column, and their sentences come first as examples |
| `min_chars` | 5000 | Shorter full text (a scan, a cover page) is left out |
| `max_cjk` | 200 | A text with more Hangul, kana or Han characters is not an English paper — left out |
| `min_df` | 3 | A phrase enters the table when it appears in at least this many papers. Lower it for a small library |
| `formulas` | `true` | Also count each phrase with chemical formulas replaced by `<f>` (`the <f> layer`) |
| `abbreviations` | `[]` | More abbreviations whose period does not end a sentence (the built-in list leans towards materials journals) |
| `boilerplate` | `[]` | More patterns of publisher text, as regular expressions (case ignored). A sentence matching one is left out, like those the built-in patterns catch (journal footers, licence lines). An invalid pattern is reported and skipped |
| `avoid_lists` | `[]` | Avoid lists, as paths relative to the config file. `phrase-check` prints the rows they hold for a phrase; a new row goes into the first list |
| `rebuild_hint_percent` | 20 | `phrase-check` suggests a rebuild once the index has grown or shrunk by this share since the table was built. 0: never |

Tag names are compared by their current name, so a name the preset's `renamed` retired still works. A tag no paper carries,
a missing cache file, an unknown key and an empty corpus or table are all reported. Examples are picked newest first.
With no `phrases` block the whole library is the corpus, and the tool says so. **Added papers need no rebuild**: the `now` line
of `phrase-check` is always current, and the rebuild suggestion comes at most once in 30 days. A table built with other settings, or by a
version of the tool that counted by other rules, is reported.

**Papers counted apart** (`papers_apart`) are out of the table, the phrasebook, the digest and the examples, so those show how
the other papers write. `phrase-check` adds an `apart:` line with their own count, and `--scope apart` counts in them alone and
shows their sentences — for staying consistent with what they already say. An expression they use is left out of the phrasebook's
"Rare" and "Absent" lists and of the digest's not-used lists, however few papers of the corpus have it. The list file is any text;
every DOI in it names a paper, and a DOI no indexed paper has is reported. A changed list makes the table read as built with other settings.

An avoid list is a Markdown table; the expression of a row is the first code span of its first cell (`research-writing` reads
the same lists by the same rule). A row is printed when its expression contains the phrase or is part of it, as whole words;
hyphens count as spaces, and an optional part such as `(s)` matches written or left out. A list that cannot be read, or has no such row, is reported.

## What is written

Everything goes to the output folder; these files hold sentences from the papers, so they stay with the index.

| File | Content |
|---|---|
| `phrases.sqlite` | Table `phrases`: `phrase`, `n` (words), `df` (papers), `count` (occurrences), `df_core`, `s_abs` … `s_unk` (occurrences per section), `year_med`, `content_words`, `has_f`. Table `meta`: when and from what it was built |
| `documents.csv` | Every indexed paper: in the corpus or the reason it is not, core, recognised sections |
| `build_summary.md` | Corpus size, sentences per section, what was removed |
| `phrasebook/<name>.md` | One per seed file: each seed with papers, occurrences, sections, surface forms and examples |
| `phrasebook/verb_collocations.md`, `candidates.md`, `summary.md`, `results.json` | Verbs after a subject noun; frequent phrases no seed covers; counts per file; the digest's input |
| `digest/<name>.md`, `digest/README.md` | The short form read while writing: per leaf the most used surface forms and what not to use |

`df` is the first sort key, so a phrase one paper repeats does not rise. In a phrase `#` is a number and `<f>` a formula.
A row with `content_words` 0 is a function-word bundle such as `of the`. Sections come from recognised headings and
can be off; `unk` is text under no recognised heading. Generated files are never edited by hand — change the seeds
or the config and build again. Paper IDs in them are those of the build; `documents.csv` names the files.

## Seed folder

One JSON file per phrasebook file; its name (without `.json`) names the output. Files starting with `_` are not seed files.
`templates/phrasebook/` is a small example to copy.

```json
{
  "title": "Results — how findings are reported",
  "section": "res",
  "use": "Results prose",
  "digest_bytes": 4096,
  "note": "a line printed under the title of the phrasebook file",
  "leaves": [
    {"leaf": "Referring to a figure or table", "seeds": ["as shown in {fig|figure|table} #", "{fig|figure} # shows"]},
    {"leaf": "Shapes", "kind": "vocabulary", "seeds": ["rod-like", "equiaxed"]}
  ]
}
```

- `section` — `abs`, `intro`, `exp`, `res`, `disc`, `concl` or null; it picks the section `candidates.md` is drawn from.
- `use` — what the file is read for (the digest index shows it). `digest_bytes` — size budget of its digest file (default 6144).
- `kind: "vocabulary"` — a leaf of single terms: the digest lists up to 20 of them, as written in the seed.
- Seed grammar — `{a|b|c}` alternatives (an empty one is allowed), `#` a number, a space matches spaces, hyphens and
  line breaks, `-` may be there or not. A seed with 25 or more alternatives in a group is shown apart as a wide pattern.
- `_flags.json` — `{"items": {"phrase": ["avoid" or "caution", "why"]}}`: a mark on entries that are frequent but not wanted.
- `_collocations.json` — `{"subjects": {"name": "regex"}, "verbs": ["grew", "grows", …]}` for the verb table.

Older seed folders are read as they are: a `file` key, the file names `_금지.json` and `_연어.json`, and the levels `금지` and `주의`.

## Using it while writing

1. Read only the digest file for the section at hand (`digest/README.md` lists what each is for).
2. Draft with the surface forms it lists; leave out what a leaf lists as not used.
3. Check an expression the digest does not have with `phrase-check`. With 0–1 papers, or when the examples show
   another meaning, do not use it and record it in the project's avoid list (`research-writing` `style-guide.md` "Usage").
   The exception is an expression the papers counted apart use while the corpus has 0–1 papers: the count alone does not rule it
   out — `phrase-check` says so on the `apart:` line, and the writer decides whether to keep it.
   With `avoid_lists` set, the same command shows what the lists already say about the expression — no separate search of the list.

## Limits

- The counts are over the papers you hold, not the field, and inherit how the library was collected.
- A count shows that an expression is used — not what it means, and not that its grammar is right. Read the examples.
- `phrase-check` does not see where in a sentence the phrase stands. When the choice depends on context
  (which verb takes this object), count that context in the full-text cache directly.
- The text is extracted automatically; heading recognition, the cut at the references and boilerplate removal are
  heuristics, and their results are in `build_summary.md`.
- Examples are for checking and are never copied into a manuscript.
