"""Direct unit tests for jochi.workspace against throwaway git directories."""
from concurrent.futures import ThreadPoolExecutor
import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from jochi import workspace

NOTES = ''.join(f'line {i}\n' for i in range(30))
WRITES = ('out/*.json', 'blocked.json')
PROTECTED = ('checks/**', '.jochi/**')
VALID_BLOCKER = {'owner': 's', 'reason': 'r', 'evidence': ['e']}


def init_repo(root, files=None):
    root = Path(root)
    subprocess.run(['git', '-C', str(root), 'init', '-q'], check=True)
    for key, value in (('user.name', 'test'), ('user.email', 'test@example.invalid')):
        subprocess.run(['git', '-C', str(root), 'config', key, value], check=True)
    for rel, content in {'notes.txt': NOTES, 'checks/verify.py': 'pass\n', **(files or {})}.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(content, encoding='utf-8')
    workspace.git(root, 'add', '-A')
    workspace.git(root, 'commit', '-q', '-m', 'initial')
    return root


class GitAndChangedPathsTests(unittest.TestCase):
    def test_git_failure_raises_stop_with_arguments_and_stderr(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp)
            with self.assertRaisesRegex(workspace.Stop, r'^git failed: switch -q nope '):
                workspace.git(root, 'switch', '-q', 'nope')
            self.assertEqual(workspace.git(root, 'switch', '-q', 'nope', check=False), '')

    def test_clean_tree_untracked_files_and_modifications(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp)
            self.assertEqual(workspace.changed_paths(root), [])
            (root / 'dir/deep').mkdir(parents=True)
            (root / 'dir/deep/a.txt').write_text('a', encoding='utf-8')
            (root / 'notes.txt').write_text('changed', encoding='utf-8')
            self.assertEqual(workspace.changed_paths(root), ['dir/deep/a.txt', 'notes.txt'])

    def test_rename_reports_original_and_new_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp)
            workspace.git(root, 'mv', 'notes.txt', 'moved.txt')
            self.assertEqual(workspace.changed_paths(root), ['moved.txt', 'notes.txt'])

    def test_copy_entry_skips_original_field_and_reports_modified_source_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp)
            workspace.git(root, 'config', 'status.renames', 'copies')
            (root / 'copy.txt').write_text(NOTES, encoding='utf-8')
            (root / 'notes.txt').write_text(NOTES + 'extra\n', encoding='utf-8')
            workspace.git(root, 'add', '-A')
            self.assertIn('C  notes.txt -> copy.txt', workspace.git(root, 'status', '--porcelain=v1'))
            self.assertEqual(workspace.changed_paths(root), ['copy.txt', 'notes.txt'])


class RunWithoutTraceGroupTests(unittest.TestCase):
    # F-17: the check's process group is recorded for the runner while it runs, then removed.
    def test_the_check_group_is_recorded_while_it_runs_and_removed_after(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside:
            root = init_repo(tmp)
            groups = Path(outside) / 'groups'
            groups.mkdir()
            listing = Path(outside) / 'listing.txt'
            code = workspace.run_without_trace(root, f'ls {groups} > {listing}', timeout=30, groups=groups)
            self.assertEqual(code, 0)
            names = listing.read_text(encoding='utf-8').split()
            self.assertEqual(len(names), 1)
            self.assertTrue(names[0].isdigit())
            self.assertEqual(list(groups.iterdir()), [])


class RevertPathsTests(unittest.TestCase):
    def test_tracked_modified_and_deleted_files_are_restored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp)
            (root / 'notes.txt').write_text('changed', encoding='utf-8')
            (root / 'checks/verify.py').unlink()
            workspace.revert_paths(root, ['notes.txt', 'checks/verify.py'])
            self.assertEqual((root / 'notes.txt').read_text(encoding='utf-8'), NOTES)
            self.assertEqual((root / 'checks/verify.py').read_text(encoding='utf-8'), 'pass\n')
            self.assertEqual(workspace.changed_paths(root), [])

    def test_tracked_files_with_names_git_quotes_are_restored_not_deleted(self):
        # F-15: git quotes these names unless asked for NUL-separated output, so they looked untracked.
        names = ['ação.txt', 'Дом.txt', 'say "hi".txt', 'back\\slash.txt']
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp, {name: 'head\n' for name in names})
            for name in names:
                (root / name).write_text('changed\n', encoding='utf-8')
            (root / 'nova-é.txt').write_text('new\n', encoding='utf-8')
            workspace.git(root, 'add', 'nova-é.txt')
            workspace.revert_paths(root, [*names, 'nova-é.txt'])
            for name in names:
                self.assertEqual((root / name).read_text(encoding='utf-8'), 'head\n', name)
            self.assertFalse((root / 'nova-é.txt').exists())
            self.assertEqual(workspace.changed_paths(root), [])

    def test_staged_untracked_file_is_unstaged_and_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp)
            (root / 'stray.txt').write_text('x', encoding='utf-8')
            workspace.git(root, 'add', 'stray.txt')
            workspace.revert_paths(root, ['stray.txt'])
            self.assertFalse((root / 'stray.txt').exists())
            self.assertNotIn('stray.txt', workspace.git(root, 'ls-files'))

    def test_empty_parents_are_removed_but_never_the_root_or_non_empty_parents(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp, {'keep/tracked.txt': 'k\n'})
            (root / 'keep/stray/deep').mkdir(parents=True)
            (root / 'keep/stray/deep/x.txt').write_text('x', encoding='utf-8')
            (root / 'solo/deep').mkdir(parents=True)
            (root / 'solo/deep/a.txt').write_text('a', encoding='utf-8')
            workspace.revert_paths(root, ['keep/stray/deep/x.txt', 'solo/deep/a.txt'])
            self.assertFalse((root / 'keep/stray').exists())
            self.assertTrue((root / 'keep/tracked.txt').is_file())
            self.assertFalse((root / 'solo').exists())
            self.assertTrue(root.is_dir())

    def test_directory_entry_is_removed_recursively_but_symlink_to_directory_is_only_unlinked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp)
            workspace.git(root, 'init', '-q', 'nested')
            outside = Path(tmp) / 'outside'
            outside.mkdir()
            (outside / 'precious.txt').write_text('p', encoding='utf-8')
            (root / 'link').symlink_to(outside, target_is_directory=True)
            workspace.revert_paths(root, ['nested/', 'link'])
            self.assertFalse((root / 'nested').exists())
            self.assertFalse((root / 'link').is_symlink())
            self.assertTrue((outside / 'precious.txt').is_file())


class RunWithoutTraceTests(unittest.TestCase):
    # F-04 / D-04: an agent's check run leaves no trace; the agent's own edits survive it.
    CHECK = (
        "import os, pathlib, sys; p = pathlib.Path; "
        "p('notes.txt').write_text('check\\n'); "            # clean tracked file: restored from HEAD
        "p('agent.txt').write_text('check\\n'); "            # agent-modified tracked file: agent's version kept
        "p('new.txt').write_text('check\\n'); "              # agent-created file: agent's version kept
        "p('gone.txt').write_text('check\\n'); "             # agent-deleted file: stays deleted
        "p('receipts/r/1.txt').parent.mkdir(parents=True); "
        "p('receipts/r/1.txt').write_text('check\\n'); "     # check-created file and folders: removed
        "os.remove('kept.txt'); "                             # check-deleted tracked file: restored
        "os.chmod('mode.sh', 0o755); "                        # mode change: undone
        "p('cache.log').write_text('check\\n'); "            # ignored file: left alone
        "p('dropped.txt').mkdir(); "                          # agent-deleted path made an empty folder: removed
        "sys.exit(3)"
    )

    def test_check_writes_are_undone_and_agent_edits_are_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp, {
                'agent.txt': 'head\n', 'gone.txt': 'head\n', 'kept.txt': 'head\n', 'mode.sh': 'head\n',
                '.gitignore': 'cache.log\n',
            })
            os.chmod(root / 'mode.sh', 0o644)
            workspace.git(root, 'add', '-A')
            workspace.git(root, 'commit', '-q', '--allow-empty', '-m', 'modes')
            (root / 'agent.txt').write_text('agent\n', encoding='utf-8')
            (root / 'new.txt').write_text('agent\n', encoding='utf-8')
            (root / 'gone.txt').unlink()
            (root / 'dropped.txt').write_text('head\n', encoding='utf-8')
            workspace.git(root, 'add', 'dropped.txt')
            workspace.git(root, 'commit', '-q', '-m', 'dropped')
            (root / 'dropped.txt').unlink()
            (root / 'sub').mkdir()
            nested = root / 'vendor'
            nested.mkdir()
            subprocess.run(['git', '-C', str(nested), 'init', '-q'], check=True)
            (nested / 'lib.txt').write_text('agent\n', encoding='utf-8')
            before = workspace.changed_paths(root)
            self.assertIn('vendor/', before)

            script = root.parent / 'check.py'
            script.write_text(self.CHECK, encoding='utf-8')
            self.assertEqual(workspace.run_without_trace(root / 'sub', f'{sys.executable} {script}', timeout=30), 3)
            self.assertEqual(workspace.changed_paths(root), before)
            self.assertFalse((root / 'dropped.txt').exists())
            self.assertEqual((nested / 'lib.txt').read_text(encoding='utf-8'), 'agent\n')
            self.assertEqual((root / 'notes.txt').read_text(encoding='utf-8'), NOTES)
            self.assertEqual((root / 'agent.txt').read_text(encoding='utf-8'), 'agent\n')
            self.assertEqual((root / 'new.txt').read_text(encoding='utf-8'), 'agent\n')
            self.assertFalse((root / 'gone.txt').exists())
            self.assertFalse((root / 'receipts').exists())
            self.assertEqual((root / 'kept.txt').read_text(encoding='utf-8'), 'head\n')
            self.assertEqual(os.stat(root / 'mode.sh').st_mode & 0o777, 0o644)
            self.assertEqual((root / 'cache.log').read_text(encoding='utf-8'), 'check\n')

    def test_agent_edits_to_a_file_the_check_rewrites_keep_their_mode_and_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp)
            (root / 'tool.sh').write_text('agent\n', encoding='utf-8')
            os.chmod(root / 'tool.sh', 0o750)
            os.symlink('notes.txt', root / 'link')
            command = "rm link && ln -s tool.sh link && chmod 600 tool.sh && echo check > tool.sh"
            self.assertEqual(workspace.run_without_trace(root, command, timeout=30), 0)
            self.assertEqual((root / 'tool.sh').read_text(encoding='utf-8'), 'agent\n')
            self.assertEqual(os.stat(root / 'tool.sh').st_mode & 0o777, 0o750)
            self.assertEqual(os.readlink(root / 'link'), 'notes.txt')

    def test_outside_a_repository_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(workspace.Stop, r'^git failed: rev-parse --show-toplevel'):
                workspace.run_without_trace(tmp, 'true', timeout=30)



@contextlib.contextmanager
def read_only(path):
    """Remove write permission under `path` for the block, then give it back so cleanup can delete it."""
    set_writable(path, False)
    try:
        yield
    finally:
        set_writable(path, True)


def set_writable(path, writable):
    """Add or remove write permission on `path` and everything under it."""
    for entry in [Path(path), *Path(path).rglob('*')]:
        if entry.is_symlink():
            continue
        mode = entry.stat().st_mode
        entry.chmod(mode | 0o200 if writable else mode & ~0o222)


@unittest.skipIf(os.geteuid() == 0, 'root ignores file permissions')
class ReadOnlyGitTests(unittest.TestCase):
    # F-19: an agent's sandbox may make .git read-only; the undo in --run-check must not need to write it.
    CHECK = (
        "import os, pathlib, sys; p = pathlib.Path; "
        "p('notes.txt').write_text('check\\n'); "
        "os.remove('kept.txt'); "
        "os.chmod('run.sh', 0o644); "
        "p('\u0444\u0430\u0439\u043b \u00e9.txt').write_text('check\\n'); "
        "os.remove('link'); p('link').write_text('check\\n'); "
        "p('ro.txt').write_text('check\\n'); os.chmod('ro.txt', 0o444); "
        "p('new.txt').write_text('check\\n'); "
        "sys.exit(3)"
    )

    def repo(self, tmp):
        root = init_repo(tmp, {'kept.txt': 'head\n', 'run.sh': 'echo head\n', 'ro.txt': 'head\n',
                               'файл é.txt': 'head\n'})
        os.chmod(root / 'run.sh', 0o755)
        os.symlink('notes.txt', root / 'link')
        workspace.git(root, 'add', '-A')
        workspace.git(root, 'commit', '-q', '-m', 'modes and link')
        return root

    def assert_matches_head(self, root):
        self.assertEqual((root / 'notes.txt').read_text(encoding='utf-8'), NOTES)
        self.assertEqual((root / 'kept.txt').read_text(encoding='utf-8'), 'head\n')
        self.assertEqual((root / 'файл é.txt').read_text(encoding='utf-8'), 'head\n')
        self.assertEqual((root / 'ro.txt').read_text(encoding='utf-8'), 'head\n')
        self.assertTrue(os.access(root / 'run.sh', os.X_OK))
        self.assertTrue((root / 'link').is_symlink())
        self.assertEqual(os.readlink(root / 'link'), 'notes.txt')
        self.assertFalse((root / 'new.txt').exists())
        self.assertEqual(workspace.changed_paths(root), [])

    def test_the_undo_needs_no_write_access_to_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.repo(tmp)
            index = (root / '.git/index').read_bytes()
            with read_only(root / '.git'):
                code = workspace.run_without_trace(root, f'{sys.executable} -c "{self.CHECK}"', timeout=30)
                self.assertEqual(code, 3)
                self.assert_matches_head(root)
            self.assertEqual((root / '.git/index').read_bytes(), index)
            self.assertFalse((root / '.git/index.lock').exists())

    def test_the_cli_form_agents_use_works_with_a_read_only_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.repo(tmp)
            with read_only(root / '.git'):
                result = subprocess.run(
                    [str(Path(__file__).resolve().parents[1] / 'tools/jochi-loop'), '--run-check',
                     f'{sys.executable} -c "{self.CHECK}"'],
                    cwd=root, capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, 3, result.stderr)
                self.assertEqual(result.stderr, '')
                self.assert_matches_head(root)

    def test_a_file_the_check_staged_is_unstaged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.repo(tmp)
            check = f"{sys.executable} -c \"import pathlib; pathlib.Path('notes.txt').write_text('check')\" && git add notes.txt"
            self.assertEqual(workspace.run_without_trace(root, check, timeout=30), 0)
            self.assertEqual((root / 'notes.txt').read_text(encoding='utf-8'), NOTES)
            self.assertEqual(workspace.changed_paths(root), [])

    def test_a_tracked_file_replaced_by_a_folder_and_edge_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp, {'f.txt': 'head\n'})
            (root / 'f.txt').unlink()
            (root / 'f.txt').mkdir()
            (root / 'f.txt/inner.txt').write_text('x', encoding='utf-8')
            workspace.revert_paths(root, ['f.txt'])
            self.assertEqual((root / 'f.txt').read_text(encoding='utf-8'), 'head\n')
            # A submodule entry has no file content to write; it is left to git.
            workspace._write_from_head(root, 'sub', '160000', '0' * 40)
            self.assertFalse((root / 'sub').exists())
            with self.assertRaisesRegex(workspace.Stop, '^git failed: cat-file missing.txt'):
                workspace._head_content(root, 'missing.txt', '0' * 40)

    def test_a_failed_undo_is_reported_apart_from_the_checks_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp, {'sub/f.txt': 'head\n'})
            check = f"{sys.executable} -c \"import os; os.remove('sub/f.txt'); os.chmod('sub', 0o555)\""
            try:
                with self.assertRaises(workspace.Stop) as caught:
                    workspace.run_without_trace(root, check, timeout=30)
            finally:
                set_writable(root / 'sub', True)
            self.assertTrue(str(caught.exception).startswith(
                'The check exited 0, but undoing its file changes failed, so they are still in the working tree: '
            ), str(caught.exception))


class NextRunIdAndCommitTests(unittest.TestCase):
    def test_next_run_id_considers_run_directories_and_branches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp)
            runs = Path('.jochi/runs')
            self.assertEqual(workspace.next_run_id(root, runs), 'run-001')
            (root / runs / 'run-002').mkdir(parents=True)
            (root / runs / 'not-a-run').mkdir()
            self.assertEqual(workspace.next_run_id(root, runs), 'run-003')
            workspace.git(root, 'branch', 'jochi/run-007')
            workspace.git(root, 'branch', 'jochi/other')
            self.assertEqual(workspace.next_run_id(root, runs), 'run-008')

    def test_commit_pass_commits_everything_and_allows_empty_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp)
            (root / 'new.txt').write_text('n', encoding='utf-8')
            workspace.commit_pass(root, 'jochi run-001 s pass 1 pass')
            workspace.commit_pass(root, 'jochi run-001 s pass 2 pass')
            self.assertEqual(
                workspace.git(root, 'log', '--format=%s', '-2').splitlines(),
                ['jochi run-001 s pass 2 pass', 'jochi run-001 s pass 1 pass'],
            )
            self.assertEqual(workspace.git(root, 'status', '--porcelain'), '')


class EnforcePathsTests(unittest.TestCase):
    def test_protected_edit_reverts_everything_and_halts_without_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp)
            (root / 'checks/verify.py').write_text('tampered', encoding='utf-8')
            (root / 'out').mkdir()
            (root / 'out/a.json').write_text('{}', encoding='utf-8')
            reason, findings, notices = workspace.enforce_paths(root, 's', WRITES, PROTECTED)
            self.assertEqual(reason, 'checks modified')
            self.assertEqual(findings, [])
            self.assertEqual(notices, ['Reverted pass that changed checks: checks/verify.py'])
            self.assertEqual(workspace.changed_paths(root), [])

    def test_outside_writes_is_reverted_and_reported_while_writable_paths_stay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp)
            (root / 'out').mkdir()
            (root / 'out/a.json').write_text('{}', encoding='utf-8')
            (root / 'stray.txt').write_text('x', encoding='utf-8')
            reason, findings, notices = workspace.enforce_paths(root, 's', WRITES, PROTECTED)
            self.assertIsNone(reason)
            self.assertEqual(findings, [{
                'owner': 's',
                'check': 'paths',
                'reason': 'Wrote outside writable paths: stray.txt',
            }])
            self.assertEqual(notices, ['Reverted paths outside step s: stray.txt'])
            self.assertTrue((root / 'out/a.json').is_file())
            self.assertFalse((root / 'stray.txt').exists())

    def test_outside_writes_edit_to_a_non_ascii_tracked_file_is_reverted_not_deleted(self):
        # F-15: the writes guard shares revert_paths; the deletion would have been committed with the pass.
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp, {'ação.txt': 'head\n'})
            (root / 'ação.txt').write_text('agent\n', encoding='utf-8')
            reason, findings, notices = workspace.enforce_paths(root, 's', WRITES, PROTECTED)
            self.assertIsNone(reason)
            self.assertEqual(findings[0]['reason'], 'Wrote outside writable paths: ação.txt')
            self.assertEqual((root / 'ação.txt').read_text(encoding='utf-8'), 'head\n')
            self.assertEqual(workspace.changed_paths(root), [])

    def test_only_writable_changes_produce_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp)
            (root / 'out').mkdir()
            (root / 'out/a.json').write_text('{}', encoding='utf-8')
            self.assertEqual(workspace.enforce_paths(root, 's', WRITES, PROTECTED), (None, [], []))


class InspectBlockerTests(unittest.TestCase):
    def inspect(self, content):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp)
            if content is not None:
                (root / 'blocked.json').write_text(
                    content if isinstance(content, str) else json.dumps(content), encoding='utf-8'
                )
            result = workspace.inspect_blocker(root, 's')
            return result, (root / 'blocked.json').exists()

    def test_absent_and_valid_blockers(self):
        self.assertEqual(self.inspect(None), ((None, [], []), False))
        (blocker, findings, notices), exists = self.inspect(VALID_BLOCKER)
        self.assertEqual((blocker, findings, notices, exists), (VALID_BLOCKER, [], [], True))

    def test_each_rejection_reverts_the_file_and_names_the_problem(self):
        without = lambda key: {k: v for k, v in VALID_BLOCKER.items() if k != key}
        evidence_problem = "missing non-empty 'evidence' list of strings"
        cases = [
            ('[1]', 'root must be a JSON object'),
            (without('owner'), "missing non-empty 'owner'"),
            (dict(VALID_BLOCKER, owner=' '), "missing non-empty 'owner'"),
            (without('reason'), "missing non-empty 'reason'"),
            (dict(VALID_BLOCKER, reason=''), "missing non-empty 'reason'"),
            (without('evidence'), evidence_problem),
            (dict(VALID_BLOCKER, evidence=[]), evidence_problem),
            (dict(VALID_BLOCKER, evidence=['ok', 3]), evidence_problem),
            (dict(VALID_BLOCKER, evidence=[' ']), evidence_problem),
        ]
        for content, problem in cases:
            with self.subTest(problem=problem, content=content):
                (blocker, findings, notices), exists = self.inspect(content)
                self.assertIsNone(blocker)
                self.assertFalse(exists)
                self.assertEqual(notices, [f'Reverted invalid blocked.json in step s: {problem}'])
                self.assertEqual(findings, [{
                    'owner': 's',
                    'check': 'blocked',
                    'reason': (
                        f'Invalid blocked.json ({problem}); expected a JSON object with '
                        'non-empty owner, reason, and evidence list'
                    ),
                }])

    def test_invalid_json_is_rejected_with_the_parser_message(self):
        (blocker, findings, notices), exists = self.inspect('{nope')
        self.assertIsNone(blocker)
        self.assertFalse(exists)
        self.assertEqual(findings[0]['check'], 'blocked')
        self.assertTrue(notices[0].startswith('Reverted invalid blocked.json in step s: '))


class WorkingCopyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        repo_dir = Path(self.tmp.name).resolve() / 'repo'
        repo_dir.mkdir()
        self.root = init_repo(repo_dir)
        # Keep copies inside this test's own temp dir so tests never see each other's worktrees.
        self.temp_dir = Path(self.tmp.name).resolve() / 'tmp'
        self.temp_dir.mkdir()
        patcher = patch.object(tempfile, 'tempdir', str(self.temp_dir))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.base = workspace.git(self.root, 'rev-parse', 'HEAD').strip()

    def new_copy(self, step_id='step'):
        copy = workspace.create_copy(self.root, self.base, 'run-001', step_id)
        self.addCleanup(workspace.remove_copy, self.root, copy)
        return copy

    def registered(self):
        return [p for p in workspace._registered_worktrees(self.root) if p != self.root.resolve()]

    def test_create_copy_is_detached_at_base_outside_the_repo_and_leaves_main_tree_clean(self):
        copy = self.new_copy('step_a')
        self.assertEqual(copy.parent, self.temp_dir.resolve())
        self.assertTrue(copy.name.startswith('jochi-run-001-step_a-'))
        self.assertEqual(workspace.git(copy, 'rev-parse', 'HEAD').strip(), self.base)
        self.assertEqual(workspace.git(copy, 'branch', '--show-current').strip(), '')
        self.assertEqual((copy / 'notes.txt').read_text(encoding='utf-8'), NOTES)
        self.assertEqual(workspace.changed_paths(self.root), [])
        self.assertEqual(workspace.git(self.root, 'status', '--porcelain'), '')

    def test_create_copy_failure_raises_stop_and_leaves_no_directory(self):
        with self.assertRaisesRegex(workspace.Stop, r'^git failed: worktree add --detach '):
            workspace.create_copy(self.root, 'no-such-commit', 'run-001', 'step')
        self.assertEqual(list(self.temp_dir.iterdir()), [])
        self.assertEqual(self.registered(), [])

    def test_worktree_commands_from_concurrent_workers_never_overlap(self):
        """BUG-022: two `git worktree add` calls at once can fail on each other's half-written entry."""
        real_git, lock = workspace.git, threading.Lock()
        running, overlaps = [0], []

        def slow_worktree_git(workdir, *args, **kwargs):
            if args[:1] != ('worktree',):
                return real_git(workdir, *args, **kwargs)
            with lock:
                running[0] += 1
                if running[0] > 1:
                    overlaps.append(args[:2])
            try:
                # Widen the window so an unserialized pair of calls is certain to overlap.
                time.sleep(0.05)
                return real_git(workdir, *args, **kwargs)
            finally:
                with lock:
                    running[0] -= 1

        with patch.object(workspace, 'git', slow_worktree_git):
            with ThreadPoolExecutor(max_workers=4) as pool:
                copies = list(pool.map(self.new_copy, ['a', 'b', 'c', 'd']))
            self.assertEqual(sorted(self.registered()), sorted(copies))
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(lambda copy: workspace.remove_copy(self.root, copy), copies))
        self.assertEqual(overlaps, [])
        self.assertEqual(self.registered(), [])

    def test_changes_since_reports_modified_added_deleted_renamed_and_untracked(self):
        copy = self.new_copy()
        (copy / 'notes.txt').write_text('changed', encoding='utf-8')
        (copy / 'checks/verify.py').unlink()
        (copy / 'out').mkdir()
        (copy / 'out/new.json').write_text('{}', encoding='utf-8')
        (copy / 'deep/er').mkdir(parents=True)
        (copy / 'deep/er/x.txt').write_text('x', encoding='utf-8')
        paths, moved = workspace.changes_since(copy, self.base)
        self.assertEqual(paths, ['checks/verify.py', 'deep/er/x.txt', 'notes.txt', 'out/new.json'])
        self.assertFalse(moved)

    def test_changes_since_reports_both_sides_of_a_rename_and_a_staged_addition(self):
        copy = self.new_copy()
        workspace.git(copy, 'mv', 'notes.txt', 'moved.txt')
        (copy / 'staged.txt').write_text('s', encoding='utf-8')
        workspace.git(copy, 'add', 'staged.txt')
        paths, moved = workspace.changes_since(copy, self.base)
        self.assertEqual(paths, ['moved.txt', 'notes.txt', 'staged.txt'])
        self.assertFalse(moved)

    def test_changes_since_catches_commits_made_inside_the_copy_and_flags_head_moved(self):
        copy = self.new_copy()
        workspace.git(copy, 'config', 'user.name', 'agent')
        workspace.git(copy, 'config', 'user.email', 'agent@example.invalid')
        (copy / 'sneaky.txt').write_text('s', encoding='utf-8')
        workspace.git(copy, 'add', '-A')
        workspace.git(copy, 'commit', '-q', '-m', 'agent commit')
        (copy / 'later.txt').write_text('l', encoding='utf-8')
        paths, moved = workspace.changes_since(copy, self.base)
        self.assertEqual(paths, ['later.txt', 'sneaky.txt'])
        self.assertTrue(moved)

    def test_a_committed_change_reverted_in_the_tree_is_not_reported(self):
        copy = self.new_copy()
        workspace.git(copy, 'config', 'user.name', 'agent')
        workspace.git(copy, 'config', 'user.email', 'agent@example.invalid')
        (copy / 'notes.txt').write_text('changed', encoding='utf-8')
        workspace.git(copy, 'commit', '-q', '-am', 'change')
        workspace.git(copy, 'revert', '--no-edit', 'HEAD')
        self.assertEqual(workspace.changes_since(copy, self.base), ([], True))

    def test_copy_back_writes_creates_parents_deletes_and_copies_symlinks_as_links(self):
        copy = self.new_copy()
        (copy / 'notes.txt').write_text('changed', encoding='utf-8')
        (copy / 'a/b').mkdir(parents=True)
        (copy / 'a/b/c.txt').write_text('nested', encoding='utf-8')
        (copy / 'checks/verify.py').unlink()
        os.symlink('notes.txt', copy / 'link')
        (self.root / 'stale.txt').write_text('stale', encoding='utf-8')
        (self.root / 'gone/dir').mkdir(parents=True)
        (self.root / 'gone/dir/old.txt').write_text('old', encoding='utf-8')
        workspace.copy_back(
            copy, self.root,
            ['notes.txt', 'a/b/c.txt', 'checks/verify.py', 'link', 'stale.txt', 'gone/dir/old.txt'],
        )
        self.assertEqual((self.root / 'notes.txt').read_text(encoding='utf-8'), 'changed')
        self.assertEqual((self.root / 'a/b/c.txt').read_text(encoding='utf-8'), 'nested')
        self.assertFalse((self.root / 'checks/verify.py').exists())
        self.assertFalse((self.root / 'stale.txt').exists())
        self.assertFalse((self.root / 'gone').exists())
        self.assertTrue((self.root / 'link').is_symlink())
        self.assertEqual(os.readlink(self.root / 'link'), 'notes.txt')

    def test_copy_back_replaces_a_main_tree_symlink_without_writing_through_it(self):
        copy = self.new_copy()
        (copy / 'target.txt').write_text('from copy', encoding='utf-8')
        (self.root / 'outside.txt').write_text('keep', encoding='utf-8')
        os.symlink('outside.txt', self.root / 'target.txt')
        workspace.copy_back(copy, self.root, ['target.txt'])
        self.assertFalse((self.root / 'target.txt').is_symlink())
        self.assertEqual((self.root / 'target.txt').read_text(encoding='utf-8'), 'from copy')
        self.assertEqual((self.root / 'outside.txt').read_text(encoding='utf-8'), 'keep')

    def test_copy_back_replaces_a_main_tree_directory_with_the_copys_file(self):
        copy = self.new_copy()
        (copy / 'thing').write_text('now a file', encoding='utf-8')
        (self.root / 'thing').mkdir()
        (self.root / 'thing/inner.txt').write_text('i', encoding='utf-8')
        workspace.copy_back(copy, self.root, ['thing'])
        self.assertEqual((self.root / 'thing').read_text(encoding='utf-8'), 'now a file')

    def test_copy_back_refuses_unsafe_paths_before_touching_anything(self):
        copy = self.new_copy()
        (copy / 'notes.txt').write_text('changed', encoding='utf-8')
        for bad in ('../escape.txt', 'a/../../escape.txt', '/etc/passwd'):
            with self.subTest(path=bad):
                with self.assertRaisesRegex(workspace.Stop, 'unsafe path'):
                    workspace.copy_back(copy, self.root, ['notes.txt', bad])
        self.assertEqual((self.root / 'notes.txt').read_text(encoding='utf-8'), NOTES)

    def test_copy_back_refuses_a_directory_entry(self):
        copy = self.new_copy()
        (copy / 'nested').mkdir()
        with self.assertRaisesRegex(workspace.Stop, 'Refusing to copy back directory: nested'):
            workspace.copy_back(copy, self.root, ['nested'])

    def test_remove_copy_is_idempotent_and_safe_for_a_path_never_created(self):
        copy = self.new_copy()
        workspace.remove_copy(self.root, copy)
        self.assertFalse(copy.exists())
        self.assertEqual(self.registered(), [])
        workspace.remove_copy(self.root, copy)
        workspace.remove_copy(self.root, self.temp_dir / 'jochi-never-created')

    def test_a_user_worktree_with_a_missing_directory_keeps_its_registration(self):
        # BUG-015: only `jochi-*` copies may be unregistered, never a user's moved worktree.
        mine = Path(self.tmp.name).resolve() / 'mine'
        workspace.git(self.root, 'worktree', 'add', '--detach', str(mine), self.base)
        moved = mine.with_name('mine-moved')
        mine.rename(moved)
        copy = self.new_copy()
        workspace.remove_copy(self.root, copy)
        workspace.prune_copies(self.root)
        self.assertIn(mine, self.registered())
        moved.rename(mine)
        self.assertEqual(workspace.git(mine, 'status', '--porcelain'), '')

    def test_orphaned_copies_are_removed_whether_or_not_their_directory_survived(self):
        # BUG-015
        kept = workspace.create_copy(self.root, self.base, 'run-001', 'kept')
        deleted = workspace.create_copy(self.root, self.base, 'run-001', 'deleted')
        subprocess.run(['rm', '-rf', str(deleted)], check=True)
        workspace.prune_copies(self.root)
        self.assertFalse(kept.exists())
        self.assertEqual(self.registered(), [])

    def test_refuse_ignored_outputs_names_the_step_and_skips_wildcards(self):
        # BUG-014
        (self.root / '.gitignore').write_text('out/ignored.json\nbuild/\n', encoding='utf-8')
        steps = [{'id': 'ok', 'writes': ['out/ok.json', 'build/*.json']}]
        workspace.refuse_ignored_outputs(self.root, steps)
        for glob in ('out/ignored.json', 'build/x.json'):
            with self.assertRaisesRegex(workspace.Stop, rf"Step 'bad' writes '{glob}'.*ignored files"):
                workspace.refuse_ignored_outputs(self.root, [{'id': 'bad', 'writes': [glob]}])

    def test_ignored_build_artifacts_under_writes_are_a_capped_notice_not_a_halt(self):
        # BUG-014: agents leave caches under broad `writes`; the step's real edits still copy back.
        (self.root / '.gitignore').write_text('__pycache__/\n*.log\n', encoding='utf-8')
        workspace.git(self.root, 'add', '-A')
        workspace.git(self.root, 'commit', '-q', '-m', 'ignore caches')
        self.base = workspace.git(self.root, 'rev-parse', 'HEAD').strip()
        copy = self.new_copy()
        (copy / 'out').mkdir()
        (copy / 'out/a.json').write_text('{}', encoding='utf-8')
        (copy / 'out/__pycache__').mkdir()
        for i in range(200):
            (copy / f'out/__pycache__/m{i}.pyc').write_bytes(b'\0')
        for i in range(12):
            (copy / f'out/run{i:02d}.log').write_text('x', encoding='utf-8')
        (copy / 'elsewhere.log').write_text('x', encoding='utf-8')
        halted, findings, notices = workspace.enforce_copy_paths(
            copy, self.root, self.base, 'coder', ('out/**', 'blocked.json'), PROTECTED
        )
        self.assertEqual((halted, findings), (None, []))
        self.assertEqual((self.root / 'out/a.json').read_text(encoding='utf-8'), '{}')
        self.assertFalse((self.root / 'out/__pycache__').exists())
        self.assertEqual(len(notices), 1)
        self.assertIn('Not copied back from step coder (gitignored): out/__pycache__/', notices[0])
        self.assertTrue(notices[0].endswith(' and 3 more'))
        self.assertNotIn('elsewhere.log', notices[0])

    def test_ignored_writes_lists_whole_ignored_directories_once(self):
        (self.root / '.gitignore').write_text('build/\n', encoding='utf-8')
        workspace.git(self.root, 'add', '-A')
        workspace.git(self.root, 'commit', '-q', '-m', 'ignore build')
        self.base = workspace.git(self.root, 'rev-parse', 'HEAD').strip()
        copy = self.new_copy()
        (copy / 'build/deep').mkdir(parents=True)
        (copy / 'build/deep/x.json').write_text('{}', encoding='utf-8')
        self.assertEqual(workspace.ignored_writes(copy, ('build/*.json',)), ['build/'])
        self.assertEqual(workspace.ignored_writes(copy, ('out/*.json',)), [])

    def test_is_ignored_reports_git_failure_as_stop(self):
        with tempfile.TemporaryDirectory() as not_a_repo:
            with self.assertRaisesRegex(workspace.Stop, r'^git failed: check-ignore out/x.json '):
                workspace.is_ignored(not_a_repo, 'out/x.json')

    def test_prune_copies_removes_orphans_and_ignores_unrelated_worktrees(self):
        deleted = workspace.create_copy(self.root, self.base, 'run-001', 'deleted')
        crashed = workspace.create_copy(self.root, self.base, 'run-001', 'crashed')
        (crashed / 'half-written.txt').write_text('x', encoding='utf-8')
        subprocess.run(['rm', '-rf', str(deleted)], check=True)
        other = Path(self.tmp.name).resolve() / 'other-worktree'
        workspace.git(self.root, 'worktree', 'add', '--detach', str(other), self.base)
        workspace.prune_copies(self.root)
        self.assertFalse(deleted.exists())
        self.assertFalse(crashed.exists())
        self.assertEqual(self.registered(), [other.resolve()])
        self.assertEqual(list(self.temp_dir.iterdir()), [])
        workspace.prune_copies(self.root)


if __name__ == '__main__':
    unittest.main()
