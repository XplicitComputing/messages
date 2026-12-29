"""
xccopilot.llm -- the LLM toolchain layer (llama.cpp llama-server).

The app speaks to any OpenAI-compatible chat endpoint; the reference backend
is llama.cpp's `llama-server`, which runs GGUF models produced by the usual
toolchains (unsloth quantizations included). Other OpenAI-compatible servers
work too -- e.g. unsloth studio's local server, which authenticates with a
Bearer token (`--api-key` / $OPENAI_API_KEY) and exposes no /health route.
Two usage modes:

  * point at a running server:   --server-url http://host:port [--model NAME]
  * let the app spawn one:       --spawn-server /path/to/model.gguf
    (the server lives for the duration of the command and is reaped on exit)

When neither is available, OfflineLLM keeps the deterministic features alive:
review still runs its schema/consistency checks, and setup degrades to a
pure question-list (no model-suggested values).

Responses are post-processed for reliability: thinking blocks (<think>...</think>)
are stripped, and the first balanced JSON object is extracted from whatever
prose surrounds it. Every LLM output is validated against the schema catalog
before it touches a System message -- the model proposes, the schema disposes.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request

# unsloth studio's local API server listens here by default; llama-server
# users point --server-url (or copilot.toml) at their own port
DEFAULT_SERVER_URL = "http://127.0.0.1:8888"


class LLMError(RuntimeError):
    """The LLM backend failed or produced unusable output."""


def strip_think(text: str) -> str:
    """Remove think.../think blocks emitted by reasoning models; the tag spacing varies by model (both "< think>" and "<think>" forms)."""
    return re.sub(r"<\s*think\s*>.*?<\s*/\s*think\s*>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()


def extract_json(text: str, prefer_keys: tuple[str, ...] = ()) -> dict:
    """Extract a JSON object from a model reply.

    Models often parrot prompt context -- which may itself contain balanced
    JSON -- before giving their answer. We collect every balanced object
    with its span, keep only the maximal ones (not contained in another),
    and return the LAST of those -- or the last one containing any of
    prefer_keys when given. Raises LLMError when nothing parses; callers
    must treat that as 'ask again or fall back', never as an empty result.
    """
    cleaned = strip_think(text)
    found: list[tuple[int, int, dict]] = []  # (start, end, obj)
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
                        end = i
                        break
        if end != -1:
            try:
                obj = json.loads(cleaned[start:end + 1])
            except json.JSONDecodeError:
                obj = None
            if isinstance(obj, dict):
                found.append((start, end, obj))
        start += 1
    # keep only maximal objects (a nested object is part of its parent)
    maximal = [f for f in found
               if not any(a < f[0] and f[1] < b for a, b, _ in found if (a, b) != (f[0], f[1]))]
    if not maximal:
        raise LLMError(f"no JSON object found in model reply: {text[:200]!r}...")
    objs = [o for _, _, o in maximal]
    if prefer_keys:
        for obj in reversed(objs):
            if any(k in obj for k in prefer_keys):
                return obj
    return objs[-1]


class LlamaServer:
    """Minimal OpenAI-compatible chat client.

    Reference backend is llama.cpp's `llama-server`; any other
    OpenAI-compatible server works as well (e.g. unsloth studio's local
    server, which requires a Bearer token and has no /health route).
    """

    def __init__(self, base_url: str = DEFAULT_SERVER_URL, model: str | None = None,
                 api_key: str | None = None, max_tokens: int = 3000,
                 temperature: float = 0.1, timeout: int = 900) -> None:
        if not re.match(r"^https?://", base_url):   # accept bare 'host:port'
            base_url = "http://" + base_url
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.timeout = timeout

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def probe(self) -> tuple[bool, int | None, list[str] | None]:
        """One liveness probe of /v1/models.

        Returns (alive, http_code, model_ids): alive is True for any HTTP
        answer -- an auth error (401/403) or 404 still proves a server is
        listening; http_code is the response code, None on connection failure;
        model_ids is the parsed id list when the route answered 200, else None.
        """
        try:
            with urllib.request.urlopen(urllib.request.Request(
                    f"{self.base_url}/v1/models", headers=self._headers()),
                    timeout=5) as r:
                data = json.loads(r.read()).get("data", [])
                return True, 200, [m.get("id", "") for m in data]
        except urllib.error.HTTPError as e:
            return True, e.code, None
        except Exception:  # noqa: BLE001 -- connection failure means 'not there'
            return False, None, None

    def _model_loaded(self, model_ids: list[str]) -> bool:
        """Pinned model id present in the server's loaded-model list (substring ok)."""
        return self.model in model_ids or any(self.model in i for i in model_ids)

    def verify(self) -> str | None:
        """Up-front configuration check; returns an error message, or None.

        Catches what would otherwise surface mid-run on the first chat call:
        a server that demands a Bearer token we did not send (or rejected
        ours), and a pinned model id that is not among the loaded models.
        Liveness itself is wait_until_ready's job; a dead endpoint passes here.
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
        if models is not None and self.model is not None \
                and not self._model_loaded(models):
            avail = ", ".join(models[:8]) or "(none)"
            return (f"model '{self.model}' is not loaded at {self.base_url}; "
                    f"available: {avail}")
        return None

    def health(self) -> bool:
        """True when the endpoint is alive (and, if it has one, ready).

        Liveness accepts any HTTP answer from the API surface: llama-server
        says 'ok' on /health, but other OpenAI-compatible servers expose no
        such route -- an auth error (401/403) or 404 from their /v1/models
        still proves a server is listening. A connection failure means there
        is nothing at that address. Model-id validation is deliberately NOT
        liveness: a wrong --model must fail up front via verify(), not masquerade
        as 'server not ready' and degrade the run to deterministic-only.
        """
        alive, _code, _models = self.probe()
        if not alive:
            return False
        # when the server has a llama-style /health, require its 'ok' so a
        # still-loading spawned server is not mistaken for ready
        try:
            with urllib.request.urlopen(f"{self.base_url}/health", timeout=5) as r:
                return b"ok" in r.read().lower()
        except urllib.error.HTTPError as e:
            return e.code == 404   # no /health route (non-llama server): alive
        except Exception:  # noqa: BLE001
            return True

    def wait_until_ready(self, tries: int = 60, delay: float = 5.0) -> bool:
        """Poll health() (used after spawn_server)."""
        for _ in range(tries):
            if self.health():
                return True
            time.sleep(delay)
        return False

    def chat(self, system: str, user: str) -> str:
        """One chat completion; returns the raw assistant text.

        Retries transient failures: dropped connections on a settling server,
        and empty completions -- which some servers return when prompt +
        max_tokens exceeds the context window (each retry halves the answer
        budget, so an overflowing request can still fit).
        """
        last_exc = None
        max_tokens = self.max_tokens
        for attempt in range(3):
            body = json.dumps({
                "model": self.model or "default",
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "max_tokens": max_tokens,
                "temperature": self.temperature,
            }).encode()
            req = urllib.request.Request(
                f"{self.base_url}/v1/chat/completions",
                data=body, headers=self._headers())
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    payload = json.loads(r.read())
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403):   # auth is a configuration problem,
                    raise LLMError(          # not a transient one: no retry
                        f"server rejected the request ({exc.code}); pass "
                        f"--api-key KEY or set OPENAI_API_KEY") from exc
                raise LLMError(f"chat request failed: {exc}") from exc
            except (urllib.error.URLError, http.client.HTTPException,
                    TimeoutError, json.JSONDecodeError) as exc:
                last_exc = exc
                if attempt < 2 and isinstance(exc, http.client.RemoteDisconnected):
                    time.sleep(3.0)   # let the server's slots settle
                    continue
                raise LLMError(f"chat request failed: {exc}") from exc
            try:
                content = payload["choices"][0]["message"]["content"] or ""
            except (KeyError, IndexError, TypeError) as exc:
                raise LLMError(f"unexpected chat payload: {str(payload)[:200]}") from exc
            if content.strip():
                return content
            last_exc = ("model returned empty content; check the server's context "
                        "size (n_ctx) and that prompt + max_tokens fit in it")
            max_tokens //= 2   # shrink the answer budget: overflow is a common cause
            if attempt < 2:
                time.sleep(1.0)   # let the slot recover; try again
        raise LLMError(f"chat request failed after retries: {last_exc}")

    def chat_json(self, system: str, user: str,
                  prefer_keys: tuple[str, ...] = ()) -> dict:
        """chat() + robust JSON extraction (the workhorse for setup/review)."""
        return extract_json(self.chat(system, user), prefer_keys)


class LlamaCli:
    """llama.cpp backend driven through ``llama-cli`` (no HTTP at all).

    The prompt goes in on stdin, the completion comes out on stdout. This is
    the most robust path in constrained environments where loopback sockets
    between unrelated processes are filtered; it is also what a bare
    llama.cpp install ships first.
    """

    def __init__(self, binary: str = "llama-cli", model_path: str | None = None,
                 max_tokens: int = 3000, timeout: float = 900.0,
                 ctx_size: int = 8192, temp: float = 0.2, threads: int = 4):
        if binary == "llama-cli":
            binary = shutil.which("llama-cli") or "/usr/local/bin/llama-cli"
        self.binary = binary
        self.model_path = model_path
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.ctx_size = ctx_size
        self.temp = temp
        self.threads = threads

    def health(self) -> bool:
        return bool(self.model_path and os.path.isfile(self.model_path))

    def wait_until_ready(self, tries: int = 1, delay: float = 0.0) -> bool:
        return self.health()

    def chat(self, system: str, user: str) -> str:
        # llama-cli runs an interactive REPL even on piped stdin: banner, the
        # echoed prompt, and a trailing timing line all land on stdout. A
        # unique sentinel line lets us cut out exactly the model's reply.
        sentinel = "XCCOPILOT-PAYLOAD-7f3a9c"
        # one-shot mode: -sys carries the system message, -p the user prompt;
        # the sentinel line marks where the model's reply begins on stdout
        cmd = [self.binary, "-m", self.model_path,
               "-sys", system,
               "-p", user + "\n" + sentinel,   # sentinel LAST: the echo ends at it
               "--no-display-prompt", "-lv", "0",
               "-c", str(self.ctx_size),
               "-n", str(self.max_tokens),
               "--temp", str(self.temp),
               "-t", str(self.threads)]
        # shared libraries may sit beside the binary or in a system lib dir
        env = dict(os.environ)
        lib_dirs = [os.path.dirname(self.binary), "/usr/local/lib", "/usr/lib"]
        cur = env.get("LD_LIBRARY_PATH", "").split(os.pathsep)
        for d in lib_dirs:
            if d not in cur:
                cur.append(d)
        env["LD_LIBRARY_PATH"] = os.pathsep.join(cur)
        try:
            p = subprocess.run(cmd, capture_output=True, env=env,
                               timeout=self.timeout)
        except FileNotFoundError as e:
            raise LLMError(f"llama-cli not found at {self.binary!r}") from e
        if p.returncode != 0:
            tail = p.stderr.decode(errors="replace").strip().splitlines()[-1:]
            raise LLMError(f"llama-cli failed (rc={p.returncode}): {tail}")
        out = p.stdout.decode(errors="replace")
        i = out.rfind("[ Prompt:")          # trailing REPL noise
        if i != -1:
            out = out[:i]
        j = out.find(sentinel)              # completion starts after the echo
        if j != -1:
            out = out[j + len(sentinel):]
        return out.strip()

    def chat_json(self, system: str, user: str,
                  prefer_keys: tuple[str, ...] = ()) -> dict:
        return extract_json(self.chat(system, user), prefer_keys)


class OfflineLLM:
    """Deterministic stand-in: no model, no guesses. chat() always fails so
    callers fall back to their non-LLM paths."""

    def health(self) -> bool:
        return False

    def wait_until_ready(self, tries: int = 1, delay: float = 0.0) -> bool:
        return False

    def chat(self, system: str, user: str) -> str:
        raise LLMError("offline mode: no LLM server configured")

    def chat_json(self, system: str, user: str) -> dict:
        raise LLMError("offline mode: no LLM server configured")


def find_llama_server() -> str | None:
    """Locate the llama-server binary (PATH first, then common install roots)."""
    path = shutil.which("llama-server")
    if path:
        return path
    for root in ("/usr/local/bin", "/opt/llama.cpp/build/bin",
                 os.path.expanduser("~/llama.cpp/build/bin")):
        cand = os.path.join(root, "llama-server")
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def spawn_server(model_path: str, port: int = 8888, ctx_size: int = 8192,
                 threads: int | None = None, log_path: str | None = None) -> subprocess.Popen:
    """Start a llama-server for the duration of this process.

    Handles the common breakage where the install's shared libraries are not
    on the loader path (LD_LIBRARY_PATH fixup from the binary's own directory).
    The caller owns reaping the process (see xc-copilot.py atexit hook).
    """
    if not os.path.isfile(model_path):
        raise LLMError(f"no such model: {model_path}")
    binary = find_llama_server()
    if binary is None:
        raise LLMError("llama-server binary not found (install llama.cpp or pass --server-url)")

    env = dict(os.environ)
    # the install's shared libraries may sit beside the binary or in a system
    # lib dir; add both so the loader always finds them
    lib_dirs = [os.path.dirname(binary), "/usr/local/lib", "/usr/lib"]
    cur = env.get("LD_LIBRARY_PATH", "").split(os.pathsep)
    for d in lib_dirs:
        if d not in cur:
            cur.append(d)
    env["LD_LIBRARY_PATH"] = os.pathsep.join(cur)

    cmd = [binary, "-m", model_path, "--port", str(port),
           "--ctx-size", str(ctx_size), "--no-webui"]
    if threads:
        cmd += ["-t", str(threads)]

    log_file = open(log_path, "w") if log_path else subprocess.DEVNULL
    proc = subprocess.Popen(cmd, env=env, stdout=log_file, stderr=subprocess.STDOUT)
    return proc