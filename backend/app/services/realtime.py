"""OpenAI Realtime API: mint a short-lived client secret for one browser voice session.

The browser connects to OpenAI over WebRTC with this secret (POST the SDP offer to SDP_URL). The API key stays here.
"""

import hashlib

import httpx

from app.core.config import get_settings

SECRETS_URL = "https://api.openai.com/v1/realtime/client_secrets"
SDP_URL = "https://api.openai.com/v1/realtime/calls"


def enabled() -> bool:
    return bool(get_settings().openai_api_key.strip())


async def mint(*, instructions: str, tools: list[dict], user_id: int) -> dict:
    """Returns {"client_secret", "expires_at", "model", "sdp_url"}. Raises RuntimeError with a short reason."""
    cfg = get_settings()
    if not enabled():
        raise RuntimeError("Talking needs an OpenAI key (OPENAI_API_KEY)")
    body = {
        "expires_after": {"anchor": "created_at", "seconds": 120},  # only has to survive the connect
        "session": {
            "type": "realtime",
            "model": cfg.realtime_model,
            "instructions": instructions,
            "audio": {
                # semantic_vad waits until the thought is finished: explanations have pauses
                "input": {
                    "turn_detection": {"type": "semantic_vad", "eagerness": "low"},
                    # a live transcript of the student's words, streamed into the chat while they speak
                    "transcription": {"model": "gpt-4o-mini-transcribe"},
                },
                "output": {"voice": cfg.realtime_voice},
            },
            "tools": tools,
            "tool_choice": "auto",
        },
    }
    headers = {
        "Authorization": f"Bearer {cfg.openai_api_key.strip()}",
        # a stable pseudonym per student, never the name or the e-mail address
        "OpenAI-Safety-Identifier": hashlib.sha256(f"delta-user-{user_id}".encode()).hexdigest()[:32],
    }
    try:
        async with httpx.AsyncClient(timeout=15) as http:
            res = await http.post(SECRETS_URL, json=body, headers=headers)
    except httpx.HTTPError as exc:
        raise RuntimeError("OpenAI is not reachable right now") from exc
    if res.status_code >= 400:
        try:
            reason = res.json()["error"]["message"]
        except Exception:
            reason = res.text[:200]
        raise RuntimeError(f"OpenAI refused the voice session: {reason}")
    data = res.json()
    return {
        "client_secret": data["value"],
        "expires_at": data.get("expires_at"),
        "model": cfg.realtime_model,
        "sdp_url": SDP_URL,
    }
