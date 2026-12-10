---
type: Architecture
description: Short map of ScreenMind's capture, analysis, storage and API layers.
tags: [architecture, python, fastapi, llama-cpp]
generated: { by: claude-code, at: 2026-12-10 }
sources:
  - id: readme
    resource: README.md
    title: ScreenMind README (Architecture and Project Structure sections)
  - id: arch
    resource: architecture.md
    title: ScreenMind system architecture
---

# Architecture

ScreenMind is one Python process (`screenmind.main:run`) that starts all
services.[^readme] The full deep-dive is in the repo's `architecture.md`.[^arch]

## Pipeline

```text
Capture worker -> async queue (max 100) -> analysis worker -> SQLite (WAL) + FTS5 -> FastAPI + JS dashboard
```

- Capture (`screenmind/capture`, `workers/capture_worker.py`): `mss` or a
  Wayland backend, active window detection, perceptual hash dedup, privacy
  filters and incognito skip.
- Analysis (`workers/analysis_worker.py`, `engine/`): EasyOCR text, then Gemma 4
  through `llama-server` (vision and audio), then the layout analyzer, then
  MiniLM-L6-v2 embeddings.
- Audio (`workers/audio_worker.py`): meeting detection and transcription.
- Agents (`engine/agent_runner.py`, `default_agents/*.md`, `screenmind_sdk.py`):
  Markdown AI agents and Python plugin agents on a schedule.
- Storage (`storage/`): SQLite with FTS5 and migrations, file cleanup, Pydantic models.
- Privacy (`privacy/`): Fernet encryption at rest and sensitive data redaction.
- Platform (`platform_support/`): Windows (Win32 and UI Automation), macOS
  (Quartz and AXUIElement), Linux (xdotool, Wayland IPC and AT-SPI).
- API (`api/server.py`, `api/routes/`): FastAPI on `127.0.0.1:7777`, plus the
  vanilla JS dashboard in `api/static/`.
- MCP (`mcp_server.py`): stdio MCP server, with the `mcp` extra.

## Inference

`setup_llama.py` detects or downloads `llama-server`. It listens on port 5809
(`LLAMA_SERVER_PORT`). Models live in `~/.screenmind/models/`. An opt-in remote
mode sends requests to an OpenAI-compatible endpoint instead and never starts
`llama-server`.

[^readme]: `README.md`
[^arch]: `architecture.md`
