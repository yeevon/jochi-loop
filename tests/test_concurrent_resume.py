"""Resume, timeout, and crash tests for concurrent batches (Feature 04)."""
import json
import os
from pathlib import Path
import signal
import subprocess
import time
import unittest
from unittest.mock import patch

from jochi import runner as jochi
from jochi import state as state_store
from tests.harness import TOOLS_JOCHI_LOOP, diamond_workflow
from tests.test_concurrent import REVIEW, ROSTER, ConcurrentCase, finding, part


class PartialBatchResumeTests(ConcurrentCase):
    def test_failed_member_alone_reruns_after_a_limit_stop_and_numbering_continues(self):
        h = self.harness(
            actions={
                'roster': [ROSTER], 'step_a': [part('a')], 'step_b': [part('b'), part('b')],
                'reviewer': [REVIEW],
            },
            check_queue=[{'exit': 0}, {'exit': 0}, {'exit': 1, 'findings': [finding('step_b', 'tag')]}],
        )
        state = h.run(max_workers=2, limit=10, pause_after=3)
        self.assertEqual(state['stop_reason'], 'limit')
        self.assertEqual(self.step(state, 'step_a')['status'], 'passed')
        self.assertEqual(self.step(state, 'step_b')['status'], 'needs_retry')

        state = h.run(resume=True, max_workers=2, limit=10)
        self.assertEqual(state['stop_reason'], 'complete')
        called = h.called_steps()  # a batch's sessions start in arbitrary order; results are applied in order
        self.assertEqual((called[0], sorted(called[1:3]), called[3:]), ('roster', ['step_a', 'step_b'], ['step_b', 'reviewer']))
        self.assertEqual([p for p, _ in self.outcomes(state, 'step_b')], [3, 4])
        self.assertEqual(self.outcomes(state, 'step_a'), [(2, 'pass')])
        self.assertEqual(state['passes'], 5)
        self.assert_no_copies(h)

    def test_failed_member_alone_reruns_after_a_repeated_stop(self):
        fa = finding('step_a', 'fa')
        h = self.harness(
            actions={
                'roster': [ROSTER], 'step_a': [part('a')] * 3, 'step_b': [part('b')],
                'reviewer': [REVIEW],
            },
            check_queue=[
                {'exit': 0}, {'exit': 1, 'findings': [fa]}, {'exit': 0}, {'exit': 1, 'findings': [fa]},
            ],
        )
        state = h.run(max_workers=2, limit=10)
        self.assertTrue(state['stop_reason'].startswith('repeated '))
        state = h.run(resume=True, max_workers=2, limit=10)
        self.assertEqual(state['stop_reason'], 'complete')
        self.assertEqual(h.called_steps().count('step_b'), 1)
        self.assertEqual(h.called_steps().count('step_a'), 3)

    def test_resumed_state_with_superseded_and_discarded_entries_validates_and_completes(self):
        for kind in ('superseded', 'discarded'):
            with self.subTest(kind=kind):
                if kind == 'superseded':
                    actions = {
                        'roster': [ROSTER] * 2, 'step_a': [part('a')] * 2, 'step_b': [part('b')] * 2,
                        'reviewer': [REVIEW],
                    }
                    queue = [{'exit': 0}, {'exit': 1, 'findings': [finding('roster', 'bad')]}]
                else:
                    protected = {'write': {'checks/verify.py': 'pass\n', 'out/lantern/part_a.json': {'ok': True}}}
                    actions = {
                        'roster': [ROSTER], 'step_a': [protected, part('a')], 'step_b': [part('b')] * 2,
                        'reviewer': [REVIEW],
                    }
                    queue = None
                h = self.harness(kind, actions=actions, check_queue=queue)
                state = h.run(max_workers=2, limit=10, pause_after=None if kind == 'discarded' else 3)
                self.assertIn(kind, [o for _, o in self.outcomes(state, 'step_b')])
                resolved = h.runner(resume=True, max_workers=2)
                with patch.dict(os.environ, h.env()):
                    resolved.start()
                state_store.validate_steps_state(state, resolved.workflow)
                resumed = h.run(resume=True, max_workers=2, limit=20)
                self.assertEqual(resumed['stop_reason'], 'complete')
                self.assertEqual(self.outcomes(resumed, 'step_b')[0][1], kind)
                self.assertEqual(self.step(resumed, 'step_b')['status'], 'passed')
                self.assert_no_copies(h)


class TimeoutInBatchTests(ConcurrentCase):
    def test_a_timed_out_member_is_recorded_alone_and_its_sibling_applies_normally(self):
        h = self.harness(actions={
            'roster': [ROSTER], 'step_a': [{'sleep': 5}], 'step_b': [part('b')],
        })
        out = []
        state = h.run(max_workers=2, limit=3, timeout=2, out=out.append)
        timeouts = [line for line in out if 'timed out' in line]
        self.assertEqual(timeouts, ['Pass 2 (step_a) timed out after 2s'])
        a, b = self.step(state, 'step_a'), self.step(state, 'step_b')
        self.assertEqual(a['status'], 'needs_retry')
        self.assertEqual(a['findings'][0]['check'], 'exists')
        self.assertEqual((b['status'], self.outcomes(state, 'step_b')), ('passed', [(3, 'pass')]))
        self.assert_no_copies(h)


class ConcurrencyChangeOnResumeTests(ConcurrentCase):
    def test_resume_may_change_max_workers_in_both_directions(self):
        h = self.harness(actions={
            'roster': [ROSTER], 'step_a': [part('a')], 'step_b': [part('b')], 'reviewer': [REVIEW],
        })
        state = h.run(max_workers=2, limit=10, pause_after=3)
        self.assertEqual(state['stop_reason'], 'limit')
        state = h.run(resume=True, max_workers=1, limit=10)
        self.assertEqual(state['stop_reason'], 'complete')
        reviewer_call = h.calls()[-1]
        self.assertEqual(Path(reviewer_call['args'][reviewer_call['args'].index('-C') + 1]), h.root)

    def test_resume_reruns_the_overlap_check_for_the_new_value(self):
        workflow = diamond_workflow()
        for step in workflow['steps']:
            if step['id'] in ('step_a', 'step_b'):
                step['writes'] = ['out/{topic}/*.json']
        h = self.harness(actions={'roster': [ROSTER]})
        h.root.joinpath('workflow.json').write_text(json.dumps(workflow), encoding='utf-8')
        h.git('commit', '-qam', 'overlapping writes')
        state = h.run(max_workers=1, limit=1)
        self.assertEqual(state['stop_reason'], 'limit')
        with patch.dict(os.environ, h.env()):
            with self.assertRaisesRegex(jochi.Stop, r"'step_a' and 'step_b'.*may overlap"):
                h.runner(resume=True, max_workers=2).start()
            self.assertEqual(h.git('rev-parse', '--abbrev-ref', 'HEAD').strip(), 'jochi/run-001')
            h.runner(resume=True, max_workers=1).start()


class KilledRunnerTests(ConcurrentCase):
    def spawn(self, h, *args):
        env = dict(os.environ, **h.env(), TMPDIR=str(self.copy_dir))
        return subprocess.Popen(
            ['bash', str(TOOLS_JOCHI_LOOP), '--param', 'topic=lantern', '--max-workers', '2', '--limit', '10', *args],
            cwd=h.root, env=env, start_new_session=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

    def kill_when(self, proc, condition, what):
        deadline = time.time() + 30
        try:
            while not condition():
                if proc.poll() is not None or time.time() > deadline:
                    self.fail(f'runner ended or timed out before: {what}')
                time.sleep(0.05)
        finally:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()

    def test_kill_with_sessions_in_flight_leaves_orphans_that_resume_prunes(self):
        sync_dir = Path(self.tmp.name).resolve() / 'h' / 'sync'
        hang = lambda me, other, name: part(name, sync={'mark': me, 'wait_for': other}, sleep_before=60)
        h = self.harness(actions={
            'roster': [ROSTER],
            'step_a': [hang('a1', 'b1', 'a'), part('a')],
            'step_b': [hang('b1', 'a1', 'b'), part('b')],
            'reviewer': [REVIEW],
        })
        proc = self.spawn(h)
        self.kill_when(
            proc, lambda: (sync_dir / 'a1.started').exists() and (sync_dir / 'b1.started').exists(),
            'both sessions in flight',
        )
        state = h.state()
        self.assertEqual((state['passes'], state['finished']), (1, False))
        self.assertEqual(h.git('status', '--porcelain'), '')
        self.assertEqual(len(self.copy_dirs()), 2)
        self.assertEqual(len(self.registered_copies(h)), 2)

        resumed = h.run(resume=True, max_workers=2, limit=10)
        self.assertEqual(resumed['stop_reason'], 'complete')
        self.assertEqual(resumed['passes'], 4)
        self.assertEqual([p for p, _ in self.outcomes(resumed, 'step_a')], [2])
        self.assert_no_copies(h)

    def registered_copies(self, h):
        listed = h.git('worktree', 'list', '--porcelain')
        return [l for l in listed.splitlines() if l.startswith('worktree ') and 'jochi-' in l]

    def test_kill_between_member_commits_loses_only_the_uncommitted_results(self):
        h = self.harness(
            actions={
                'roster': [ROSTER], 'step_a': [part('a')], 'step_b': [part('b'), part('b')],
                'reviewer': [REVIEW],
            },
            # step_a's check passes at once; step_b's check hangs, so the kill lands after
            # step_a's commit and before step_b's.
            check_queue=[{'exit': 0}, {'exit': 0}, {'exit': 0, 'sleep': 60}],
        )
        proc = self.spawn(h)
        self.kill_when(
            proc,
            lambda: any('step_a pass 2 pass' in s for s in h.subjects())
            and (h.root / 'out/lantern/part_b.json').exists(),
            "step_a committed and step_b's result copied back",
        )
        state = h.state()
        self.assertEqual(state['passes'], 2)
        self.assertEqual(state['passes'], sum(1 for s in h.subjects() if s.startswith('jochi run-001 ')))
        self.assertEqual(self.step(state, 'step_a')['status'], 'passed')
        self.assertNotEqual(self.step(state, 'step_b')['status'], 'passed')
        self.assertEqual(self.step(state, 'step_b')['attempt_history'], [])
        # The copied-back, uncommitted result sits in the main tree; as after any killed
        # single-tree run, the owner discards it before resuming.
        self.assertIn('out/lantern/part_b.json', h.git('status', '--porcelain'))
        h.git('clean', '-fdq')
        self.assertEqual(h.git('status', '--porcelain'), '')

        h.set_checks([])
        resumed = h.run(resume=True, max_workers=2, limit=10)
        self.assertEqual(resumed['stop_reason'], 'complete')
        self.assertEqual(self.outcomes(resumed, 'step_a'), [(2, 'pass')])
        self.assertEqual(self.outcomes(resumed, 'step_b'), [(3, 'pass')])
        self.assertEqual(resumed['passes'], 4)
        self.assert_no_copies(h)


if __name__ == '__main__':
    unittest.main()
