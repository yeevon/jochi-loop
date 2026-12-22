"""Direct unit tests for ralph.workspace against throwaway git directories."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from ralph import workspace

NOTES = ''.join(f'line {i}\n' for i in range(30))
WRITES = ('out/*.json', 'blocked.json')
PROTECTED = ('checks/**', '.ralph/**')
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


class NextRunIdAndCommitTests(unittest.TestCase):
    def test_next_run_id_considers_run_directories_and_branches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp)
            runs = Path('.ralph/runs')
            self.assertEqual(workspace.next_run_id(root, runs), 'run-001')
            (root / runs / 'run-002').mkdir(parents=True)
            (root / runs / 'not-a-run').mkdir()
            self.assertEqual(workspace.next_run_id(root, runs), 'run-003')
            workspace.git(root, 'branch', 'ralph/run-007')
            workspace.git(root, 'branch', 'ralph/other')
            self.assertEqual(workspace.next_run_id(root, runs), 'run-008')

    def test_commit_pass_commits_everything_and_allows_empty_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = init_repo(tmp)
            (root / 'new.txt').write_text('n', encoding='utf-8')
            workspace.commit_pass(root, 'ralph run-001 s pass 1 pass')
            workspace.commit_pass(root, 'ralph run-001 s pass 2 pass')
            self.assertEqual(
                workspace.git(root, 'log', '--format=%s', '-2').splitlines(),
                ['ralph run-001 s pass 2 pass', 'ralph run-001 s pass 1 pass'],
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


if __name__ == '__main__':
    unittest.main()
