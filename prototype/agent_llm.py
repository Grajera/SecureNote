"""Model provider interface: one chat call, one JSON answer, explicit failure.

The agents and orchestrator never talk to a model directly — they ask a
provider for a response that matches a requested JSON schema. Providers:

- ScriptedModelProvider: deterministic canned responses for tests only.
  real_inference=False is reported honestly; it can never serve as evidence
  that the system "reasoned".
- OpenAICompatibleProvider: any /v1/chat/completions server (Strata,
  llama.cpp server, vLLM, ...). Structured-output support varies wildly
  between compatible servers, so json_mode is an explicit capability
  ("schema", "object", or "none") and the response is ALWAYS re-validated
  locally against the requested schema before use.
- OllamaProvider: /api/chat with format=<schema> structured outputs.

No provider retries here; failures surface as ProviderError(kind=...) and
the orchestrator decides what is retriable.
"""

import json
import time
import urllib.error
import urllib.request

from .schemas import SchemaError, validate


class ProviderError(Exception):
    def __init__(self, kind, message):
        super().__init__("%s: %s" % (kind, message))
        self.kind = kind  # timeout | unavailable | http | empty | parse | schema | exhausted


class ModelProvider:
    real_inference = False

    def __init__(self, name, model, capabilities=None):
        self.name = name
        self.model = model
        self.capabilities = dict(capabilities or {})

    def complete(self, *, system, user, schema, timeout=60.0):
        """Return {"data", "model", "usage", "latency_ms"} or raise ProviderError.

        The default contract: the returned data validates against schema.
        """
        raise NotImplementedError


class ScriptedModelProvider(ModelProvider):
    """Replays queued responses in order; validates each against the requested
    schema, so scripted fixtures exercise the same validation path as real
    models. fail_at=<index> injects a ProviderError for resilience tests."""

    def __init__(self, responses, *, name="scripted", fail_at=None, fail_kind="unavailable"):
        super().__init__(name, "scripted-scenario", {"scripted": True, "json_schema": True})
        self.responses = list(responses)
        self.fail_at = fail_at
        self.fail_kind = fail_kind
        self.calls = 0

    def complete(self, *, system, user, schema, timeout=60.0):
        started = time.perf_counter()
        index = self.calls
        self.calls += 1
        if self.fail_at is not None and index == self.fail_at:
            raise ProviderError(self.fail_kind, "scripted provider failure injected at call %d" % index)
        if index >= len(self.responses):
            raise ProviderError("exhausted", "scripted provider ran out of queued responses")
        data = self.responses[index]
        try:
            validate(data, schema, "response")
        except SchemaError as error:
            raise ProviderError("schema", str(error)) from error
        return {
            "data": data,
            "model": self.model,
            "usage": None,
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        }


def http_json(url, payload, timeout, headers=None):
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, allow_nan=False).encode("utf-8"),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read(8 * 1024 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise ProviderError("http", "server returned HTTP %d" % error.code) from error
    except urllib.error.URLError as error:
        reason = getattr(error, "reason", error)
        if isinstance(reason, TimeoutError):
            raise ProviderError("timeout", "request timed out") from error
        raise ProviderError("unavailable", str(reason)) from error
    except (TimeoutError, OSError) as error:
        raise ProviderError("timeout", str(error)) from error


class OpenAICompatibleProvider(ModelProvider):
    """POST /v1/chat/completions. json_mode selects how JSON is requested:
    "schema" (response_format json_schema, strict), "object" (json_object),
    or "none" (instruction-only; the text is still parsed as JSON and
    schema-validated locally). Usage is included when the server reports it."""

    def __init__(self, base_url, model, *, json_mode="object", api_key_env=None,
                 temperature=0.0, max_tokens=700):
        import os

        super().__init__(
            "openai-compatible",
            model,
            {
                "json_schema": json_mode == "schema",
                "json_object": json_mode in ("schema", "object"),
                "usage": True,
            },
        )
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.json_mode = json_mode
        self.api_key = os.environ.get(api_key_env) if api_key_env else None
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.real_inference = True

    def complete(self, *, system, user, schema, timeout=60.0):
        payload = {
            "model": self.model,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if self.json_mode == "schema":
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "agent_response", "strict": True, "schema": schema},
            }
        elif self.json_mode == "object":
            payload["response_format"] = {"type": "json_object"}
        headers = {}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        started = time.perf_counter()
        body = http_json(self.base_url + "/v1/chat/completions", payload, timeout, headers)
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise ProviderError("empty", "malformed completion envelope") from error
        return self._parse(content, body, schema, latency_ms)

    def _parse(self, content, body, schema, latency_ms=None):
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("empty", "server returned an empty completion")
        text = content.strip()
        if text.startswith("```"):  # fence-stripping for weaker compatible servers
            text = text.strip("`")
            text = text[text.find("\n") + 1 :] if "\n" in text else text
        try:
            data = json.loads(text)
        except json.JSONDecodeError as error:
            raise ProviderError("parse", "completion was not JSON") from error
        try:
            validate(data, schema, "response")
        except SchemaError as error:
            raise ProviderError("schema", str(error)) from error
        usage = body.get("usage")
        return {
            "data": data,
            "model": body.get("model", self.model),
            "usage": (
                {
                    "prompt_tokens": usage.get("prompt_tokens"),
                    "completion_tokens": usage.get("completion_tokens"),
                }
                if isinstance(usage, dict)
                else None
            ),
            "latency_ms": latency_ms,
        }


class OllamaProvider(ModelProvider):
    """POST /api/chat with format=<schema> (structured outputs) and
    temperature 0; usage comes from prompt_eval_count/eval_count."""

    def __init__(self, base_url, model, *, num_ctx=8192):
        super().__init__(
            "ollama", model, {"json_schema": True, "json_object": True, "usage": True}
        )
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.num_ctx = num_ctx
        self.real_inference = True

    def complete(self, *, system, user, schema, timeout=60.0):
        started = time.perf_counter()
        body = http_json(
            self.base_url + "/api/chat",
            {
                "model": self.model,
                "stream": False,
                "temperature": 0,
                "format": schema,
                "options": {"num_ctx": self.num_ctx},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
            timeout,
        )
        try:
            content = body["message"]["content"]
        except (KeyError, TypeError) as error:
            raise ProviderError("empty", "malformed chat envelope") from error
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("empty", "model returned an empty completion")
        try:
            data = json.loads(content)
        except json.JSONDecodeError as error:
            raise ProviderError("parse", "model returned non-JSON content") from error
        try:
            validate(data, schema, "response")
        except SchemaError as error:
            raise ProviderError("schema", str(error)) from error
        usage = body.get("prompt_eval_count"), body.get("eval_count")
        return {
            "data": data,
            "model": body.get("model", self.model),
            "usage": (
                {"prompt_tokens": usage[0], "completion_tokens": usage[1]}
                if usage[0] is not None or usage[1] is not None
                else None
            ),
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        }
