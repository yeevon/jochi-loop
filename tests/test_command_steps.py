"""F-07/F-08: command steps run a command instead of an agent session."""
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

from jochi import runner as jochi
from tests.harness import RepoHarness, diamond_workflow, two_step_workflow
from tests.test_concurrent import ROSTER, REVIEW, ConcurrentCase, part

PY = sys.executable
ONE = {'out/alpha/one.json': {'ok': True}}
TWO = {'out/alpha/two.json': {'ok': True}}
# Writes the manifest that later steps build on: the run-start setup F-07 asked for.
SETUP = f'{PY} tools/setup.py out/{{item}}/manifest.json'
SETUP_SCRIPT = '''import json, pathlib, sys
path = pathlib.Path(sys.argv[1])
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps({"ok": True}))
'''
# Fails with findings read from a file the test controls, then passes once the file is gone.
SCRIPTED = f'{PY} tools/scripted.py'
SCRIPTED_SCRIPT = '''import json, pathlib, sys
plan = pathlib.Path("tools/plan.json")
steps = json.loads(plan.read_text()) if plan.is_file() else []
count = pathlib.Path("out/alpha/count.txt")
n = int(count.read_text()) if count.is_file() else 0
count.parent.mkdir(parents=True, exist_ok=True)
count.write_text(str(n + 1))
entry = steps[n] if n < len(steps) else {"exit": 0}
if entry.get("write"):
    for name, text in entry["write"].items():
        pathlib.Path(name).write_text(text)
if entry.get("findings") is not None:
    print(json.dumps(entry["findings"]))
sys.exit(entry["exit"])
'''


def with_tools(h, plan=None):
    tools = h.root / 'tools'
    tools.mkdir(exist_ok=True)
    (tools / 'setup.py').write_text(SETUP_SCRIPT, encoding='utf-8')
    (tools / 'scripted.py').write_text(SCRIPTED_SCRIPT, encoding='utf-8')
    if plan is not None:
        (tools / 'plan.json').write_text(json.dumps(plan), encoding='utf-8')
    h.git('add', 'tools')
    h.git('commit', '-qm', 'command step tools')
    h.base_sha = h.git('rev-parse', 'HEAD').strip()
    return h


def setup_then_chain():
    workflow = two_step_workflow()
    workflow['steps'].insert(0, {'id': 'setup', 'run': SETUP, 'writes': ['out/{item}/manifest.json']})
    workflow['steps'][1]['after'] = ['setup']
    workflow['steps'][2]['after'] = ['step1']
    return workflow


def chain_with_command(run=SCRIPTED, writes=('out/{item}/count.txt',), **extra):
    """step1 (agent) -> seal (command) -> step2 (agent)."""
    workflow = two_step_workflow()
    workflow['steps'].insert(1, {'id': 'seal', 'run': run, 'writes': list(writes), 'after': ['step1'], **extra})
    workflow['steps'][2]['after'] = ['seal']
    return workflow


class CommandStepWorkflowTests(unittest.TestCase):
    def load(self, tmp, workflow):
        h = RepoHarness(tmp, workflow=workflow)
        return h.dry_run()

    def test_a_step_has_exactly_one_of_prompt_or_run(self):
        for label, change in (
            ('both', {'run': 'true'}),
            ('neither', {'prompt': None}),
        ):
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                workflow = two_step_workflow()
                workflow['steps'][0].update(change)
                if change.get('prompt', '') is None:
                    del workflow['steps'][0]['prompt']
                with self.assertRaisesRegex(
                    jochi.Stop, r"Step 'step1' needs exactly one of 'prompt' \(an agent step\) or 'run' \(a command step\)"
                ):
                    self.load(tmp, workflow)

    def test_check_is_optional_only_for_command_steps(self):
        with tempfile.TemporaryDirectory() as tmp:
            workflow = two_step_workflow()
            del workflow['steps'][0]['check']
            with self.assertRaisesRegex(jochi.Stop, "Step 'step1' 'check'"):
                self.load(tmp, workflow)
        with tempfile.TemporaryDirectory() as tmp:
            workflow = chain_with_command(check='')
            with self.assertRaisesRegex(jochi.Stop, "Step 'seal' 'check'"):
                self.load(tmp, workflow)

    def test_the_dry_run_shows_the_command_and_no_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            preview = self.load(tmp, setup_then_chain())
            self.assertIn(f'  run: {PY} tools/setup.py out/alpha/manifest.json', preview)
            self.assertIn('  check: none', preview)
            self.assertIn('  prompt: prompts/step1.md', preview)

    def test_run_placeholders_must_be_declared_parameters(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(jochi.Stop, "step 'seal' 'run'"):
                self.load(tmp, chain_with_command(run='echo {nope}'))


class CommandStepRunTests(unittest.TestCase):
    def test_a_setup_step_runs_once_before_the_agents_and_its_output_is_committed(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = with_tools(RepoHarness(tmp, workflow=setup_then_chain(), actions=[{'write': ONE}, {'write': TWO}]))
            state = h.run(limit=5)
            self.assertEqual((state['stop_reason'], state['passes']), ('complete', 3))
            self.assertEqual(h.called_steps(), ['step1', 'step2'])
            self.assertEqual(h.subjects()[2], 'jochi run-001 setup pass 1 pass')
            self.assertEqual(state['steps']['setup']['attempt_history'][0]['agent'], 'command')
            self.assertEqual(json.loads(h.git('show', 'HEAD:out/alpha/manifest.json')), {'ok': True})
            progress = (h.root / '.jochi/progress.md').read_text(encoding='utf-8').splitlines()
            self.assertIn('· agent command · step setup · pass 1 ·', progress[0])
            message = (h.root / '.jochi/runs/run-001/pass-01.md').read_text(encoding='utf-8')
            self.assertIn(f'Ran command: {PY} tools/setup.py out/alpha/manifest.json', message)

    def test_a_command_between_agent_steps_can_send_work_back(self):
        plan = [{'exit': 1, 'findings': [{'owner': 'step1', 'check': 'seal', 'reason': 'one.json has no id'}]}]
        with tempfile.TemporaryDirectory() as tmp:
            h = with_tools(RepoHarness(
                tmp, workflow=chain_with_command(),
                actions=[{'write': ONE}, {'write': {'out/alpha/one.json': {'ok': True, 'id': 1}}}, {'write': TWO}],
            ), plan)
            state = h.run(limit=5)
            self.assertEqual((state['stop_reason'], state['passes']), ('complete', 5))
            self.assertEqual(h.called_steps(), ['step1', 'step1', 'step2'])
            self.assertIn('- step1 · seal · one.json has no id', h.calls()[1]['prompt'])
            self.assertEqual([a['outcome'] == 'pass' for a in state['steps']['seal']['attempt_history']], [False, True])

    def test_a_command_that_blames_a_later_step_halts_like_a_check(self):
        plan = [{'exit': 1, 'findings': [{'owner': 'step2', 'check': 'seal', 'reason': 'not yours'}]}]
        with tempfile.TemporaryDirectory() as tmp:
            h = with_tools(RepoHarness(tmp, workflow=chain_with_command(), actions=[{'write': ONE}]), plan)
            out = []
            state = h.run(limit=5, out=out.append)
            self.assertEqual(state['stop_reason'], 'check contract')
            self.assertTrue(any(line.startswith("Invalid finding owner(s) from step 'seal' check: 'step2'") for line in out), out)

    def test_a_command_that_fails_on_its_own_stops_as_repeated_without_calling_later_agents(self):
        plan = [{'exit': 3}, {'exit': 3}]
        with tempfile.TemporaryDirectory() as tmp:
            h = with_tools(RepoHarness(tmp, workflow=chain_with_command(), actions=[{'write': ONE}]), plan)
            state = h.run(limit=5)
            self.assertTrue(state['stop_reason'].startswith('repeated '), state['stop_reason'])
            self.assertEqual(state['passes'], 3)
            self.assertEqual(h.called_steps(), ['step1'])
            self.assertEqual(state['steps']['seal']['findings'][0]['check'], 'check-output')

    def test_writes_outside_the_command_steps_paths_are_reverted(self):
        plan = [{'exit': 0, 'write': {'stray.txt': 'x'}}]
        with tempfile.TemporaryDirectory() as tmp:
            h = with_tools(RepoHarness(tmp, workflow=chain_with_command(), actions=[{'write': ONE}]), plan)
            out = []
            state = h.run(limit=1, out=out.append)
            self.assertEqual(state['steps']['seal']['findings'][0]['check'], 'paths')
            self.assertFalse((h.root / 'stray.txt').exists())
            self.assertIn('Reverted paths outside step seal: stray.txt', out)

    def test_an_optional_check_runs_after_a_clean_command(self):
        check = f'{PY} checks/verify.py seal out/{{item}}/count.txt'
        with tempfile.TemporaryDirectory() as tmp:
            h = with_tools(RepoHarness(
                tmp, workflow=chain_with_command(check=check), actions=[{'write': ONE}],
                check_queue=[{'exit': 0}, {'exit': 1, 'findings': [{'owner': 'seal', 'check': 'count', 'reason': 'bad'}]}],
            ))
            state = h.run(limit=1)
            self.assertEqual(state['steps']['seal']['findings'][0]['check'], 'count')

    def test_a_command_that_runs_past_the_check_timeout_is_a_timeout_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = RepoHarness(tmp, workflow=chain_with_command(run=f'{PY} -c "import time; time.sleep(30)"'),
                            actions=[{'write': ONE}])
            state = h.run(limit=1, check_timeout=1)
            self.assertEqual(state['steps']['seal']['findings'][0]['check'], 'timeout')

    def test_a_run_of_only_command_steps_needs_no_installed_agent(self):
        # F-20: the agent's executable is checked only when some step starts an agent.
        only_commands = {
            'parameters': ['item'], 'protected': two_step_workflow()['protected'],
            'steps': [{'id': 'setup', 'run': SETUP, 'writes': ['out/{item}/manifest.json']}],
        }
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as cfg_dir:
            missing = os.path.join(cfg_dir, 'agents.json')
            with open(missing, 'w', encoding='utf-8') as stream:
                json.dump({'agents': {'ghost': {'command': ['jochi-no-such-agent']}}, 'default_agent': 'ghost'}, stream)
            h = with_tools(RepoHarness(tmp, workflow=only_commands))
            self.assertIn('Step 1: setup', h.dry_run(agents=missing))
            state = h.run(limit=5, agents=missing, max_workers=2)
            self.assertEqual(state['stop_reason'], 'complete')

            h.git('switch', '-q', *state['start_ref'])
            mixed = setup_then_chain()
            h.root.joinpath('workflow.json').write_text(json.dumps(mixed), encoding='utf-8')
            for name in ('step1', 'step2'):
                h.root.joinpath(f'prompts/{name}.md').write_text(f'Do {name}.\n', encoding='utf-8')
            h.git('add', '-A')
            h.git('commit', '-qm', 'add agent steps')
            with self.assertRaisesRegex(jochi.Stop, "Agent 'ghost' executable"):
                h.run(limit=5, agents=missing)

    def test_a_run_of_only_command_steps_needs_no_agent_call(self):
        workflow = {
            'parameters': ['item'], 'protected': two_step_workflow()['protected'],
            'steps': [{'id': 'setup', 'run': SETUP, 'writes': ['out/{item}/manifest.json']}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            h = with_tools(RepoHarness(tmp, workflow=workflow))
            state = h.run(limit=5)
            self.assertEqual((state['stop_reason'], state['passes']), ('complete', 1))
            self.assertEqual(h.calls(), [])


class ConcurrentCommandStepTests(ConcurrentCase):
    def test_a_command_step_runs_in_its_own_copy_beside_an_agent_step(self):
        workflow = diamond_workflow()
        step_b = next(s for s in workflow['steps'] if s['id'] == 'step_b')
        del step_b['prompt']
        step_b['run'] = f'{PY} tools/setup.py out/{{topic}}/part_b.json'
        h = self.harness(actions={'roster': [ROSTER], 'step_a': [part('a')], 'reviewer': [REVIEW]})
        h.root.joinpath('workflow.json').write_text(json.dumps(workflow), encoding='utf-8')
        h.git('commit', '-qam', 'step_b is a command step')
        with_tools(h)
        state = h.run(max_workers=2, limit=5)
        self.assertEqual((state['stop_reason'], state['passes']), ('complete', 4))
        self.assertEqual(h.called_steps(), ['roster', 'step_a', 'reviewer'])
        self.assertEqual(self.outcomes(state, 'step_b'), [(3, 'pass')])
        self.assertTrue((h.root / 'out/lantern/part_b.json').is_file())
        self.assert_no_copies(h)


if __name__ == '__main__':
    unittest.main()
