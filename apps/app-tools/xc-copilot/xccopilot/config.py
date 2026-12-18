"""
xccopilot.config -- runtime configuration from a copilot.toml file.

A small, high-level config file keeps per-project runtime parameters (server
url, model id, API key) out of every command line:

    [server]
    url = "http://127.0.0.1:8888"     # OpenAI-compatible endpoint (for WAN: use an SSH tunnel to connect)
    model = "unsloth/Qwen3-4B-GGUF"   # model id as loaded by the server
    api_key = ""                      # Bearer token (empty -> $OPENAI_API_KEY)

    [llama]
    threads = 4                       # CPU threads for --llama-cli

Search order (first hit wins; later files are not merged):
  1. --config PATH        explicit path on the command line
  2. $XCOPILOT_CONFIG     environment variable naming a file
  3. ./copilot.toml       current working directory
  4. ~/.copilot.toml      user home

Precedence of a single parameter: CLI flag > config file > $OPENAI_API_KEY
(for the key) > built-in default. The file is TOML (stdlib tomllib, Python
3.11+); unknown keys are ignored so files can carry notes for other tools.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from .llm import DEFAULT_SERVER_URL

CONFIG_FILENAMES = ("copilot.toml",)          # searched in CWD and home
CONFIG_ENV = "XCOPILOT_CONFIG"                # env var naming a config file


@dataclass(frozen=True)
class Config:
    """Parsed runtime parameters; None/empty mean 'use the built-in default'."""
    path: str | None = None                  # file loaded (None: built-ins only)
    server_url: str = DEFAULT_SERVER_URL
    model: str | None = None
    api_key: str | None = None
    llama_threads: int = 4


def _parse_toml(path: str) -> Config:
    try:
        import tomllib
    except ImportError as exc:   # Python < 3.11
        raise SystemExit(
            f"error: {path} is TOML and needs Python 3.11+ (tomllib); "
            f"running {os.sys.version.split()[0]}") from exc
    with open(path, "rb") as fin:
        raw = tomllib.load(fin)

    def _str(section: str, key: str) -> str | None:
        v = raw.get(section, {}).get(key)
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        if not isinstance(v, str):
            raise SystemExit(f"error: {path}: [{section}] {key} must be a string")
        return v.strip()

    threads = raw.get("llama", {}).get("threads", 4)
    if not isinstance(threads, int) or isinstance(threads, bool) or threads < 1:
        raise SystemExit(f"error: {path}: [llama] threads must be a positive integer")

    return Config(path=os.path.abspath(path),
                  server_url=_str("server", "url") or DEFAULT_SERVER_URL,
                  model=_str("server", "model"),
                  api_key=_str("server", "api_key"),
                  llama_threads=threads)


def find_config(explicit: str | None = None) -> Config:
    """Locate and parse the config file (see module docstring for the order).

    An explicitly named file (--config / $XCOPILOT_CONFIG) must exist; the
    conventional locations are simply skipped when absent.
    """
    if explicit:
        if not os.path.isfile(explicit):
            raise SystemExit(f"error: no such config file: {explicit}")
        return _parse_toml(explicit)
    env = os.environ.get(CONFIG_ENV)
    if env:
        if not os.path.isfile(env):
            raise SystemExit(f"error: ${CONFIG_ENV} does not name a file: {env}")
        return _parse_toml(env)
    for d in (os.getcwd(), os.path.expanduser("~")):
        for fn in CONFIG_FILENAMES:
            p = os.path.join(d, fn)
            if os.path.isfile(p):
                return _parse_toml(p)
    return Config()   # no file: built-in defaults
