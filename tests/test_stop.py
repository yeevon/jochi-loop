"""STORY-060 (F-16, F-17): stopping a run with Ctrl-C, a terminal hangup, or `--stop`, and process-group kills."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from jochi import processes
from jochi import runner as jochi
from jochi import workspace
from tests.harness import TOOLS_JOCHI_LOOP, RepoHarness, diamond_workflow, two_step_workflow

STOP = f'{shlex.quote(str(jochi.CLI))} --stop'
# Long enough that a test only finishes in time if the runner really killed the session.
HANG = 30


def background_writer(path, delay):
    """A shell job that outlives its parent unless its process group is killed."""
    return f'(sleep {delay}; echo late > {shlex.quote(str(path))}) > /dev/null 2>&1 &'


class StopCase(unittest.TestCase):
    def assert_stopped_quickly(self, started):
        self.assertLess(time.monotonic() - started, HANG / 3, 'the session was not killed')

    def assert_clean(self, h):
        self.assertEqual(h.git('status', '--porcelain'), '')
        self.assertFalse(workspace.stop_request_path(h.root).exists())

    def run_direct(self, h, **options):
        """Run without the harness commit audit, for runs whose branch a stop removes."""
        with patch.dict(os.environ, h.env()):
            return h.runner(**options).run()


class StopRequestTests(StopCase):
    def test_stop_command_cancels_the_running_pass_and_resume_reruns_the_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = []
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': True}}},
                {'write': {'out/alpha/two.json': {'ok': True}, 'stray.txt': 'x'}, 'run': [STOP], 'sleep': HANG},
                {'write': {'out/alpha/two.json': {'ok': True}}},
            ])
            started = time.monotonic()
            state = h.run(limit=5, out=out.append)
            self.assert_stopped_quickly(started)
            self.assertEqual((state['stop_reason'], state['finished'], state['passes']), ('stopped', True, 1))
            self.assertEqual(out[-2], f"Stopped: stopped · {state['run_id']} · step step2 · loop 1 · 1 passes")
            saved = h.state()
            self.assertEqual((saved['passes'], saved['stop_reason'], saved['finished']), (1, None, False))
            self.assertEqual(h.git('branch', '--show-current').strip(), state['branch'])
            self.assertFalse((h.root / 'out/alpha/two.json').exists())
            self.assertFalse((h.root / 'stray.txt').exists())
            self.assertFalse((h.root / f".jochi/runs/{state['run_id']}/pass-02.md").exists())
            self.assert_clean(h)

            resumed = h.run(resume=True, limit=5)
            self.assertEqual((resumed['stop_reason'], resumed['passes']), ('complete', 2))
            self.assertEqual(h.called_steps(), ['step1', 'step2', 'step2'])

    def test_a_new_run_stopped_before_its_first_pass_leaves_no_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': True}}, 'run': [STOP], 'sleep': HANG},
            ])
            start_branch = h.git('branch', '--show-current').strip()
            state = self.run_direct(h, limit=5)
            self.assertEqual((state['stop_reason'], state['passes'], state['step_id']), ('stopped', 0, None))
            self.assertEqual(h.git('branch', '--show-current').strip(), start_branch)
            self.assertEqual(h.git('branch', '--list', 'jochi/*').strip(), '')
            self.assertEqual(h.git('rev-parse', 'HEAD').strip(), h.base_sha)
            self.assertFalse((h.root / '.jochi').exists())
            self.assert_clean(h)

    def test_no_return_hint_when_the_stopped_run_is_already_back_on_its_start_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[{'run': [STOP], 'sleep': HANG}])
            out = []
            state = self.run_direct(h, limit=5, out=out.append)
            self.assertEqual((state['stop_reason'], state['passes']), ('stopped', 0))
            # F-21: no step is complete, and none was recorded.
            self.assertEqual(out[-1], f"Stopped: stopped · {state['run_id']} · step none · loop 0 · 0 passes")

    def test_a_detached_start_is_restored_when_the_first_pass_is_stopped(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[{'run': [STOP], 'sleep': HANG}])
            h.git('switch', '-q', '--detach', 'HEAD')
            self.assertEqual(self.run_direct(h, limit=5)['stop_reason'], 'stopped')
            self.assertEqual(h.git('branch', '--show-current').strip(), '')
            self.assertEqual(h.git('rev-parse', 'HEAD').strip(), h.base_sha)
            self.assertEqual(h.git('branch', '--list', 'jochi/*').strip(), '')

    def test_the_runner_check_run_is_cancelled_too(self):
        workflow = two_step_workflow()
        workflow['steps'][0]['check'] = f'{STOP}; sleep {HANG}'
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, workflow=workflow, actions=[{'write': {'out/alpha/one.json': {'ok': True}}}])
            started = time.monotonic()
            state = self.run_direct(h, limit=5)
            self.assert_stopped_quickly(started)
            self.assertEqual((state['stop_reason'], state['passes']), ('stopped', 0))
            self.assertFalse((h.root / 'out/alpha/one.json').exists())
            self.assert_clean(h)

    def test_a_commit_the_agent_made_is_undone_with_the_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': True}}},
                {'write': {'out/alpha/two.json': {'ok': True}}, 'git': [['add', '-A'], ['commit', '-q', '-m', 'agent']],
                 'run': [STOP], 'sleep': HANG},
            ])
            state = h.run(limit=5)
            self.assertEqual((state['stop_reason'], state['passes']), ('stopped', 1))
            self.assertNotIn('agent', h.subjects())
            self.assert_clean(h)

    def test_a_stop_between_passes_ends_the_run_without_cancelling_anything(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': True}}},
                {'write': {'out/alpha/two.json': {'ok': True}}},
            ])
            def one_pass_then_stop(real=jochi.Runner.one_pass):
                def wrapper(self):
                    real(self)
                    self.stop_event.set()
                return wrapper

            with patch.object(jochi.Runner, 'one_pass', one_pass_then_stop()):
                state = h.run(limit=5)
            self.assertEqual((state['stop_reason'], state['passes']), ('stopped', 1))
            self.assertEqual(h.called_steps(), ['step1'])
            self.assert_clean(h)

    def test_a_stale_stop_request_does_not_stop_the_next_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': True}}},
                {'write': {'out/alpha/two.json': {'ok': True}}},
            ])
            workspace.stop_request_path(h.root).write_text('stop\n', encoding='utf-8')
            self.assertEqual(h.run(limit=5)['stop_reason'], 'complete')


class StopSignalTests(StopCase):
    def test_ctrl_c_and_a_terminal_hangup_cancel_the_running_pass(self):
        for name in ('INT', 'HUP'):
            with self.subTest(signal=name), tempfile.TemporaryDirectory() as tmp:
                out = []
                h = RepoHarness(tmp, actions=[
                    {'write': {'out/alpha/one.json': {'ok': True}}},
                    {'write': {'out/alpha/two.json': {'ok': True}}, 'run': [f'kill -{name} {os.getpid()}'], 'sleep': HANG},
                ])
                started = time.monotonic()
                state = h.run(limit=5, out=out.append)
                self.assert_stopped_quickly(started)
                self.assertEqual((state['stop_reason'], state['passes']), ('stopped', 1))
                self.assertFalse((h.root / 'out/alpha/two.json').exists())
                self.assert_clean(h)

    def test_the_cli_stops_cleanly_on_ctrl_c_and_on_a_terminal_hangup(self):
        import signal
        for sig in (signal.SIGINT, signal.SIGHUP):
            with self.subTest(signal=sig.name), tempfile.TemporaryDirectory() as tmp:
                h = RepoHarness(tmp, actions=[{'write': {'out/alpha/one.json': {'ok': True}}, 'sleep': HANG}])
                started = time.monotonic()
                process = subprocess.Popen(
                    ['bash', str(TOOLS_JOCHI_LOOP), '--param', 'item=alpha', '--limit', '5'],
                    cwd=h.root, env=dict(os.environ, **h.env()), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
                while not (h.log.is_file() and h.log.read_text(encoding='utf-8')):
                    self.assertIsNone(process.poll(), 'the run ended before its agent started')
                    time.sleep(0.05)
                process.send_signal(sig)
                stdout, stderr = process.communicate(timeout=HANG)
                self.assert_stopped_quickly(started)
                self.assertEqual(process.returncode, 1, stderr)
                self.assertIn('Stopped: stopped', stdout)
                self.assertEqual(h.git('branch', '--list', 'jochi/*').strip(), '')
                self.assert_clean(h)

    def test_signal_handlers_are_restored_after_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': True}}},
                {'write': {'out/alpha/two.json': {'ok': True}}},
            ])
            import signal
            before = (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGHUP))
            h.run(limit=5)
            self.assertEqual((signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGHUP)), before)

    def test_a_closed_terminal_does_not_break_the_final_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': True}}},
                {'write': {'out/alpha/two.json': {'ok': True}}},
            ])

            def closed_terminal(_line):
                raise OSError(5, 'Input/output error')

            self.assertEqual(h.run(limit=5, out=closed_terminal)['stop_reason'], 'complete')

    def test_a_run_outside_the_main_thread_still_stops_on_request(self):
        import threading
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, actions=[{'run': [STOP], 'sleep': HANG}])
            result = {}
            with patch.dict(os.environ, h.env()):
                worker = threading.Thread(target=lambda: result.update(state=h.runner(limit=5).run()))
                worker.start()
                worker.join(HANG)
            self.assertEqual(result['state']['stop_reason'], 'stopped')


class ProcessGroupTests(StopCase):
    def test_a_timed_out_session_takes_everything_it_started_with_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            late = Path(tmp) / 'late.txt'
            h = RepoHarness(tmp, actions=[{'run': [background_writer(late, 1.5)], 'sleep': HANG}])
            started = time.monotonic()
            state = h.run(limit=1, timeout=1)
            self.assert_stopped_quickly(started)
            self.assertEqual(state['stop_reason'], 'limit')
            time.sleep(2.5)
            self.assertFalse(late.exists())

    def test_background_jobs_left_by_a_finished_session_are_stopped(self):
        with tempfile.TemporaryDirectory() as tmp:
            late = Path(tmp) / 'late.txt'
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': True}}, 'run': [background_writer(late, 1.5)]},
            ])
            h.run(limit=1)
            time.sleep(2.5)
            self.assertFalse(late.exists())

    def test_a_hung_check_the_agent_runs_dies_with_the_timed_out_pass(self):
        # F-17: no separate timeout for --run-check; the pass timeout kills it with the session.
        with tempfile.TemporaryDirectory() as tmp:
            late = Path(tmp) / 'late.txt'
            hung = f'{shlex.quote(str(jochi.CLI))} --run-check {shlex.quote(f"sleep 2; echo late > {late}")}'
            h = RepoHarness(tmp, actions=[{'run': [hung + ' > /dev/null 2>&1 &'], 'sleep': HANG}])
            started = time.monotonic()
            h.run(limit=1, timeout=1)
            self.assert_stopped_quickly(started)
            time.sleep(3)
            self.assertFalse(late.exists())

    def test_run_group_returns_output_and_raises_on_timeout_and_cancel(self):
        done = processes.run_group(['sh', '-c', 'cat; echo err >&2; exit 3'], input='in\n', timeout=5, should_stop=lambda: False)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (3, 'in\n', 'err\n'))
        with self.assertRaises(subprocess.TimeoutExpired) as caught:
            processes.run_group('echo partial; sleep 30', shell=True, timeout=0.5, should_stop=lambda: False)
        self.assertEqual(caught.exception.output, 'partial\n')
        with self.assertRaises(processes.Cancelled):
            processes.run_group('sleep 30', shell=True, timeout=30, should_stop=lambda: True)

    def test_a_process_that_left_the_group_cannot_hold_the_runner(self):
        with patch.object(processes, 'DRAIN_SECONDS', 0.5):
            started = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired) as caught:
                processes.run_group('setsid sleep 3 & sleep 30', shell=True, timeout=0.5, should_stop=lambda: False)
            self.assertLess(time.monotonic() - started, 2.5)
        self.assertEqual(caught.exception.output, '')


class CheckTimeoutTests(StopCase):
    # F-17 gap: --run-check is bounded by the check timeout, like the runner's own check run.
    def run_check_cli(self, h, command, *args, env=None):
        return subprocess.run(
            ['bash', str(TOOLS_JOCHI_LOOP), '--run-check', command, *args],
            cwd=h.root, env=dict(os.environ, **(env or {})), capture_output=True, text=True, timeout=HANG,
        )

    def test_a_hung_check_times_out_its_writes_are_undone_and_a_timeout_finding_is_printed(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp)
            late = Path(tmp) / 'late.txt'
            command = f'echo partial > receipt.txt; {background_writer(late, 1.5)} sleep {HANG}'
            for label, args, env in (
                ('flag', ['--check-timeout', '1'], {'JOCHI_STEP': 'step1'}),
                ('environment', [], {'JOCHI_STEP': 'step1', 'JOCHI_CHECK_TIMEOUT': '1'}),
            ):
                with self.subTest(source=label):
                    started = time.monotonic()
                    result = self.run_check_cli(h, command, *args, env=env)
                    self.assert_stopped_quickly(started)
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(json.loads(result.stdout), [{
                        'owner': 'step1', 'check': 'timeout',
                        'reason': f'Check command timed out after 1s: {command}',
                    }])
                    self.assertIn('check timed out after 1s', result.stderr)
                    self.assertFalse((h.root / 'receipt.txt').exists())
                    self.assertEqual(h.git('status', '--porcelain'), '')
            time.sleep(2)
            self.assertFalse(late.exists(), 'the check kept running after its timeout')

    def test_check_timeout_settings_in_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp)
            previous = os.getcwd()
            try:
                os.chdir(h.root)
                with patch.dict(os.environ, {'JOCHI_CHECK_TIMEOUT': '1'}), patch('sys.stdout') as stdout:
                    os.environ.pop('JOCHI_STEP', None)
                    self.assertEqual(jochi.main(['--run-check', f'sleep {HANG}']), 1)
                printed = ''.join(call.args[0] for call in stdout.write.call_args_list)
                self.assertEqual(json.loads(printed.splitlines()[0]), [{
                    'check': 'timeout', 'reason': f'Check command timed out after 1s: sleep {HANG}',
                }])
                for raw in ('x', '0'):
                    with patch.dict(os.environ, {'JOCHI_CHECK_TIMEOUT': raw}), patch('sys.stderr') as stderr:
                        self.assertEqual(jochi.main(['--run-check', 'true']), 1)
                    written = ''.join(call.args[0] for call in stderr.write.call_args_list)
                    self.assertIn(f'JOCHI_CHECK_TIMEOUT must be a whole number of seconds, got {raw!r}', written)
                with patch.dict(os.environ, {}, clear=False):
                    os.environ.pop('JOCHI_CHECK_TIMEOUT', None)
                    self.assertEqual(jochi.check_timeout_from_env(), jochi.DEFAULT_CHECK_TIMEOUT)
            finally:
                os.chdir(previous)

    def test_the_agent_session_passes_the_check_timeout_to_run_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / 'report.json'
            hung = f'{shlex.quote(str(jochi.CLI))} --run-check {shlex.quote(f"sleep {HANG}")} > {shlex.quote(str(report))}'
            h = RepoHarness(tmp, actions=[{'write': {'out/alpha/one.json': {'ok': True}}, 'run': [hung]}])
            started = time.monotonic()
            state = h.run(limit=1, timeout=HANG, check_timeout=1)
            self.assert_stopped_quickly(started)
            self.assertEqual(state['steps']['step1']['attempt_history'][-1]['outcome'], 'pass')
            self.assertEqual(json.loads(report.read_text(encoding='utf-8'))[0]['owner'], 'step1')

    def test_a_check_still_running_when_the_session_ends_is_killed_with_it(self):
        # The check has its own process group, so only the runner's record of it can end it.
        with tempfile.TemporaryDirectory() as tmp:
            late = Path(tmp) / 'late.txt'
            check = f'sleep 1.5; echo late > {shlex.quote(str(late))}'
            background = f'{shlex.quote(str(jochi.CLI))} --run-check {shlex.quote(check)} > /dev/null 2>&1 &'
            h = RepoHarness(tmp, actions=[
                {'write': {'out/alpha/one.json': {'ok': True}}, 'run': [background], 'sleep': 0.8},
            ])
            h.run(limit=1)
            time.sleep(2.5)
            self.assertFalse(late.exists())


class StopCommandTests(StopCase):
    def test_stop_writes_a_request_in_the_git_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp)
            (h.root / 'out').mkdir()
            result = subprocess.run(['bash', str(TOOLS_JOCHI_LOOP), '--stop'], cwd=h.root / 'out',
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0)
            self.assertIn('Stop requested', result.stdout)
            self.assertTrue((h.root / '.git/jochi-stop').is_file())
            self.assertEqual(h.git('status', '--porcelain'), '')

    def test_stop_in_process_and_outside_a_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp)
            previous = os.getcwd()
            try:
                os.chdir(h.root)
                with patch('sys.stdout'):
                    self.assertEqual(jochi.main(['--stop']), 0)
                self.assertTrue(workspace.stop_request_path(h.root).is_file())
                os.chdir(tmp)
                with patch('sys.stderr') as stderr:
                    self.assertEqual(jochi.main(['--stop']), 1)
                written = ''.join(call.args[0] for call in stderr.write.call_args_list)
                self.assertTrue(written.startswith('jochi-loop stopped: git failed: rev-parse --show-toplevel'))
            finally:
                os.chdir(previous)


class ConcurrentStopTests(StopCase):
    def test_a_stop_during_a_concurrent_batch_cancels_every_member(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Members run in worktrees, whose own `--stop` would address their worktree: request the
            # stop for the main repository, as a user in another terminal would.
            stop_main = f"touch {shlex.quote(str(Path(tmp) / 'target-repo/.git/jochi-stop'))}"
            h = RepoHarness(tmp, workflow=diamond_workflow(), actions={
                'roster': [{'write': {'out/lantern/roster.json': {'ok': True}}}],
                'step_a': [
                    {'write': {'out/lantern/part_a.json': {'ok': True}}, 'run': [stop_main], 'sleep': HANG},
                    {'write': {'out/lantern/part_a.json': {'ok': True}}},
                ],
                'step_b': [
                    {'write': {'out/lantern/part_b.json': {'ok': True}}, 'sleep': HANG},
                    {'write': {'out/lantern/part_b.json': {'ok': True}}},
                ],
                'reviewer': [{'write': {'out/lantern/review.json': {'ok': True}}}],
            })
            started = time.monotonic()
            state = h.run(max_workers=2, limit=10)
            self.assert_stopped_quickly(started)
            self.assertEqual((state['stop_reason'], state['passes']), ('stopped', 1))
            self.assertFalse((h.root / 'out/lantern/part_a.json').exists())
            self.assertFalse((h.root / 'out/lantern/part_b.json').exists())
            self.assertEqual(sorted(Path(tempfile.gettempdir()).glob(f"jochi-{state['run_id']}-*")), [])
            worktrees = [l for l in h.git('worktree', 'list', '--porcelain').splitlines() if l.startswith('worktree ')]
            self.assertEqual(worktrees, [f'worktree {h.root}'])
            self.assert_clean(h)

            resumed = h.run(resume=True, max_workers=2, limit=10)
            self.assertEqual((resumed['stop_reason'], resumed['passes']), ('complete', 4))


if __name__ == '__main__':
    unittest.main()
