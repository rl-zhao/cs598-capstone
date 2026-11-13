"""Resolve CLI inference controls without importing an SDK or reading clinical data.

These are requested settings, not a guarantee that a hosted backend honors them.
Legacy preset dictionaries are copied, never mutated: saved runs pin their bytes.
"""

from __future__ import annotations

from copy import deepcopy
import math
from typing import Any, Mapping

# Model-specific request options sent as ``extra_body``.
# GLM-5.3 always thinks; ``reasoning_effort`` only sets the budget: "low", "high" or "max" (the
# default when omitted or given any other value, such as "none" or "minimal"). Lumen ignores
# "thinking". "glm-low" is the smallest budget and what all runs so far used; its dict is pinned in
# their manifests, so leave it unchanged. ``clear_thinking`` only affects multi-turn chats; pass
# clear_thinking=true if a prompt condition ever sends earlier assistant turns back.
REASONING_OPTIONS = {
    "glm-low": {"thinking": {"type": "enabled"}, "reasoning_effort": "low"},
    "glm-high": {"reasoning_effort": "high"},
    "none": None,  # send nothing: the model's default (GLM-5.3: max)
}


def _in_range(name: str, value: float, minimum: float, maximum: float, *, open_min: bool = False) -> None:
    inside = minimum < value <= maximum if open_min else minimum <= value <= maximum
    if not math.isfinite(value) or not inside:
        boundary = "greater than" if open_min else "at least"
        raise ValueError(f"{name} must be finite, {boundary} {minimum}, and at most {maximum}")


def resolve_inference_settings(
    model: str,
    *,
    reasoning: str = "auto",
    reasoning_effort: str | None = None,
    reasoning_effort_location: str = "request",
    thinking: str | None = None,
    clear_thinking: bool | None = None,
    enable_thinking: bool | None = None,
    temperature: float = 0,
    top_p: float | None = None,
    top_k: int | None = None,
    presence_penalty: float | None = None,
    seed: int | None = None,
) -> dict[str, Any]:
    """Explicit controls override the preset; unspecified controls stay unspecified.

    ``none`` is the historical preset meaning "send no preset", NOT thinking off.
    ``default`` removes an effort/thinking override and restores the server default.
    """
    model_id = model.lower().rsplit("/", 1)[-1]
    is_glm = model_id in {"glm", "glm-5.3"}
    is_deepseek = model_id.startswith("deepseek")
    if reasoning == "auto":
        reasoning = "glm-low" if is_glm else "none"
    if reasoning not in REASONING_OPTIONS:
        raise ValueError("Unknown reasoning preset")
    if reasoning_effort_location not in {"request", "chat-template"}:
        raise ValueError("Reasoning effort location must be request or chat-template")
    if reasoning_effort_location != "request" and reasoning_effort is None:
        raise ValueError("--reasoning-effort-location requires --reasoning-effort")
    if thinking not in {None, "default", "enabled", "disabled"}:
        raise ValueError("Thinking must be default, enabled, or disabled")
    if is_glm and thinking == "disabled":
        raise ValueError("GLM-5.3 always thinks; use --reasoning-effort low instead of --thinking disabled")
    if clear_thinking is not None and not is_glm:
        raise ValueError("--clear-thinking / --no-clear-thinking are GLM-5.3 chat-template controls")
    _in_range("Temperature", temperature, 0, 2)
    if top_p is not None:
        _in_range("Top-p", top_p, 0, 1, open_min=True)
    if top_k is not None and (isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1):
        raise ValueError("Top-k must be a positive integer")
    if seed is not None and (isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 2**32 - 1):
        raise ValueError("Seed must be an integer between 0 and 4294967295")

    body = deepcopy(REASONING_OPTIONS[reasoning]) or {}
    if reasoning_effort is not None:
        effort: str | int = reasoning_effort.lower()
        if effort != "default":
            if is_glm:
                if effort not in {"low", "high", "max"}:
                    raise ValueError("GLM-5.3 effort must be low, high, max, or default")
            elif effort.isdigit():
                if not is_deepseek or not 1 <= int(effort) <= 100:
                    raise ValueError("Numeric effort is supported here only for DeepSeek, in the range 1-100")
                effort = int(effort)
            elif effort not in {"low", "medium", "high", "max"}:
                raise ValueError("Effort must be low, medium, high, max, default, or a DeepSeek integer 1-100")
        body.pop("reasoning_effort", None)
        if effort != "default":
            if reasoning_effort_location == "request":
                body["reasoning_effort"] = effort
            else:
                body.setdefault("chat_template_kwargs", {})["reasoning_effort"] = effort
    if thinking is not None:
        body.pop("thinking", None)
        if thinking != "default":
            body["thinking"] = {"type": thinking}
    if clear_thinking is not None:
        body.setdefault("chat_template_kwargs", {})["clear_thinking"] = clear_thinking
    if enable_thinking is not None:
        # Nemotron and Qwen-style chat templates switch reasoning on or off with this flag.
        if is_glm or thinking is not None:
            raise ValueError("--enable-thinking is a chat-template switch; do not combine it with GLM or --thinking")
        body.setdefault("chat_template_kwargs", {})["enable_thinking"] = enable_thinking
    if top_k is not None:
        body["top_k"] = top_k
    if presence_penalty is not None:
        # Sent through extra_body (merged into the request JSON); Qwen3.6's thinking-mode recommendation uses it.
        _in_range("Presence penalty", presence_penalty, -2, 2)
        body["presence_penalty"] = presence_penalty
    effective_effort = body.get("reasoning_effort")
    if effective_effort is None:
        effective_effort = body.get("chat_template_kwargs", {}).get("reasoning_effort")
    if thinking == "disabled" and effective_effort is not None:
        raise ValueError("Do not combine --thinking disabled with an explicit reasoning effort")

    # Keep the legacy schema exactly when no new controls are selected.
    settings: dict[str, Any] = {"reasoning": reasoning, "extra_body": body or None, "temperature": temperature}
    if top_p is not None:
        settings["top_p"] = top_p
    if seed is not None:
        settings["seed"] = seed
    return settings


def request_kwargs(settings: Mapping[str, Any], max_tokens: int) -> dict[str, Any]:
    """The one shared path for originals, truncation retries, and optional reruns."""
    return {**{key: deepcopy(settings[key]) for key in ("temperature", "top_p", "seed", "extra_body")
               if key in settings}, "max_tokens": max_tokens}


def retry_settings(settings: Mapping[str, Any], max_tokens: int) -> dict[str, Any]:
    """Pin all controls while retaining compatibility with existing retry manifests."""
    policy = {**deepcopy(dict(settings)), "max_tokens": max_tokens}
    if policy.get("temperature") == 0:
        del policy["temperature"]  # historic policy implied temperature=0
    return policy
