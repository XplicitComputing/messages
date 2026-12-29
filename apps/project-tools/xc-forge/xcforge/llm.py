"""
xcforge.llm -- the creative-content slot layer (any OpenAI-compatible server).

The factory speaks to any OpenAI-compatible chat endpoint; the house reference
backend is llama.cpp's `llama-server` or unsloth studio's local server on
:8888 (Bearer token via --api-key / $OPENAI_API_KEY). The LLM never touches
structure: it proposes creative slots (tagline, overview, extra unit tests)
against a spec summary, and every proposal is validated here before the
blueprint sees it. Invalid or missing proposals fall back to templates --
"the model proposes, the blueprint disposes", shared with xc-copilot.

Responses are post-processed for reliability: thinking blocks are stripped and
the last balanced JSON object is extracted from whatever prose surrounds it.
When no server is alive, OfflineLLM keeps the factory fully functional in
blueprint-only mode (exit code unaffected; a note is recorded instead).
"""
from __future__ import annotations

import http.client
import json
import os
import re
import textwrap
import time
import urllib.error
import urllib.request

# house default: unsloth studio's local API server listens here (xc-copilot precedent)
DEFAULT_SERVER_URL = "http://127.0.0.1:8888"

MAX_PROPOSALS = 3          # cap adopted LLM test methods per generation
TEST_NAME_RE = re.compile(r"^test_[A-Za-z][A-Za-z0-9_]*$")


class LLMError(RuntimeError):
    """The LLM backend failed or produced unusable output."""


def strip_think(text: str) -> str:
    """Remove think.../think blocks; tag spacing varies by model."""
    return re.sub(r"<\s*think\s*>.*?<\s*/\s*think\s*>", "", text,
                  flags=re.DOTALL | re.IGNORECASE).strip()


def extract_json(text: str, prefer_keys: tuple[str, ...] = ()) -> dict:
    """Extract the last balanced JSON object from a model reply.

    Models often parrot prompt context (which may itself contain balanced
    braces) before answering. Collect every maximal object with its span and
    return the LAST one -- or the last containing any prefer_key when given.
    Raises LLMError when nothing parses; callers treat that as 'fall back',
    never as an empty result.
    """
    cleaned = strip_think(text)
    found: list[tuple[int, int, dict]] = []   # (start, end, obj)
    start = 0
    while True:
        start = cleaned.find("{", start)
        if start == -1:
            break
        depth, in_str, esc, end = 0, False, False, -1
        for i in range(start, len(cleaned)):
            ch = cleaned[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        end = i + 1
                        break
        if end > start:
            try:
                obj = json.loads(cleaned[start:end])
                if isinstance(obj, dict):
                    found.append((start, end, obj))
            except json.JSONDecodeError:
                pass
        start += 1
    # keep only maximal objects (not contained in another)
    maximal = [(s, e, o) for s, e, o in found
               if not any(s2 <= s and e <= e2 and (s2, e2) != (s, e)
                          for s2, e2, _ in found)]
    if prefer_keys:
        preferred = [o for _, _, o in maximal
                     if any(k in o for k in prefer_keys)]
        if preferred:
            return preferred[-1]
    if not maximal:
        raise LLMError("no JSON object found in model reply")
    return maximal[-1][2]


class OpenAICompatLLM:
    """Minimal chat client for any OpenAI-compatible /v1 endpoint (stdlib only)."""

    def __init__(self, server_url: str = DEFAULT_SERVER_URL, model: str | None = None,
                 api_key: str | None = None, timeout: float = 120.0,
                 max_tokens: int = 4000, temperature: float = 0.2):
        url = server_url.strip()
        if not re.match(r"^https?://", url):     # bare host:port accepted (house rule)
            url = "http://" + url
        self.base_url = url.rstrip("/")
        self.model = model
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY") or None
        self.timeout = timeout
        self.max_tokens = max_tokens
        self.temperature = temperature

    # -- liveness & configuration checks (fail up front, house pattern) ----

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def probe(self) -> tuple[bool, int | None, list[str] | None]:
        """(alive, http_code, model_ids): is anything listening at /v1/models?"""
        try:
            req = urllib.request.Request(f"{self.base_url}/v1/models",
                                         headers=self._headers())
            with urllib.request.urlopen(req, timeout=8) as r:
                payload = json.loads(r.read())
            ids = [m.get("id", "") for m in payload.get("data", [])]
            return True, 200, ids
        except urllib.error.HTTPError as e:
            # an auth error or 404 still proves a server is listening
            if e.code in (401, 403):
                return True, e.code, None
            try:   # some servers answer /v1/models poorly but exist
                return True, e.code, None
            except Exception:  # noqa: BLE001
                return False, e.code, None
        except (urllib.error.URLError, http.client.HTTPException,
                TimeoutError, json.JSONDecodeError, OSError):
            return False, None, None

    def verify(self) -> str | None:
        """Up-front configuration check; returns an error message, or None.

        Catches what would otherwise surface mid-run: a server demanding a
        Bearer token we did not send (or rejected ours), and a pinned model id
        that is not loaded. A dead endpoint passes here -- liveness is the
        caller's decision to degrade offline.
        """
        alive, code, models = self.probe()
        if not alive:
            return None
        if code in (401, 403):
            if self.api_key:
                return (f"server at {self.base_url} rejected the API key "
                        f"(HTTP {code}); check --api-key / $OPENAI_API_KEY")
            return (f"server at {self.base_url} requires a Bearer token "
                    f"(HTTP {code}); pass --api-key KEY or set OPENAI_API_KEY")
        if models is not None and self.model \
                and not any(self.model in i for i in models):
            return (f"model '{self.model}' is not loaded at {self.base_url}; "
                    f"available: {', '.join(models[:8]) or '(none)'}")
        return None

    def health(self) -> bool:
        """True when something answers at the API surface (any HTTP reply)."""
        alive, _code, _models = self.probe()
        return alive

    # -- chat ---------------------------------------------------------------

    def chat(self, system: str, user: str) -> str:
        """One chat completion; returns raw assistant text (retries transient)."""
        last_exc: object = None
        max_tokens = self.max_tokens
        for attempt in range(3):
            body = json.dumps({
                "model": self.model or "default",
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": user}],
                "max_tokens": max_tokens,
                "temperature": self.temperature,
            }).encode()
            req = urllib.request.Request(f"{self.base_url}/v1/chat/completions",
                                         data=body, headers=self._headers())
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    payload = json.loads(r.read())
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403):   # configuration problem: no retry
                    raise LLMError(
                        f"server rejected the request ({exc.code}); pass "
                        f"--api-key KEY or set OPENAI_API_KEY") from exc
                raise LLMError(f"chat request failed: {exc}") from exc
            except (urllib.error.URLError, http.client.HTTPException,
                    TimeoutError, json.JSONDecodeError) as exc:
                last_exc = exc
                if attempt < 2 and isinstance(exc, http.client.RemoteDisconnected):
                    time.sleep(3.0)          # let the server's slots settle
                    continue
                raise LLMError(f"chat request failed: {exc}") from exc
            try:
                content = payload["choices"][0]["message"]["content"] or ""
            except (KeyError, IndexError, TypeError) as exc:
                raise LLMError(
                    f"unexpected chat payload: {str(payload)[:200]}") from exc
            if content.strip():
                return content
            last_exc = ("model returned empty content; check the server's "
                        "context size and that prompt + max_tokens fit in it")
            max_tokens //= 2                 # overflow is a common cause
            if attempt < 2:
                time.sleep(1.0)
        raise LLMError(f"chat request failed after retries: {last_exc}")

    def chat_json(self, system: str, user: str,
                  prefer_keys: tuple[str, ...] = ()) -> dict:
        """chat() + robust JSON extraction (the workhorse for slot proposals)."""
        return extract_json(self.chat(system, user), prefer_keys)


class OfflineLLM:
    """Deterministic stand-in: no model, no guesses. chat() always fails so
    callers fall back to their blueprint-only paths."""

    def health(self) -> bool:
        return False

    def verify(self) -> str | None:
        return None

    def chat(self, system: str, user: str) -> str:
        raise LLMError("offline mode: no LLM server configured")

    def chat_json(self, system: str, user: str,
                  prefer_keys: tuple[str, ...] = ()) -> dict:
        raise LLMError("offline mode: no LLM server configured")


# ---------------------------------------------------------------------------
# slot proposal: the only thing the LLM is asked to do, and its validation
# ---------------------------------------------------------------------------

SLOT_SYSTEM = """You are the creative-content slot of xc-forge, an app factory for \
the XCOMPUTE XC-Messages ecosystem. You receive an app specification and return ONLY \
one JSON object (no prose, no markdown fences) with exactly these keys:
  "tagline": one line, at most 240 characters, saying what the app does for engineers
  "overview": 1-3 short paragraphs of README prose in markdown, at most 1500 characters
  "extra_tests": an array of 0 to 3 items {"name": "test_snake_case", "code": "..."}; \
`code` is a complete python unittest method source starting with 'def test_...(self):' \
that passes deterministically without network access or file-system writes outside tempfile
Return {} if you cannot help."""

# the API surface proposals may rely on (kept in the prompt so small local
# models write tests against real functions instead of inventing them)
API_CONTEXT = """The generated app's package exposes exactly:
  field_stats(values) -> dict(count, min, max, mean, rms); raises ValueError on empty input
  load_vector(path) -> dict(name, units, components, values); needs protobuf runtime
  save_vector(values, path, name='', units='', components=0) -> int; needs protobuf runtime
  vector_info(rec) -> list[str] summary lines for a loaded record
  CoreError -- raised with guidance when the protobuf runtime is absent
Sample helper: make_sample_data.write_sample(path=None) -> (path, count),
64 sine samples in m s^-1. Tests run under `python3 -m unittest discover`."""


def _proposal_prompt(spec) -> str:
    pkg = spec.resolved_package()
    cmds = ", ".join(spec.command_names()) or "info, stats, demo"
    return (f"App specification:\n  name: {spec.name}\n  category: {spec.category}"
            f"\n  package: {pkg}\n  draft tagline: {spec.tagline or '(none yet)'}"
            f"\n  commands: {cmds}\n\n{API_CONTEXT}")


def _validate_tagline(value: object, rejected: list[str]) -> str | None:
    if not isinstance(value, str) or not value.strip():
        rejected.append("tagline: missing or not a string")
        return None
    tag = " ".join(value.split())
    if len(tag) > 240:
        rejected.append(f"tagline: {len(tag)} chars exceeds the 240-char card limit")
        return None
    return tag


def _validate_overview(value: object, rejected: list[str]) -> str | None:
    if value in (None, ""):
        return None                       # optional slot; template default stands
    if not isinstance(value, str):
        rejected.append("overview: not a string")
        return None
    ov = value.strip()
    if len(ov) > 1500:
        rejected.append(f"overview: {len(ov)} chars exceeds the 1500-char cap")
        return None
    return ov


def _validate_tests(value: object, rejected: list[str]) -> list[dict]:
    """Each proposal must compile as a unittest method; bad ones drop individually."""
    if not isinstance(value, list):
        if value not in (None, []):
            rejected.append("extra_tests: not an array")
        return []
    adopted: list[dict] = []
    for i, item in enumerate(value[:MAX_PROPOSALS + 1]):
        if len(adopted) >= MAX_PROPOSALS:
            rejected.append(f"extra_tests[{i}]: over the {MAX_PROPOSALS}-proposal cap")
            break
        if not isinstance(item, dict):
            rejected.append(f"extra_tests[{i}]: not an object")
            continue
        name, code = str(item.get("name", "")), str(item.get("code", ""))
        if not TEST_NAME_RE.match(name):
            rejected.append(f"extra_tests[{i}]: name {name!r} is not test_snake_case")
            continue
        if not code.strip().startswith("def "):
            rejected.append(f"extra_tests[{i}] ({name}): code must start with 'def'")
            continue
        # compile as a method inside a TestCase: catches indentation/syntax lies
        wrapped = ("import unittest\nclass _Probe(unittest.TestCase):\n"
                   + textwrap.indent(code.strip("\n"), "    ") + "\n")
        try:
            compile(wrapped, f"<proposal:{name}>", "exec")
        except SyntaxError as exc:
            rejected.append(f"extra_tests[{i}] ({name}): does not compile: {exc.msg}")
            continue
        adopted.append({"name": name, "code": code.strip("\n")})
    return adopted


def propose_slots(llm, spec) -> dict:
    """Ask *llm* for creative slots; validate every field; never raise on bad content.

    Returns {mode, slots:{tagline?, overview?, extra_tests?}, rejected:[reasons]}.
    mode is 'llm' when a proposal landed, 'offline' otherwise -- the caller
    records it in the manifest either way (provenance travels with the app).
    """
    result = {"mode": "offline", "slots": {}, "rejected": []}
    rejected: list[str] = result["rejected"]
    try:
        payload = llm.chat_json(SLOT_SYSTEM, _proposal_prompt(spec),
                                prefer_keys=("tagline", "extra_tests"))
    except LLMError as exc:
        rejected.append(f"chat failed: {exc}")
        return result

    slots: dict = {}
    tagline = _validate_tagline(payload.get("tagline"), rejected)
    if tagline and tagline != (spec.tagline or "").strip():
        slots["tagline"] = tagline
    overview = _validate_overview(payload.get("overview"), rejected)
    if overview:
        slots["overview"] = overview
    tests = _validate_tests(payload.get("extra_tests"), rejected)
    if tests:
        slots["extra_tests"] = tests
    result["slots"] = slots
    result["mode"] = "llm" if slots else "offline"
    return result
