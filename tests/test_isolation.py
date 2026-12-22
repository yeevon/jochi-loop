"""Isolated working-copy execution tests (Feature 04): attribution, copy-back, and cleanup."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jochi import runner as jochi
from jochi import workspace
from tests.harness import RepoHarness, diamond_workflow, two_step_workflow

GOOD = [
    {'write': {'out/alpha/one.json': {'ok': True}}},
    {'write': {'out/alpha/two.json': {'ok': True}}},
]


def linear_workflow():
    workflow = two_step_workflow()
    workflow['steps'][1]['after'] = ['step1']
    return workflow


class IsolationCase(unittest.TestCase):
    """Base: copies land in a private temp dir so leaks are detected exactly."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.copy_dir = Path(self.tmp.name).resolve() / 'copies'
        self.copy_dir.mkdir()
        patcher = patch.object(tempfile, 'tempdir', str(self.copy_dir))
        patcher.start()
        self.addCleanup(patcher.stop)

    def harness(self, name='h', **options):
        root = Path(self.tmp.name).resolve() / name
        root.mkdir()
        options.setdefault('workflow', linear_workflow())
        return RepoHarness(root, **options)

    def copy_dirs(self):
        # Only `jochi-*` working copies count: a killed runner also leaves its own prompt temp dirs.
        return sorted(p.name for p in self.copy_dir.iterdir() if p.name.startswith('jochi-'))

    def assert_no_copies(self, h):
        self.assertEqual(self.copy_dirs(), [])
        listed = h.git('worktree', 'list', '--porcelain')
        self.assertEqual([l for l in listed.splitlines() if l.startswith('worktree ')], [f'worktree {h.root}'])

    def assert_main_tree_matches_base_except_jochi(self, h, state):
        changed = h.git('diff', '--name-only', h.run_bases[state['run_id']], state['branch']).splitlines()
        return [p for p in changed if not p.startswith('.jochi/')]


class IsolatedRunTests(IsolationCase):
    def test_isolated_run_matches_single_tree_run_and_agent_sees_a_copy(self):
        results = []
        for workers, name in ((1, 'single'), (2, 'isolated')):
            h = self.harness(name, actions=GOOD)
            state = h.run(max_workers=workers)
            results.append((h, state))
        (single, s1), (isolated, s2) = results
        self.assertEqual(s1['steps'], s2['steps'])
        self.assertEqual((s1['passes'], s1['stop_reason']), (s2['passes'], s2['stop_reason']))
        self.assertEqual(
            [s.split(' ', 2)[2] for s in single.assert_runner_commits(s1)],
            [s.split(' ', 2)[2] for s in isolated.assert_runner_commits(s2)],
        )
        self.assertEqual(
            (single.root / 'out/alpha/two.json').read_text(encoding='utf-8'),
            (isolated.root / 'out/alpha/two.json').read_text(encoding='utf-8'),
        )
        for call in isolated.calls():
            workdir = Path(call['args'][call['args'].index('-C') + 1])
            self.assertNotEqual(workdir, isolated.root)
            self.assertEqual(workdir.parent, self.copy_dir)
            self.assertTrue(workdir.name.startswith('jochi-run-001-step'))
        for call in single.calls():
            self.assertEqual(Path(call['args'][call['args'].index('-C') + 1]), single.root)
        self.assert_no_copies(isolated)

    def test_stray_write_is_a_paths_finding_for_that_step_and_never_reaches_the_main_tree(self):
        h = self.harness(actions=[
            {'write': {'out/alpha/one.json': {'ok': True}, 'stray.txt': 'x', 'docs/new.md': 'y'}},
        ])
        out = []
        state = h.run(max_workers=2, limit=1, out=out.append)
        finding = state['steps']['step1']['findings'][0]
        self.assertEqual((finding['owner'], finding['check']), ('step1', 'paths'))
        self.assertIn('docs/new.md, stray.txt', finding['reason'])
        self.assertFalse((h.root / 'stray.txt').exists())
        self.assertFalse((h.root / 'docs').exists())
        self.assertTrue((h.root / 'out/alpha/one.json').is_file())
        self.assertTrue(any('Discarded paths outside step step1' in line for line in out))
        self.assertEqual(h.git('status', '--porcelain'), '')
        self.assert_no_copies(h)

    def test_protected_edit_halts_names_the_step_and_leaves_the_main_tree_untouched(self):
        h = self.harness(actions=[
            {'write': {'checks/verify.py': 'import sys; sys.exit(0)\n', 'out/alpha/one.json': {'ok': True}}},
        ])
        out = []
        state = h.run(max_workers=2, out=out.append)
        self.assertEqual(state['stop_reason'], 'checks modified')
        self.assertEqual(state['steps']['step1']['attempt_history'][0]['outcome'], 'checks-modified')
        self.assertTrue(any('step step1' in line and 'checks/verify.py' in line for line in out))
        self.assertEqual(self.assert_main_tree_matches_base_except_jochi(h, state), [])
        self.assertFalse((h.root / 'out').exists())
        self.assertEqual(h.git('status', '--porcelain'), '')
        self.assert_no_copies(h)

    def test_commits_made_inside_the_copy_are_still_judged_and_discarded(self):
        h = self.harness(actions=[
            {
                'write': {'out/alpha/one.json': {'ok': True}, 'sneaky.txt': 's', 'checks/verify.py': 'pass\n'},
                'git': [['add', '-A'], ['-c', 'user.name=a', '-c', 'user.email=a@example.invalid', 'commit', '-q', '-m', 'agent']],
            },
        ])
        out = []
        state = h.run(max_workers=2, out=out.append)
        self.assertEqual(state['stop_reason'], 'checks modified')
        self.assertTrue(any('Discarded commits made inside the working copy of step step1' in l for l in out))
        self.assertEqual(self.assert_main_tree_matches_base_except_jochi(h, state), [])
        self.assertNotIn('agent', h.subjects())
        self.assert_no_copies(h)

    def test_committed_stray_file_is_reported_not_hidden(self):
        h = self.harness(actions=[
            {
                'write': {'out/alpha/one.json': {'ok': True}, 'sneaky.txt': 's'},
                'git': [['add', '-A'], ['-c', 'user.name=a', '-c', 'user.email=a@example.invalid', 'commit', '-q', '-m', 'agent']],
            },
        ])
        state = h.run(max_workers=2, limit=1)
        self.assertEqual(state['steps']['step1']['findings'][0]['check'], 'paths')
        self.assertFalse((h.root / 'sneaky.txt').exists())
        self.assertTrue((h.root / 'out/alpha/one.json').is_file())
        self.assert_no_copies(h)


class CopyCleanupTests(IsolationCase):
    def test_copy_is_removed_after_agent_timeout(self):
        h = self.harness(actions=[
            {'write': {'out/alpha/one.json': {'ok': True}}, 'sleep': 3},
        ])
        out = []
        state = h.run(max_workers=2, limit=1, timeout=1, out=out.append)
        self.assertTrue(any('timed out' in line for line in out))
        self.assertEqual(state['steps']['step1']['status'], 'passed')
        self.assert_no_copies(h)

    def test_copy_is_removed_when_the_runner_raises_or_is_interrupted(self):
        for exc in (RuntimeError('boom'), KeyboardInterrupt()):
            with self.subTest(exc=type(exc).__name__):
                h = self.harness(type(exc).__name__, actions=GOOD)
                with patch.dict(os.environ, h.env()), patch.object(jochi.Runner, 'invoke', side_effect=exc):
                    with self.assertRaises(type(exc)):
                        h.runner(max_workers=2).run()
                self.assert_no_copies(h)

    def test_start_prunes_orphans_at_any_max_workers_without_changing_the_run(self):
        # BUG-012: an orphan from a killed concurrent run is pruned by `--resume --max-workers 1`.
        results = []
        for name, with_orphan in (('control', False), ('orphaned', True)):
            h = self.harness(name, actions=GOOD)
            self.assertEqual(h.run(limit=10, pause_after=1)['stop_reason'], 'limit')
            orphan = workspace.create_copy(h.root, h.base_sha, 'run-001', 'crashed') if with_orphan else None
            state = h.run(resume=True, max_workers=1, limit=5)
            if orphan:
                self.assertFalse(orphan.exists())
                self.assert_no_copies(h)
            results.append((state['steps'], [s.split(' ', 2)[2] for s in h.subjects()[:2]]))
        self.assertEqual(results[0], results[1])

    def test_start_prunes_orphans_when_isolating(self):
        h = self.harness(actions=GOOD)
        orphan = workspace.create_copy(h.root, h.base_sha, 'run-000', 'crashed')
        h.run(max_workers=2)
        self.assertFalse(orphan.exists())


class IsolatedResumeAndExecutableTests(IsolationCase):
    def test_resume_may_switch_to_isolation(self):
        h = self.harness(actions=GOOD)
        state = h.run(limit=10, pause_after=1)
        self.assertEqual(state['stop_reason'], 'limit')
        h.script([{}] + GOOD[1:])
        state = h.run(resume=True, limit=5, max_workers=2)
        self.assertEqual(state['stop_reason'], 'complete')
        isolated_call = h.calls()[1]
        self.assertEqual(Path(isolated_call['args'][isolated_call['args'].index('-C') + 1]).parent, self.copy_dir)
        self.assert_no_copies(h)

    def agents_with_workdir_executable(self, h, *, tracked):
        (h.root / 'bin').mkdir()
        agent = h.root / 'bin/agent'
        agent.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
        agent.chmod(0o755)
        (h.root / 'agents.json').write_text(json.dumps({
            'agents': {'local': {'command': ['{workdir}/bin/agent']}},
            'default_agent': 'local',
        }), encoding='utf-8')
        (h.root / '.gitignore').write_text('' if tracked else 'bin/agent\n', encoding='utf-8')
        h.git('add', '-A')
        h.git('commit', '-q', '-m', 'add local agent')

    def test_untracked_agent_executable_under_workdir_is_refused_only_when_isolating(self):
        h = self.harness()
        self.agents_with_workdir_executable(h, tracked=False)
        with self.assertRaisesRegex(jochi.Stop, r"Agent 'local' executable bin/agent is not tracked at HEAD"):
            h.runner(max_workers=2).start()
        self.assertEqual(h.git('branch', '--list', 'jochi/*').strip(), '')
        h.runner(max_workers=1).start()

    def test_agent_executable_outside_the_repository_needs_no_tracking(self):
        h = self.harness()
        outside = h.root.parent / 'outside-agent'
        outside.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
        outside.chmod(0o755)
        (h.root / 'agents.json').write_text(json.dumps({
            'agents': {'far': {'command': ['../outside-agent']}},
            'default_agent': 'far',
        }), encoding='utf-8')
        h.git('add', '-A')
        h.git('commit', '-q', '-m', 'add far agent')
        h.runner(max_workers=2).start()

    def test_dry_run_applies_the_tracked_executable_check_fresh_and_on_resume(self):
        # BUG-011: `--dry-run` must refuse what the real run would refuse.
        h = self.harness()
        self.agents_with_workdir_executable(h, tracked=False)
        for options in ({'max_workers': 2},):
            with self.assertRaisesRegex(jochi.Stop, 'executable bin/agent is not tracked at HEAD'):
                h.runner(**options).dry_run()
        self.assertIn('Max workers: 1', h.runner(max_workers=1).dry_run())
        self.assertEqual(h.git('branch', '--list', 'jochi/*').strip(), '')
        self.assertFalse((h.root / '.jochi').exists())
        self.assertEqual(h.git('status', '--porcelain'), '')

        self.assertEqual(h.run(max_workers=1, limit=1)['stop_reason'], 'limit')
        with self.assertRaisesRegex(jochi.Stop, 'executable bin/agent is not tracked at HEAD'):
            h.runner(resume=True, max_workers=2).dry_run()
        self.assertIn('Max workers: 1', h.runner(resume=True, max_workers=1).dry_run())

    def test_ignored_literal_output_is_refused_before_pass_zero_and_by_dry_run_only_when_isolating(self):
        # BUG-014
        h = self.harness(files={'.gitignore': 'out/lantern/roster.json\n'}, name='ignored', workflow=diamond_workflow())
        with patch.dict(os.environ, h.env()):
            for call in (lambda r: r.dry_run(), lambda r: r.run()):
                with self.assertRaisesRegex(jochi.Stop, r"Step 'roster' writes 'out/lantern/roster.json'.*ignored files"):
                    call(h.runner(max_workers=2))
            self.assertEqual(h.git('branch', '--list', 'jochi/*').strip(), '')
            self.assertFalse((h.root / '.jochi').exists())
            self.assertIn('Max workers: 1', h.runner(max_workers=1).dry_run())

    def test_ignored_output_under_a_wildcard_is_reported_and_left_to_the_check(self):
        # BUG-014: a notice, not a halt; the step's check reports the missing output as usual.
        workflow = diamond_workflow()
        workflow['steps'][0]['writes'] = ['out/{topic}/*.json']
        h = self.harness(
            files={'.gitignore': 'out/lantern/roster.json\n'}, workflow=workflow,
            actions={'roster': [{'write': {'out/lantern/roster.json': {'ok': True}}}]},
        )
        out = []
        state = h.run(max_workers=2, limit=1, out=out.append)
        self.assertEqual(state['stop_reason'], 'limit')
        roster = state['steps']['roster']
        self.assertEqual((roster['status'], roster['findings'][0]['check']), ('needs_retry', 'exists'))
        self.assertTrue(any('Not copied back from step roster (gitignored): out/lantern/roster.json' in l for l in out))
        self.assertFalse((h.root / 'out/lantern/roster.json').exists())
        self.assertEqual(h.git('status', '--porcelain'), '')
        self.assert_no_copies(h)

    def test_ignored_build_artifacts_do_not_stop_a_step_that_passes(self):
        # BUG-014 regression: a cache left under a broad `writes` glob must not discard the real output.
        workflow = diamond_workflow()
        workflow['steps'][0]['writes'] = ['out/{topic}/**']
        h = self.harness(
            files={'.gitignore': '__pycache__/\n'}, workflow=workflow,
            actions={'roster': [{'write': {
                'out/lantern/roster.json': {'ok': True}, 'out/lantern/__pycache__/x.pyc': 'cache',
            }}]},
        )
        out = []
        state = h.run(max_workers=2, limit=1, out=out.append)
        self.assertEqual(state['stop_reason'], 'limit')
        self.assertEqual(state['steps']['roster']['status'], 'passed')
        self.assertTrue((h.root / 'out/lantern/roster.json').is_file())
        self.assertFalse((h.root / 'out/lantern/__pycache__').exists())
        self.assertTrue(any('(gitignored): out/lantern/__pycache__/' in l for l in out))
        self.assert_no_copies(h)

    def test_ignored_files_outside_writes_stay_invisible(self):
        h = self.harness(
            files={'.gitignore': '*.cache\n'}, workflow=diamond_workflow(),
            actions={'roster': [{'write': {'out/lantern/roster.json': {'ok': True}, 'x.cache': 'c'}}]},
        )
        state = h.run(max_workers=2, limit=1)
        self.assertEqual(state['steps']['roster']['status'], 'passed')
        self.assertFalse((h.root / 'x.cache').exists())

    def test_tracked_agent_executable_under_workdir_is_accepted(self):
        h = self.harness()
        self.agents_with_workdir_executable(h, tracked=True)
        h.runner(max_workers=2).start()
        self.assertEqual(h.git('rev-parse', '--abbrev-ref', 'HEAD').strip(), 'jochi/run-001')


if __name__ == '__main__':
    unittest.main()
