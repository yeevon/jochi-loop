"""Tests for STORY-054: hygiene of the agent setup guide and its two templates."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from jochi import workflow as wf

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL_PATH = REPO_ROOT / 'skills/jochi-setup/SKILL.md'


def fenced_block(text, language, first_line_contains):
    for match in re.finditer(r'```' + language + r'\n(.*?)```', text, flags=re.DOTALL):
        if first_line_contains in match.group(1):
            return match.group(1)
    raise AssertionError(f'no {language} block containing {first_line_contains!r} in the setup guide')


class SetupSkillTests(unittest.TestCase):
    def setUp(self):
        self.raw = SKILL_PATH.read_text(encoding='utf-8')

    def test_frontmatter_forbidden_and_required_terms(self):
        match = re.match(r'^---\n(.*?)\n---\n(.*)$', self.raw, flags=re.DOTALL)
        self.assertIsNotNone(match, 'SKILL.md must start with YAML frontmatter')
        fields = {}
        for line in match.group(1).splitlines():
            key, _, value = line.partition(':')
            self.assertNotIn(key.strip(), fields, f'duplicate frontmatter key {key!r}')
            fields[key.strip()] = value.strip()
        self.assertEqual(set(fields), {'name', 'description'})
        self.assertEqual(fields['name'], 'jochi-setup')
        self.assertIn('set up jochi-loop', fields['description'])

        lowered = self.raw.lower()
        for pattern in (
            r'goblin', r'\bdays?\b', r'\bstages?\b', r'\broles?\b', r'\.agents', r'\bpreflight\b',
            r'\bcodex\b', r'\bclaude\b', r'\bgemini\b',
        ):
            self.assertIsNone(re.search(pattern, lowered), f'forbidden reference {pattern!r} in SKILL.md')
        for required in ('tools/jochi-loop', 'workflow.json', 'writes', 'protected', '--dry-run', 'owner', 'reason'):
            self.assertIn(required, match.group(2), f'expected {required!r} in SKILL.md body')

    def test_guide_covers_caches_commit_fallback_and_failure_ids(self):
        # BUG-017, BUG-018, BUG-021
        body = self.raw
        self.assertIn('git status --porcelain`: anything new that is not a step', body)
        self.assertIn('.gitignore', body)
        self.assertIn('covers the caches, build output, dependency folders, and local environment files', body)
        self.assertIn('stops the run as `checks modified`', body)
        self.assertIn('`paths` finding naming cache or build files', body)
        self.assertIn('If you cannot commit', body)
        self.assertIn("git add workflow.json prompts checks .gitignore && git commit", body)
        self.assertNotIn('repeated <step>', body)
        self.assertIn('`repeated <id>`', body)

    def test_workflow_template_loads(self):
        template = fenced_block(self.raw, 'json', '"steps"')
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'workflow.json').write_text(template, encoding='utf-8')
            loaded = wf.load_workflow(tmp)
        self.assertEqual(loaded['order'], ['implement', 'docs'])
        for always_protected in ('checks/**', 'prompts/**', 'workflow.json'):
            self.assertIn(always_protected, loaded['protected'])

    def test_check_template_follows_the_findings_contract(self):
        script = fenced_block(self.raw, 'python', 'TAIL_LINES')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'check_tests.py'
            path.write_text(script, encoding='utf-8')

            def run(*command):
                return subprocess.run(
                    [sys.executable, '-B', str(path), 'implement', *command],
                    capture_output=True, text=True, timeout=60,
                )

            passing = run(sys.executable, '-c', 'raise SystemExit(0)')
            self.assertEqual((passing.returncode, passing.stdout), (0, ''))

            failing = run(sys.executable, '-c', 'import sys; print("boom one"); sys.exit(3)')
            self.assertEqual(failing.returncode, 1)
            findings = json.loads(failing.stdout)
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0]['owner'], 'implement')
            self.assertIn('boom one', findings[0]['reason'])
            self.assertNotIn('check', findings[0], 'wrapped test output must not carry a stable check name')

            changed = run(sys.executable, '-c', 'import sys; print("boom two"); sys.exit(3)')
            self.assertNotEqual(json.loads(changed.stdout)[0]['reason'], findings[0]['reason'])

            missing = run('definitely-not-an-installed-command-xyz')
            self.assertEqual(missing.returncode, 1)
            self.assertEqual(json.loads(missing.stdout)[0]['owner'], 'implement')


if __name__ == '__main__':
    unittest.main()
