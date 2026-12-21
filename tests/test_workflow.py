"""Unit tests for STORY-001, STORY-002, STORY-003, STORY-005 globs, and STORY-006 prompt rendering."""
import json
from pathlib import Path
import tempfile
import unittest

from ralph import runner as ralph_runner
from ralph import workflow as wf

REPO_ROOT = Path(__file__).resolve().parents[1]


class HygieneTests(unittest.TestCase):
    def test_removed_goblin_return_files(self):
        for rel in ('ralph/iterations.py', 'ralph/stages.json', 'ralph/REVIEW_PROMPT.md'):
            self.assertFalse((REPO_ROOT / rel).exists(), f'{rel} should be removed')

    def test_no_goblin_return_references_in_ralph_package(self):
        forbidden = ('evaluation', 'story/', 'audit/days', 'stages.json', 'codex_home', 'preflight')
        for path in (REPO_ROOT / 'ralph').iterdir():
            if path.is_file():
                text = path.read_text(encoding='utf-8')
                for term in forbidden:
                    self.assertNotIn(term, text, f'Found {term!r} in {path.name}')

    def test_duplicate_json_keys_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Duplicate JSON key'):
            wf.loads_json('{"a": 1, "a": 2}')


class WorkflowValidationTests(unittest.TestCase):
    def write_wf(self, root, content):
        path = Path(root) / 'workflow.json'
        path.write_text(
            content if isinstance(content, str) else json.dumps(content),
            encoding='utf-8',
        )
        return path

    def test_valid_workflow_and_optional_after_field(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write_wf(tmp, {
                'parameters': ['day'],
                'protected': ['checks/**', 'workflow.json'],
                'steps': [
                    {
                        'id': 'roster',
                        'prompt': 'skills/roster.md',
                        'writes': ['out/day-{day}/roster.json'],
                        'check': 'python3 check.py {day}',
                    },
                    {
                        'id': 'details',
                        'after': ['roster'],
                        'prompt': 'skills/details.md',
                        'writes': ['out/day-{day}/details.json'],
                        'check': 'python3 check_details.py {day}',
                    },
                ],
            })
            loaded = wf.load_workflow(tmp)
            self.assertEqual(loaded['parameters'], ['day'])
            self.assertEqual([s['id'] for s in loaded['steps']], ['roster', 'details'])
            self.assertEqual(loaded['steps'][1]['after'], ['roster'])

    def test_missing_workflow_raises_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(wf.Stop, 'Workflow file not found'):
                wf.load_workflow(tmp)

    def test_malformed_json_and_duplicate_keys_raise_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write_wf(tmp, '{bad json')
            with self.assertRaisesRegex(wf.Stop, 'Invalid workflow JSON'):
                wf.load_workflow(tmp)

            self.write_wf(tmp, '{"steps": [], "steps": []}')
            with self.assertRaisesRegex(wf.Stop, 'Duplicate JSON key'):
                wf.load_workflow(tmp)

    def test_duplicate_step_ids_and_missing_fields_raise_stop(self):
        base_step = {
            'id': 's1',
            'prompt': 'p.md',
            'writes': ['out/a.json'],
            'check': 'true',
        }
        with tempfile.TemporaryDirectory() as tmp:
            self.write_wf(tmp, {'steps': [base_step, dict(base_step)]})
            with self.assertRaisesRegex(wf.Stop, 'Duplicate step id'):
                wf.load_workflow(tmp)

            for missing_key in ('id', 'prompt', 'writes', 'check'):
                bad = dict(base_step)
                del bad[missing_key]
                self.write_wf(tmp, {'steps': [bad]})
                with self.assertRaises(wf.Stop):
                    wf.load_workflow(tmp)

            self.write_wf(tmp, {'steps': [dict(base_step, writes=[])]})
            with self.assertRaisesRegex(wf.Stop, 'non-empty list'):
                wf.load_workflow(tmp)


class ParameterAndPlaceholderTests(unittest.TestCase):
    def test_param_parsing_and_substitution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'prompts').mkdir()
            (root / 'prompts/roster.md').write_text('Extract roster for {day}.\n', encoding='utf-8')
            (root / 'workflow.json').write_text(json.dumps({
                'parameters': ['day'],
                'protected': ['checks/**'],
                'steps': [{
                    'id': 'roster',
                    'prompt': 'prompts/roster.md',
                    'writes': ['out/day-{day}/roster.json'],
                    'check': 'python3 -m checks.roster out/day-{day}/roster.json',
                }],
            }), encoding='utf-8')

            loaded = wf.load_workflow(root)
            params = wf.parse_params(['day=001'])
            resolved = wf.resolve_workflow(root, loaded, params)
            step = resolved['steps'][0]
            self.assertEqual(step['writes'], ['out/day-001/roster.json'])
            self.assertEqual(step['check'], 'python3 -m checks.roster out/day-001/roster.json')

            with self.assertRaisesRegex(wf.Stop, 'Missing required parameter'):
                wf.resolve_workflow(root, loaded, {})

            with self.assertRaisesRegex(wf.Stop, 'Unknown parameter'):
                wf.resolve_workflow(root, loaded, {'day': '001', 'extra': '2'})

            with self.assertRaisesRegex(wf.Stop, 'expected KEY=VALUE'):
                wf.parse_params(['day001'])

    def test_unknown_placeholder_rejected_before_pass_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'workflow.json').write_text(json.dumps({
                'parameters': ['day'],
                'steps': [{
                    'id': 'roster',
                    'prompt': 'prompts/roster.md',
                    'writes': ['out/{undeclared}/roster.json'],
                    'check': 'true',
                }],
            }), encoding='utf-8')
            with self.assertRaisesRegex(wf.Stop, r'Unknown placeholder \{undeclared\}'):
                wf.load_workflow(root)


class GlobMatchingTests(unittest.TestCase):
    def test_segment_aware_glob_matching(self):
        self.assertTrue(wf.match_path('out/day-001/roster.json', 'out/day-001/*.json'))
        self.assertFalse(wf.match_path('out/day-001/nested/roster.json', 'out/day-001/*.json'))

        self.assertTrue(wf.match_path('checks/roster.py', 'checks/**'))
        self.assertTrue(wf.match_path('checks/nested/deep/roster.py', 'checks/**'))
        self.assertFalse(wf.match_path('checks_other/roster.py', 'checks/**'))

        self.assertTrue(wf.match_path('.ralph/state.json', '.ralph/**'))
        self.assertTrue(wf.match_path('.ralph/runs/run-001/pass-01.md', '.ralph/**'))

        self.assertTrue(wf.match_path('a/b.json', 'a/**/b.json'))
        self.assertTrue(wf.match_path('a/x/y/b.json', 'a/**/b.json'))
        self.assertFalse(wf.match_path('ax/b.json', 'a/**/b.json'))


class PromptRenderingTests(unittest.TestCase):
    def test_prompt_renders_self_contained_with_and_without_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'prompts').mkdir()
            (root / 'prompts/extract.md').write_text(
                'Write clean data for {item} into out/{item}.json.\n',
                encoding='utf-8',
            )
            (root / 'workflow.json').write_text(json.dumps({
                'parameters': ['item'],
                'protected': ['checks/**', 'workflow.json'],
                'steps': [{
                    'id': 'extract',
                    'prompt': 'prompts/extract.md',
                    'writes': ['out/{item}.json'],
                    'check': 'python3 checks/verify.py out/{item}.json',
                }],
            }), encoding='utf-8')

            runner = ralph_runner.Runner(root, params=['item=apple'], out=lambda _: None)
            _, runner.workflow = runner._prepare_config(None)
            step = runner.workflow['steps'][0]

            first_prompt = runner.prompt(step, [])
            self.assertNotIn('{', first_prompt)
            self.assertNotIn('}', first_prompt)
            self.assertIn('Step extract', first_prompt)
            self.assertIn('- item: apple', first_prompt)
            self.assertIn('prompts/extract.md', first_prompt)
            self.assertIn('Write clean data for apple into out/apple.json.', first_prompt)
            self.assertIn('out/apple.json', first_prompt)
            self.assertIn('python3 checks/verify.py out/apple.json', first_prompt)
            self.assertIn('blocked.json', first_prompt)
            self.assertIn('None.', first_prompt)
            for term in ('revision', 'preflight', '.agents/skills', 'evaluation/'):
                self.assertNotIn(term, first_prompt)

            retry_prompt = runner.prompt(step, [
                {'owner': 'extract', 'check': 'schema', 'reason': 'Missing count field'},
                {'owner': 'extract', 'reason': 'Empty title'},
            ])
            self.assertNotIn('{', retry_prompt)
            self.assertIn('- extract · schema · Missing count field', retry_prompt)
            self.assertIn('- extract · Empty title', retry_prompt)


if __name__ == '__main__':
    unittest.main()
