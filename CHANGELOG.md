# Changelog

User-facing changes to each plugin, newest first. Each released version gets a `### <version> — <date>` entry at the top of its plugin's section.
`python scripts/release.py check` stops when a raised version has no entry.

## research-writing

### 0.14.6 — 2026-12-31

- `style-guide.md` — one replacement in the "Avoid — colloquialism, metaphor and rhetoric" table put `however` inside the sentence, against the rule
  of the same document that a conjunctive adverb opens the sentence. It now reads `However, this X is accompanied by ...`

### 0.14.5 — 2026-12-31

- `style-guide.md` "Usage" — where the literature config names the avoid list in `phrases.avoid_lists` (paper-index 0.14.0), `phrase-check`
  prints the rows the list holds for an expression, so the list need not be searched by hand
- The same bullet — an expression that the papers counted apart use (`phrases.papers_apart`, a list of papers left out of the corpus)
  while the other papers hardly do is not dropped on the count alone: both counts are given and the user decides

### 0.14.4 — 2026-12-30

- `style-guide.md` "Usage" — where the literature index has a phrasebook digest (paper-index 0.13.0), read the digest file for the section
  before drafting, and check an expression it does not list with `phrase-check`
- `style-guide.md` and `citation-rules.md` — the examples are invented and belong to no field. The two tables of expressions to avoid keep
  their 41 rows; in 10 of them `X` or a plain noun stands where a material or a sample was named. The rules themselves are unchanged
- `tracker-workflow.md` — the code identifiers in the location examples are invented ones

### 0.14.3 — 2026-12-28

- Every tool answers `--help` with a short usage, one line per option, and writes nothing. `index_records.py --help` used to rebuild the
  record index, and `check_numbers.py --help` stopped with `FileNotFoundError`
- A tool refuses an option it does not know and writes nothing — `index_records.py` used to rebuild the index whatever the argument.
  The exit code is 2, except where 2 has another meaning: `check_sync.py` exits 3, as its description said (it used to exit 2, the
  code of an unconfirmed ERROR), and `new_pending.py` and `new_record.py` exit 1
- `index_records.py --check-targets` ends a line with the count when its list is empty, instead of an empty `— `
- **Existing projects** — after updating the plugin, run `update_tools.py <project> --apply` once to bring in the new tool copies.
  Copies that have not been updated keep working as they are

### 0.14.2 — 2026-11-28

- A save of a shared file (`tools/_sync.py`, used by `new_pending.py`, `replace_once` and the sync state) waits out a reader. Windows refuses
  to replace a file while another process has it open — another session reading it for its own pre-save check — and the save failed with
  `PermissionError` and left a `<file>.tmp<pid>` behind. It now tries again for about two seconds, and a save that still fails removes its
  temporary file
- **Existing projects** — after updating the plugin, run `update_tools.py <project> --apply` once to bring in the new `_sync.py`.
  Copies that have not been updated keep working as they are

### 0.14.1 — 2026-11-27

- New managed tool `tools/_textio.py` — the one definition of `nfc` and the Hangul character class, shared with paper-index.
  `_config.py` imports it, so the updated tools need it beside them
- `update_tools.py --apply` adds a missing required module (`_textio.py` · `_config.py` · `_location.py` · `_sync.py`, the modules the other tools import)
  without `--add`, in a project that has the tool set. Any other missing tool still needs `--add`
- **Existing projects** — after updating the plugin, run `update_tools.py <project> --apply` once; it brings `_config.py` and `_textio.py` in together.
  Copies that have not been updated keep working as they are
- Location syntax: the text of a cell is read in NFC, and Hangul written in decomposed form (pasted from a macOS file name) counts as Hangul
- The state-folder name of a project or computer whose name contains a stand-alone Hangul jamo (such as `ㄱ`) keeps it now instead of turning it into `-`,
  so such a project starts a new state folder once. Names made of syllables, Latin letters and other characters keep the name they had
- `references/environment.md`: scripts written during a session compare file names in NFC and open a file by the name the listing returned

### 0.14.0 — 2026-11-25

- The format the tools write into a project is English — block markers (`<!-- location-table -->` · `<!-- now -->` · `<!-- archived-list:A -->` …),
  the generation stamp, column names (`Item` · `Location` · `Trigger` · `Status` · `Note` …), completion-record fields (`**Completed**` · `**Target**` · `**Status**`),
  status words (`applied (awaiting confirmation)` · `confirmed` · `closed` · `done` · `waiting` …), the `now` trigger, the focus line, the generated blocks
  and the record index. The Korean spellings of earlier versions are read forever; they are listed, with their meanings, in one legacy section of
  `tools/_config.py`, and `tracker-workflow.md` "Format tokens" describes the rules
- A project's format is read from its anchors (markers, stamps, `| ID |` header rows). The writing tools refuse a project whose anchors are still Korean
  or mixed (exit 5); diagnosis keeps working. The sync check gains S9 — mixed anchors are an ERROR, Korean ones an INFO
- `update_tools.py` migrates an existing project in the same run (`migrate_format.py`): without `--apply` it previews; with `--apply` it updates the tool
  copies, rewrites the marker lines, stamp lines and known column names, and rebuilds the generated files. Completion records, archive rows, status
  and trigger values, headings and `project.json` stay as written. Idempotent, under the write lock, with Drive snapshots before and after.
  It refuses while the sync check has an open ERROR other than S9, and a managed tool the project never installed does not block it
- English status words count only at the head of the cell; `needed` or `waiting` anywhere keeps an item open (`done (visual check needed)`)
- New projects get English templates and a shorter `CLAUDE.md` — §1 identity · §2 what to read for each task · §3 the single source of each record ·
  §4 the session start and end commands · §5 read-only sources · §6 domain limits. It leaves out the folder map and the full tool list, points to the
  `manuscript-workflow` reference table instead of copying it, and points to rules kept in the skills rather than repeating them. The chapter outline
  and the manuscript's own writing rules go to a new `writing_guide.md`, which is read only when writing. Existing projects keep their `CLAUDE.md`;
  it is written only when a project is created
- `grammar_baseline.py` writes English keys and the packet format `grammar-packet/2`; older baselines and packets are read
- The sync loss report (S6) leaves out anchor lines, so the migration does not raise it on other computers
- Location syntax: a plain word after a code file counts only as an item of a file list (after the file or `·` / `,`), so English remarks after a
  file are no longer read as section names, and a backticked `Class.method` is one identifier. A record index can change by a row on the next rebuild
- The longer reference documents (`tracker-workflow.md` · `revision-protocol.md` · `style-guide.md` · `project-config.md` · `environment.md`) open with a
  table of contents
- The `manuscript` and `manuscript-workflow` skills do not ask the agent to open `CLAUDE.md` · `AGENTS.md` again — the app loads
  them at the start, and a generated `AGENTS.md` already points Codex to `CLAUDE.md`
- The `manuscript` entry skill no longer reads the `procedure` document at the start of a session; it only checks that the file exists.
  The document is opened when a row of the project's reading guide (`CLAUDE.md` §2) points to it, for the task that needs it.
  A large procedure document works best as a short index that points to per-task files (`project-config.md`)
- Rules that were repeated across documents now live in one place, and the other documents point to it — local-skill registration, the tool
  list and how to use `update_tools.py` in `project-config.md`, the trigger rule in `tracker-workflow.md`
- Skill instructions, reference documents, tool messages and help are in English
- Reference documents have English section titles — notes in existing projects that cite a section by its Korean title should use
  the English one
- The plugin `README.md` is in English, with the Korean edition in `README.ko.md` beside it
- `index_records.py --check-targets` replaces the old Korean flag, which is still accepted; `tidy_tracker.py --focus` takes `off` or `none` to turn the focus off
- **Existing projects — in this order.** ① Update the plugin on every computer (`bootstrap.py update`) and reopen the sessions — an older tool that meets
  English anchors rebuilds the record index with empty fields and adds a Korean stamp, and S9 then reports the mix. ② Per project, preview with
  `update_tools.py <project>`, then run `--apply` once the user agrees — it replaces every managed tool and migrates the anchors together.
  ③ On the other computers, open the project after Drive has caught up and check S9 with `check_sync.py`. Until a project is migrated, write values
  in the spelling its files already use

### 0.13.1 — 2026-11-24

- `update_tools.py` — when a tool exists under both its new and its old name and the old copy was edited by hand, the old copy is kept; only `--force`
  removes it, after backing it up

### 0.13.0 — 2026-11-24

- Nine management tools have English file names — `_동기화.py` → `_sync.py` · `_위치.py` → `_location.py` · `동기화_점검.py` → `check_sync.py` ·
  `번호점검.py` → `check_numbers.py` · `문법기준.py` → `grammar_baseline.py` · `수정필요_정리.py` → `tidy_tracker.py` ·
  `완료기록_색인.py` → `index_records.py` · `완료기록_새항목.py` → `new_record.py` · `미결_새항목.py` → `new_pending.py`
- New projects get English default names — tools folder `tools/` (new setting `tools_dir`) · manuscript folder `manuscript_src/` · tracker files `tracker_*.md` ·
  records folder `records/` (migrated records `records/archive.md`) · snapshots `archive/tracker_backup/` · tool backups `.manuscript/tools_backup/` ·
  grammar baseline `.manuscript/grammar_baseline.jsonl` (packets `grammar_packets/`)
- Projects made by 0.12 or earlier — old (Korean) names written in the settings keep working. If they are not written and only the old names exist, the tools
  stop and the hook blocks every write except to the settings file; both show the values to add. `update_tools.py` shows the same values and does not apply
  until they are added; after that, `--apply` moves the old-name tool copies to the new names. A grammar baseline file that exists only under its old name is
  used as it is
- Names used by the tools, the hook and project setup are read from the defaults in `_config.py`
- Update every computer that uses the same project together — hooks from 0.12 or earlier cannot find the new-name tool copies and skip the check for
  hand-registered pending numbers

### 0.12.2 — 2026-11-24

- The README install line and the manifest's repository URL point to `sky-born/research-plugins`

### 0.12.1 — 2026-11-23

- Plugin `README.md` — one-line install, requirements (hooks on Windows need Git Bash), and a summary of the skills, hooks and project tools
- `plugin.json` has the keyword `scaffold`, which only the marketplace entry had

## paper-index

### 0.14.0 — 2026-12-31

- `phrase-check` looks each phrase up in the avoid lists named in the new key `phrases.avoid_lists` (paths relative to the config
  file) and prints the rows they hold for it above the counts. The rows are read by the rule research-writing uses for the same
  lists — the first code span of a row's first cell is the expression. For a phrase no paper uses, it names the list a new row goes into
- New key `phrases.papers_apart` — a list file of DOIs naming papers to leave out of the corpus and count apart (your own papers are
  one example). They are left out of the table, the phrasebook, the digest and the examples, so those show how the other papers write;
  `phrase-check` reports them on an `apart:` line of their own, and `--scope apart` shows their sentences. Where those papers use an
  expression and the corpus hardly does, `phrase-check` says so in place of the advice to avoid it, and an expression they use is left
  out of the phrasebook's "Rare" and "Absent" lists and of the digest's not-used lists
- New key `phrases.boilerplate` — your own patterns of publisher text (regular expressions); a sentence matching one is left out
  of the table and the phrasebook. The built-in list no longer names one conference: a library that holds its proceedings adds
  `"boilerplate": ["conference \\(ectc\\)", "components and technology conference"]` and counts as before
- `phrases.spot_checks` is removed, with its section of the build summary. A config that still has the key gets the unknown-key warning
- **Rebuild the table once with `phrases`.** A table built by 0.13.0 is reported as counted by other rules until then; `phrase-check`
  keeps working, and its `now` line is current as always

### 0.13.0 — 2026-12-30

- New command `phrases` — counts every 1–5 word phrase of the full-text cache into a table (`_phrases/phrases.sqlite` under the index
  folder): papers, occurrences, sections, median year. Which papers count is the new `phrases` block of the config (tags to leave out,
  core tags); without the block the whole library counts
- With a seed folder (`phrases.seeds`) the same command writes a phrasebook — each seed phrase with its counts, surface forms and
  examples — and a short digest to read while writing. `templates/phrasebook/` is an example seed folder
- New command `phrase-check "<phrase>"` — papers and occurrences of an expression, from the table and from the full text as it is now,
  with example sentences, from papers of your core tags first and the newest first. Adding papers calls for no rebuild: the live count is always current, and a rebuild is only suggested,
  at most once a month, once the library has changed by a fifth (`phrases.rebuild_hint_percent`)
- **numpy is needed to build the table, and for nothing else** — `python -m pip install numpy`. Without it `phrases` stops with that
  hint; `phrase-check` and the phrasebook steps keep working
- Config keys, file formats and limits are in `references/phrasebook.md`
- **The bundled preset `solder-thesis.json` is removed.** It was tuned to one library. `presets/example.json` (six tags) shows the format
  in its place, and a preset of your own belongs beside your config, where the tool looks first. **If your config names
  `solder-thesis.json`**, take that file from the tag `paper-index--v0.12.3` of this repository and save it beside your config; the config
  needs no change
- A `preset` name that is not found stops the command. It used to carry on, with the `tags.auto.json` draft of the index folder if there
  was one, and otherwise the next `index` marked every paper `untagged`. The name is looked for beside the config, in the index folder and
  in the plugin's `presets/`, with or without `.json` (the index folder and the bare name beside the config are new)
- `tags-auto`, `SKILL.md` and the README say to save a preset beside the config, not in the plugin's `presets/`, which an update replaces

### 0.12.3 — 2026-12-28

- `papertool.py`, `verify_index.py` and the `citecheck.py` template answer `--help` with a short usage — one line for every command
  and option, in place of the whole module description. Nothing else changes

### 0.12.2 — 2026-11-28

- `resync` keeps a renamed paper's own full-text cache under the new name. Until this version the cache went to `_fulltext/_obsolete/`,
  the entry was left without full text, and `reindex` did not extract it again; a text restored by `repair` was lost with it
- `resync` settles every entry whose file is still there before it matches names, so an entry whose file is gone no longer takes the
  file of another entry, which was then dropped as a duplicate
- The supplement marker of a long file name survives the 34-character cut, so a supplement and its paper no longer share a name key
- `resync` lists the matches made by a name key that several files or entries share, and copies `papers_index.json` to `_backup/`
  before it drops or renames entries
- `reindex` extracts every missing full-text cache, of existing entries too, and lists the PDFs it could not extract; `doctor` points
  to it. A `pdftotext` that cannot be found is reported once, apart from a PDF that fails
- Full-text caches and OA texts are extracted with UTF-8 output (`-enc UTF-8`). The xpdf `pdftotext` that Git for Windows ships writes
  Latin-1 by default, and Greek and other non-ASCII letters were lost from the caches it made. Caches made before this version are not
  extracted again. `repair` still reads the extractor's own output, on which its restoration is tuned

### 0.12.1 — 2026-11-27

- File names with Korean or accented letters, which macOS and Google Drive mirrors on it return in decomposed form (NFD), are the same papers as in an
  index written elsewhere — `doctor`, `index`, `reindex`, `resync`, `repair`, `search` and `verify_index.py` compare library and cache names in NFC and
  open each file by its name on disk. Until this version a Mac counted every such PDF as both missing and new, so `resync` or `reindex` there would
  have added them again
- Full-text cache names are made from the NFC name, so every computer writes and finds the same `_fulltext/*.txt`
- Name matching in `resync` and duplicate-title grouping keep the Hangul of decomposed names
- The path fields of `papers_index.json` (`rel` · `txt` · `file` · `folder`) are read in NFC and written back that way

### 0.12.0 — 2026-11-25

- Skill instructions, the reference document, tool messages and help are in English
- What it writes to disk is English — `papers_index.md` (headings such as `## By topic` · `## Needs attention`, `year unknown`), the CSV header,
  tool-written notes, fallback journal names, the `untagged` tag, Scopus result files (`match_by` · `oa_note` · `## Per-entry abstracts`),
  the citation-check report and the `tags.auto.json` draft. The Korean values of earlier versions are read; they are listed, with their meanings,
  in `lib/legacy.py`
- The first `index` / `reindex` after updating rewrites the values earlier versions wrote into existing rows of `papers_index.json` — tags of the
  preset, the two tool notes and the fallback journal names, exact matches only — and keeps one copy of the old file in `<index_dir>/_backup/`.
  Hand-written notes, edited tags and titles stay as written. Old Scopus result files stay as they are.
  Update the plugin on every computer that shares the index first — an older version would add Korean tags to new rows (the next `reindex` converts them)
- A preset can rename its tags with `"renamed": {"<old name>": "<new name>"}`; the bundled `solder-thesis.json` uses it for its English tag names.
  `search --tag` finds a tag by its old or new name
- `scopus-tidy` moves old launcher files to `_scopus/_done/`; an existing older archive folder is still used. The download list an agent keeps is
  `download_requests.md`; an existing older list keeps being used
- The citation-check example config looks in `manuscript_src/`, the default manuscript folder of `research-writing`
- The plugin `README.md` and the citation-check `README.md` are in English, with Korean editions in `README.ko.md` beside them

### 0.11.0 — 2026-11-24

- The default OA staging folder (`oa_staging`) is `_oa_inbox` instead of `_수신` ("received"). Without `oa_staging` in the settings, an existing `_수신` folder
  is still used when it is the only one. A value written in the settings is always followed

### 0.10.2 — 2026-11-24

- The README install line and the manifest's repository URL point to `sky-born/research-plugins`

### 0.10.1 — 2026-11-23

- The preset `solder-thesis.json` is described as an example preset (tag rules unchanged)

### 0.10.0 — 2026-11-23

- Scopus is called through one implementation, `lib/scopus.py` — `scopus_search.ps1` and `make_launcher.py` (which built a double-click launcher) are removed.
  Where direct calls are blocked, run the same `papertool.py scopus` command in a terminal on a computer that has the key
- `scopus-merge` does not clean up launcher files. `--keep-launcher` is accepted and does nothing
- `scopus-tidy` remains for launcher files that 0.9 or earlier left in the index folder
- `README.md` uses the current name instead of `paper-index-tool` and has a one-line install
