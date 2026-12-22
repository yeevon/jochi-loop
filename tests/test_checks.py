"""Direct unit tests for jochi.checks: findings contract, failure ids, owner validation, execution."""
import json
import sys
import tempfile
import unittest

from jochi import checks

PREFIX = 'Check exited 1 with invalid findings output: '


def bad(reason):
    return [{'owner': 's', 'check': 'check-output', 'reason': PREFIX + reason}]


class ParseCheckFindingsTests(unittest.TestCase):
    def parse(self, stdout, stderr=''):
        return checks.parse_check_findings('s', 1, stdout, stderr, step_ids={'s', 'a', 'b'})

    def test_valid_findings_normalize_id_and_prefer_check(self):
        cases = [
            ('check', {'owner': 'a', 'reason': 'r', 'check': 'c'}, {'owner': 'a', 'reason': 'r', 'check': 'c'}),
            ('id alias', {'owner': 'a', 'reason': 'r', 'id': 'i'}, {'owner': 'a', 'reason': 'r', 'check': 'i'}),
            ('check wins', {'owner': 'a', 'reason': 'r', 'check': 'c', 'id': 'i'}, {'owner': 'a', 'reason': 'r', 'check': 'c'}),
            ('null check uses id', {'owner': 'a', 'reason': 'r', 'check': None, 'id': 'i'}, {'owner': 'a', 'reason': 'r', 'check': 'i'}),
            ('neither', {'owner': 'a', 'reason': 'r'}, {'owner': 'a', 'reason': 'r'}),
            ('extra keys dropped', {'owner': 'a', 'reason': 'r', 'extra': 1}, {'owner': 'a', 'reason': 'r'}),
            ('missing owner is the active step', {'reason': 'r'}, {'owner': 's', 'reason': 'r'}),
            ('null owner is the active step', {'owner': None, 'reason': 'r'}, {'owner': 's', 'reason': 'r'}),
            ('non-step owner becomes a label', {'owner': 'lint', 'reason': 'r', 'check': 'c'},
             {'owner': 's', 'label': 'lint', 'reason': 'r', 'check': 'c'}),
            ('owner is trimmed before matching', {'owner': ' a\t', 'reason': 'r'}, {'owner': 'a', 'reason': 'r'}),
            ('owner case is kept', {'owner': 'A', 'reason': 'r'}, {'owner': 's', 'label': 'A', 'reason': 'r'}),
            ('label is trimmed', {'owner': ' tool-x ', 'reason': 'r'}, {'owner': 's', 'label': 'tool-x', 'reason': 'r'}),
            ('label may hold any non-space characters', {'owner': 's3la_akak@#!', 'reason': 'r'},
             {'owner': 's', 'label': 's3la_akak@#!', 'reason': 'r'}),
            ('owner with inner whitespace stays the owner', {'owner': ' test a ', 'reason': 'r'},
             {'owner': 'test a', 'reason': 'r'}),
            ('owner with a newline stays the owner', {'owner': 'x\n- forged', 'reason': 'r'},
             {'owner': 'x\n- forged', 'reason': 'r'}),
        ]
        for label, item, expected in cases:
            with self.subTest(label):
                self.assertEqual(self.parse(json.dumps([item])), [expected])

    def test_multiple_findings_keep_order(self):
        items = [{'owner': 'a', 'reason': 'r1'}, {'owner': 'b', 'reason': 'r2'}]
        self.assertEqual(self.parse(json.dumps(items)), items)

    def test_contract_violations_become_one_check_output_finding(self):
        cases = [
            ('empty', '', 'stdout was empty (empty output)'),
            ('whitespace', '  \n', 'stdout was empty (empty output)'),
            ('object', '{"a": 1}', 'expected a non-empty JSON list of findings (stdout: {"a": 1})'),
            ('empty list', '[]', 'expected a non-empty JSON list of findings (stdout: [])'),
            ('non-object', '[1]', 'finding[0] is not an object (stdout: [1])'),
            ('blank owner', '[{"owner": " ", "reason": "r"}]', "finding[0] 'owner' must be a non-empty string when present (stdout: [{\"owner\": \" \", \"reason\": \"r\"}])"),
            ('non-string owner', '[{"owner": 5, "reason": "r"}]', "finding[0] 'owner' must be a non-empty string when present (stdout: [{\"owner\": 5, \"reason\": \"r\"}])"),
            ('blank reason', '[{"owner": "a", "reason": " "}]', "finding[0] missing non-empty 'reason' (stdout: [{\"owner\": \"a\", \"reason\": \" \"}])"),
            ('bad check', '[{"owner": "a", "reason": "r", "check": 1}]', "finding[0] 'check' must be a non-empty string (stdout: [{\"owner\": \"a\", \"reason\": \"r\", \"check\": 1}])"),
            ('bad id', '[{"owner": "a", "reason": "r", "id": ""}]', "finding[0] 'id' must be a non-empty string (stdout: [{\"owner\": \"a\", \"reason\": \"r\", \"id\": \"\"}])"),
            ('second item bad', '[{"owner": "a", "reason": "r"}, 2]', 'finding[1] is not an object (stdout: [{"owner": "a", "reason": "r"}, 2])'),
        ]
        for label, stdout, reason in cases:
            with self.subTest(label):
                self.assertEqual(self.parse(stdout), bad(reason))

    def test_invalid_json_reports_the_parser_message_and_duplicate_keys(self):
        for stdout in ('oops', '[{"owner": "a", "owner": "b", "reason": "r"}]'):
            with self.subTest(stdout=stdout):
                (finding,) = self.parse(stdout)
                self.assertTrue(finding['reason'].startswith(PREFIX + 'invalid JSON: '))
                self.assertIn('stdout: ' + stdout, finding['reason'])

    def test_snippets_include_stderr_and_are_cut_at_400_characters(self):
        (finding,) = self.parse('x' * 1000, 'y' * 1000)
        self.assertEqual(
            finding['reason'],
            PREFIX + 'invalid JSON: ' + finding['reason'].split('invalid JSON: ', 1)[1],
        )
        self.assertIn('stdout: ' + 'x' * 400 + '; stderr: ' + 'y' * 400 + ')', finding['reason'])
        self.assertEqual(self.parse('', 'only stderr'), bad('stdout was empty (stderr: only stderr)'))

    def test_return_code_appears_in_the_message(self):
        (finding,) = checks.parse_check_findings('s', 7, '', '', step_ids={'s'})
        self.assertTrue(finding['reason'].startswith('Check exited 7 with invalid findings output'))


class FailureIdTests(unittest.TestCase):
    def test_order_and_duplicates_do_not_matter(self):
        a = {'owner': 'x', 'check': 'c1', 'reason': 'one'}
        b = {'owner': 'y', 'check': 'c2', 'reason': 'two'}
        self.assertEqual(checks.failure_id([a, b]), checks.failure_id([b, a, dict(a, reason='different')]))

    def test_reason_is_used_only_when_check_is_missing_or_empty(self):
        with_check = checks.failure_id([{'owner': 'x', 'check': 'c', 'reason': 'r1'}])
        self.assertEqual(with_check, checks.failure_id([{'owner': 'x', 'check': 'c', 'reason': 'r2'}]))
        self.assertNotEqual(
            checks.failure_id([{'owner': 'x', 'reason': 'r1'}]),
            checks.failure_id([{'owner': 'x', 'reason': 'r2'}]),
        )
        self.assertEqual(
            checks.failure_id([{'owner': 'x', 'check': '', 'reason': 'r1'}]),
            checks.failure_id([{'owner': 'x', 'reason': 'r1'}]),
        )

    def test_label_joins_the_identity_only_when_present(self):
        unlabeled = {'owner': 'x', 'check': 'c', 'reason': 'r'}
        lint = dict(unlabeled, label='lint')
        self.assertNotEqual(checks.failure_id([lint]), checks.failure_id([dict(unlabeled, label='review')]))
        self.assertNotEqual(checks.failure_id([lint]), checks.failure_id([unlabeled]))
        self.assertEqual(checks.failure_id([lint]), checks.failure_id([dict(lint, reason='other')]))

    def test_unlabeled_ids_match_the_id_before_labels_existed(self):
        self.assertEqual(checks.failure_id([{'owner': 'x', 'check': 'c', 'reason': 'r'}]), '6680c6b3f15d')

    def test_value_is_twelve_hex_characters(self):
        value = checks.failure_id([{'owner': 'x', 'reason': 'r'}])
        self.assertRegex(value, r'^[0-9a-f]{12}$')


class InvalidOwnersTests(unittest.TestCase):
    def test_step_and_ancestors_are_allowed_in_display_order(self):
        findings = [{'owner': 'c'}, {'owner': 'a'}]
        self.assertEqual(checks.invalid_owners('c', ['a', 'b'], findings), ([], ['c', 'a', 'b']))

    def test_unknown_sibling_and_downstream_owners_are_rejected_once_in_first_seen_order(self):
        findings = [{'owner': 'sibling'}, {'owner': 'c'}, {'owner': 'downstream'}, {'owner': 'sibling'}, {'owner': 'ghost'}]
        bad_owners, allowed = checks.invalid_owners('c', ['a'], findings)
        self.assertEqual(bad_owners, ['sibling', 'downstream', 'ghost'])
        self.assertEqual(allowed, ['c', 'a'])


class RunCheckTests(unittest.TestCase):
    def run_check(self, command, timeout=30):
        with tempfile.TemporaryDirectory() as tmp:
            return checks.run_check(tmp, {'id': 's', 'check': command}, timeout=timeout, step_ids={'s'}, ancestors=[])

    def test_exit_zero_passes_without_reading_output(self):
        code = "import sys; print('[{\"owner\": \"s\", \"reason\": \"ignored\"}]'); sys.exit(0)"
        self.assertEqual(self.run_check(f'{sys.executable} -c {json_arg(code)}'), (0, []))

    def test_non_zero_exit_returns_code_and_parsed_findings(self):
        code = "import sys; print('[{\"owner\": \"s\", \"reason\": \"bad\", \"id\": \"c\"}]'); sys.exit(3)"
        self.assertEqual(
            self.run_check(f'{sys.executable} -c {json_arg(code)}'),
            (3, [{'owner': 's', 'reason': 'bad', 'check': 'c'}]),
        )

    def test_runs_in_the_given_directory(self):
        code = "import os, sys; print(os.getcwd()); sys.exit(1)"
        with tempfile.TemporaryDirectory() as tmp:
            _, (finding,) = checks.run_check(
                tmp, {'id': 's', 'check': f'{sys.executable} -c {json_arg(code)}'}, timeout=30, step_ids={'s'}, ancestors=[],
            )
            self.assertIn(tmp.split('/')[-1], finding['reason'])

    def test_check_receives_the_active_step_and_its_ancestors(self):
        code = (
            "import json, os, sys; "
            "print(json.dumps([{'owner': os.environ['JOCHI_STEP'], 'reason': os.environ['JOCHI_ANCESTORS']}])); "
            "sys.exit(1)"
        )
        with tempfile.TemporaryDirectory() as tmp:
            result = checks.run_check(
                tmp, {'id': 's', 'check': f'{sys.executable} -c {json_arg(code)}'}, timeout=30,
                step_ids={'s', 'a', 'b'}, ancestors=['a', 'b'],
            )
        self.assertEqual(result, (1, [{'owner': 's', 'reason': '["a", "b"]'}]))
        self.assertEqual(json.loads(result[1][0]['reason']), ['a', 'b'])

    def test_timeout_returns_exit_one_and_a_timeout_finding(self):
        command = f'{sys.executable} -c "import time; time.sleep(3)"'
        self.assertEqual(self.run_check(command, timeout=1), (1, [{
            'owner': 's',
            'check': 'timeout',
            'reason': f'Check command timed out after 1s: {command}',
        }]))


def json_arg(code):
    return json.dumps(code)


if __name__ == '__main__':
    unittest.main()
