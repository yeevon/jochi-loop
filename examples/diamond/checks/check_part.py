"""Validate out/<topic>/part_<aspect>.json against roster.json and emit findings owned by step_id."""
import json
from pathlib import Path
import re
import sys

SLUG = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')


def main():
    step_id = sys.argv[1]
    roster_path = Path(sys.argv[2])
    part_path = Path(sys.argv[3])
    aspect_key = sys.argv[4]
    findings = []

    if not roster_path.is_file():
        print(json.dumps([{
            'owner': 'roster',
            'check': 'roster-exists',
            'reason': f'Missing upstream roster {roster_path.as_posix()}',
        }]))
        return 1

    if not part_path.is_file():
        print(json.dumps([{
            'owner': step_id,
            'check': 'exists',
            'reason': f'Missing specialist output {part_path.as_posix()}',
        }]))
        return 1

    try:
        roster = json.loads(roster_path.read_text(encoding='utf-8'))
    except ValueError as exc:
        print(json.dumps([{
            'owner': 'roster',
            'check': 'roster-json',
            'reason': f'Invalid JSON in {roster_path.as_posix()}: {exc}',
        }]))
        return 1

    if not isinstance(roster, dict):
        print(json.dumps([{
            'owner': 'roster',
            'check': 'roster-type',
            'reason': f'{roster_path.as_posix()} root must be a JSON object',
        }]))
        return 1

    if not isinstance(roster.get('aspects'), dict):
        print(json.dumps([{
            'owner': 'roster',
            'check': 'roster-aspects',
            'reason': f'{roster_path.as_posix()} "aspects" must be a JSON object',
        }]))
        return 1

    try:
        data = json.loads(part_path.read_text(encoding='utf-8'))
    except ValueError as exc:
        print(json.dumps([{
            'owner': step_id,
            'check': 'json',
            'reason': f'Invalid JSON in {part_path.as_posix()}: {exc}',
        }]))
        return 1

    if not isinstance(data, dict):
        print(json.dumps([{
            'owner': step_id,
            'check': 'type',
            'reason': f'{part_path.name} root must be a JSON object',
        }]))
        return 1

    if data.get('schema_version') != 1:
        findings.append({
            'owner': step_id,
            'check': 'schema_version',
            'reason': f'{part_path.name} must set integer "schema_version": 1',
        })

    if data.get('topic') != roster.get('topic'):
        findings.append({
            'owner': step_id,
            'check': 'topic',
            'reason': f'Expected "topic" to equal {roster.get("topic")!r}',
        })

    if data.get('aspect') != aspect_key:
        findings.append({
            'owner': step_id,
            'check': 'aspect',
            'reason': f'Expected "aspect" to equal {aspect_key!r}',
        })

    expected_title = roster.get('aspects', {}).get(aspect_key)
    if data.get('title') != expected_title:
        findings.append({
            'owner': step_id,
            'check': 'title',
            'reason': f'Expected "title" to equal roster aspect {expected_title!r}',
        })

    summary = data.get('summary')
    if not isinstance(summary, str) or len(summary.strip()) < 12:
        findings.append({
            'owner': step_id,
            'check': 'summary',
            'reason': '"summary" must be a string of at least 12 characters',
        })

    if aspect_key == 'b':
        peer_tag = data.get('peer_tag')
        if not isinstance(peer_tag, str) or len(peer_tag) < 3 or not SLUG.match(peer_tag):
            findings.append({
                'owner': step_id,
                'check': 'peer_tag',
                'reason': '"peer_tag" is required on part_b.json as a lowercase slug of at least 3 characters',
            })
    elif 'peer_tag' in data and data['peer_tag'] is not None:
        peer_tag = data['peer_tag']
        if not isinstance(peer_tag, str) or len(peer_tag) < 3 or not SLUG.match(peer_tag):
            findings.append({
                'owner': step_id,
                'check': 'peer_tag',
                'reason': '"peer_tag" must be a lowercase slug of at least 3 characters when present',
            })

    if findings:
        print(json.dumps(findings))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
