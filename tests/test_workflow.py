"""Unit tests for STORY-001, STORY-002, STORY-003, STORY-005 globs, and STORY-006 prompt rendering."""
import json
import re
from pathlib import Path
import tempfile
import unittest

from jochi import runner as jochi_runner
from jochi import workflow as wf

REPO_ROOT = Path(__file__).resolve().parents[1]


class HygieneTests(unittest.TestCase):
    def test_no_goblin_return_references_in_jochi_package(self):
        forbidden = (r'\bevaluation/', r'\bstory/', r'audit/days', r'stages\.json', r'codex_home', r'\bpreflight\b')
        for path in (REPO_ROOT / 'jochi').iterdir():
            if path.is_file():
                text = path.read_text(encoding='utf-8')
                for pattern in forbidden:
                    self.assertIsNone(re.search(pattern, text), f'Found {pattern!r} in {path.name}')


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
            self.assertEqual(loaded['steps'][0]['after'], [])
            self.assertEqual(loaded['steps'][1]['after'], ['roster'])
            self.assertEqual(loaded['order'], ['roster', 'details'])
            self.assertEqual(loaded['ancestors'], {'roster': [], 'details': ['roster']})
            self.assertEqual(loaded['descendants'], {'roster': ['details'], 'details': []})
            self.assertEqual(set(loaded['steps_by_id'].keys()), {'roster', 'details'})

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

            for spaced_id in ('s 1', ' s1', 's1\n'):
                self.write_wf(tmp, {'steps': [dict(base_step, id=spaced_id)]})
                with self.assertRaisesRegex(wf.Stop, f'^Step id {re.escape(repr(spaced_id))} must not contain whitespace$'):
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

    def test_valid_dag_topologies_tie_breaking_and_resolved_metadata(self):
        def step(sid, after=None):
            data = {
                'id': sid,
                'prompt': f'prompts/{sid}.md',
                'writes': [f'out/{{topic}}/{sid}.json'],
                'check': f'python3 checks/{sid}.py {{topic}}',
            }
            if after is not None:
                data['after'] = after
            return data

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'prompts').mkdir()
            for name in ('roster', 'step_a', 'step_b', 'reviewer', 'r1', 'r2', 'j1', 'j2'):
                (root / f'prompts/{name}.md').write_text(f'Work on {name} for {{topic}}.\n', encoding='utf-8')

            # 1. Omitted after preserves declared order.
            self.write_wf(root, {'parameters': ['topic'], 'steps': [step('r2'), step('r1')]})
            omitted = wf.load_workflow(root)
            self.assertEqual(omitted['order'], ['r2', 'r1'])
            self.assertEqual(omitted['ancestors'], {'r2': [], 'r1': []})
            self.assertEqual(omitted['descendants'], {'r2': [], 'r1': []})

            # 2. Out-of-order diamond: steps stay in declared order, order uses Kahn + declaration tie-break.
            self.write_wf(root, {
                'parameters': ['topic'],
                'steps': [
                    step('reviewer', ['step_a', 'step_b']),
                    step('step_b', ['roster']),
                    step('roster'),
                    step('step_a', ['roster']),
                ],
            })
            diamond = wf.load_workflow(root)
            self.assertEqual([s['id'] for s in diamond['steps']], ['reviewer', 'step_b', 'roster', 'step_a'])
            self.assertEqual(diamond['order'], ['roster', 'step_b', 'step_a', 'reviewer'])
            self.assertEqual(diamond['ancestors'], {
                'roster': [],
                'step_b': ['roster'],
                'step_a': ['roster'],
                'reviewer': ['roster', 'step_b', 'step_a'],
            })
            self.assertEqual(diamond['descendants'], {
                'roster': ['step_b', 'step_a', 'reviewer'],
                'step_b': ['reviewer'],
                'step_a': ['reviewer'],
                'reviewer': [],
            })

            resolved = wf.resolve_workflow(root, diamond, {'topic': 'lantern'})
            self.assertEqual(resolved['order'], ['roster', 'step_b', 'step_a', 'reviewer'])
            self.assertEqual(resolved['ancestors'], diamond['ancestors'])
            self.assertEqual(resolved['descendants'], diamond['descendants'])
            self.assertEqual(
                resolved['steps_by_id']['step_a']['writes'],
                ['out/lantern/step_a.json'],
            )
            self.assertIs(resolved['steps_by_id']['reviewer'], resolved['steps'][0])

            # 3. Multi-root graph.
            self.write_wf(root, {
                'parameters': ['topic'],
                'steps': [
                    step('j1', ['r1', 'r2']),
                    step('r1'),
                    step('j2', ['r2']),
                    step('r2'),
                ],
            })
            multi = wf.load_workflow(root)
            self.assertEqual(multi['order'], ['r1', 'r2', 'j1', 'j2'])
            self.assertEqual(multi['ancestors']['j1'], ['r1', 'r2'])
            self.assertEqual(multi['descendants']['r2'], ['j1', 'j2'])

    def test_invalid_after_types_duplicates_unknown_and_cycles_rejected(self):
        def step(sid, after=None):
            data = {
                'id': sid,
                'prompt': 'p.md',
                'writes': [f'out/{sid}.json'],
                'check': 'true',
            }
            if after is not None:
                data['after'] = after
            return data

        with tempfile.TemporaryDirectory() as tmp:
            bad_cases = [
                ([step('a', None)], None),
                ([dict(step('a'), after=None)], "'after' must be a list"),
                ([step('a', 'b')], "'after' must be a list"),
                ([step('a', 123)], "'after' must be a list"),
                ([step('a', [''])], "Step 'a' 'after\\[0\\]' must be a non-empty string"),
                ([step('a', ['   '])], "Step 'a' 'after\\[0\\]' must be a non-empty string"),
                ([step('a', [42])], "Step 'a' 'after\\[0\\]' must be a non-empty string"),
                ([step('a'), step('b', ['a', 'a'])], "Duplicate dependency 'a' in step 'b'"),
                ([step('a', ['ghost'])], "Step 'a' depends on unknown step 'ghost'"),
                ([step('self_step', ['self_step'])], 'Dependency cycle detected.*self_step -> self_step'),
                ([step('a', ['b']), step('b', ['a'])], 'Dependency cycle detected.*a.*b'),
                (
                    [step('a', ['c']), step('b', ['a']), step('c', ['b'])],
                    'Dependency cycle detected.*a.*b.*c',
                ),
                (
                    [step('valid_root'), step('cyc1', ['cyc2']), step('cyc2', ['cyc1']), step('tail', ['cyc2'])],
                    'Dependency cycle detected.*cyc1 -> cyc2 -> cyc1',
                ),
            ]
            for steps, pattern in bad_cases:
                self.write_wf(tmp, {'steps': steps})
                if pattern is None:
                    loaded = wf.load_workflow(tmp)
                    self.assertEqual(loaded['order'], ['a'])
                else:
                    with self.assertRaisesRegex(wf.Stop, pattern):
                        wf.load_workflow(tmp)

    def test_after_entries_are_literal_step_ids_without_parameter_substitution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'prompts').mkdir()
            (root / 'prompts/p.md').write_text('Prompt.\n', encoding='utf-8')

            # '{target}' does not match step 'alpha' even when --param target=alpha exists.
            self.write_wf(root, {
                'parameters': ['target'],
                'steps': [
                    {'id': 'alpha', 'prompt': 'prompts/p.md', 'writes': ['out/a.json'], 'check': 'true'},
                    {
                        'id': 'beta',
                        'after': ['{target}'],
                        'prompt': 'prompts/p.md',
                        'writes': ['out/b.json'],
                        'check': 'true',
                    },
                ],
            })
            with self.assertRaisesRegex(wf.Stop, r"Step 'beta' depends on unknown step '\{target\}'"):
                wf.load_workflow(root)

            # Literal match with braces stays literal after resolve_workflow().
            self.write_wf(root, {
                'parameters': ['target'],
                'steps': [
                    {'id': 'raw_{target}', 'prompt': 'prompts/p.md', 'writes': ['out/a.json'], 'check': 'true'},
                    {
                        'id': 'beta',
                        'after': ['raw_{target}'],
                        'prompt': 'prompts/p.md',
                        'writes': ['out/{target}.json'],
                        'check': 'true',
                    },
                ],
            })
            loaded = wf.load_workflow(root)
            resolved = wf.resolve_workflow(root, loaded, {'target': 'alpha'})
            self.assertEqual(resolved['steps_by_id']['beta']['after'], ['raw_{target}'])
            self.assertEqual(resolved['order'], ['raw_{target}', 'beta'])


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

        self.assertTrue(wf.match_path('.jochi/state.json', '.jochi/**'))
        self.assertTrue(wf.match_path('.jochi/runs/run-001/pass-01.md', '.jochi/**'))

        self.assertTrue(wf.match_path('a/b.json', 'a/**/b.json'))
        self.assertTrue(wf.match_path('a/x/y/b.json', 'a/**/b.json'))
        self.assertFalse(wf.match_path('ax/b.json', 'a/**/b.json'))


class GlobCompilationTests(unittest.TestCase):
    def test_pattern_syntax_edge_cases_are_pinned(self):
        cases = [
            # (path, pattern, expected)
            ('a1', 'a?', True),
            ('a/', 'a?', False),
            ('a/b', 'a?b', False),
            ('b', '[abc]', True),
            ('d', '[abc]', False),
            ('d', '[!abc]', True),
            ('a', '[!abc]', False),
            ('a', '[^abc]', False),
            (']', '[]]', True),
            ('a', '[]a]', True),
            ('b', '[!]a]', True),
            ('a[b', 'a[b', True),  # unclosed '[' is literal
            ('ab', 'a[b', False),
            ('a.py', './a.py', True),
            ('a.py', '././a.py', True),
            ('', '', True),  # an empty pattern matches only the empty path
            ('a', '', False),
            ('x', '**', True),
            ('a/b/c', '**', True),
            ('a/b', 'a/**/b', True),  # '**' in the middle may match zero directories
            ('a/x/y/b', 'a/**/b', True),
            ('a/x/b', 'a/**/**/b', True),  # consecutive '**' segments collapse
            ('ax/b', 'a/**/b', False),
            ('a', 'a/**', False),
            ('a/b', 'a/**', True),
            ('top.py', '**/top.py', True),
            ('d/e/top.py', '**/top.py', True),
            ('x', 'x/', True),  # trailing slash is stripped
        ]
        for path, pattern, expected in cases:
            with self.subTest(path=path, pattern=pattern):
                self.assertIs(wf.matches_any(path, [pattern]), expected)

    def test_matches_any_is_false_for_no_patterns(self):
        self.assertFalse(wf.matches_any('a', []))


class SchemaAndParameterGuardTests(unittest.TestCase):
    def load(self, content):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'workflow.json').write_text(
                content if isinstance(content, str) else json.dumps(content), encoding='utf-8'
            )
            return wf.load_workflow(tmp)

    def test_workflow_schema_errors_have_exact_messages(self):
        step = {'id': 's', 'prompt': 'p.md', 'writes': ['o.json'], 'check': 'true'}
        cases = [
            ('root not object', '[]', 'Workflow workflow.json must be a JSON object'),
            ('parameters not list', {'parameters': 'x', 'steps': [step]}, "Workflow 'parameters' must be a list of parameter names"),
            ('parameter not string', {'parameters': [1], 'steps': [step]}, 'Invalid parameter name in workflow: 1'),
            ('parameter bad name', {'parameters': ['1x'], 'steps': [step]}, "Invalid parameter name in workflow: '1x'"),
            ('parameter duplicate', {'parameters': ['a', 'a'], 'steps': [step]}, "Duplicate parameter name in workflow: 'a'"),
            ('protected not list', {'protected': 'x', 'steps': [step]}, "Workflow 'protected' must be a list of path globs"),
            ('steps missing', {}, "Workflow 'steps' must be a non-empty list of step objects"),
            ('steps empty', {'steps': []}, "Workflow 'steps' must be a non-empty list of step objects"),
            ('step not object', {'steps': ['x']}, "Workflow 'steps[0]' must be an object"),
        ]
        for label, content, message in cases:
            with self.subTest(label):
                with self.assertRaises(wf.Stop) as caught:
                    self.load(content)
                self.assertEqual(str(caught.exception), message)

    def test_param_parsing_errors_and_mapping_input(self):
        self.assertEqual(wf.parse_params(None), {})
        self.assertEqual(wf.parse_params({'a': 1}), {'a': '1'})
        cases = [
            (['a=1', 'a=2'], "Duplicate --param 'a'"),
            (['=v'], "Invalid parameter name '' in --param '=v'"),
            (['1x=v'], "Invalid parameter name '1x' in --param '1x=v'"),
            ([5], 'Invalid --param 5: expected KEY=VALUE'),
        ]
        for raw, message in cases:
            with self.subTest(raw=raw):
                with self.assertRaises(wf.Stop) as caught:
                    wf.parse_params(raw)
                self.assertEqual(str(caught.exception), message)

    def test_placeholder_format_specs_are_rejected_and_known_substitution_without_values_is_identity(self):
        with self.assertRaisesRegex(wf.Stop, r'Invalid placeholder \{item:>5\} in ctx'):
            wf.substitute('{item:>5}', ['item'], None, context='ctx')
        with self.assertRaisesRegex(wf.Stop, r'Invalid placeholder \{item!r\} in ctx'):
            wf.substitute('{item!r}', ['item'], None, context='ctx')
        self.assertEqual(wf.substitute_known('keep {x}', {}), 'keep {x}')

    def test_workflow_refs_outside_the_root_stay_absolute_and_dot_slash_paths_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'repo'
            root.mkdir()
            outside = Path(tmp) / 'other.json'
            self.assertEqual(wf.normalize_workflow_ref(root, str(outside)), str(outside.resolve()))
            self.assertEqual(wf.normalize_workflow_ref(root, 'sub/../workflow.json'), 'workflow.json')
        self.assertTrue(wf.match_path('./a/b.json', 'a/*.json'))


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

            runner = jochi_runner.Runner(root, params=['item=apple'], out=lambda _: None)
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
            self.assertIn('owned by `extract`', first_prompt)
            self.assertIn('retriggers that upstream step', first_prompt)
            self.assertIn('never suppress upstream findings', first_prompt)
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


class WritesOverlapTests(unittest.TestCase):
    def test_writes_may_overlap_without_double_star(self):
        cases = [
            ('out/a.json', 'out/a.json', True),
            ('out/a.json', 'out/b.json', False),
            ('out/*.json', 'out/*.json', True),
            ('out/*.json', 'out/a.json', True),
            ('out/a_*.json', 'out/b_*.json', True),  # conservative: wildcard segments are never proven apart
            ('out/x/*.json', 'out/y/*.json', False),
            ('out/*.json', 'out/x/*.json', False),
            ('out/lantern/part_a.json', 'out/lantern/part_b.json', False),
        ]
        for first, second, expected in cases:
            with self.subTest(first=first, second=second):
                self.assertEqual(wf.writes_may_overlap(first, second), expected)
                self.assertEqual(wf.writes_may_overlap(second, first), expected)

    def test_writes_may_overlap_with_double_star(self):
        cases = [
            ('out/a/**', 'out/b/**', False),
            ('out/a/**', 'out/a/x.json', True),
            ('out/a/**', 'out/**', True),
            ('**', 'out/a.json', True),
            ('out/**/x.json', 'logs/**/x.json', False),
            ('out/*/x.json', 'out/**', True),
            ('out/a/**', 'other/b.json', False),
            ('out/**/**', './out/a/x.json', True),  # repeated ** collapses, ./ is ignored
        ]
        for first, second, expected in cases:
            with self.subTest(first=first, second=second):
                self.assertEqual(wf.writes_may_overlap(first, second), expected)
                self.assertEqual(wf.writes_may_overlap(second, first), expected)

    def test_concurrent_pairs_and_groups_follow_the_dag(self):
        diamond = {
            'order': ['roster', 'step_a', 'step_b', 'reviewer'],
            'ancestors': {
                'roster': [], 'step_a': ['roster'], 'step_b': ['roster'],
                'reviewer': ['roster', 'step_a', 'step_b'],
            },
        }
        self.assertEqual(wf.concurrent_pairs(diamond), [('step_a', 'step_b')])
        self.assertEqual(wf.concurrent_groups(diamond), [['step_a', 'step_b']])
        linear = {'order': ['a', 'b'], 'ancestors': {'a': [], 'b': ['a']}}
        self.assertEqual(wf.concurrent_pairs(linear), [])
        self.assertEqual(wf.concurrent_groups(linear), [])

    def test_refuse_overlapping_writes_names_both_steps_and_globs_and_honors_exempt(self):
        workflow = {
            'order': ['a', 'b'],
            'ancestors': {'a': [], 'b': []},
            'steps_by_id': {
                'a': {'writes': ['out/*.json']},
                'b': {'writes': ['out/x.json']},
            },
        }
        with self.assertRaisesRegex(wf.Stop, r"'a' and 'b'.*'out/\*\.json'.*'out/x\.json'"):
            wf.refuse_overlapping_writes(workflow)
        workflow['steps_by_id'] = {'a': {'writes': ['blocked.json']}, 'b': {'writes': ['blocked.json']}}
        wf.refuse_overlapping_writes(workflow, exempt=('blocked.json',))


if __name__ == '__main__':
    unittest.main()
