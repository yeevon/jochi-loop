"""Child processes the runner can always stop completely.

An agent session or a check runs in its own process group. The whole group is killed when the
command exits, times out, or the run is asked to stop, so nothing it started (a test runner, a
background job) keeps writing after the runner has moved on.

A check an agent runs through `--run-check` gets a group of its own, so `--run-check` can bound it
with the check timeout. It records that group in the folder the runner names in `JOCHI_GROUPS`, and
the runner kills every recorded group when the agent session ends, so the check cannot outlive the
session either.
"""
import os
from pathlib import Path
import signal
import subprocess
import time

POLL_SECONDS = 0.2
# After the group is killed, wait this long for output pipes to close. A process that left the
# group on purpose can hold them open; it is outside what the runner supports stopping.
DRAIN_SECONDS = 5


class Cancelled(Exception):
    """The run was asked to stop while the process ran; the process group was killed."""


def run_group(command, *, timeout, should_stop, input=None, capture=True, on_start=None, **kwargs):
    """Run `command` in a new process group and return a CompletedProcess.

    With `capture` the output is returned as text; without it the command writes to this process's
    stdout and stderr. `on_start(pid)` is called once the group exists (its id is `pid`).
    Raises subprocess.TimeoutExpired (with any partial output) after `timeout` seconds, and
    Cancelled as soon as `should_stop()` is true; either way the whole group is killed first.
    """
    stdin = subprocess.PIPE if input is not None else kwargs.pop('stdin', None)
    pipe = subprocess.PIPE if capture else None
    process = subprocess.Popen(
        command, stdin=stdin, stdout=pipe, stderr=pipe, text=True, start_new_session=True, **kwargs,
    )
    if on_start is not None:
        on_start(process.pid)
    deadline = time.monotonic() + timeout
    pending_input = input
    while True:
        try:
            # Retrying communicate after a timeout keeps all output read so far; input goes only to the first call.
            wait = max(0, min(POLL_SECONDS, deadline - time.monotonic()))
            stdout, stderr = process.communicate(pending_input, timeout=wait)
            _signal_group(process)  # background jobs the command left behind
            return subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)
        except subprocess.TimeoutExpired:
            pending_input = None
            if should_stop():
                _kill_group(process)
                raise Cancelled() from None
            if time.monotonic() >= deadline:
                stdout, stderr = _kill_group(process)
                raise subprocess.TimeoutExpired(process.args, timeout, output=stdout, stderr=stderr) from None


def _signal_group(process):
    kill_group(process.pid)


def kill_group(group_id):
    try:
        os.killpg(group_id, signal.SIGKILL)
    except ProcessLookupError:
        pass  # every process in the group has already exited: nothing left to stop


def kill_recorded_groups(folder):
    """Kill every process group recorded in `folder` (one file per group, named by its id)."""
    for entry in sorted(Path(folder).iterdir()) if Path(folder).is_dir() else []:
        kill_group(int(entry.name))
        entry.unlink(missing_ok=True)


def _kill_group(process):
    """Kill the process group; return whatever output can still be read."""
    _signal_group(process)
    try:
        return process.communicate(timeout=DRAIN_SECONDS)
    except subprocess.TimeoutExpired:
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                stream.close()
        process.wait()
        return '', ''
