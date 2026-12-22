# WATCH-010 · Protected Unicode filename deletion

**Watching** · Origin: external review finding (to be triaged) · [Backlog index](README.md)

## What to watch for

A protected file whose name contains Unicode characters may be deleted. Legitimate filenames should never cause data loss, so this violates a core guarantee.

## Condition to address

Review before the next real-project run. Reproduce with a protected file that has a non-ASCII name and confirm whether it is deleted. If it is, fix it, because the data-loss guarantee is not conditional on a run failing first.

## Potential fix (if triggered)

Not yet investigated. Start by checking how paths from `git status` are parsed and quoted (git quotes non-ASCII paths by default) and whether protected-path matching or cleanup uses the quoted form.
