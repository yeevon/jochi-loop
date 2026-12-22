"""Validate out/<topic>/review.json and route upstream specialist findings on mismatch."""
import json
from pathlib import Path
import re
import sys

SLUG = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
ALLOWED_UPSTREAM_OWNERS = ('step_a', 'step_b')


def main():
    part_a_path = Path(sys.argv[1])
    part_b_path = Path(sys.argv[2])
    review_path = Path(sys.argv[3])

    if not part_a_path.is_file():
        print(json.dumps([{
            'owner': 'step_a',
            'check': 'part-a-exists',
            'reason': f'Missing upstream file {part_a_path.as_posix()}',
        }]))
        return 1

    if not part_b_path.is_file():
        print(json.dumps([{
            'owner': 'step_b',
            'check': 'part-b-exists',
            'reason': f'Missing upstream file {part_b_path.as_posix()}',
        }]))
        return 1

    try:
        part_a = json.loads(part_a_path.read_text(encoding='utf-8'))
    except ValueError as exc:
        print(json.dumps([{
            'owner': 'step_a',
            'check': 'part-a-json',
            'reason': f'Invalid JSON in {part_a_path.as_posix()}: {exc}',
        }]))
        return 1

    try:
        part_b = json.loads(part_b_path.read_text(encoding='utf-8'))
    except ValueError as exc:
        print(json.dumps([{
            'owner': 'step_b',
            'check': 'part-b-json',
            'reason': f'Invalid JSON in {part_b_path.as_posix()}: {exc}',
        }]))
        return 1

    expected_tag = part_b.get('peer_tag') if isinstance(part_b, dict) else None
    if not isinstance(expected_tag, str) or len(expected_tag) < 3 or not SLUG.match(expected_tag):
        print(json.dumps([{
            'owner': 'step_b',
            'check': 'peer_tag',
            'reason': f'{part_b_path.as_posix()} is missing a valid lowercase slug "peer_tag"',
        }]))
        return 1

    if not review_path.is_file():
        print(json.dumps([{
            'owner': 'reviewer',
            'check': 'exists',
            'reason': f'Missing review file {review_path.as_posix()}',
        }]))
        return 1

    try:
        review = json.loads(review_path.read_text(encoding='utf-8'))
    except ValueError as exc:
        print(json.dumps([{
            'owner': 'reviewer',
            'check': 'json',
            'reason': f'Invalid JSON in {review_path.as_posix()}: {exc}',
        }]))
        return 1

    if not isinstance(review, dict):
        print(json.dumps([{
            'owner': 'reviewer',
            'check': 'type',
            'reason': 'review.json root must be a JSON object',
        }]))
        return 1

    reviewer_findings = []
    if review.get('schema_version') != 1:
        reviewer_findings.append({
            'owner': 'reviewer',
            'check': 'schema_version',
            'reason': 'review.json must set integer "schema_version": 1',
        })

    approved = review.get('approved')
    if not isinstance(approved, bool):
        reviewer_findings.append({
            'owner': 'reviewer',
            'check': 'approved',
            'reason': 'review.json must set boolean "approved"',
        })

    raw_findings = review.get('findings')
    upstream_findings = []
    if not isinstance(raw_findings, list):
        reviewer_findings.append({
            'owner': 'reviewer',
            'check': 'findings',
            'reason': 'review.json "findings" must be a JSON list',
        })
    else:
        for idx, item in enumerate(raw_findings):
            if not isinstance(item, dict):
                reviewer_findings.append({
                    'owner': 'reviewer',
                    'check': 'finding-type',
                    'reason': f'review.json findings[{idx}] must be an object',
                })
                continue
            owner = item.get('owner')
            reason = item.get('reason')
            check_name = item.get('check', 'peer_tag')
            if owner not in ALLOWED_UPSTREAM_OWNERS:
                reviewer_findings.append({
                    'owner': 'reviewer',
                    'check': 'finding-owner',
                    'reason': (
                        f'review.json findings[{idx}] has invalid owner {owner!r}; '
                        f'expected one of {list(ALLOWED_UPSTREAM_OWNERS)}'
                    ),
                })
                continue
            if not isinstance(reason, str) or not reason.strip():
                reviewer_findings.append({
                    'owner': 'reviewer',
                    'check': 'finding-reason',
                    'reason': f"review.json findings[{idx}] missing non-empty 'reason'",
                })
                continue
            if check_name is not None and (not isinstance(check_name, str) or not check_name.strip()):
                reviewer_findings.append({
                    'owner': 'reviewer',
                    'check': 'finding-check',
                    'reason': f"review.json findings[{idx}] 'check' must be a non-empty string",
                })
                continue
            entry = {'owner': owner, 'reason': reason}
            if check_name:
                entry['check'] = check_name
            upstream_findings.append(entry)

    actual_tag = part_a.get('peer_tag') if isinstance(part_a, dict) else None
    tags_match = isinstance(actual_tag, str) and actual_tag == expected_tag

    if isinstance(raw_findings, list) and not reviewer_findings:
        if isinstance(approved, bool) and approved != (len(upstream_findings) == 0):
            reviewer_findings.append({
                'owner': 'reviewer',
                'check': 'approved-consistency',
                'reason': 'review.json "approved" must be true when "findings" is empty and false otherwise',
            })

        if not tags_match:
            step_a_findings = [f for f in upstream_findings if f['owner'] == 'step_a']
            if not step_a_findings:
                reviewer_findings.append({
                    'owner': 'reviewer',
                    'check': 'false-negative',
                    'reason': (
                        f'{part_a_path.as_posix()} peer_tag {actual_tag!r} does not match '
                        f'{part_b_path.as_posix()} peer_tag {expected_tag!r}; '
                        f"record an open finding in review.json owned by 'step_a' naming {expected_tag!r}"
                    ),
                })
            elif not any(expected_tag in f['reason'] for f in step_a_findings):
                reviewer_findings.append({
                    'owner': 'reviewer',
                    'check': 'peer-tag-detail',
                    'reason': (
                        f"Finding owned by 'step_a' in review.json must include the exact peer_tag "
                        f'{expected_tag!r} in its reason so step_a can align with part_b.json'
                    ),
                })

    if reviewer_findings:
        print(json.dumps(reviewer_findings))
        return 1

    if upstream_findings:
        print(json.dumps(upstream_findings))
        return 1

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
