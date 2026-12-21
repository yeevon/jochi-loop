"""Validate out/<item>/summary.md against out/<item>/spec.json and emit JSON findings on failure."""
import json
from pathlib import Path
import sys


def main():
    spec_path = Path(sys.argv[1])
    summary_path = Path(sys.argv[2])
    findings = []

    if not spec_path.is_file():
        print(json.dumps([{
            'owner': 'summary',
            'check': 'spec-exists',
            'reason': f'Missing upstream spec {spec_path.as_posix()}',
        }]))
        return 1

    if not summary_path.is_file():
        print(json.dumps([{
            'owner': 'summary',
            'check': 'exists',
            'reason': f'Missing summary file {summary_path.as_posix()}',
        }]))
        return 1

    spec = json.loads(spec_path.read_text(encoding='utf-8'))
    text = summary_path.read_text(encoding='utf-8')
    lines = [line.strip() for line in text.splitlines() if line.strip()]

    expected_heading = f"# {spec['item']}"
    if not lines or lines[0] != expected_heading:
        findings.append({
            'owner': 'summary',
            'check': 'heading',
            'reason': f'First non-empty line must be {expected_heading!r}',
        })

    if spec['purpose'].strip() not in text:
        findings.append({
            'owner': 'summary',
            'check': 'purpose',
            'reason': 'Summary must include the exact purpose sentence from spec.json',
        })

    missing_features = [feat for feat in spec['features'] if feat not in text]
    if missing_features:
        findings.append({
            'owner': 'summary',
            'check': 'features',
            'reason': 'Summary is missing feature(s) from spec.json: ' + ', '.join(missing_features),
        })

    if findings:
        print(json.dumps(findings))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
