"""
Unified LLM Client for ScreenMind
Communicates with llama-server (llama.cpp) via OpenAI-compatible API, or —
opt-in, GEMMA_MODE=remote — with a remote OpenAI-compatible endpoint such as
Google's Gemini API. Supports text, vision (images), and audio input.

Inference priority: chat can cancel in-flight analysis via cancel_current_inference().
llama-server frees the GPU slot when the HTTP client disconnects.
"""

import base64
import logging
import threading
import time
from typing import Optional, List

import httpx

from screenmind.config import settings, is_remote_mode

logger = logging.getLogger("screenmind.engine.llm_client")


# Timeout for inference calls (screenshots can take 30-60s on slow hardware)
INFERENCE_TIMEOUT = 300.0
HEALTH_TIMEOUT = 5.0


class InferenceCancelled(Exception):
    """Raised when an in-flight inference is cancelled (e.g., chat pre-emption)."""
    pass


class RemoteModelError(RuntimeError):
    """The remote endpoint returned an error or an unusable reply."""
    pass


# Remote retry policy: transient statuses only, bounded (the analysis worker
# adds its own retries on top, so keep this short).
REMOTE_MAX_ATTEMPTS = 3
REMOTE_RETRY_STATUSES = {408, 429, 500, 502, 503, 504}
REMOTE_MAX_BACKOFF = 60.0

# The llama.cpp "skip thinking" prefill used by fast analysis. A remote API
# can't use it (Gemini thinking can't be turned off) and may reject it.
_NO_THINK_PREFILL = "<think>\n</think>\n"


# ── Cancellation state ──────────────────────────────────────────────────────
# _cancel_event: set by cancel_current_inference(), cleared at start of chat()
# _active_client: the httpx.Client for the in-flight request (closed to abort)
# _client_lock: protects only _active_client reference, never blocks requests
_cancel_event = threading.Event()
_active_client: Optional[httpx.Client] = None
_client_lock = threading.Lock()


def cancel_current_inference():
    """
    Cancel any in-flight inference request. Safe to call anytime.

    Sets the cancel flag and closes the active HTTP client, which causes
    llama-server to free the GPU slot immediately. The caller (analysis worker)
    will receive an InferenceCancelled or httpx exception and should re-queue.

    Mainly beneficial for merged/accurate mode (~76s). In fast mode (~12s),
    the analysis may finish before cancellation propagates.
    """
    _cancel_event.set()
    with _client_lock:
        if _active_client:
            try:
                _active_client.close()
            except Exception:
                pass  # Already closed or errored — fine
    logger.info("Inference cancelled (chat priority)")


def has_slot_endpoint() -> bool:
    """True when the backend is llama-server, which exposes /slots."""
    return not is_remote_mode()


def is_inference_active() -> bool:
    """Check if an inference request is currently in-flight."""
    with _client_lock:
        return _active_client is not None


def _base_url() -> str:
    if is_remote_mode():
        return settings.remote_chat_base
    return settings.llama_server_host.rstrip("/")


def _remote_headers() -> dict:
    key = settings.remote_key
    return {"Authorization": f"Bearer {key}"} if key else {}


def _backoff_wait(seconds: float) -> bool:
    """Sleep before a retry. Returns True if inference was cancelled meanwhile."""
    return _cancel_event.wait(seconds)


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    """Honour Retry-After (seconds) when present, else exponential backoff with jitter."""
    header = response.headers.get("retry-after")
    if header:
        try:
            return min(max(float(header), 0.0), REMOTE_MAX_BACKOFF)
        except ValueError:
            pass  # HTTP-date form — fall back to backoff
    import random
    return min(2.0 ** attempt + random.uniform(0, 1), REMOTE_MAX_BACKOFF)


def _remote_error(response: httpx.Response) -> RemoteModelError:
    """A clear error from an HTTP failure. Never includes the key (it's a header)."""
    detail = ""
    try:
        body = response.json()
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict):
            detail = str(err.get("message") or err.get("status") or "")
        elif isinstance(body, list) and body and isinstance(body[0], dict):
            detail = str((body[0].get("error") or {}).get("message", ""))
    except Exception:
        detail = (response.text or "")[:200]
    return RemoteModelError(
        f"Remote model at {settings.remote_host} returned HTTP {response.status_code}"
        + (f": {detail}" if detail else "")
    )


def _remote_payload(payload: dict, model: Optional[str]) -> dict:
    """Adapt a llama-server payload for a remote OpenAI-compatible API."""
    messages = payload["messages"]
    if (messages and messages[-1].get("role") == "assistant"
            and messages[-1].get("content") == _NO_THINK_PREFILL):
        messages = messages[:-1]
    out = {
        "model": model or settings.remote_model,
        "messages": messages,
        "temperature": payload["temperature"],
        "max_tokens": payload["max_tokens"],
    }
    if settings.remote_reasoning_effort:
        out["reasoning_effort"] = settings.remote_reasoning_effort
    return out


def _remote_content(data: dict) -> str:
    try:
        choice = data["choices"][0]
        content = choice["message"].get("content")
    except (KeyError, IndexError, TypeError, AttributeError) as e:
        raise RemoteModelError(f"Remote model returned an unexpected reply: {e}") from e
    if content is None:
        reason = choice.get("finish_reason") or "unknown"
        raise RemoteModelError(f"Remote model returned no text (finish_reason: {reason})")
    return content


def chat(
    messages: list,
    temperature: float = 0.1,
    max_tokens: int = 1024,
    timeout: float = INFERENCE_TIMEOUT,
    model: Optional[str] = None,
) -> str:
    """
    Send a chat completion request to llama-server (or the remote endpoint).

    Messages follow OpenAI format:
    [{"role": "user", "content": "text"}]
    or multimodal:
    [{"role": "user", "content": [
        {"type": "text", "text": "..."},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,..."}},
    ]}]

    Raises InferenceCancelled if cancel_current_inference() is called during request.
    In remote mode raises RemoteModelError on HTTP errors (after bounded
    retries on 408/429/5xx) or an empty reply. `model` overrides the remote
    model name (ignored by llama-server).
    Returns the assistant's response text.
    """
    global _active_client

    # Clear cancel flag at start of every request — prevents stale cancellation
    # from a previous cancel_current_inference() call that had nothing to cancel
    _cancel_event.clear()

    payload = {
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        # Reuse the KV cache for the shared prompt prefix (system prompt,
        # analysis instructions) instead of re-processing it every request.
        # Recent llama-server builds default to this; older or external
        # servers may not. This is the only HTTP path to llama-server —
        # generate(), chat_with_images() and transcribe_audio() all call chat().
        "cache_prompt": True,
    }
    # A remote OpenAI-compatible server (LLAMA_SERVER_HOST pointing at a proxy)
    # needs a model name and may need a key; llama-server needs neither.
    if settings.llm_model:
        payload["model"] = settings.llm_model
    headers = {"Authorization": f"Bearer {settings.llm_api_key}"} if settings.llm_api_key else {}

    if is_remote_mode():
        return _chat_remote(_remote_payload(payload, model), timeout)

    url = f"{_base_url()}/v1/chat/completions"

    # Create a dedicated client for this request so it can be closed independently
    client = httpx.Client(timeout=timeout)
    with _client_lock:
        _active_client = client

    try:
        response = client.post(url, json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()
        return data["choices"][0]["message"]["content"]
    except Exception as e:
        # Check if this was a cancellation (flag set + connection error)
        if _cancel_event.is_set():
            raise InferenceCancelled("Inference cancelled for chat priority") from e
        raise
    finally:
        with _client_lock:
            if _active_client is client:
                _active_client = None
        try:
            client.close()
        except Exception:
            pass


def _chat_remote(payload: dict, timeout: float) -> str:
    """POST to <remote base>/chat/completions with bounded retry.

    Each attempt uses its own client registered as _active_client, so
    cancel_current_inference() aborts an in-flight request or a backoff wait.
    """
    global _active_client
    url = f"{settings.remote_chat_base}/chat/completions"
    headers = _remote_headers()

    for attempt in range(1, REMOTE_MAX_ATTEMPTS + 1):
        client = httpx.Client(timeout=timeout)
        with _client_lock:
            _active_client = client
        try:
            response = client.post(url, json=payload, headers=headers)
        except Exception as e:
            if _cancel_event.is_set():
                raise InferenceCancelled("Inference cancelled for chat priority") from e
            raise
        finally:
            with _client_lock:
                if _active_client is client:
                    _active_client = None
            try:
                client.close()
            except Exception:
                pass

        if response.status_code < 400:
            try:
                data = response.json()
            except ValueError as e:
                raise RemoteModelError("Remote model returned a non-JSON reply") from e
            return _remote_content(data)

        if response.status_code not in REMOTE_RETRY_STATUSES or attempt == REMOTE_MAX_ATTEMPTS:
            raise _remote_error(response)

        delay = _retry_delay(response, attempt)
        logger.warning(
            f"Remote model HTTP {response.status_code}, retry {attempt}/{REMOTE_MAX_ATTEMPTS - 1} in {delay:.1f}s"
        )
        if _backoff_wait(delay):
            raise InferenceCancelled("Inference cancelled for chat priority")

    raise RemoteModelError("Remote model request failed")  # unreachable


def chat_with_images(
    prompt: str,
    images: List[bytes],
    system: Optional[str] = None,
    temperature: float = 0.1,
    max_tokens: int = 1024,
    timeout: float = INFERENCE_TIMEOUT,
) -> str:
    """
    Chat with image inputs. Convenience wrapper for vision calls.

    Args:
        prompt: User text prompt
        images: List of JPEG image bytes
        system: Optional system message
        temperature: Sampling temperature
        max_tokens: Max response tokens
    """
    content = [{"type": "text", "text": prompt}]
    for img_bytes in images:
        b64 = base64.b64encode(img_bytes).decode()
        content.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
        })

    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": content})

    return chat(messages, temperature=temperature, max_tokens=max_tokens, timeout=timeout)


def transcribe_audio(
    audio_bytes: bytes,
    prompt: str = "Transcribe this audio accurately. Output only the transcription, nothing else.",
    audio_format: str = "wav",
    temperature: float = 0.1,
    max_tokens: int = 1024,
    timeout: float = INFERENCE_TIMEOUT,
) -> str:
    """
    Transcribe audio using Gemma 4's native audio encoder.

    Args:
        audio_bytes: Raw audio file bytes (WAV format recommended)
        prompt: Instruction for the model
        audio_format: Audio format (wav, mp3, etc.)
        temperature: Sampling temperature
        max_tokens: Max response tokens

    Raises:
        ValueError: If the active model doesn't support audio input.
    """
    # Guard: check if active model supports audio
    from screenmind.engine import model_manager
    remote = is_remote_mode()
    if not model_manager.is_audio_capable():
        if remote:
            raise ValueError(
                f"Remote model '{settings.remote_audio_model or settings.remote_model}' does not "
                f"support audio input (REMOTE_AUDIO=false)."
            )
        active = model_manager.get_active_model() or "unknown"
        raise ValueError(
            f"Model '{active}' does not support audio input. "
            f"Switch to Gemma 4 E2B or E4B for voice memo and meeting transcription."
        )

    b64_audio = base64.b64encode(audio_bytes).decode()

    messages = [{
        "role": "user",
        "content": [
            {"type": "text", "text": prompt},
            {"type": "input_audio", "input_audio": {"data": b64_audio, "format": audio_format}},
        ],
    }]

    result = chat(messages, temperature=temperature, max_tokens=max_tokens, timeout=timeout,
                  model=(settings.remote_audio_model if remote else None))

    # Strip Gemma's <unusedN> garbage tokens — these appear when the audio
    # encoder can't parse the input (too short, silence, noise)
    import re
    result = re.sub(r'<unused\d+>', '', result).strip()

    return result


def generate(
    prompt: str,
    temperature: float = 0.3,
    max_tokens: int = 1024,
    timeout: float = INFERENCE_TIMEOUT,
) -> str:
    """
    Simple text generation (no conversation history).
    Replaces ollama client.generate().
    """
    messages = [{"role": "user", "content": prompt}]
    return chat(messages, temperature=temperature, max_tokens=max_tokens, timeout=timeout)


def remote_probe() -> str:
    """Cheap remote check: GET <base>/models with the key.

    Returns "ok", "auth_error" (401/403) or "unreachable". Only the status
    code is checked — the body shape differs between providers.
    """
    try:
        r = httpx.get(f"{settings.remote_chat_base}/models",
                      headers=_remote_headers(), timeout=HEALTH_TIMEOUT)
    except Exception as e:
        logger.debug(f"Remote probe failed: {type(e).__name__}")
        return "unreachable"
    if r.status_code == 200:
        return "ok"
    if r.status_code in (401, 403):
        return "auth_error"
    return "unreachable"


def is_available() -> bool:
    """Check if llama-server (or the remote endpoint) is reachable and healthy."""
    if is_remote_mode():
        return remote_probe() == "ok"
    try:
        url = f"{_base_url()}/health"
        response = httpx.get(url, timeout=HEALTH_TIMEOUT)
        return response.status_code == 200
    except Exception:
        return False


def get_server_status() -> dict:
    """Get detailed server status."""
    if is_remote_mode():
        state = remote_probe()
        return {"status": "ok" if state == "ok" else state,
                "detail": f"remote endpoint {settings.remote_host}"}
    try:
        url = f"{_base_url()}/health"
        response = httpx.get(url, timeout=HEALTH_TIMEOUT)
        if response.status_code == 200:
            return {"status": "ok", "detail": response.json() if response.text else {}}
        return {"status": "error", "detail": f"HTTP {response.status_code}"}
    except httpx.ConnectError:
        return {"status": "unreachable", "detail": "Cannot connect to llama-server"}
    except Exception as e:
        return {"status": "error", "detail": str(e)}
