"""Validate out/<item>/spec.json and emit JSON findings on failure."""
import json
from pathlib import Path
import re
import sys

SLUG = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')


def main():
    spec_path = Path(sys.argv[1])
    expected_item = sys.argv[2]
    findings = []

    if not spec_path.is_file():
        print(json.dumps([{
            'owner': 'spec',
            'check': 'exists',
            'reason': f'Missing specification file {spec_path.as_posix()}',
        }]))
        return 1

    try:
        data = json.loads(spec_path.read_text(encoding='utf-8'))
    except ValueError as exc:
        print(json.dumps([{
            'owner': 'spec',
            'check': 'json',
            'reason': f'Invalid JSON in {spec_path.as_posix()}: {exc}',
        }]))
        return 1

    if not isinstance(data, dict):
        print(json.dumps([{
            'owner': 'spec',
            'check': 'type',
            'reason': 'Specification root must be a JSON object',
        }]))
        return 1

    if data.get('schema_version') != 1:
        findings.append({
            'owner': 'spec',
            'check': 'schema_version',
            'reason': 'spec.json must set integer "schema_version": 1',
        })

    if data.get('item') != expected_item:
        findings.append({
            'owner': 'spec',
            'check': 'item',
            'reason': f'Expected "item" to equal {expected_item!r}',
        })

    purpose = data.get('purpose')
    if not isinstance(purpose, str) or len(purpose.strip()) < 10:
        findings.append({
            'owner': 'spec',
            'check': 'purpose',
            'reason': '"purpose" must be a string of at least 10 characters',
        })

    features = data.get('features')
    if (
        not isinstance(features, list)
        or len(features) < 2
        or not all(isinstance(f, str) and SLUG.match(f) for f in features)
    ):
        findings.append({
            'owner': 'spec',
            'check': 'features',
            'reason': '"features" must be a list of at least 2 lowercase slug strings',
        })

    if findings:
        print(json.dumps(findings))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
