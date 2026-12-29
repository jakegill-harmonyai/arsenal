"""Ask one question through OpenRouter and return the model's JSON text."""

import json
import logging
import math
import os
import time

import requests

from .answers import Answer

logger = logging.getLogger(__name__)

URL = "https://openrouter.ai/api/v1/chat/completions"
# Decision models weigh named options and return a probability for each.
DECISIONS_URL = "https://openrouter.ai/api/alpha/decisions"
TIMEOUT = 180
ATTEMPTS = 4
RETRYABLE = frozenset({429, 502, 503, 504})
RETRYABLE_TYPES = frozenset({"rate_limit_exceeded", "provider_unavailable", "provider_overloaded", "timeout"})
# These say the model will never answer this input. Every other error says nothing about the input.
REFUSED_TYPES = frozenset({"context_length_exceeded", "content_policy_violation"})


class OpenRouter:
    def __init__(self, key_env: str):
        self.key_env = key_env

    def __call__(self, question: dict, text: str) -> Answer:
        model = question["model"]
        key = os.getenv(self.key_env)
        if not key:
            raise ValueError(f"Set {self.key_env} on the worker to ask {model}")
        url, body = _choice(question, text) if "options" in question else _writing(question, text)
        reason, wait = "", 0.0
        for attempt in range(ATTEMPTS):
            time.sleep(wait)
            wait = 10.0 * 2**attempt
            try:
                response = requests.post(url, headers={"Authorization": f"Bearer {key}"}, json=body, timeout=TIMEOUT)
            except requests.RequestException as error:
                reason = type(error).__name__
                continue
            after = response.headers.get("Retry-After", "").strip()
            wait = float(after) if after.isdigit() else wait
            if response.status_code in RETRYABLE:
                reason = f"status {response.status_code}"
                continue
            if response.status_code == 401:
                raise ValueError(f"OpenRouter does not accept the key in {self.key_env}")
            if not response.ok:
                raise ValueError(f"{model} refused the request with status {response.status_code}. {_message(response)}")
            data = response.json()
            choice = (data.get("choices") or [{}])[0]
            error = data.get("error") or choice.get("error")
            usage = data.get("usage") or {}
            if not error:
                if "options" in question:
                    answer, empty = _probabilities(data), "The model made no choice"
                else:
                    answer = ((choice.get("message") or {}).get("content") or "").strip()
                    empty = f"The model gave no answer. It finished with {choice.get('finish_reason')}"
                return Answer(answer, usage=usage) if answer else Answer(None, empty, usage)
            kind = (error.get("metadata") or {}).get("error_type")
            reason = f"{kind or error.get('code') or 'unknown'}: {error.get('message')}"
            if kind in REFUSED_TYPES:
                return Answer(None, reason, usage)
            if kind is not None and kind not in RETRYABLE_TYPES and error.get("code") not in RETRYABLE:
                raise ValueError(f"{model} did not answer. {reason}")
        # The worker tries the run again later. Every answer so far is saved.
        logger.warning("%s did not answer. %s", model, reason)
        raise TimeoutError(f"{model} did not answer")


def _message(response: requests.Response) -> str:
    try:
        text = str(response.json()["error"]["message"])
    except (ValueError, KeyError, TypeError):
        text = response.text
    return " ".join(text.split())[:300]


def _writing(question: dict, text: str) -> tuple[str, dict]:
    content = [
        # Every question in a run repeats the prompt, and a cached prompt costs a fraction of a new one.
        {"type": "text", "text": question["prompt"], "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": text},
    ]
    return URL, {
        "model": question["model"],
        "messages": [{"role": "user", "content": content}],
        "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": question["schema"]}},
    }


def _choice(question: dict, text: str) -> tuple[str, dict]:
    choice = {"type": "choice", "instructions": question["prompt"], "criteria": question["options"]}
    return DECISIONS_URL, {"model": question["model"], "state": json.loads(text), "questions": {"choice": choice}}


def _probabilities(data: dict) -> str | None:
    """Some models send every option's probability, and others only their pick and its confidence."""
    choice = (data.get("answers") or {}).get("choice") or {}
    weighed = choice.get("probabilities") or {choice.get("choice"): choice.get("confidence")}
    usable = {option: value for option, value in weighed.items() if isinstance(option, str) and isinstance(value, int | float) and math.isfinite(value)}
    return json.dumps(usable) if usable else None
