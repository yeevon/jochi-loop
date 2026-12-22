"""Concurrent batch tests (Feature 04): overlap, attribution, in-order application, and limits."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jochi import runner as jochi
from tests.harness import RepoHarness, diamond_workflow
from tests.test_isolation import IsolationCase

ROSTER = {'write': {'out/lantern/roster.json': {'ok': True}}}
REVIEW = {'write': {'out/lantern/review.json': {'ok': True}}}


def part(name, **extra):
    return {'write': {f'out/lantern/part_{name}.json': {'ok': True}}, **extra}


def finding(owner, check='c'):
    return {'owner': owner, 'check': check, 'reason': f'{check} failed'}


class ConcurrentCase(IsolationCase):
    def harness(self, name='h', **options):
        root = Path(self.tmp.name).resolve() / name
        root.mkdir()
        return RepoHarness(root, workflow=diamond_workflow(), **options)

    def step(self, state, step_id):
        return state['steps'][step_id]

    def outcomes(self, state, step_id):
        return [(a['pass'], a['outcome']) for a in self.step(state, step_id)['attempt_history']]


class ConcurrentDispatchTests(ConcurrentCase):
    def test_siblings_overlap_in_time_in_distinct_copies_and_finish_the_diamond(self):
        h = self.harness(actions={
            'roster': [ROSTER],
            'step_a': [part('a', sync={'mark': 'a', 'wait_for': 'b'})],
            'step_b': [part('b', sync={'mark': 'b', 'wait_for': 'a'})],
            'reviewer': [{'write': {'out/lantern/review.json': {'ok': True}}}],
        })
        state = h.run(max_workers=2, limit=10)
        self.assertEqual(state['stop_reason'], 'complete')
        self.assertEqual(state['passes'], 4)
        calls = {c['prompt'].splitlines()[0].split('Step ')[1]: c for c in h.calls()}
        workdirs = {sid: c['args'][c['args'].index('-C') + 1] for sid, c in calls.items()}
        self.assertEqual(len(set(workdirs.values())), 4)
        self.assertNotIn(str(h.root), workdirs.values())
        self.assertEqual(
            [s.split(' ', 2)[2] for s in reversed(h.subjects()[:4])],
            ['roster pass 1 pass', 'step_a pass 2 pass', 'step_b pass 3 pass', 'reviewer pass 4 pass'],
        )
        self.assert_no_copies(h)

    def test_batch_is_capped_by_max_workers_only_because_the_limit_is_per_step(self):
        # F-10: with --limit 1 every step still gets its one pass; siblings share a batch.
        h = self.harness(actions={'roster': [ROSTER], 'step_a': [part('a')], 'step_b': [part('b')]})
        state = h.run(max_workers=2, limit=1)
        self.assertEqual((state['passes'], state['stop_reason']), (4, 'limit'))
        self.assertEqual(h.called_steps()[0], 'roster')
        self.assertEqual(sorted(h.called_steps()[1:3]), ['step_a', 'step_b'])
        self.assertEqual(h.called_steps()[3], 'reviewer')
        self.assertEqual(self.outcomes(state, 'step_a'), [(2, 'pass')])
        self.assertEqual(self.outcomes(state, 'step_b'), [(3, 'pass')])
        self.assertEqual(self.step(state, 'reviewer')['status'], 'needs_retry')

    def test_stray_edit_is_attributed_to_its_step_while_the_sibling_passes_cleanly(self):
        h = self.harness(actions={
            'roster': [ROSTER],
            'step_a': [part('a', write={'out/lantern/part_a.json': {'ok': True}, 'stray.txt': 's'})],
            'step_b': [part('b')],
        })
        state = h.run(max_workers=2, limit=10, pause_after=3)
        a, b = self.step(state, 'step_a'), self.step(state, 'step_b')
        self.assertEqual(a['status'], 'needs_retry')
        self.assertEqual((a['findings'][0]['owner'], a['findings'][0]['check']), ('step_a', 'paths'))
        self.assertEqual((b['status'], b['findings']), ('passed', []))
        self.assertFalse((h.root / 'stray.txt').exists())
        self.assertTrue((h.root / 'out/lantern/part_b.json').is_file())
        self.assert_no_copies(h)

    def test_protected_edit_halts_discards_the_sibling_and_leaves_the_main_tree_untouched(self):
        h = self.harness(actions={
            'roster': [ROSTER],
            'step_a': [{'write': {'checks/verify.py': 'pass\n', 'out/lantern/part_a.json': {'ok': True}}}],
            'step_b': [part('b')],
        })
        out = []
        state = h.run(max_workers=2, limit=10, out=out.append)
        self.assertEqual(state['stop_reason'], 'checks modified')
        self.assertEqual(self.outcomes(state, 'step_a'), [(2, 'checks-modified')])
        self.assertEqual(self.outcomes(state, 'step_b'), [(3, 'discarded')])
        self.assertEqual(self.step(state, 'step_b')['status'], 'pending')
        self.assertTrue(any('step step_a' in line and 'checks/verify.py' in line for line in out))
        self.assertFalse((h.root / 'out/lantern/part_a.json').exists())
        self.assertFalse((h.root / 'out/lantern/part_b.json').exists())
        self.assertEqual(h.git('show', 'HEAD:checks/verify.py'), h.git('show', f'{h.base_sha}:checks/verify.py'))
        self.assertEqual(h.git('status', '--porcelain'), '')
        self.assertIn('step_b pass 3 discarded', h.subjects()[0])
        self.assert_no_copies(h)

    def test_a_check_blaming_a_shared_ancestor_supersedes_the_later_sibling(self):
        h = self.harness(
            actions={'roster': [ROSTER], 'step_a': [part('a')], 'step_b': [part('b')]},
            check_queue=[{'exit': 0}, {'exit': 1, 'findings': [finding('roster', 'bad_roster')]}],
        )
        state = h.run(max_workers=2, limit=10, pause_after=3)
        self.assertEqual(self.outcomes(state, 'step_a'), [(2, jochi.failure_id([finding('roster', 'bad_roster')]))])
        self.assertEqual(self.outcomes(state, 'step_b'), [(3, 'superseded')])
        b = self.step(state, 'step_b')
        self.assertEqual((b['status'], b['last_failure'], b['retrigger_failures']), ('pending', None, {}))
        self.assertEqual(self.step(state, 'roster')['status'], 'needs_retry')
        self.assertFalse((h.root / 'out/lantern/part_b.json').exists())
        self.assertIn('step_b pass 3 superseded', h.subjects()[0])

    def test_finishing_order_never_changes_state_or_commits(self):
        results = []
        for name, delays in (('a_first', (0, 0.6)), ('b_first', (0.6, 0))):
            h = self.harness(name, actions={
                'roster': [ROSTER],
                'step_a': [part('a', sleep_before=delays[0])],
                'step_b': [part('b', sleep_before=delays[1])],
                'reviewer': [{'write': {'out/lantern/review.json': {'ok': True}}}],
            })
            state = h.run(max_workers=2, limit=10)
            results.append((state['steps'], [s.split(' ', 2)[2] for s in h.subjects()[:4]]))
        self.assertEqual(results[0], results[1])

    def test_two_valid_blockers_stop_blocked_on_the_first_member_and_discard_the_other(self):
        blocker = lambda who: {'write': {'blocked.json': {'owner': who, 'reason': 'r', 'evidence': ['e']}}}
        h = self.harness(actions={'roster': [ROSTER], 'step_a': [blocker('step_a')], 'step_b': [blocker('step_b')]})
        state = h.run(max_workers=2, limit=10)
        self.assertEqual(state['stop_reason'], 'blocked')
        self.assertEqual(self.outcomes(state, 'step_a'), [(2, 'blocked')])
        self.assertEqual(self.outcomes(state, 'step_b'), [(3, 'discarded')])
        self.assertEqual(json.loads((h.root / 'blocked.json').read_text(encoding='utf-8'))['owner'], 'step_a')
        self.assert_no_copies(h)

    def test_repeated_stop_keeps_applying_siblings_and_the_first_stop_reason_wins(self):
        fa, fb = finding('step_a', 'fa'), finding('step_b', 'fb')
        h = self.harness(
            actions={'roster': [ROSTER], 'step_a': [part('a')] * 2, 'step_b': [part('b')] * 2},
            check_queue=[
                {'exit': 0},
                {'exit': 1, 'findings': [fa]}, {'exit': 1, 'findings': [fb]},
                {'exit': 1, 'findings': [fa]}, {'exit': 1, 'findings': [fb]},
            ],
        )
        state = h.run(max_workers=2, limit=10)
        self.assertEqual(state['stop_reason'], 'repeated ' + jochi.failure_id([fa]))
        self.assertEqual([o for _, o in self.outcomes(state, 'step_b')], [jochi.failure_id([fb])] * 2)
        self.assertEqual(state['passes'], 5)

    def repeated_then_halting_sibling(self, halting_action):
        """Batch 1: both fail. Batch 2: step_a repeats its failure while step_b does `halting_action`."""
        fa, fb = finding('step_a', 'fa'), finding('step_b', 'fb')
        h = self.harness(
            actions={
                'roster': [ROSTER], 'step_a': [part('a')] * 2,
                'step_b': [{'write': {'out/lantern/part_b.json': {'ok': True, 'v': 1}}}, halting_action],
            },
            check_queue=[
                {'exit': 0},
                {'exit': 1, 'findings': [fa]}, {'exit': 1, 'findings': [fb]},
                {'exit': 1, 'findings': [fa]},
            ],
        )
        return h, h.run(max_workers=2, limit=10)

    def test_a_blocker_behind_an_earlier_repeated_stop_still_stops_blocked(self):
        # BUG-010
        blocker = {'write': {'blocked.json': {'owner': 'step_b', 'reason': 'r', 'evidence': ['e']}}}
        h, state = self.repeated_then_halting_sibling(blocker)
        self.assertEqual(state['stop_reason'], 'blocked')
        self.assertEqual(self.outcomes(state, 'step_a')[-1], (4, jochi.failure_id([finding('step_a', 'fa')])))
        self.assertEqual(self.outcomes(state, 'step_b')[-1], (5, 'blocked'))
        self.assertIn('step_b pass 5 blocked', h.subjects()[0])
        self.assertEqual(json.loads(h.git('show', 'HEAD:blocked.json'))['owner'], 'step_b')
        with patch.dict(os.environ, h.env()):
            with self.assertRaisesRegex(jochi.Stop, 'stopped on blocked.json'):
                h.runner(resume=True, max_workers=2).start()
        self.assert_no_copies(h)

    def test_a_protected_edit_behind_an_earlier_repeated_stop_still_halts(self):
        # BUG-010
        edit = {'write': {'checks/verify.py': 'pass\n', 'out/lantern/part_b.json': {'ok': True, 'v': 2}}}
        h, state = self.repeated_then_halting_sibling(edit)
        self.assertEqual(state['stop_reason'], 'checks modified')
        self.assertEqual(self.outcomes(state, 'step_b')[-1], (5, 'checks-modified'))
        self.assertEqual(
            json.loads((h.root / 'out/lantern/part_b.json').read_text(encoding='utf-8')), {'ok': True, 'v': 1}
        )
        self.assertEqual(h.git('show', 'HEAD:checks/verify.py'), h.git('show', f'{h.base_sha}:checks/verify.py'))
        self.assertEqual(h.git('status', '--porcelain'), '')

    def test_the_first_halt_still_wins_over_a_later_halt(self):
        edit = {'write': {'checks/verify.py': 'pass\n'}}
        blocker = {'write': {'blocked.json': {'owner': 'step_b', 'reason': 'r', 'evidence': ['e']}}}
        h = self.harness(actions={'roster': [ROSTER], 'step_a': [edit], 'step_b': [blocker]})
        state = h.run(max_workers=2, limit=10)
        self.assertEqual(state['stop_reason'], 'checks modified')
        self.assertEqual(self.outcomes(state, 'step_b'), [(3, 'discarded')])

    def test_main_tree_edits_during_a_batch_halt_discard_every_member_and_resume_cleanly(self):
        # BUG-013
        for rel, protected in (('checks/verify.py', True), ('rogue.txt', False)):
            with self.subTest(path=rel):
                root = Path(self.tmp.name).resolve() / ('p' if protected else 'u') / 'target-repo'
                h = self.harness('p' if protected else 'u', actions={
                    'roster': [ROSTER],
                    'step_a': [{'write': {'out/lantern/part_a.json': {'ok': True}, '/' + str(root / rel): 'rogue\n'}}] + [part('a')],
                    'step_b': [part('b')] * 2,
                    'reviewer': [REVIEW],
                })
                out = []
                state = h.run(max_workers=2, limit=10, out=out.append)
                self.assertEqual(state['stop_reason'], 'main tree modified')
                self.assertEqual(self.outcomes(state, 'step_a'), [(2, 'discarded')])
                self.assertEqual(self.outcomes(state, 'step_b'), [(3, 'discarded')])
                notice = next(l for l in out if 'main tree during the batch' in l)
                self.assertIn(rel, notice)
                self.assertEqual('protected' in notice, protected)
                self.assertFalse((h.root / 'out/lantern/part_a.json').exists())
                self.assertEqual(h.git('show', f'HEAD:checks/verify.py'), h.git('show', f'{h.base_sha}:checks/verify.py'))
                self.assertFalse((h.root / 'rogue.txt').exists())
                self.assertEqual(h.git('status', '--porcelain'), '')
                self.assertEqual(sum(1 for s in h.subjects() if 'discarded' in s), 2)
                self.assert_no_copies(h)

                resumed = h.run(resume=True, max_workers=2, limit=20)
                self.assertEqual(resumed['stop_reason'], 'complete')
                self.assertEqual(self.step(resumed, 'step_a')['status'], 'passed')

    def test_commits_and_branch_switches_made_in_the_main_repository_during_a_batch_are_undone(self):
        # BUG-016
        agent = ['-c', 'user.name=a', '-c', 'user.email=a@example.invalid']
        for name in ('commit', 'switch'):
            with self.subTest(kind=name):
                h = self.harness(name, actions={})
                main = str(h.root)
                if name == 'commit':
                    rogue = {
                        'write': {'out/lantern/part_a.json': {'ok': True}, main + '/checks/verify.py': 'rogue\n'},
                        'git': [['-C', main, 'add', '-A'], ['-C', main, *agent, 'commit', '-q', '-m', 'agent commit']],
                    }
                else:
                    rogue = {**part('a'), 'git': [['-C', main, 'switch', '-q', '-c', 'elsewhere']]}
                h.script({'roster': [ROSTER], 'step_a': [rogue, part('a')], 'step_b': [part('b')] * 2, 'reviewer': [REVIEW]})
                out = []
                state = h.run(max_workers=2, limit=10, out=out.append)
                self.assertEqual(state['stop_reason'], 'main tree modified')
                self.assertEqual(self.outcomes(state, 'step_a'), [(2, 'discarded')])
                self.assertEqual(self.outcomes(state, 'step_b'), [(3, 'discarded')])
                self.assertEqual(h.git('rev-parse', '--abbrev-ref', 'HEAD').strip(), 'jochi/run-001')
                self.assertIn('step_b pass 3 discarded', h.subjects()[0])
                self.assertNotIn('agent commit', h.subjects())
                self.assertEqual(h.git('show', 'HEAD:checks/verify.py'), h.git('show', f'{h.base_sha}:checks/verify.py'))
                self.assertEqual(h.git('status', '--porcelain'), '')
                self.assertTrue(any('HEAD moved during the batch' in l for l in out))
                if name == 'commit':
                    self.assertTrue(any('commits: agent commit' in l for l in out))
                self.assert_no_copies(h)

    def test_repeated_stop_still_applies_a_clean_sibling(self):
        fa = finding('step_a', 'fa')
        h = self.harness(
            actions={'roster': [ROSTER], 'step_a': [part('a')] * 2, 'step_b': [part('b')]},
            check_queue=[
                {'exit': 0},
                {'exit': 1, 'findings': [fa]}, {'exit': 0},
                {'exit': 1, 'findings': [fa]},
            ],
        )
        state = h.run(max_workers=2, limit=10)
        self.assertEqual(state['stop_reason'], 'repeated ' + jochi.failure_id([fa]))
        self.assertEqual(self.step(state, 'step_b')['status'], 'passed')
        self.assertEqual(self.outcomes(state, 'step_b'), [(3, 'pass')])

    def test_a_worker_error_removes_every_copy_and_saves_nothing_from_the_batch(self):
        h = self.harness(actions={'roster': [ROSTER], 'step_a': [part('a')], 'step_b': [part('b')]})
        real_invoke = jochi.Runner.invoke

        def invoke(runner, step_id, text, workdir=None):
            if step_id == 'step_b':
                raise jochi.Stop('worker failed')
            return real_invoke(runner, step_id, text, workdir=workdir)

        with patch.object(jochi.Runner, 'invoke', invoke):
            with self.assertRaisesRegex(jochi.Stop, 'worker failed'):
                h.run(max_workers=2, limit=10)
        self.assertEqual(h.state()['passes'], 1)
        self.assertFalse((h.root / 'out/lantern/part_a.json').exists())
        self.assert_no_copies(h)


if __name__ == '__main__':
    unittest.main()
