"""Unit tests for STORY-011 (agents.json loading and validation) and STORY-016 (neutral skill hygiene)."""
import json
import os
from pathlib import Path
import re
import tempfile
import unittest

from ralph import agents as ralph_agents
from ralph import workflow as wf

REPO_ROOT = Path(__file__).resolve().parents[1]


class AgentsConfigTests(unittest.TestCase):
    def write_agents(self, path, content):
        target = Path(path)
        target.write_text(
            content if isinstance(content, str) else json.dumps(content, indent=2),
            encoding='utf-8',
        )
        return target

    def test_bundled_agents_config_valid_and_defines_standard_agents(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = ralph_agents.load_agents(tmp)
            self.assertEqual(cfg['path'], ralph_agents.BUNDLED_AGENTS)
            self.assertEqual(cfg['default_agent'], 'codex')
            self.assertTrue({'codex', 'claude', 'gemini'}.issubset(cfg['agents'].keys()))
            for entry in cfg['agents'].values():
                self.assertTrue(entry['command'])
                self.assertEqual(entry['cwd'], '{workdir}')

    def test_resolution_precedence_explicit_then_repo_then_bundled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'repo'
            root.mkdir()

            # 1. Falls back to bundled ralph/agents.json when repo has none.
            bundled = ralph_agents.load_agents(root)
            self.assertEqual(bundled['path'], ralph_agents.BUNDLED_AGENTS)

            # 2. Repo-local agents.json overrides bundled config.
            repo_cfg = self.write_agents(root / 'agents.json', {
                'agents': {
                    'local_a': {'command': ['echo', '{prompt}']},
                },
                'default_agent': 'local_a',
            })
            loaded_local = ralph_agents.load_agents(root)
            self.assertEqual(loaded_local['path'], repo_cfg.resolve())
            self.assertEqual(loaded_local['default_agent'], 'local_a')
            self.assertEqual(loaded_local['agents']['local_a']['cwd'], '{workdir}')

            # 3. Explicit --agents overrides repo-local and bundled config.
            custom_cfg = self.write_agents(Path(tmp) / 'custom-agents.json', {
                'agents': {
                    'custom_b': {'command': ['cat', '{prompt_file}'], 'cwd': '{workdir}/sub'},
                },
                'default_agent': 'custom_b',
            })
            loaded_custom = ralph_agents.load_agents(root, str(custom_cfg))
            self.assertEqual(loaded_custom['path'], custom_cfg.resolve())
            self.assertEqual(loaded_custom['default_agent'], 'custom_b')
            self.assertEqual(loaded_custom['agents']['custom_b']['cwd'], '{workdir}/sub')

            # Explicit --agents pointing to a missing file raises Stop without falling back.
            with self.assertRaisesRegex(wf.Stop, 'Agents config file not found'):
                ralph_agents.load_agents(root, str(Path(tmp) / 'missing.json'))

    def test_invalid_json_duplicate_keys_and_schema_errors_raise_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            self.write_agents(root / 'agents.json', '{not valid json')
            with self.assertRaisesRegex(wf.Stop, 'Invalid agents JSON'):
                ralph_agents.load_agents(root)

            self.write_agents(
                root / 'agents.json',
                '{"agents": {"a": {"command": ["x"]}, "a": {"command": ["y"]}}, "default_agent": "a"}',
            )
            with self.assertRaisesRegex(wf.Stop, 'Duplicate JSON key'):
                ralph_agents.load_agents(root)

            bad_configs = [
                ([], 'must be a JSON object'),
                ({'default_agent': 'a'}, 'non-empty object'),
                ({'agents': {}, 'default_agent': 'a'}, 'non-empty object'),
                ({'agents': {'bad name': {'command': ['echo']}}, 'default_agent': 'bad name'}, 'Invalid agent name'),
                ({'agents': {'a': 'not-an-object'}, 'default_agent': 'a'}, 'must be a JSON object'),
                ({'agents': {'a': {'command': []}}, 'default_agent': 'a'}, 'non-empty list'),
                ({'agents': {'a': {'command': ['echo', '']}}, 'default_agent': 'a'}, 'non-empty string'),
                ({'agents': {'a': {'command': ['echo'], 'cwd': '  '}}, 'default_agent': 'a'}, 'non-empty string'),
                ({'agents': {'a': {'command': ['echo']}}}, "'default_agent' must be a non-empty string"),
                ({'agents': {'a': {'command': ['echo']}}, 'default_agent': 'b'}, "not defined in 'agents'"),
            ]
            for payload, pattern in bad_configs:
                self.write_agents(root / 'agents.json', payload)
                with self.assertRaisesRegex(wf.Stop, pattern):
                    ralph_agents.load_agents(root)

    def test_placeholder_validation_allows_only_supported_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write_agents(root / 'agents.json', {
                'agents': {
                    'all_tokens': {
                        'command': [
                            '{workdir}/bin/agent',
                            '--dir', '{workdir}',
                            '--prompt', '{prompt}',
                            '--prompt-file', '{prompt_file}',
                            '--out', '{message_file}',
                        ],
                        'cwd': '{workdir}',
                    },
                },
                'default_agent': 'all_tokens',
            })
            cfg = ralph_agents.load_agents(root)
            rendered_cmd, rendered_cwd, used = ralph_agents.render_agent_invocation(
                cfg['agents']['all_tokens'],
                {
                    'workdir': '/repo',
                    'prompt': 'hello',
                    'prompt_file': '/tmp/p.md',
                    'message_file': '/tmp/m.md',
                },
            )
            self.assertEqual(rendered_cwd, '/repo')
            self.assertEqual(used, {'workdir', 'prompt', 'prompt_file', 'message_file'})
            self.assertEqual(rendered_cmd[0], '/repo/bin/agent')
            self.assertIn('hello', rendered_cmd)

            invalid_templates = [
                (['agent', '{unknown}'], '{workdir}', r'Unknown placeholder \{unknown\}'),
                (['agent', '{model}'], '{workdir}', r'Unknown placeholder \{model\}'),
                (['agent'], '{bad_dir}', r'Unknown placeholder \{bad_dir\}'),
                (['agent'], '{prompt}', r"'cwd' cannot use placeholder\(s\): prompt"),
                (['agent'], '{prompt_file}', r"'cwd' cannot use placeholder\(s\): prompt_file"),
                (['agent'], '{message_file}', r"'cwd' cannot use placeholder\(s\): message_file"),
                (['agent', '{workdir'], '{workdir}', 'Invalid placeholder syntax'),
                (['agent', '{}'], '{workdir}', 'Invalid placeholder'),
                (['agent', '{prompt!r}'], '{workdir}', 'Invalid placeholder'),
                (['{prompt}', 'arg'], '{workdir}', "executable 'command\\[0\\]' cannot use placeholder"),
            ]
            for command, cwd, pattern in invalid_templates:
                self.write_agents(root / 'agents.json', {
                    'agents': {'a': {'command': command, 'cwd': cwd}},
                    'default_agent': 'a',
                })
                with self.assertRaisesRegex(wf.Stop, pattern):
                    ralph_agents.load_agents(root)

    def test_executable_validation_checks_which_and_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / 'bin'
            bin_dir.mkdir()
            good_bin = bin_dir / 'my-agent'
            good_bin.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
            good_bin.chmod(0o755)

            non_exec = bin_dir / 'not-executable'
            non_exec.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
            non_exec.chmod(0o644)

            resolved = ralph_agents.validate_agent_executable(
                root, 'a', {'command': ['{workdir}/bin/my-agent'], 'cwd': '{workdir}'},
            )
            self.assertEqual(resolved, str(good_bin.resolve()))

            with self.assertRaisesRegex(wf.Stop, 'not found or not executable'):
                ralph_agents.validate_agent_executable(
                    root, 'a', {'command': ['{workdir}/bin/not-executable'], 'cwd': '{workdir}'},
                )

            with self.assertRaisesRegex(wf.Stop, 'not found on PATH'):
                ralph_agents.validate_agent_executable(
                    root, 'a', {'command': ['definitely-nonexistent-ralph-binary-xyz'], 'cwd': '{workdir}'},
                )

            with self.assertRaisesRegex(wf.Stop, "working directory 'cwd' not found or not a directory"):
                ralph_agents.validate_agent_executable(
                    root, 'a', {'command': ['{workdir}/bin/my-agent'], 'cwd': '{workdir}/missing-subdir'},
                )

            with self.assertRaisesRegex(wf.Stop, "working directory 'cwd' not found or not a directory"):
                ralph_agents.validate_agent_executable(
                    root, 'a', {'command': ['{workdir}/bin/my-agent'], 'cwd': str(good_bin)},
                )

            sub_dir = root / 'sub'
            sub_dir.mkdir()
            rendered_cmd, rendered_cwd, _ = ralph_agents.render_agent_invocation(
                {'command': ['bin/my-agent', '--flag'], 'cwd': '{workdir}/sub'},
                {
                    'workdir': str(root.resolve()),
                    'prompt': 'hi',
                    'prompt_file': '/tmp/p.md',
                    'message_file': '/tmp/m.md',
                },
            )
            self.assertEqual(rendered_cmd[0], str(good_bin.resolve()))
            self.assertEqual(rendered_cwd, str(sub_dir.resolve()))
            self.assertTrue(os.access(good_bin, os.X_OK))

    def test_workflow_rejects_step_level_agent_field(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'workflow.json').write_text(json.dumps({
                'steps': [{
                    'id': 'step1',
                    'agent': 'codex',
                    'prompt': 'prompts/step1.md',
                    'writes': ['out/one.json'],
                    'check': 'true',
                }],
            }), encoding='utf-8')
            with self.assertRaisesRegex(wf.Stop, "Step 'step1' cannot specify 'agent'"):
                wf.load_workflow(root)


class SkillAndRunnerNeutralityTests(unittest.TestCase):
    def test_runner_code_never_hardcodes_vendor_names_or_flags(self):
        runner_text = (REPO_ROOT / 'ralph/runner.py').read_text(encoding='utf-8').lower()
        for forbidden in ('codex', 'claude', 'gemini', 'workspace-write'):
            self.assertNotIn(forbidden, runner_text, f'ralph/runner.py must not hardcode {forbidden!r}')

    def test_neutral_ralph_loop_skill_location_and_hygiene(self):
        self.assertFalse((REPO_ROOT / '.agents').exists(), '.agents/ directory must not exist')
        skill_path = REPO_ROOT / 'skills/ralph-loop/SKILL.md'
        self.assertTrue(skill_path.is_file(), 'skills/ralph-loop/SKILL.md must exist')

        raw = skill_path.read_text(encoding='utf-8')
        match = re.match(r'^---\n(.*?)\n---\n(.*)$', raw, flags=re.DOTALL)
        self.assertIsNotNone(match, 'SKILL.md must start with YAML frontmatter')
        frontmatter_text, body = match.group(1), match.group(2)

        fm_keys = {}
        for line in frontmatter_text.splitlines():
            self.assertIn(':', line, f'Invalid frontmatter line: {line!r}')
            key, _, val = line.partition(':')
            key = key.strip()
            self.assertNotIn(key, fm_keys, f'Duplicate frontmatter key: {key!r}')
            fm_keys[key] = val.strip()

        self.assertEqual(set(fm_keys.keys()), {'name', 'description'})
        self.assertEqual(fm_keys['name'], 'ralph-loop')
        self.assertTrue(fm_keys['description'])

        lowered = raw.lower()
        forbidden_terms = (
            'goblin',
            'day',
            'stage',
            'roles',
            'evaluation/',
            'audit/',
            'revision',
            '.agents',
            'preflight',
            'codex',
            'claude',
            'gemini',
        )
        for term in forbidden_terms:
            self.assertNotIn(term, lowered, f'Forbidden reference {term!r} found in SKILL.md')

        for required in ('tools/ralph', 'writes', 'protected', '.ralph/**', 'check', 'blocked.json', 'upstream', 'retrigger'):
            self.assertIn(required, body, f'Expected {required!r} in SKILL.md body')


if __name__ == '__main__':
    unittest.main()


class DevSkillHygieneTests(unittest.TestCase):
    def test_dev_skills_have_exact_frontmatter_and_no_vendor_names(self):
        skills = sorted((REPO_ROOT / 'dev/skills').glob('*/SKILL.md'))
        self.assertTrue(skills, 'no dev skills found')
        for path in skills:
            with self.subTest(skill=path.parent.name):
                text = path.read_text(encoding='utf-8')
                match = re.match(r'^---\n(.*?)\n---\n', text, re.DOTALL)
                self.assertIsNotNone(match, 'missing frontmatter')
                fields = dict(line.split(': ', 1) for line in match.group(1).splitlines())
                self.assertEqual(sorted(fields), ['description', 'name'])
                self.assertEqual(fields['name'], path.parent.name)
                self.assertTrue(fields['description'].strip())
                for vendor in ('codex', 'claude', 'gemini'):
                    self.assertNotIn(vendor, text.lower())
