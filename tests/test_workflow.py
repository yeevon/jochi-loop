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



if __name__ == '__main__':
    unittest.main()
