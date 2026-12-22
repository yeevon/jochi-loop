"""Git and path-enforcement operations on one working directory.

Every function takes the `workdir` it acts on, so the single-tree runner and any future
per-step working copy share one implementation. Functions return notices and findings
instead of printing, which keeps them testable without a runner.
"""
from pathlib import Path
import re
import shutil
import subprocess

from ralph.workflow import Stop, load_json, matches_any

_RUN_NUM = re.compile(r'^run-(\d+)$')


def git(workdir, *args, check=True):
    result = subprocess.run(['git', '-C', str(workdir), *args], capture_output=True, text=True)
    if check and result.returncode:
        raise Stop('git failed: ' + ' '.join(args) + ' ' + result.stderr.strip())
    return result.stdout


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


def revert_paths(workdir, paths):
    """Restore tracked paths from HEAD and delete (and unstage) paths HEAD does not have."""
    root = Path(workdir)
    head_tracked = set(git(root, 'ls-tree', '-r', '--name-only', 'HEAD', check=False).splitlines())
    staged = set(git(root, 'ls-files', check=False).splitlines())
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
        parent = target.parent
        while parent != root and parent.exists():
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent
    for path in tracked:
        git(root, 'checkout', 'HEAD', '--', path)


def next_run_id(workdir, runs_dir):
    """Smallest unused `run-NNN`, considering both run directories and `ralph/run-*` branches."""
    used = set()
    runs_path = Path(workdir) / runs_dir
    if runs_path.is_dir():
        for entry in runs_path.iterdir():
            match = _RUN_NUM.match(entry.name)
            if match:
                used.add(int(match.group(1)))
    branches = git(workdir, 'branch', '--list', 'ralph/run-*', '--format=%(refname:short)', check=False)
    for line in branches.splitlines():
        match = _RUN_NUM.match(line.strip().removeprefix('ralph/'))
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
