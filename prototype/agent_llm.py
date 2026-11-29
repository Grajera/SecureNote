"""Model provider interface: one chat call, one JSON answer, explicit failure.

The agents and orchestrator never talk to a model directly — they ask a
provider for a response that matches a requested JSON schema. Providers:

- ScriptedModelProvider: deterministic canned responses for tests only.
  real_inference=False is reported honestly; it can never serve as evidence
  that the system "reasoned". Responses are either keyed by decision stage
  (preferred: scenarios stay readable and failure injection is local to the
  stage it tests) or a flat list replayed in order (legacy).
- OpenAICompatibleProvider: any /v1/chat/completions server (Strata,
  llama.cpp server, vLLM, ...). Structured-output support varies wildly
  between compatible servers, so json_mode is an explicit capability
  ("schema", "object", or "none") and the response is ALWAYS re-validated
  locally against the requested schema before use.
- OllamaProvider: /api/chat with format=<schema> structured outputs.

ProviderError.kind is an explicit taxonomy so callers can distinguish
failure modes instead of treating everything as one opaque error:

  empty        visible content was blank (e.g. a reasoning model spent its
               whole token budget on thinking and emitted no answer)
  parse        content was not JSON
  schema       content was valid JSON but violated the requested schema
  truncated    generation stopped at max_tokens (finish_reason "length");
               the answer may be cut mid-JSON or the budget went to reasoning
  timeout      the request exceeded its per-call timeout
  unavailable  transport failure (connection refused, host gone)
  http         the server answered an error status
  unsupported  the request used a capability this server rejects; the
               OpenAI-compatible provider answers this with ONE bounded
               capability downgrade (response_format -> instruction-mode)
               and reports capability_downgraded=True on the result
  exhausted    scripted scenario ran out of queued responses

The bounded retry/escalation policy itself lives in agent_roles.call_model
(hard attempt cap + wall-clock deadline -> kinds "budget"/"deadline").
No provider loops on failures beyond the single capability downgrade.

Reasoning content is never touched: providers read only message.content.
reasoning_content is never returned, never logged, and never fed back into
any subsequent prompt. When the server reports usage details,
reasoning_tokens are tracked as a separate number in usage (counts only,
content never).
"""

import json
import time
import urllib.error
import urllib.request

from .schemas import SchemaError, validate


class ProviderError(Exception):
    def __init__(self, kind, message):
        super().__init__("%s: %s" % (kind, message))
        self.kind = kind  # see module docstring for the taxonomy
        # set by agent_roles.call_model when it raises: the bounded
        # controller's bookkeeping (attempt kinds, escalations, repairs,
        # usage totals) so traces/benchmarks see WHY every attempt failed,
        # not just the last kind
        self.meta = None


class ModelProvider:
    real_inference = False

    def __init__(self, name, model, capabilities=None):
        self.name = name
        self.model = model
        self.capabilities = dict(capabilities or {})

    def complete(self, *, system, user, schema, timeout=60.0, max_tokens=None, stage=None):
        """Return {"data", "model", "usage", "latency_ms"} or raise ProviderError.

        The default contract: the returned data validates against schema.
        max_tokens (when given) is this call's output-token budget; the
        bounded controller in agent_roles escalates it for empty/truncated
        outcomes. stage names the decision being made ("routing",
        "archivist_turn", "verifier_pass"); scripted providers key off it.
        """
        raise NotImplementedError


def _usage_from_openai_style(usage):
    """Normalize usage counts; reasoning_tokens (when the server reports
    them) are kept as a separate count — never the reasoning text."""
    if not isinstance(usage, dict):
        return None
    normalized = {
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
    }
    details = usage.get("completion_tokens_details")
    if isinstance(details, dict) and details.get("reasoning_tokens") is not None:
        normalized["reasoning_tokens"] = details["reasoning_tokens"]
    if all(count is None for count in normalized.values()):
        return None
    return normalized


class ScriptedModelProvider(ModelProvider):
    """Replays canned responses; validates each against the requested
    schema, so scripted fixtures exercise the same validation path as real
    models.

    dict form (preferred): {"routing": {...}, "archivist_turn": [a, b], ...}
      — a stage's single value is reused every time that stage is asked; a
      list is consumed in per-stage order. fail_on={"archivist_turn": 1}
      injects a ProviderError at that stage's 2nd call: failure injection
      no longer depends on a global call index.
    list form (legacy): responses in global call order; fail_at=<index>.
    """

    def __init__(self, responses, *, name="scripted", fail_at=None, fail_kind="unavailable",
                 fail_on=None):
        super().__init__(name, "scripted-scenario", {"scripted": True, "json_schema": True})
        if isinstance(responses, dict):
            self.responses = {
                stage: (list(value) if isinstance(value, (list, tuple)) else value)
                for stage, value in responses.items()
            }
        else:
            self.responses = list(responses)
        self.fail_at = fail_at
        self.fail_on = dict(fail_on or {})
        self.fail_kind = fail_kind
        self.calls = 0
        self.stage_calls = {}

    def complete(self, *, system, user, schema, timeout=60.0, max_tokens=None, stage=None):
        started = time.perf_counter()
        index = self.calls
        self.calls += 1
        if isinstance(self.responses, dict):
            key = stage or "default"
            stage_index = self.stage_calls.get(key, 0)
            self.stage_calls[key] = stage_index + 1
            if self.fail_on.get(key) == stage_index:
                # injection consumes an attempt but not a response slot, so
                # the scenario can still replay the same expected answer
                raise ProviderError(
                    self.fail_kind, "scripted failure injected at %s call %d" % (key, stage_index)
                )
            value = self.responses.get(key)
            if value is None:
                raise ProviderError("exhausted", "no scripted responses for stage %r" % key)
            if isinstance(value, list):
                if stage_index >= len(value):
                    raise ProviderError(
                        "exhausted", "scripted provider ran out of responses for stage %r" % key
                    )
                data = value[stage_index]
            else:
                data = value
        else:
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
    schema-validated locally). Usage is included when the server reports it.

    Capability negotiation, bounded and loud: if a response_format request
    draws an HTTP error from the server, the provider retries the SAME call
    exactly once without response_format (instruction mode); on success it
    flips its own json_mode/capabilities to "none" and marks the result
    capability_downgraded=True so callers can tell negotiated answers from
    configured ones. If both attempts fail, the transport error surfaces
    unchanged — a dead server is not a capability story.
    """

    def __init__(self, base_url, model, *, json_mode="none", api_key_env=None,
                 temperature=0.0, max_tokens=900):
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

    def _request(self, mode, token_budget, timeout, system, user, schema):
        payload = {
            "model": self.model,
            "temperature": self.temperature,
            "max_tokens": token_budget,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if mode == "schema":
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "agent_response", "strict": True, "schema": schema},
            }
        elif mode == "object":
            payload["response_format"] = {"type": "json_object"}
        headers = {}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        started = time.perf_counter()
        body = http_json(self.base_url + "/v1/chat/completions", payload, timeout, headers)
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        try:
            choice = body["choices"][0]
            message = choice["message"]
            content = message.get("content")
            finish_reason = choice.get("finish_reason")
        except (KeyError, IndexError, TypeError) as error:
            raise ProviderError("empty", "malformed completion envelope") from error
        # message.reasoning_content is deliberately NEVER read: thinking text
        # must not be returned, logged, or echoed into later agent prompts.
        return self._parse(content, body, schema, latency_ms, finish_reason, token_budget)

    def complete(self, *, system, user, schema, timeout=60.0, max_tokens=None, stage=None):
        token_budget = int(max_tokens or self.max_tokens)
        try:
            result = self._request(self.json_mode, token_budget, timeout, system, user, schema)
            result["capability_downgraded"] = False
            return result
        except ProviderError as error:
            if self.json_mode == "none" or error.kind != "http":
                raise
            try:
                result = self._request("none", token_budget, timeout, system, user, schema)
            except ProviderError:
                # both attempts failed: the plain retry carries the truth
                raise error
            self.json_mode = "none"
            self.capabilities["json_schema"] = False
            self.capabilities["json_object"] = False
            result["capability_downgraded"] = True
            return result

    def _parse(self, content, body, schema, latency_ms, finish_reason=None, token_budget=None):
        if finish_reason == "length":
            # Truncation is its own kind: for reasoning servers the budget
            # may have gone entirely to thinking, and even a non-empty
            # answer here may be cut. The bounded controller escalates.
            raise ProviderError(
                "truncated",
                "generation stopped at max_tokens=%s" % token_budget,
            )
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
        return {
            "data": data,
            # `or` not get(key, default): defensive — a server replying
            # with explicit "model": null must not push a null model id
            # into results/traces (the 2026-11-29 e2e crash turned out to
            # be tool_call events lacking "model", fixed in the demo's
            # trace totals; this guard closes the provider-side variant)
            "model": body.get("model") or self.model,
            "usage": _usage_from_openai_style(body.get("usage")),
            "latency_ms": latency_ms,
            "capability_downgraded": False,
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

    def complete(self, *, system, user, schema, timeout=60.0, max_tokens=None, stage=None):
        started = time.perf_counter()
        body = http_json(
            self.base_url + "/api/chat",
            {
                "model": self.model,
                "stream": False,
                "temperature": 0,
                "format": schema,
                "options": {
                    "num_ctx": self.num_ctx,
                    "num_predict": int(max_tokens or 900),
                },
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
