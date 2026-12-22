"""Characterization tests that pin current runner guard behavior (Feature 03.1 Phase B)."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from ralph import runner as ralph
from tests.harness import CHECK_SCRIPT, RepoHarness

OK_ONE = {'out/alpha/one.json': {'ok': True}}
NOTES = ''.join(f'line {i}\n' for i in range(30))


def paths_finding(*paths):
    return {
        'owner': 'step1',
        'check': 'paths',
        'reason': 'Wrote outside writable paths: ' + ', '.join(paths),
    }


class ChangedPathsTests(unittest.TestCase):
    def repo(self, tmp):
        root = Path(tmp)
        subprocess.run(['git', '-C', str(root), 'init', '-q'], check=True)
        for key, value in (('user.name', 'test'), ('user.email', 'test@example.invalid')):
            subprocess.run(['git', '-C', str(root), 'config', key, value], check=True)
        (root / 'notes.txt').write_text(NOTES, encoding='utf-8')
        subprocess.run(['git', '-C', str(root), 'add', '-A'], check=True)
        subprocess.run(['git', '-C', str(root), 'commit', '-q', '-m', 'initial'], check=True)
        return root, ralph.Runner(root, out=lambda _: None)

    def test_rename_reports_original_and_new_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, runner = self.repo(tmp)
            subprocess.run(['git', '-C', str(root), 'mv', 'notes.txt', 'moved.txt'], check=True)
            self.assertEqual(runner.changed(), ['moved.txt', 'notes.txt'])

    def test_copy_entry_reports_new_path_and_modified_source_once(self):
        # Pinned: git only reports a copy (C) when the source is also modified, so the source
        # shows up through its own entry and the copy's original-path field is skipped.
        with tempfile.TemporaryDirectory() as tmp:
            root, runner = self.repo(tmp)
            subprocess.run(['git', '-C', str(root), 'config', 'status.renames', 'copies'], check=True)
            (root / 'copy.txt').write_text(NOTES, encoding='utf-8')
            (root / 'notes.txt').write_text(NOTES + 'extra\n', encoding='utf-8')
            subprocess.run(['git', '-C', str(root), 'add', '-A'], check=True)
            porcelain = runner.git('status', '--porcelain=v1')
            self.assertIn('C  notes.txt -> copy.txt', porcelain)
            self.assertEqual(runner.changed(), ['copy.txt', 'notes.txt'])

    def test_clean_tree_reports_nothing_and_untracked_files_are_listed_individually(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, runner = self.repo(tmp)
            self.assertEqual(runner.changed(), [])
            (root / 'dir/deep').mkdir(parents=True)
            (root / 'dir/deep/a.txt').write_text('a', encoding='utf-8')
            self.assertEqual(runner.changed(), ['dir/deep/a.txt'])


class PathEnforcementCharacterizationTests(unittest.TestCase):
    def assertClean(self, h):
        self.assertEqual(h.git('status', '--porcelain', '-uall'), '')

    def test_rename_of_protected_file_halts_and_restores_both_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'mkdir': ['out/alpha'], 'git': [['mv', 'checks/verify.py', 'out/alpha/x.json']]},
            ])
            state = h.run(limit=3)
            self.assertEqual(state['stop_reason'], 'checks modified')
            self.assertEqual(state['passes'], 1)
            self.assertEqual((h.root / 'checks/verify.py').read_text(encoding='utf-8'), CHECK_SCRIPT)
            self.assertFalse((h.root / 'out/alpha/x.json').exists())
            self.assertClean(h)

    def test_rename_within_writes_is_not_a_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/a.json': {'ok': False, 'error': 'not yet'}}},
                {'git': [['mv', 'out/alpha/a.json', 'out/alpha/b.json']], 'write': OK_ONE},
            ])
            state = h.run(limit=2)
            self.assertEqual(state['steps']['step1']['status'], 'passed')
            self.assertEqual(state['steps']['step1']['findings'], [])
            self.assertTrue((h.root / 'out/alpha/b.json').is_file())
            self.assertFalse((h.root / 'out/alpha/a.json').exists())

    def test_rename_from_outside_writes_into_writes_reverts_original_only(self):
        # Pinned: the original path is restored and reported; the destination inside `writes` stays.
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, files={'notes.txt': NOTES}, actions=[
                {'mkdir': ['out/alpha'], 'git': [['mv', 'notes.txt', 'out/alpha/moved.json']], 'write': OK_ONE},
            ])
            state = h.run(limit=1)
            self.assertEqual(state['steps']['step1']['findings'], [paths_finding('notes.txt')])
            self.assertEqual((h.root / 'notes.txt').read_text(encoding='utf-8'), NOTES)
            self.assertTrue((h.root / 'out/alpha/moved.json').is_file())

    def test_staged_untracked_stray_file_is_unstaged_removed_and_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {**OK_ONE, 'stray.txt': 'x'}, 'git': [['add', 'stray.txt']]},
            ])
            state = h.run(limit=1)
            self.assertEqual(state['steps']['step1']['status'], 'needs_retry')
            self.assertEqual(state['steps']['step1']['findings'][0], paths_finding('stray.txt'))
            self.assertFalse((h.root / 'stray.txt').exists())
            self.assertNotIn('stray.txt', h.git('ls-files'))

    def test_stray_directory_is_removed_without_touching_non_empty_parents(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, files={'keep/tracked.txt': 'kept\n'}, actions=[
                {'write': {**OK_ONE, 'keep/stray/deep/x.txt': 'x', 'solo/deep/a.txt': 'a'}},
            ])
            state = h.run(limit=1)
            self.assertEqual(
                state['steps']['step1']['findings'],
                [paths_finding('keep/stray/deep/x.txt', 'solo/deep/a.txt')],
            )
            self.assertFalse((h.root / 'keep/stray').exists())
            self.assertEqual((h.root / 'keep/tracked.txt').read_text(encoding='utf-8'), 'kept\n')
            self.assertFalse((h.root / 'solo').exists())
            self.assertTrue(h.root.is_dir())

    def test_nested_repository_directory_entry_is_removed_whole(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[{'write': OK_ONE, 'git': [['init', '-q', 'nested']]}])
            state = h.run(limit=1)
            self.assertEqual(state['steps']['step1']['findings'], [paths_finding('nested/')])
            self.assertFalse((h.root / 'nested').exists())

    def test_deleting_tracked_file_outside_writes_restores_and_reports_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, files={'notes.txt': NOTES}, actions=[
                {'write': OK_ONE, 'delete': ['notes.txt']},
            ])
            state = h.run(limit=1)
            self.assertEqual(state['steps']['step1']['findings'], [paths_finding('notes.txt')])
            self.assertEqual((h.root / 'notes.txt').read_text(encoding='utf-8'), NOTES)

    def test_deleting_protected_tracked_file_halts_and_restores_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[{'write': OK_ONE, 'delete': ['checks/verify.py']}])
            state = h.run(limit=3)
            self.assertEqual(state['stop_reason'], 'checks modified')
            self.assertEqual(state['passes'], 1)
            self.assertEqual((h.root / 'checks/verify.py').read_text(encoding='utf-8'), CHECK_SCRIPT)
            self.assertFalse((h.root / 'out/alpha/one.json').exists())
            self.assertClean(h)


if __name__ == '__main__':
    unittest.main()
