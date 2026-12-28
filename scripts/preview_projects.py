#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Run the canonical tools on a **copy** of a sibling project to see what a release would change. Never writes to the original.

    python -X utf8 scripts/preview_projects.py <project> [<project> ...]
        [--set tracker.record_index_exclude='["archive/"]' ...]   value (JSON) to put in the copy's project.json
        [--with-manuscript]                                     copy the manuscript folder with its content and run check_numbers
        [--focus chN]                                           focus diagnostics count for that chapter
        [--keep]                                                keep the temporary folder (prints its path)
        [--diff]                                                print a unified diff of changed generated files
        [--grammar]                                             also run the grammar_baseline scenarios on a manuscript copy (tests/grammar_scenarios.py)
        [--state-from <sync-state folder>]                      after the run, check the copy as another computer would — with a copy of that state

The copy — everything the preview makes sits under one temporary folder, deleted at the end (a path that could not be deleted is
printed). Files the tools read keep their content: the sync check's own list of shared files (tracker files · records · manuscript
`.md`), settings, hooks and tools. Every other file of the project, and every name beside the project folder, is an empty file or
folder of the same name — the location syntax only asks whether a path exists, also one level above the root. The sync state of every
run stays in that temporary folder, whatever `SYNC_STATE_HOME` says.

What it does — first runs the project's **own** tools on the copy (`index_records.py`, `tidy_tracker.py --apply`), keeps the result as
the baseline and says whether it equals the original. Then it overwrites the tools with the canonical files listed in
`managed_files.json`, runs `update_tools.py --apply` (the command a user runs — it migrates the tracker anchors and rebuilds; a
following `migrate_format.py` preview must find nothing), `index_records.py` and `tidy_tracker.py --apply` (twice — the second run must
change nothing) and compares with the baseline, so the two sides differ only in the tools. Reports the format before and after · the
migration plan · changed files · line endings · sizes · row counts of index §1 and list §3. `--set` values go into the copy after the
baseline, so their effect is part of the differences. With `--state-from`, a copy of a computer's sync state for the project
(`~/.claude/sync-state/<id>`) is placed under the copy's project id and `check_sync.py` runs with it — what that computer's session
start would report after Drive delivers the migrated files.

--grammar — copies only the grammar-check scope the settings name (after `--set`: chapter files · `grammar.sources` ·
`grammar.avoid_lists`) to a temporary folder of its own. Paths outside the root (`../avoid_phrases/…`) keep the same relative place
from the copy's root. Shows the scope with the canonical `grammar_baseline.py` (status), runs the scenarios in turn, then checks
that the original files' bytes are unchanged.
"""
from __future__ import annotations

import argparse
import difflib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL = REPO_ROOT / 'plugins' / 'research-writing' / 'skills' / 'new-manuscript'
PY = [sys.executable, '-X', 'utf8', '-B']
sys.path.insert(0, str(SKILL / 'tools'))
import _config  # noqa: E402
import _sync  # noqa: E402

SKIP_DIRS = ('__pycache__', '.git')


def load_cfg(project: Path) -> dict:
    """The settings file as it is, plus old default names (0.12 or earlier) it does not write — the copy runs with these values."""
    for rel in ('.manuscript/project.json', '.writing/project.json'):
        p = project / rel
        if p.is_file():
            raw = json.loads(p.read_text(encoding='utf-8'))
            pins = _config.legacy_pins(str(project), raw)
            if pins:
                print(f'The settings do not write the old default names — adding them to the copy\'s settings: {", ".join(pins)}')
            return _config._merge(raw, pins)
    raise SystemExit(f'No settings file: {project}')


def load_raw(project: Path) -> dict:
    for rel in ('.manuscript/project.json', '.writing/project.json'):
        if (project / rel).is_file():
            return json.loads((project / rel).read_text(encoding='utf-8'))
    return {}


def names(cfg: dict) -> dict:
    """Settings merged with the defaults — for reading names."""
    return _config._merge(_config.DEFAULTS, cfg)


def copy_names(project: Path, dst: Path, whole: set, folders: list):
    """The project under `dst` — a file the tools read (in `whole`, or under one of `folders`) with its content and time, every other
    file as an empty file, and beside `dst` the names found beside the project. Returns (files with content, names only, paths not made)."""
    prefixes = tuple(_config.nfc(f.replace('\\', '/').strip('/')) + '/' for f in folders)
    kept, named, failed = 0, 0, []
    for d, dirs, files in os.walk(project):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        rel_d = Path(d).relative_to(project)
        try:
            (dst / rel_d).mkdir(parents=True, exist_ok=True)
        except OSError:
            failed.append(rel_d.as_posix())
            dirs[:] = []
            continue
        for f in files:
            rel = (rel_d / f).as_posix()
            key = _config.nfc(rel)
            try:
                if key in whole or key.startswith(prefixes):
                    st = os.stat(Path(d) / f)
                    shutil.copyfile(Path(d) / f, dst / rel)
                    os.utime(dst / rel, ns=(st.st_atime_ns, st.st_mtime_ns))
                    kept += 1
                else:
                    (dst / rel).touch()
                    named += 1
            except OSError:
                failed.append(rel)
    for entry in os.scandir(project.parent):
        if entry.name != project.name:
            try:
                (dst.parent / entry.name).mkdir() if entry.is_dir() else (dst.parent / entry.name).touch()
            except OSError:
                failed.append('../' + entry.name)
    return kept, named, failed


def remove_tree(path: Path):
    """Deletes a temporary folder and prints what is left. A read-only attribute stops a delete on Windows, so it is cleared first."""
    left = []

    def drop(p, rm):
        try:
            os.chmod(p, stat.S_IRWXU)
            rm(p)
        except OSError:
            left.append(p)

    for d, _dirs, files in os.walk(path, topdown=False):
        try:
            os.chmod(d, stat.S_IRWXU)
        except OSError:
            pass
        for f in files:
            drop(os.path.join(d, f), os.remove)
        drop(d, os.rmdir)
    if left:
        print(f'! could not delete {len(left)} path(s) under {path} — first: {left[0]}')


def own_tool(root: Path, tools_dir: str, src: str):
    """The project's own copy of a managed tool, under its current or its old file name."""
    for name in (Path(src).name, _config.LEGACY_TOOL_NAMES.get(src)):
        if name and (root / tools_dir / name).is_file():
            return root / tools_dir / name
    return None


def block_rows(text: str, start: str, end: str) -> int:
    """Table rows between the markers (or headings) — the two header lines are not counted."""
    try:
        a = text.index(start); b = text.index(end, a)
    except ValueError:
        return -1
    rows = [l for l in text[a:b].split('\n') if l.startswith('|')]
    return max(len(rows) - 2, 0)


def set_key(cfg: dict, dotted: str, value):
    keys = dotted.split('.')
    d = cfg
    for k in keys[:-1]:
        d = d.setdefault(k, {})
    d[keys[-1]] = value


def run(cmd, cwd: Path, state: Path):
    # per-computer state of the sync guard goes to the preview's temporary folder, not the real home — the copy's ID and fingerprint never touch the real project's state
    env = dict(os.environ, SYNC_STATE_HOME=str(state))
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding='utf-8', errors='replace', env=env)
    return r.returncode, (r.stdout or '') + (r.stderr or '')


def preview_grammar(project: Path, sets: list[tuple[str, object]], keep: bool) -> int:
    sys.path.insert(0, str(REPO_ROOT / 'tests'))
    import grammar_scenarios as S                    # the same scenarios as the synthetic-sample tests

    raw = load_cfg(project)
    for k, v in sets:
        set_key(raw, k, v)
    m = raw.get('manuscript', {})
    src = names(raw)['manuscript']['source_dir']
    refs = m.get('references', 'references.md')
    files = [src.strip('/') + '/' + c['file'] for c in m.get('chapters', []) if c['file'] != refs]
    g = raw.get('grammar') or {}
    files += [s_['file'] for s_ in g.get('sources', [])] + list(g.get('avoid_lists', []))
    rels = []
    for f in files:
        f = f.replace('\\', '/')
        if f not in rels:
            rels.append(f)
    depth = max([len([x for x in r.split('/') if x == '..']) for r in rels] + [0])

    tmp = Path(tempfile.mkdtemp(prefix='preview-grammar-' + project.name + '-'))
    root = tmp.joinpath(*(['_'] * depth), project.name)   # so paths outside the root (`../`) also land inside the temporary folder
    state, work, outside = tmp / 'state', tmp / 'work', tmp / 'outside'
    rc = 0
    try:
        before, missing = {}, []
        for r in rels:
            real = S.find_real(project, r)
            if real is None or not real.is_file():
                missing.append(r)
                continue
            dst = Path(os.path.normpath(root / r))
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(real, dst)
            before[real] = real.read_bytes()
        (root / src).mkdir(parents=True, exist_ok=True)
        (root / '.manuscript').mkdir(parents=True, exist_ok=True)
        (root / '.manuscript' / 'project.json').write_text(json.dumps(raw, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

        print('=' * 78)
        print(f'grammar_baseline preview  {project}')
        print(f'temporary folder {tmp}')
        if missing:
            print('  ! scope files missing from the original: ' + ' · '.join(missing))
        q = S.Proj(root, state)
        q.install()
        st = q.run('status', codes=None)
        print('--- status (no baseline — exit %d)' % st.returncode)
        print('\n'.join('    ' + l for l in st.stdout.rstrip().split('\n')))
        for name, fn, needs_work in S.SCENARIOS:
            try:
                _p, msg = S.run_scenario(fn, needs_work, root, state, work)
                print(f'  ok   {name:16s} {msg}')
            except AssertionError as e:
                rc = 1
                print(f'  FAIL {name:16s} {str(e)[:600]}')
        try:
            _q, msg = S.s_readonly(root, state, outside)
            print(f'  ok   {"readonly":16s} {msg}')
        except AssertionError as e:
            rc = 1
            print(f'  FAIL {"readonly":16s} {str(e)[:600]}')
        changed = [str(k) for k, b in before.items() if k.read_bytes() != b]
        if changed:
            rc = 1
            print('  FAIL original bytes changed: ' + ' · '.join(changed))
        else:
            print(f'--- original {len(before)} files byte-identical')
        return rc
    finally:
        if keep:
            print(f'kept the temporary folder: {tmp}')
        else:
            remove_tree(tmp)


def location_rows(text: str) -> int:
    """Rows of the list's location table — the markers in either spelling (`_config.BLOCKS`)."""
    for name in _config.BLOCKS['locations']:
        n = block_rows(text, f'<!-- {name} -->', f'<!-- /{name} -->')
        if n >= 0:
            return n
    return -1


def project_format(root: Path) -> str:
    """'en' · 'ko' · 'mixed' · 'none' with the files behind it — `_config.project_format` on the given folder."""
    try:
        cfg = _config.Config(str(root), names(load_cfg(root)))
        state, per = _config.project_format(cfg)
    except (SystemExit, OSError, ValueError) as e:
        return f'? ({e})'
    return state + ('' if not per else ' — ' + '; '.join(f'{r}: {"+".join(v)}' for r, v in sorted(per.items())))


def other_computer_view(tmp: Path, tools_dir: str, state_from: Path, base: Path) -> str:
    """check_sync on the copy with a copy of another computer's sync state for the project, kept under `base`."""
    raw = names(load_cfg(tmp))
    pid = _sync.project_id(raw.get('project') or tmp.name, str(tmp))
    shutil.copytree(state_from, base / pid, ignore=shutil.ignore_patterns('write.lock*', '*.tmp*'))
    env = dict(os.environ, SYNC_STATE_HOME=str(base))
    go = lambda *extra: subprocess.run(PY + [str(tmp / tools_dir / 'check_sync.py')] + list(extra), cwd=tmp, capture_output=True,   # noqa: E731
                                       text=True, encoding='utf-8', errors='replace', env=env)
    start = go()                                       # what that computer's session start reports
    damage = go('--damage')                            # every lost line — only files present in the copy (the rest were never copied)
    keep, on = [], False
    for line in (damage.stdout or '').splitlines():
        m = re.match(r'^\s*! (.+?) — of \d+ lines', line)
        if m:
            on = (tmp / m.group(1)).is_file()
        elif not line.startswith('        '):
            on = False
        if on:
            keep.append(line)
    return (f'session start (exit {start.returncode}):\n' + (start.stdout or '') + (start.stderr or '')
            + '\nlost lines in copied files (--damage):\n' + ('\n'.join(keep) or '    none'))


def preview(project: Path, sets: list[tuple[str, object]], with_manuscript: bool, focus: str | None,
            keep: bool, show_diff: bool, state_from: str | None = None) -> int:
    cfg = load_cfg(project)
    eff = names(cfg)
    t = eff['tracker']
    tracker_files = [t[k] for k in ('index', 'pending', 'record_index', 'literature', 'proposals')]
    records_dir, tools_dir = t['records_dir'], eff['tools_dir']
    manifest = json.loads((SKILL / 'managed_files.json').read_text(encoding='utf-8'))

    box = Path(tempfile.mkdtemp(prefix='preview-' + project.name + '-'))
    tmp, state = box / 'tree' / project.name, box / 'state'      # one level down — the names beside the project go beside the copy
    os.environ['SYNC_STATE_HOME'] = str(state)                  # for the Sync object below too
    try:
        whole = {_config.nfc(r) for r in _sync.Sync(_config.Config(str(project), eff)).shared_files()}
        whole |= {_config.nfc(f.replace('\\', '/')) for f in tracker_files}
        folders = [records_dir, '.manuscript', '.writing', '.claude', tools_dir]
        src_dir = cfg.get('manuscript', {}).get('source_dir')
        if with_manuscript and src_dir:
            folders.append(src_dir)
        kept, named, failed = copy_names(project, tmp, whole, folders)

        print('=' * 78)
        print(f'preview  {project}')
        print(f'temporary folder {box}')
        print(f'--- copy: {kept} files with content · {named} names only'
              + (f' · ! {len(failed)} not made (first: {failed[0]})' if failed else ''))
        print(f'--- format of the original: {project_format(project)}')
        # the baseline — what the project's own tools make of the copy
        logs = []
        for src, extra in (('tools/index_records.py', []), ('tools/tidy_tracker.py', ['--apply'])):
            tool = own_tool(tmp, tools_dir, src)
            if tool:
                rc, out = run(PY + [str(tool)] + extra, tmp, state)
                logs.append((' '.join(['own', tool.name] + extra) + '  — baseline', rc, out))
        own_ran = bool(logs)
        base = {f: (tmp / f).read_bytes() for f in tracker_files if (tmp / f).is_file()}
        off = [f for f, b in base.items() if (project / f).is_file() and (project / f).read_bytes() != b]
        # overwrite with the canonical files
        for item in manifest['files']:
            s = SKILL / item['src']; d = tmp / item['dst'].replace('{tools_dir}', tools_dir)
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(s, d)
            old_name = _config.LEGACY_TOOL_NAMES.get(item['src'])
            if old_name:
                (d.parent / old_name).unlink(missing_ok=True)          # remove old-name copies, as update_tools --apply does
        # put settings values (copy only) — --set and old names the settings do not write
        if sets or cfg != load_raw(project):
            cfg_path = tmp / '.manuscript' / 'project.json'
            if not cfg_path.is_file():
                cfg_path = tmp / '.writing' / 'project.json'
            raw = cfg
            for k, v in sets:
                set_key(raw, k, v)
            cfg_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

        rc, out = run(PY + [str(SKILL / 'update_tools.py'), str(tmp), '--apply'], tmp, state); logs.append(('update_tools.py --apply', rc, out))
        rc, out = run(PY + [str(SKILL / 'migrate_format.py'), str(tmp)], tmp, state); logs.append(('migrate_format.py (after — preview)', rc, out))
        rc, out = run(PY + [str(tmp / tools_dir / 'index_records.py')], tmp, state); logs.append(('index_records.py', rc, out))
        rc, out = run(PY + [str(tmp / tools_dir / 'tidy_tracker.py'), '--apply'], tmp, state); logs.append(('tidy_tracker.py --apply', rc, out))
        snap = {f: (tmp / f).read_bytes() for f in tracker_files if (tmp / f).is_file()}
        rc, out = run(PY + [str(tmp / tools_dir / 'tidy_tracker.py'), '--apply'], tmp, state); logs.append(('tidy_tracker.py --apply (2nd run)', rc, out))
        idem = all((tmp / f).read_bytes() == b for f, b in snap.items())
        if with_manuscript:
            rc, out = run(PY + [str(tmp / tools_dir / 'check_numbers.py')], tmp, state); logs.append(('check_numbers.py', rc, out))
        if focus:
            rc, out = run(PY + [str(tmp / tools_dir / 'tidy_tracker.py'), '--focus', focus], tmp, state); logs.append((f'--focus {focus} (diagnostics)', rc, out))
        for name, rc, out in logs:
            print(f'--- {name}  (exit {rc})')
            keep_lines = 45 if name.startswith('update_tools.py --apply') else 12
            print('\n'.join('    ' + l for l in out.rstrip().split('\n')[-keep_lines:]))
        if not own_ran:
            print('--- baseline: the project has no tools of its own — the files as copied')
        print('--- baseline equals the original: ' + ('yes' if not off else 'no — ' + ' · '.join(off)
              + " (the project's own tools would change these now, or the copy does not reproduce the project)"))
        print(f'--- same after two runs: {"yes" if idem else "no — not idempotent"}')
        print(f'--- format of the copy now: {project_format(tmp)}')
        if state_from:
            print('--- check_sync as the computer whose state was copied')
            print('\n'.join('    ' + l for l in other_computer_view(tmp, tools_dir, Path(state_from), box / 'other-state').rstrip().split('\n')))

        print('--- differences from the baseline')
        for f in tracker_files:
            if f not in base or not (tmp / f).is_file():
                continue
            ab, bb = base[f], (tmp / f).read_bytes()
            eol = lambda x: 'CRLF' if b'\r\n' in x else 'LF'
            if ab == bb:
                print(f'    {f:24s} same'); continue
            at, bt = ab.decode('utf-8', 'replace'), bb.decode('utf-8', 'replace')
            note = []
            if eol(ab) != eol(bb):
                note.append(f'line endings {eol(ab)} → {eol(bb)}')
            note.append(f'{len(at):,} → {len(bt):,} chars')
            r1 = block_rows(at, '## 1.', '## 2.'); r2 = block_rows(bt, '## 1.', '## 2.')
            if r1 >= 0 and f == t.get('record_index'):
                note.append(f'§1 {r1} → {r2} rows')
            r1, r2 = location_rows(at), location_rows(bt)
            if r1 >= 0:
                note.append(f'§3 {r1} → {r2} rows')
            print(f'    {f:24s} changed — ' + ' · '.join(note))
            if show_diff:
                for l in difflib.unified_diff(at.replace('\r\n', '\n').split('\n'), bt.replace('\r\n', '\n').split('\n'),
                                              f'baseline/{f}', f'copy/{f}', lineterm='', n=1):
                    print('        ' + l)
        return 0
    finally:
        if keep:
            print(f'kept the temporary folder: {box}')
        else:
            remove_tree(box)


def main() -> int:
    ap = argparse.ArgumentParser(description='Run the canonical tools on a copy of a project to see what a release would change.')
    ap.add_argument('projects', nargs='+', help='project folders to preview; they are only read')
    ap.add_argument('--set', action='append', default=[], metavar='KEY=JSON', help="settings value for the copy's project.json")
    ap.add_argument('--with-manuscript', action='store_true', help='copy the manuscript folder with its content and run check_numbers')
    ap.add_argument('--focus', help='also run the focus diagnostics for this chapter, such as ch3')
    ap.add_argument('--keep', action='store_true', help='keep the temporary folder and print its path')
    ap.add_argument('--diff', action='store_true', help='print a unified diff of the changed files')
    ap.add_argument('--grammar', action='store_true', help='also run the grammar_baseline scenarios on a copy of the manuscript')
    ap.add_argument('--state-from', metavar='DIR', help="check the copy with a copy of another computer's sync state")
    a = ap.parse_args()
    sets = []
    for s in a.set:
        k, _, v = s.partition('=')
        sets.append((k.strip(), json.loads(v)))
    rc = 0
    for p in a.projects:
        rc |= preview(Path(p).resolve(), sets, a.with_manuscript, a.focus, a.keep, a.diff, a.state_from)
        if a.grammar:
            rc |= preview_grammar(Path(p).resolve(), sets, a.keep)
    return rc


if __name__ == '__main__':
    raise SystemExit(main())
