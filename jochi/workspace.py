"""Git and path-enforcement operations on one working directory.

Every function takes the `workdir` it acts on, so the single-tree runner and any future
per-step working copy share one implementation. Functions return notices and findings
instead of printing, which keeps them testable without a runner.
"""
import contextlib
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import threading

from jochi import processes
from jochi.workflow import Stop, has_wildcard, load_json, matches_any, writes_may_overlap

_RUN_NUM = re.compile(r'^run-(\d+)$')
IGNORED_NOTICE_LIMIT = 10
# F-19: `git status` otherwise refreshes the index opportunistically, which an agent's sandbox may forbid.
GIT_ENV = dict(os.environ, GIT_OPTIONAL_LOCKS='0')


def git(workdir, *args, check=True):
    # A new session keeps Ctrl-C and a terminal hangup, meant for the runner, from killing git mid-commit.
    result = subprocess.run(
        ['git', '-C', str(workdir), *args], capture_output=True, text=True, start_new_session=True,
        env=GIT_ENV,
    )
    if check and result.returncode:
        raise Stop('git failed: ' + ' '.join(args) + ' ' + result.stderr.strip())
    return result.stdout


def _head_content(root, path, oid):
    """The bytes checkout would write for `path` (blob `oid`), with eol and content filters applied."""
    result = subprocess.run(
        ['git', '-C', str(root), 'cat-file', '--filters', f'--path={path}', oid],
        capture_output=True, start_new_session=True, env=GIT_ENV,
    )
    if result.returncode:
        raise Stop(f'git failed: cat-file {path} ' + result.stderr.decode(errors='replace').strip())
    return result.stdout


def _write_from_head(root, path, mode, oid):
    """Put HEAD's version of `path` in the working tree without writing to `.git` (F-19)."""
    if mode == '160000':
        return  # a submodule: its commit lives in the index, not in a file here
    target = root / path
    data = _head_content(root, path, oid)
    # Replaced, not written into, as checkout does: a read-only file or a symlink must not get in the way.
    if target.is_dir() and not target.is_symlink():
        shutil.rmtree(target)
    else:
        target.unlink(missing_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    if mode == '120000':
        os.symlink(os.fsdecode(data), target)
        return
    # The umask sets the permissions, as for checkout; HEAD's mode decides only whether it is executable.
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o777 if mode == '100755' else 0o666)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(data)


def changed_paths(workdir):
    """Every changed, added or deleted path relative to the repository root.

    Rename and copy entries carry the original path as the next NUL-separated field. A rename's
    original path counts as changed (it was removed); a copy's does not (it is untouched).
    """
    paths = set()
    entries = git(workdir, 'status', '--porcelain=v1', '-z', '-uall').split('\0')
    expect_orig = False
    skip_orig = False
    for entry in entries:
        if expect_orig:
            if entry:
                paths.add(entry)
            expect_orig = False
            continue
        if skip_orig:
            skip_orig = False
            continue
        if not entry:
            continue
        code, path = entry[:2], entry[3:]
        paths.add(path)
        if 'R' in code:
            expect_orig = True
        elif 'C' in code:
            skip_orig = True
    return sorted(paths)


def _remove_empty_parents(root, target):
    """Remove now-empty directories above `target`, never `root` or a non-empty directory."""
    parent = target.parent
    while parent != root and parent.exists():
        try:
            parent.rmdir()
        except OSError:
            break
        parent = parent.parent


def revert_paths(workdir, paths):
    """Restore tracked paths from HEAD and delete (and unstage) paths HEAD does not have.

    Nothing here writes to `.git` unless the paths were staged, which only a process that can write
    `.git` could have done (F-19).
    """
    root = Path(workdir)
    # -z: without it git quotes unusual names (non-ASCII, quotes, backslashes), so they never match.
    head_tracked = {}
    for record in filter(None, git(root, 'ls-tree', '-r', '-z', 'HEAD', check=False).split('\0')):
        meta, path = record.split('\t', 1)
        mode, _kind, oid = meta.split(' ')
        head_tracked[path] = (mode, oid)
    staged = set(filter(None, git(root, 'ls-files', '-z', check=False).split('\0')))
    staged_changes = set(filter(None, git(
        root, 'diff', '--cached', '--no-renames', '--name-only', '-z', 'HEAD', check=False,
    ).split('\0')))
    untracked = [p for p in paths if p not in head_tracked]
    tracked = [p for p in paths if p in head_tracked]
    # Longest first so nested entries go before their parents.
    for path in sorted(untracked, key=len, reverse=True):
        if path in staged:
            git(root, 'rm', '-q', '-f', '--cached', '--ignore-unmatch', '--', path, check=False)
        target = root / path
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        else:
            target.unlink(missing_ok=True)
        _remove_empty_parents(root, target)
    for path in tracked:
        if path in staged_changes:
            git(root, '--literal-pathspecs', 'reset', '-q', 'HEAD', '--', path)
        _write_from_head(root, path, *head_tracked[path])


def _snapshot(target):
    """What `target` holds now: a file's bytes and mode, a link's target, a directory, or None if absent."""
    if target.is_symlink():
        return ('link', os.readlink(target))
    if target.is_file():
        return ('file', target.read_bytes(), target.stat().st_mode & 0o7777)
    if target.is_dir():
        return ('dir',)
    return None


def _restore_snapshot(root, path, saved):
    target = root / path
    current = _snapshot(target)
    if current == saved or saved == ('dir',):
        return
    if current == ('dir',):
        shutil.rmtree(target)
    elif current is not None:
        target.unlink()
    if saved is None:
        _remove_empty_parents(root, target)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    if saved[0] == 'link':
        os.symlink(saved[1], target)
    else:
        target.write_bytes(saved[1])
        os.chmod(target, saved[2])


class UndoFailed(Stop):
    """Putting the working tree back after a command failed; its changes are still there."""


@contextlib.contextmanager
def undoing_writes(workdir):
    """Yield the repository root; afterwards undo every file change made meanwhile (see run_without_trace)."""
    root = Path(git(workdir, 'rev-parse', '--show-toplevel').strip())
    before = {path: _snapshot(root / path) for path in changed_paths(root)}
    try:
        yield root
    finally:
        try:
            revert_paths(root, [path for path in changed_paths(root) if path not in before])
            for path, saved in before.items():
                _restore_snapshot(root, path, saved)
        except (Stop, OSError) as exc:
            raise UndoFailed(str(exc)) from exc


def run_without_trace(workdir, command, *, timeout, groups=None):
    """Run shell `command` at the repository root, undo every file change it made, and return its exit code.

    Agents run a step's check through this: only the runner's own check run may leave writes, so a
    check that writes receipts or baselines never fails an agent's pass. Paths the agent had already
    changed are put back exactly as the agent left them, paths that matched HEAD are restored from
    HEAD, and ignored files are left alone.

    The command runs in its own process group, killed whole after `timeout` seconds (then
    subprocess.TimeoutExpired is raised, after the restore). When `groups` names a folder, the group
    is recorded there while it runs, so the runner can kill it if the agent session ends first.
    """
    recorded = []

    def record(group_id):
        if groups:
            entry = Path(groups) / str(group_id)
            entry.write_text('', encoding='utf-8')
            recorded.append(entry)

    exit_code = None
    try:
        with undoing_writes(workdir) as root:
            try:
                exit_code = processes.run_group(
                    command, shell=True, cwd=root, timeout=timeout, should_stop=lambda: False,
                    capture=False, on_start=record,
                ).returncode
            finally:
                for entry in recorded:
                    entry.unlink(missing_ok=True)
        return exit_code
    except UndoFailed as exc:
        # F-19: say the undo failed, so the agent does not take it for the check's own result.
        ran = f'exited {exit_code}' if exit_code is not None else 'did not finish'
        raise Stop(
            f'The check {ran}, but undoing its file changes failed, so they are still in the working tree: {exc}'
        ) from exc


def stop_request_path(workdir):
    """Where `--stop` asks the run in this repository to stop: inside the git directory, never in the tree."""
    root = Path(git(workdir, 'rev-parse', '--show-toplevel').strip())
    return root / git(root, 'rev-parse', '--git-path', 'jochi-stop').strip()


def next_run_id(workdir, runs_dir):
    """Smallest unused `run-NNN`, considering both run directories and `jochi/run-*` branches."""
    used = set()
    runs_path = Path(workdir) / runs_dir
    if runs_path.is_dir():
        for entry in runs_path.iterdir():
            match = _RUN_NUM.match(entry.name)
            if match:
                used.add(int(match.group(1)))
    branches = git(workdir, 'branch', '--list', 'jochi/run-*', '--format=%(refname:short)', check=False)
    for line in branches.splitlines():
        match = _RUN_NUM.match(line.strip().removeprefix('jochi/'))
        if match:
            used.add(int(match.group(1)))
    return f'run-{max(used, default=0) + 1:03d}'


def commit_pass(workdir, subject):
    """Commit everything, including empty passes, so the branch has exactly one commit per pass."""
    git(workdir, 'add', '-A')
    git(workdir, 'commit', '-q', '--allow-empty', '-m', subject)


def enforce_paths(workdir, step_id, writable_patterns, protected_patterns):
    """Revert disallowed edits; return (stop_reason_or_None, findings, notices).

    A protected-path edit reverts everything and halts. Edits outside the step's writable
    paths are reverted and reported as a `paths` finding.
    """
    changed = changed_paths(workdir)
    protected_hits = [p for p in changed if matches_any(p, protected_patterns)]
    if protected_hits:
        revert_paths(workdir, changed)
        return 'checks modified', [], ['Reverted pass that changed checks: ' + ', '.join(protected_hits)]

    outside = [p for p in changed if not matches_any(p, writable_patterns)]
    if not outside:
        return None, [], []
    revert_paths(workdir, outside)
    finding = {
        'owner': step_id,
        'check': 'paths',
        'reason': 'Wrote outside writable paths: ' + ', '.join(outside),
    }
    return None, [finding], [f"Reverted paths outside step {step_id}: {', '.join(outside)}"]


def inspect_blocker(workdir, step_id):
    """Validate a root `blocked.json`; return (blocker_or_None, findings, notices).

    An invalid blocker is reverted and reported as a `blocked` finding so the run continues.
    """
    path = Path(workdir) / 'blocked.json'
    if not path.is_file():
        return None, [], []

    def reject(problem):
        revert_paths(workdir, ['blocked.json'])
        finding = {
            'owner': step_id,
            'check': 'blocked',
            'reason': (
                f'Invalid blocked.json ({problem}); expected a JSON object with '
                'non-empty owner, reason, and evidence list'
            ),
        }
        return None, [finding], [f'Reverted invalid blocked.json in step {step_id}: {problem}']

    try:
        data = load_json(path)
    except (OSError, ValueError) as exc:
        return reject(str(exc))
    if not isinstance(data, dict):
        return reject('root must be a JSON object')
    owner = data.get('owner')
    reason = data.get('reason')
    evidence = data.get('evidence')
    if not isinstance(owner, str) or not owner.strip():
        return reject("missing non-empty 'owner'")
    if not isinstance(reason, str) or not reason.strip():
        return reject("missing non-empty 'reason'")
    if (
        not isinstance(evidence, list)
        or not evidence
        or not all(isinstance(item, str) and item.strip() for item in evidence)
    ):
        return reject("missing non-empty 'evidence' list of strings")
    return data, [], []


UPSTREAM = 'upstream.json'


def inspect_upstream(workdir, step_id, ancestors):
    """Consume a root `upstream.json`; return (finding_or_None, findings, notices).

    F-11: an agent sends work back to an ancestor step by naming it in `upstream.json`. The file
    is always removed, so it is never committed. A valid report becomes a finding owned by that
    ancestor with check `upstream`; an invalid one becomes an `upstream` finding on the active step.
    """
    if UPSTREAM not in changed_paths(workdir):
        return None, [], []
    path = Path(workdir) / UPSTREAM
    try:
        data = load_json(path) if path.is_file() else None
    except (OSError, ValueError) as exc:
        data = exc
    revert_paths(workdir, [UPSTREAM])

    def reject(problem):
        finding = {
            'owner': step_id,
            'check': 'upstream',
            'reason': (
                f'Invalid {UPSTREAM} ({problem}); expected a JSON object with owner set to an earlier '
                'step id, a non-empty reason, and a non-empty evidence list'
            ),
        }
        return None, [finding], [f'Ignored invalid {UPSTREAM} from step {step_id}: {problem}']

    if isinstance(data, Exception):
        return reject(str(data))
    if not isinstance(data, dict):
        return reject('root must be a JSON object')
    owner, reason, evidence = data.get('owner'), data.get('reason'), data.get('evidence')
    if not isinstance(owner, str) or not owner.strip():
        return reject("missing non-empty 'owner'")
    owner = owner.strip()
    if owner not in ancestors:
        allowed = ', '.join(ancestors) or 'none'
        return reject(f'owner {owner!r} is not an earlier step of {step_id!r} (allowed: {allowed})')
    if not isinstance(reason, str) or not reason.strip():
        return reject("missing non-empty 'reason'")
    if (
        not isinstance(evidence, list)
        or not evidence
        or not all(isinstance(item, str) and item.strip() for item in evidence)
    ):
        return reject("missing non-empty 'evidence' list of strings")
    def flat(text):
        # Agent-written text goes into the next prompt's findings list: one line, so it cannot add bullets.
        return ' '.join(text.split())

    finding = {
        'owner': owner,
        'check': 'upstream',
        'reason': f"{flat(reason)} (reported by {step_id}; evidence: {'; '.join(flat(e) for e in evidence)})",
    }
    return finding, [], [f'Step {step_id} sent work back to {owner}: {flat(reason)}']


# `git worktree add` and `remove` read every registered worktree's metadata and fail on another
# call's half-written entry (`failed to read .git/worktrees/<name>/commondir`), so the concurrent
# runner's workers take turns.
_WORKTREE_LOCK = threading.Lock()


def create_copy(root, base, run_id, step_id):
    """Add a detached git worktree of `base` under the system temp dir; return its path."""
    path = Path(tempfile.mkdtemp(prefix=f'jochi-{run_id}-{step_id}-'))
    try:
        with _WORKTREE_LOCK:
            git(root, 'worktree', 'add', '--detach', str(path), base)
    except BaseException:
        remove_copy(root, path)
        raise
    return path


def remove_copy(root, path):
    """Delete a working copy and its worktree registration; safe to call twice."""
    with _WORKTREE_LOCK:
        git(root, 'worktree', 'remove', '--force', str(path), check=False)
    if Path(path).exists():
        shutil.rmtree(path, ignore_errors=True)


def _registered_worktrees(root):
    paths = []
    for line in git(root, 'worktree', 'list', '--porcelain').splitlines():
        if line.startswith('worktree '):
            paths.append(Path(line.removeprefix('worktree ')))
    return paths


def prune_copies(root):
    """Remove registered `jochi-*` temp worktrees left behind by a killed runner.

    Only the runner's own copies are touched: a bare `git worktree prune` would also drop the
    registration of any user worktree whose directory is merely unmounted or moved.
    """
    temp_dir = Path(tempfile.gettempdir()).resolve()
    for path in _registered_worktrees(root):
        if path.name.startswith('jochi-') and path.parent.resolve() == temp_dir:
            remove_copy(root, path)


def changes_since(workdir, base):
    """Return (sorted changed paths relative to `base`, whether HEAD moved off `base`).

    The diff against `base` also catches edits the agent committed inside the copy. A rename
    reports both its original and new path, as `changed_paths` does.
    """
    paths = set(filter(None, git(workdir, 'diff', '--name-only', '--no-renames', '-z', base).split('\0')))
    entries = git(workdir, 'status', '--porcelain=v1', '-z', '-uall').split('\0')
    skip_orig = False
    for entry in entries:
        if skip_orig:
            skip_orig = False
        elif entry[:2] == '??':
            paths.add(entry[3:])
        elif 'R' in entry[:2] or 'C' in entry[:2]:
            skip_orig = True
    head_moved = git(workdir, 'rev-parse', 'HEAD').strip() != git(workdir, 'rev-parse', base).strip()
    return sorted(paths), head_moved


def is_ignored(root, path):
    """Whether `.gitignore` would ignore `path`, even if the file does not exist yet."""
    result = subprocess.run(
        ['git', '-C', str(root), 'check-ignore', '-q', '--no-index', '--', path], capture_output=True, text=True
    )
    if result.returncode > 1:
        raise Stop('git failed: check-ignore ' + path + ' ' + result.stderr.strip())
    return result.returncode == 0


def refuse_ignored_outputs(root, steps):
    """Raise Stop when a step's wildcard-free `writes` path is gitignored.

    An isolated working copy never contains ignored files, so such an output could neither
    leave its copy nor be read by a later step.
    """
    for step in steps:
        for glob in step['writes']:
            if not has_wildcard(glob) and is_ignored(root, glob):
                raise Stop(
                    f"Step {step['id']!r} writes {glob!r}, which .gitignore ignores; "
                    'isolated runs (--max-workers above 1) cannot carry ignored files'
                )


def ignored_writes(copy, writable_patterns):
    """Ignored untracked paths in the copy that fall under the step's writable globs.

    A directory that an ignore pattern matches as a whole is listed once (`dir/`), so a package
    or cache tree stays cheap.
    """
    entries = git(copy, 'status', '--porcelain=v1', '-z', '--ignored=matching', '-uall')
    found = []
    for entry in (e[3:] for e in entries.split('\0') if e.startswith('!! ')):
        if entry.endswith('/'):
            under = any(writes_may_overlap(entry + '**', pattern) for pattern in writable_patterns)
        else:
            under = matches_any(entry, writable_patterns)
        if under:
            found.append(entry)
    return found


def copy_back(copy, root, paths):
    """Mirror each path from the working copy into the main tree, deleting what the copy deleted."""
    copy, root = Path(copy), Path(root)
    for path in paths:
        if Path(path).is_absolute() or '..' in Path(path).parts:
            raise Stop(f'Refusing to copy back unsafe path: {path}')
    for path in paths:
        source, target = copy / path, root / path
        if source.is_dir() and not source.is_symlink():
            raise Stop(f'Refusing to copy back directory: {path}')
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.is_dir():
            shutil.rmtree(target)
        if not (source.is_symlink() or source.exists()):
            _remove_empty_parents(root, target)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_symlink():
            os.symlink(os.readlink(source), target)
        else:
            shutil.copy2(source, target)


def enforce_copy_paths(copy, root, base, step_id, writable_patterns, protected_patterns):
    """Judge a working copy's changes and copy the allowed ones back; return (stop_reason, findings, notices).

    Nothing is copied back when a protected path changed, so the main tree stays untouched.
    Paths outside the step's writable globs are attributed to the step and never copied back.
    """
    changed, head_moved = changes_since(copy, base)
    notices = []
    if head_moved:
        notices.append(f'Discarded commits made inside the working copy of step {step_id}')
    protected_hits = [p for p in changed if matches_any(p, protected_patterns)]
    if protected_hits:
        notices.append(f'Discarded pass of step {step_id} that changed checks: ' + ', '.join(protected_hits))
        return 'checks modified', [], notices
    ignored = ignored_writes(copy, writable_patterns)
    if ignored:
        # A notice, not a halt: agents routinely leave ignored build artifacts (caches, packages)
        # under broad `writes` globs, and the step's check still decides whether output is missing.
        shown = ', '.join(ignored[:IGNORED_NOTICE_LIMIT])
        more = len(ignored) - IGNORED_NOTICE_LIMIT
        notices.append(
            f'Not copied back from step {step_id} (gitignored): {shown}' + (f' and {more} more' if more > 0 else '')
        )
    allowed = [p for p in changed if matches_any(p, writable_patterns)]
    outside = [p for p in changed if p not in allowed]
    copy_back(copy, root, allowed)
    if not outside:
        return None, [], notices
    finding = {
        'owner': step_id,
        'check': 'paths',
        'reason': 'Wrote outside writable paths: ' + ', '.join(outside),
    }
    notices.append(f"Discarded paths outside step {step_id}: {', '.join(outside)}")
    return None, [finding], notices
