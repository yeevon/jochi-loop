"""Unit tests for STORY-001, STORY-002, STORY-003, STORY-005 globs, and STORY-006 prompt rendering."""
import json
from pathlib import Path
import tempfile
import unittest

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



if __name__ == '__main__':
    unittest.main()
