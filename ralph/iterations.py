"""Select an unused revision without treating progress prose as a reservation."""
from pathlib import Path
import re
from ralph.models import load
from evaluation.review import explanation


def next_revision(day,root=Path('.')):
    name=f'day-{day:03}'
    paths=[root/'audit'/sub/name for sub in ('days','candidates','standards/plans')]
    used={int(m[1]) for base in paths if base.exists() for entry in base.iterdir()
          if (m:=re.match(r'^r(\d+)(?:$|[.-])',entry.name))}
    for path in [root/'audit/actions.jsonl',root/'audit/decisions.jsonl']:
        if path.exists():
            import json
            for line in path.read_text().splitlines():
                item=json.loads(line)
                if item.get('day')==day and (m:=re.fullmatch(r'r(\d+)',str(item.get('revision')))):
                    used.add(int(m[1]))
    return 'r'+str(max(used,default=0)+1)
