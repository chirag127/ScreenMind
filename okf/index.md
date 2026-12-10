---
okf_version: "0.3"
title: ScreenMind fork knowledge
description: Repository-local knowledge for the chirag127/ScreenMind fork of ayushh0110/ScreenMind.
---

# ScreenMind fork knowledge

Repository-local durable knowledge lives in this plain Markdown bundle.

- Upstream: `ayushh0110/ScreenMind` (default branch `main`). The fork tracks it.
- Keep this index lean; link focused notes for verified facts, decisions and gotchas.
- Never store secrets, screenshots or captured screen text here.
- Notes on how the owner runs this fork locally live in the owner's private
  workspace knowledge base, not in this public repo.

## Notes

- [commands.md](commands.md): install, test, lint and build commands with healthy output.
- [architecture.md](architecture.md): map of the capture, analysis, storage and API layers.

## Local run (verified 2026-12-08)

- Create the virtual environment outside the repo, for example
  `%LOCALAPPDATA%\venvs\screenmind`. A `.venv` inside the repo breaks
  `tests/test_logging_conventions.py`, which skips `venv` but not `.venv`.
- A dev (editable) install puts `llama-server` in the repo's `llama/` folder,
  which `.gitignore` already covers.
