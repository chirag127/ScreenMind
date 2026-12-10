# ScreenMind (fork) agent guide

ScreenMind is a privacy-first screen activity journal in Python. It captures
screenshots, runs OCR and Gemma 4 (through llama.cpp's `llama-server`) on them,
stores results in SQLite with FTS5, and serves a FastAPI dashboard at
`http://127.0.0.1:7777`.

This is the `chirag127/ScreenMind` fork of `ayushh0110/ScreenMind`. Work on the
fork's `main` branch. Upstream PRs use a short-lived branch cut from
`upstream/main`. Keep this file and `okf/` fork-only; never send them upstream.

## Layout

- `screenmind/` the package. The entry point is `screenmind.main:run` (CLI `screenmind`).
- `screenmind/capture`, `engine`, `workers`, `storage`, `privacy`, `api` are the main layers.
- `screenmind/api/static/js/*.js` is the vanilla JS dashboard.
- `tests/` the pytest suite (about 39 files).
- `architecture.md` is the upstream deep-dive on threading, caching and search.

## Setup

Create the virtual environment outside the repo. A `.venv` inside the repo
breaks `tests/test_logging_conventions.py`.

```bash
python -m venv "$LOCALAPPDATA/venvs/screenmind"
"$LOCALAPPDATA/venvs/screenmind/Scripts/python.exe" -m pip install -r requirements-test.txt -e .
```

`requirements-test.txt` is the light CI set (no PyTorch or EasyOCR). For the full
app use `pip install -e ".[ai,dev]"`.

## Commands (same as `.github/workflows/ci.yml`)

There is no build step for development. Run these from the repo root with the
venv's Python.

Test:

```bash
python -m pytest -q
```

Healthy output (verified 2026-12-10 after the upstream 0.3.0 sync, Python 3.11):

```text
986 passed, 6 skipped, 1 warning in 32.80s
```

Lint (no bare `print()` in source):

```bash
python -m flake8 --jobs=1 --select=T201 --exclude=tests/,screenmind/ui/overlay.py,screenmind/setup_llama.py,screenmind/setup_wizard.py .
```

Healthy output is no output and exit code 0. Keep `--jobs=1` on this machine:
with 64 CPUs, flake8's multiprocessing pool crashes on Windows
("need at most 63 handles").

JavaScript syntax check:

```bash
for f in screenmind/api/static/js/*.js; do node --check "$f"; done
```

Healthy output is no output.

Release build (PyPI, on `v*` tags only, see `.github/workflows/publish.yml`):

```bash
python -m pip install build && python -m build
```

The tag must match `__version__` in `screenmind/__init__.py`. In this fork the
publish job is skipped: only upstream has a PyPI trusted publisher.

## Constraints

- Python 3.10 or newer. CI runs on `windows-latest` with Python 3.10 and Node 20.
- Never commit screenshots, captured screen text, models or `.env`.
- Use `logging`, not `print()`, in package code (enforced by flake8 T201 and
  `tests/test_logging_conventions.py`).
- Do not auto-format this fork. Keep diffs to the intended change.
- Remote model mode is opt-in and sends data off the device. Keep it off by default.

## Knowledge

Read `okf/index.md` for fork notes: commands, architecture and local run gotchas.
