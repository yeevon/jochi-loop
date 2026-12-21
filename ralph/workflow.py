"""Load, validate, and resolve declarative workflow.json files."""
import json
from pathlib import Path
import re
import string


class Stop(Exception):
    """End the run with a stop reason."""


_PARAM_NAME = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
_PLACEHOLDER_IN_TEXT = re.compile(r'\{([A-Za-z_][A-Za-z0-9_]*)\}')


def _no_duplicate_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f'Duplicate JSON key: {key!r}')
        obj[key] = value
    return obj


def loads_json(text):
    """Parse JSON while rejecting duplicate object keys."""
    return json.loads(text, object_pairs_hook=_no_duplicate_keys)


def load_json(path):
    """Read and parse a UTF-8 JSON file, rejecting duplicate keys."""
    return loads_json(Path(path).read_text(encoding='utf-8'))


