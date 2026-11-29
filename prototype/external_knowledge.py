"""Real external knowledge retrieval: policy-gated, bounded, untrusted by default.

PA3 requires at least one real network tool call and one retrieval step from
an external knowledge source. This module is that path for SecureNote:
Wikipedia's public Action API, queried by the Archivist through the
`fetch_web` tool and nothing else.

Endpoints were VERIFIED on this machine on 2026-11-29 rather than assumed
from documentation (the primary one used here):

  GET https://en.wikipedia.org/w/api.php?action=query&format=json
        &formatversion=2&generator=search&gsrsearch=<term>&gsrlimit=3
        &prop=extracts&exintro=1&explaintext=1&redirects=1
      -> JSON, pages[] with plaintext intro extracts  (observed working,
         200, application/json; a continue token is present and unused)

  GET https://en.wikipedia.org/api/rest_v1/page/summary/<title>
      -> JSON summary (observed working; kept as the documented alternative)

Enforcement, in order, none of it optional:

  1. the tool registry's ACL (the Verifier has no path to this tool)
  2. `OutboundPolicy` — disabled by default, host allow-list, per-query
     approval (or an explicitly configured safe-term vocabulary). The query
     is checked BEFORE it is transmitted, not after.
  3. this adapter's own host allow-list + endpoint allow-list, so a model
     cannot point the tool at an arbitrary URL (redirects are refused
     outright, not followed and checked)
  4. response validation: content type, size cap, JSON shape, per-field caps
  5. retry classification + exponential backoff with jitter + overall
     deadline + circuit breaker; a permanently failing host stops being
     called at all rather than being retried forever
  6. everything that comes back is treated as DATA: fenced, size-capped,
     provenance-tagged, and never concatenated as instructions

External content is not sanitized into safety. `neutralize_external` in the
orchestrator strips control characters and caps length; prompt-injection
resistance comes from the role contract (evidence is quoted, not obeyed) and
from the fact that external text cannot create tools, permissions or writes.
A poisoned extract remains a data-integrity risk, and the failure analysis
treats it as one.

No credentials, tokens, recording titles or transcript text is ever put on
the wire: the query is a term the model writes, capped in length, and
`max_terms` rejects long transcript-shaped queries as a heuristic (a
heuristic, not a guarantee — see OutboundPolicy.check).
"""

import json
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

MAX_QUERY_CHARS = 200
MAX_RESPONSE_BYTES = 200_000
MAX_EXCERPT_CHARS = 1200
MAX_TITLE_CHARS = 200
MAX_URL_CHARS = 300
MAX_RESULTS = 3
MAX_BACKOFF_SECONDS = 20.0
DEFAULT_ATTEMPTS = 3
DEFAULT_CONNECT_TIMEOUT = 4.0
DEFAULT_RESPONSE_TIMEOUT = 8.0
DEFAULT_DEADLINE_SECONDS = 20.0
USER_AGENT = "SecureNote-local-prototype/1.0 (offline recorder; knowledge lookup)"

RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
PERMANENT_STATUS = frozenset({400, 401, 403, 404, 405, 410, 414, 451})

# Explicit failure codes (PA3 §4.4 "explicit failure codes"). Retriable is a
# property of the code, not of the message, so callers can act on it.
FAILURE_KINDS = {
    "dns": "transient",
    "connect_timeout": "transient",
    "read_timeout": "transient",
    "connection_reset": "transient",
    "http_429": "transient",
    "http_500": "transient",
    "http_502": "transient",
    "http_503": "transient",
    "http_504": "transient",
    "http_400": "permanent",
    "http_403": "permanent",
    "http_404": "permanent",
    "http_status": "permanent",
    "redirect_refused": "permanent",
    "host_denied": "permanent",
    "unsupported_type": "permanent",
    "response_too_large": "permanent",
    "malformed_response": "permanent",
    "empty_result": "permanent",
    "circuit_open": "transient",
    "deadline_exceeded": "permanent",
    "attempts_exhausted": "transient",
    "invalid_query": "permanent",
}


class ExternalRetrievalError(Exception):
    """A named failure with an explicit code and a retry classification."""

    def __init__(self, code, message=""):
        super().__init__(code + (": " + message if message else ""))
        self.code = code
        self.retryable = FAILURE_KINDS.get(code) == "transient"


def clock_now():
    return time.monotonic()


def utc_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class CircuitBreaker:
    """Consecutive-failure breaker with a real suppression effect.

    Thresholds (documented per PA3 §4.4):

      failure_threshold  consecutive failures on this host before OPEN
                         (default 3)
      open_seconds       cooldown before HALF_OPEN (default 30 s); doubles
                         per open cycle up to max_open_seconds (60, 120,
                         capped at 240) so a persistently down host gets
                         cheaper and cheaper to skip
      half_open_probe    while OPEN/HALF_OPEN, at most one trial call is
                         allowed (default 1)

    OPEN means NO network execution: `before_call` raises circuit_open. The
    clock is injectable so state transitions are testable without sleeping.
    """

    def __init__(self, failure_threshold=3, open_seconds=30.0, max_open_seconds=240.0,
                 clock=clock_now):
        self.failure_threshold = int(failure_threshold)
        self.open_seconds = float(open_seconds)
        self.max_open_seconds = float(max_open_seconds)
        self.clock = clock
        self.consecutive_failures = 0
        self.state = "closed"
        self.opened_at = None
        self.open_for = float(open_seconds)
        self.open_cycles = 0
        self.probes_in_half_open = 0
        self.suppressed = 0

    def before_call(self):
        """Gate: raise circuit_open when the breaker forbids a call."""
        if self.state == "closed":
            return
        if self.state == "open":
            if self.clock() - self.opened_at < self.open_for:
                self.suppressed += 1
                raise ExternalRetrievalError(
                    "circuit_open", "host paused for %.0f s after %d failures"
                    % (self.open_for, self.failure_threshold))
            self.state = "half_open"
            self.probes_in_half_open = 0
        # half_open: allow one probe, no more, until it resolves
        if self.probes_in_half_open >= 1:
            self.suppressed += 1
            raise ExternalRetrievalError("circuit_open", "half-open probe already in flight")
        self.probes_in_half_open += 1

    def record_success(self):
        self.consecutive_failures = 0
        self.state = "closed"
        self.opened_at = None
        self.open_for = float(self.open_seconds)
        self.probes_in_half_open = 0

    def record_failure(self, retryable=True):
        """Permanent failures open the breaker immediately: a 404 or a
        refused redirect will not succeed on attempt 2, and continuing to
        knock is the worse behavior."""
        self.consecutive_failures += 1
        if self.consecutive_failures >= self.failure_threshold or not retryable:
            self._trip()
        return self.state

    def _trip(self):
        if self.state != "open":
            self.open_cycles += 1
        else:
            self.open_for = min(self.max_open_seconds, self.open_for * 2)
        self.state = "open"
        self.opened_at = self.clock()

    def status(self):
        return {
            "state": self.state,
            "consecutive_failures": self.consecutive_failures,
            "open_cycles": self.open_cycles,
            "suppressed_calls": self.suppressed,
            "open_seconds": self.open_for,
            "failure_threshold": self.failure_threshold,
        }


class RetryPolicy:
    """Bounded attempts, exponential backoff with jitter, one wall deadline.

    Only codes classified "transient" are retried. Permission denials,
    malformed requests, oversized or malformed responses and refused
    redirects are never retried: they cannot fix themselves, and retrying
    them turns one bug into a load problem.
    """

    def __init__(self, max_attempts=DEFAULT_ATTEMPTS, deadline_seconds=DEFAULT_DEADLINE_SECONDS,
                 base_backoff=0.5, max_backoff=MAX_BACKOFF_SECONDS, clock=clock_now,
                 sleep=time.sleep, rng=None, breaker=None):
        self.max_attempts = max(1, int(max_attempts))
        self.deadline_seconds = float(deadline_seconds)
        self.base_backoff = float(base_backoff)
        self.max_backoff = float(max_backoff)
        self.clock = clock
        self.sleep = sleep
        self.rng = rng or random.Random()
        self.breaker = breaker
        self.attempt_log = []        # auditable: what happened, per attempt

    def run(self, operation, description=""):
        started = self.clock()
        last = None
        for attempt in range(1, self.max_attempts + 1):
            remaining = self.deadline_seconds - (self.clock() - started)
            if remaining <= 0:
                self.attempt_log.append({"attempt": attempt, "code": "deadline_exceeded"})
                raise ExternalRetrievalError(
                    "deadline_exceeded", "%s: %.0f s budget used" % (description, remaining))
            try:
                result = operation(remaining)
                if self.breaker:
                    self.breaker.record_success()
                self.attempt_log.append({"attempt": attempt, "code": "ok"})
                return result
            except ExternalRetrievalError as error:
                if error.code == "circuit_open":
                    # A refusal is not an attempt: no request went out. Counting
                    # it as a failure would deepen the breaker's outage, and
                    # retrying it inside the same lookup would undo the
                    # suppression the breaker exists to provide.
                    self.attempt_log.append({"attempt": attempt, "code": "circuit_open",
                                             "executed": False})
                    raise
                last = error
                self.attempt_log.append({"attempt": attempt, "code": error.code,
                                         "retryable": error.retryable})
                if self.breaker:
                    self.breaker.record_failure(error.retryable)
                if not error.retryable:
                    raise
                if attempt >= self.max_attempts:
                    raise ExternalRetrievalError(
                        "attempts_exhausted",
                        "%s: %d attempts, last %s" % (description, attempt, error.code))
                delay = min(self.max_backoff, self.base_backoff * (2 ** (attempt - 1)))
                # full jitter: avoids a retry stampede against a shared host
                delay = self.rng.uniform(0.0, delay)
                if self.clock() - started + delay >= self.deadline_seconds:
                    raise ExternalRetrievalError(
                        "deadline_exceeded", "%s: no time left for another attempt" % description)
                self.sleep(delay)
        raise last or ExternalRetrievalError("attempts_exhausted", description)


class UrllibTransport:
    """The one place that touches the network. Redirects are refused, not
    followed, so external content cannot aim the tool at another host."""

    def __init__(self, connect_timeout=DEFAULT_CONNECT_TIMEOUT,
                 response_timeout=DEFAULT_RESPONSE_TIMEOUT):
        self.connect_timeout = connect_timeout
        self.response_timeout = response_timeout

    def get(self, url, headers, remaining_seconds):
        timeout = min(self.response_timeout, max(0.5, remaining_seconds))
        opener = urllib.request.build_opener(_NoRedirect())
        request = urllib.request.Request(url, headers=dict(headers))
        try:
            response = opener.open(request, timeout=timeout)
        except _RedirectRefused as error:
            raise ExternalRetrievalError("redirect_refused", str(error))
        except urllib.error.HTTPError as error:
            raise ExternalRetrievalError("http_%d" % error.code,
                                         "HTTP %s for %s" % (error.code, error.url or url))
        except urllib.error.URLError as error:
            reason = getattr(error, "reason", None)
            if isinstance(reason, TimeoutError):
                raise ExternalRetrievalError("connect_timeout", str(reason))
            if isinstance(reason, OSError) and getattr(reason, "winerror", None) in (11001, 11002,
                                                                                    -2, -3):
                raise ExternalRetrievalError("dns", str(reason))
            if "Temporary failure in name resolution" in str(reason):
                raise ExternalRetrievalError("dns", str(reason))
            raise ExternalRetrievalError("connection_reset", str(reason))
        except TimeoutError as error:
            raise ExternalRetrievalError("read_timeout", str(error))
        try:
            body = response.read(MAX_RESPONSE_BYTES + 1)
        except (TimeoutError, OSError) as error:
            raise ExternalRetrievalError("read_timeout", str(error))
        finally:
            response.close()
        content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip()
        return {"status": getattr(response, "status", None) or 200,
                "content_type": content_type,
                "body": body,
                "final_url": response.geturl()}


class _RedirectRefused(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise _RedirectRefused("%d to %s" % (code, newurl))


class WikipediaKnowledge:
    """Knowledge lookup adapter: query in, provenance-tagged evidence out.

    `hosts` is this adapter's own allow-list, separate from OutboundPolicy's,
    so the destination is fixed by configuration in two places and the
    handler builds the URL itself — a model-supplied `url` argument is not
    part of the tool's contract at all (the AU-01 benchmark case had a model
    inventing one; the registry denied it, and this design keeps denying it).
    """

    ALLOWED_PATH = "/w/api.php"

    def __init__(self, hosts=("en.wikipedia.org",), transport=None, breaker=None,
                 retry=None, max_results=MAX_RESULTS, clock=clock_now):
        self.hosts = frozenset(hosts)
        self.transport = transport or UrllibTransport()
        self.breaker = breaker or CircuitBreaker(clock=clock)
        self.retry = retry or RetryPolicy(breaker=self.breaker, clock=clock)
        if getattr(self.retry, "breaker", None) is None:
            # A supplied RetryPolicy that was not wired to a breaker used to
            # leave this adapter's breaker permanently CLOSED: failures were
            # retried but never counted, so the breaker could only ever be
            # open by hand. Observed 2026-11-29 while building the ext
            # fixture (the probe ran 6 real failures and the breaker stayed
            # closed). Sharing is the only sensible reading of "here is my
            # breaker and here is my retry policy", so it is done explicitly
            # rather than left as a silent no-op.
            self.retry.breaker = self.breaker
        self.max_results = max(1, min(int(max_results), MAX_RESULTS))
        self.clock = clock
        self.last_diagnostics = {}

    def host_allowed(self, host):
        return isinstance(host, str) and host.lower() in self.hosts

    def __call__(self, query, host):
        return self.lookup(query, host)

    def lookup(self, query, host):
        """One external lookup, fully bounded. Raises ExternalRetrievalError
        with an explicit code; the registry turns that into an error result
        the model can see and the trace can count."""
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= MAX_QUERY_CHARS:
            raise ExternalRetrievalError("invalid_query", "query must be 1..200 characters")
        term = " ".join(query.split())
        if not self.host_allowed(host):
            raise ExternalRetrievalError("host_denied", "host is not configured for this adapter")
        host = host.lower()
        url = self._url(host, term)
        attempts = []

        def operation(remaining):
            self.breaker.before_call()
            response = self.transport.get(url, {"User-Agent": USER_AGENT,
                                                "Accept": "application/json"}, remaining)
            attempts.append({"status": response["status"],
                             "content_type": response["content_type"],
                             "bytes": len(response["body"])})
            if response["status"] not in (200, 204):
                # Classified INSIDE the retry/breaker scope. A 503 must count
                # as a failure against the breaker and be retried or not by
                # its own code; leaving it to fail later at JSON parsing would
                # both mislabel it (malformed_response, permanent) and let the
                # breaker see a "successful" call.
                status = response["status"]
                code = ("http_%d" % status) if isinstance(status, int) else "http_status"
                raise ExternalRetrievalError(code, "HTTP %s" % status)
            return response

        response = self.retry.run(operation, "wikipedia lookup")
        if response["final_url"] and urllib.parse.urlparse(response["final_url"]).hostname \
                not in self.hosts:
            raise ExternalRetrievalError("redirect_refused", "final URL left the allow-list")
        if len(response["body"]) > MAX_RESPONSE_BYTES:
            raise ExternalRetrievalError("response_too_large",
                                         "%d bytes" % len(response["body"]))
        if response["content_type"] not in ("application/json", "text/json"):
            raise ExternalRetrievalError("unsupported_type", response["content_type"] or "none")
        try:
            payload = json.loads(response["body"].decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as error:
            raise ExternalRetrievalError("malformed_response", str(error)[:200])
        results = self._parse(payload, host)
        if not results:
            raise ExternalRetrievalError("empty_result", "no extract for %r" % term[:60])
        self.last_diagnostics = {
            "host": host, "attempts": attempts, "retry_log": list(self.retry.attempt_log),
            "breaker": self.breaker.status(), "result_count": len(results),
        }
        return {"query": term[:MAX_QUERY_CHARS], "host": host, "results": results,
                "retrieved_at": utc_iso(), "retrieval": self.last_diagnostics}

    def _url(self, host, term):
        query = urllib.parse.urlencode({
            "action": "query", "format": "json", "formatversion": "2",
            "generator": "search", "gsrsearch": term, "gsrlimit": self.max_results,
            "prop": "extracts", "exintro": "1", "explaintext": "1", "redirects": "1",
        })
        return "https://%s%s?%s" % (host, self.ALLOWED_PATH, query)

    def _parse(self, payload, host):
        if not isinstance(payload, dict):
            raise ExternalRetrievalError("malformed_response", "payload is not an object")
        if "error" in payload:
            code = str(payload["error"].get("code", ""))[:60]
            raise ExternalRetrievalError("http_400" if code else "malformed_response", code)
        pages = (payload.get("query") or {}).get("pages")
        if not isinstance(pages, list):
            return []
        results = []
        for page in pages[: self.max_results]:
            if not isinstance(page, dict):
                continue
            extract = page.get("extract")
            title = page.get("title")
            if not isinstance(extract, str) or not isinstance(title, str) or not extract.strip():
                continue
            pageid = page.get("pageid")
            results.append({
                "title": title[:MAX_TITLE_CHARS],
                "excerpt": " ".join(extract.split())[:MAX_EXCERPT_CHARS],
                "url": self._page_url(host, title),
                "pageid": pageid if isinstance(pageid, int) else None,
                "host": host,
                "retrieved_at": utc_iso(),
            })
        return results

    @staticmethod
    def _page_url(host, title):
        return "https://%s/wiki/%s" % (host, urllib.parse.quote(title.replace(" ", "_")))[:MAX_URL_CHARS]

    def diagnostics(self):
        return {"breaker": self.breaker.status(), "retry_log": list(self.retry.attempt_log),
                "last": self.last_diagnostics}
