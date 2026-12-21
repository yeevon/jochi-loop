"""External Ralph loop. Start one fresh Codex run per pass and decide continuation from the checks."""
import argparse
from datetime import datetime, timezone
from fnmatch import fnmatch
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from evaluation import preflight, stage
from evaluation.review import explanation
from ralph.models import load

STATE = Path('ralph/state.json')
PROGRESS = Path('ralph/progress.md')
RUNS = Path('ralph/runs')
RUNNER_OWNED = (str(STATE), str(PROGRESS), str(RUNS)+'/*')
PROTECTED = ('evaluation/*', 'ralph/*', 'tests/*', 'tools/*', '.agents/*')
REVIEWED = (1, 2, 3, 4, 5)


class Stop(Exception):
    """End the run with a stop reason."""


def failure_id(findings):
    """Stable across order. Changes when any finding is fixed or added."""
    pairs = sorted({(f['owner'], f['check']) for f in findings})
    return hashlib.sha256(json.dumps(pairs).encode()).hexdigest()[:12]


def codex_home():
    return Path(os.environ.get('CODEX_HOME', Path.home()/'.codex'))
