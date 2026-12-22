# STORY-047 · Add working-copy lifecycle and change detection to `ralph/workspace.py`

**Implemented** · Depends on: [STORY-046](STORY-046.md) · [Feature 04](../FEATURE.md)

Provide the workdir-parameterized building blocks for isolated working copies, tested directly in `tests/test_workspace.py`. Nothing in `Runner` uses them yet.

## Acceptance criteria

- `create_copy(root, base, run_id, step_id)` runs `git worktree add --detach <path> <base>` into a new directory under the system temp dir named `ralph-<run_id>-<step_id>-*` (outside the target repo, so the main tree's `git status` never sees it) and returns its path.
- `remove_copy(root, path)` runs `git worktree remove --force` and deletes the directory if anything is left; it is safe to call twice and on a path that was never fully created.
- `prune_copies(root)` runs `git worktree prune` and removes any registered worktree whose path matches the `ralph-*` temp naming, so copies orphaned by a killed runner are cleaned up at the next `start()`.
- `changes_since(workdir, base)` returns every path changed relative to `base`, combining `git diff --name-only -z <base>` (catching edits the agent committed inside the copy) with untracked files from `git status --porcelain=v1 -z -uall`, and keeping rename originals as `changed_paths` does. It also returns whether the copy's `HEAD` moved off `base`.
- `copy_back(copy, root, paths)` mirrors each given path from the copy into the main tree: writes the file (a symlink is copied as a link, never followed), creates parent directories, or deletes the main-tree file when the path is gone in the copy. It rejects any path that is absolute or contains `..`.
- No function prints; all raise `Stop` on git failure with the failing command in the message.

## Review case

`tests/test_workspace.py` creates a disposable repo, makes a copy at a commit, and verifies: the copy is detached at `base`; the main tree's `git status` stays clean; `changes_since` reports modified, added, deleted, renamed, and committed-in-copy paths and the moved-`HEAD` flag; `copy_back` handles write, nested create, delete, and symlink, and refuses `..`; `remove_copy` is idempotent; `prune_copies` removes a registered copy whose directory was deleted and one left behind after a simulated crash.
