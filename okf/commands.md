---
type: Playbook
description: Build, test and lint commands for the ScreenMind fork, matching CI, with healthy output.
tags: [commands, ci, pytest, flake8]
generated: { by: claude-code, at: 2026-12-10 }
sources:
  - id: ci
    resource: .github/workflows/ci.yml
    title: CI workflow
  - id: publish
    resource: .github/workflows/publish.yml
    title: PyPI publish workflow
---

# Commands

All commands run from the repo root with the Python of a venv kept outside the
repo (for example `%LOCALAPPDATA%\venvs\screenmind`).[^ci]

## Install

```bash
python -m pip install -r requirements-test.txt -e .
```

`requirements-test.txt` skips PyTorch and EasyOCR, which tests mock or skip.

## Test

`python -m pytest -q`. Verified 2026-12-10 on Python 3.11.9 after the upstream
0.3.0 sync: `986 passed, 6 skipped, 1 warning in 32.80s`.

## Lint

- `python -m flake8 --jobs=1 --select=T201 --exclude=tests/,screenmind/ui/overlay.py,screenmind/setup_llama.py,screenmind/setup_wizard.py .`
  exits 0 with no output.
- Gotcha: without `--jobs=1`, flake8 crashes on this 64-CPU Windows machine
  with `ValueError: need at most 63 handles`. CI runners have fewer CPUs, so
  CI omits the flag.
- `node --check` on each `screenmind/api/static/js/*.js` file. No output means pass.

## Build

`python -m build` makes the sdist and wheel. Publishing runs only on `v*` tags,
and the tag must equal `__version__` in `screenmind/__init__.py` (0.3.0 on
2026-12-10). The publish job runs only in the upstream repo, because only it
has a PyPI trusted publisher; fork tag pushes skip it.[^publish]

## Gotcha

A venv breaks when the Python it was made from is removed. On 2026-12-10 the
venv at `%LOCALAPPDATA%\venvs\screenmind` was recreated with
`python -m venv --clear` on Python 3.11 for this reason.

[^ci]: `.github/workflows/ci.yml`
[^publish]: `.github/workflows/publish.yml`
