"""External Ralph loop. Start one fresh agent session per pass and decide continuation from external checks."""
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

from ralph.workflow import Stop, load_json


def failure_id(findings):
    """Stable across order. Changes when any finding is fixed or added."""
    pairs = sorted({(f['owner'], f['check']) for f in findings})
    return hashlib.sha256(json.dumps(pairs).encode()).hexdigest()[:12]


class Runner:
    def __init__(self, root, *, codex='codex', limit=20, resume=False, timeout=3600, out=print):
        self.root = Path(root).resolve()
        self.codex = codex
        self.limit = limit
        self.resume = resume
        self.timeout = timeout
        self.out = out

    def invoke(self, text, label):
        """One fresh, non-resumed Codex session. Its final message is kept for the record only."""
        with tempfile.TemporaryDirectory() as tmp:
            last = Path(tmp) / 'last.md'
            command = [self.codex, 'exec', '-C', str(self.root), '-s', 'workspace-write', '-o', str(last), '-']
            try:
                subprocess.run(command, input=text, text=True, cwd=self.root, timeout=self.timeout,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except subprocess.TimeoutExpired:
                self.out(f'{label} timed out after {self.timeout}s')
            return last.read_text(encoding='utf-8') if last.is_file() else ''
