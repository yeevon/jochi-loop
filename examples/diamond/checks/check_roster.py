"""Validate out/<topic>/roster.json and emit JSON findings owned by 'roster' on failure."""
import json
from pathlib import Path
import sys


def main():
    roster_path = Path(sys.argv[1])
    expected_topic = sys.argv[2]
    findings = []

    if not roster_path.is_file():
        print(json.dumps([{
            'owner': 'roster',
            'check': 'exists',
            'reason': f'Missing roster file {roster_path.as_posix()}',
        }]))
        return 1

    try:
        data = json.loads(roster_path.read_text(encoding='utf-8'))
    except ValueError as exc:
        print(json.dumps([{
            'owner': 'roster',
            'check': 'json',
            'reason': f'Invalid JSON in {roster_path.as_posix()}: {exc}',
        }]))
        return 1

    if not isinstance(data, dict):
        print(json.dumps([{
            'owner': 'roster',
            'check': 'type',
            'reason': 'Roster root must be a JSON object',
        }]))
        return 1

    if data.get('schema_version') != 1:
        findings.append({
            'owner': 'roster',
            'check': 'schema_version',
            'reason': 'roster.json must set integer "schema_version": 1',
        })

    if data.get('topic') != expected_topic:
        findings.append({
            'owner': 'roster',
            'check': 'topic',
            'reason': f'Expected "topic" to equal {expected_topic!r}',
        })

    aspects = data.get('aspects')
    if not isinstance(aspects, dict) or set(aspects.keys()) != {'a', 'b'}:
        findings.append({
            'owner': 'roster',
            'check': 'aspects',
            'reason': '"aspects" must be a JSON object with exact keys "a" and "b"',
        })
    else:
        for key in ('a', 'b'):
            val = aspects.get(key)
            if not isinstance(val, str) or len(val.strip()) < 4:
                findings.append({
                    'owner': 'roster',
                    'check': f'aspect-{key}',
                    'reason': f'"aspects.{key}" must be a non-empty string of at least 4 characters',
                })

    if findings:
        print(json.dumps(findings))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
