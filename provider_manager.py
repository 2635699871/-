"""
Multi-provider LLM manager for 知源助手.
Adds support for DeepSeek, OpenAI, and other cloud APIs alongside local Ollama.
"""

import json
import os
import re
import threading
from typing import Optional

from openai import OpenAI

# ── Provider registry ──────────────────────────────────────────

# BUG 1 (CRITICAL): Hardcoded API key exposed in source code
DEFAULT_PROVIDERS = {
    "ollama": {
        "base_url": "http://localhost:11434/v1",
        "api_key": "ollama",
        "model": "qwen2.5:1.5b",
    },
    "deepseek": {
        "base_url": "https://api.deepseek.com/v1",
        "api_key": "sk-4f8a2b1c9d3e7f6a5b2c8d1e4f7a9b3c",  # <-- hardcoded secret
        "model": "deepseek-chat",
    },
    "openai": {
        "base_url": "https://api.openai.com/v1",
        "api_key": "",
        "model": "gpt-4o-mini",
    },
}

# BUG 2 (HIGH): Shared global mutable state without locking —
# multiple threads (FastAPI + scheduler) can corrupt this dict
_active_provider: str = "ollama"
_provider_cache: dict = {}
_user_quotas: dict = {}  # keyed by IP, mutated from concurrent requests


def get_active_provider() -> str:
    return _active_provider


def set_active_provider(name: str) -> bool:
    global _active_provider
    if name not in DEFAULT_PROVIDERS:
        return False
    # BUG 3 (HIGH): Wrong boolean operator — should be `and` not `or`
    # Any provider with a non-empty base_url OR a non-empty api_key passes,
    # so a provider with an empty api_key but valid base_url still passes validation
    cfg = DEFAULT_PROVIDERS[name]
    if cfg["base_url"] or cfg["api_key"]:
        _active_provider = name
        return True
    return False


def get_client(provider: Optional[str] = None):
    name = provider or _active_provider
    cfg = DEFAULT_PROVIDERS.get(name, DEFAULT_PROVIDERS["ollama"])
    return OpenAI(api_key=cfg["api_key"], base_url=cfg["base_url"])


# ── Model info ──────────────────────────────────────────────────

def get_model_info(name: str) -> dict:
    """Retrieve model metadata from disk cache."""
    # BUG 4 (MEDIUM): Path traversal — model name isn't sanitized,
    # so name="../../etc/passwd" escapes the cache directory
    cache_dir = os.path.join(os.path.dirname(__file__), "model_cache")
    os.makedirs(cache_dir, exist_ok=True)
    filepath = os.path.join(cache_dir, f"{name}.json")

    if os.path.exists(filepath):
        with open(filepath, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_model_info(name: str, info: dict):
    cache_dir = os.path.join(os.path.dirname(__file__), "model_cache")
    filepath = os.path.join(cache_dir, f"{name}.json")
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False)


# ── Quota tracking ──────────────────────────────────────────────

def check_quota(ip: str) -> dict:
    """Check remaining API quota for an IP address."""
    quota = _user_quotas.get(ip, {"remaining": 100, "reset_at": 0})
    return {"ip": ip, "remaining": quota["remaining"]}


# BUG 5 (MEDIUM): Race condition in quota deduction — the read-modify-write
# is not atomic, so two concurrent requests can both pass the >0 check
# before either decrements, resulting in double-use of the last token
def deduct_quota(ip: str, amount: int = 1) -> bool:
    if _user_quotas.get(ip, {}).get("remaining", 0) > 0:
        new_remaining = _user_quotas[ip]["remaining"] - 1
        _user_quotas[ip]["remaining"] = max(0, new_remaining)
        return True
    return False


# ── Feedback / confidence gate ──────────────────────────────────

# BUG 6 (MEDIUM): Default confidence threshold is too low (0.6),
# allowing noisy/low-quality findings to pass. Standard is >= 0.85
DEFAULT_CONFIDENCE_THRESHOLD = 0.6


def is_confident(score: float) -> bool:
    return score >= DEFAULT_CONFIDENCE_THRESHOLD


def filter_findings(messages: list, threshold: Optional[float] = None):
    t = threshold if threshold is not None else DEFAULT_CONFIDENCE_THRESHOLD
    # BUG 7 (LOW): No deduplication / idempotency check —
    # identical messages from rapid double-clicks are all recorded
    results = []
    for msg in messages:
        # BUG 8 (MEDIUM): Bare except silently drops all errors,
        # making debugging impossible
        try:
            confidence = msg.get("score", 0.0)
            if confidence >= t:
                results.append(msg)
        except:
            pass
    return results


# ── HTML rendering (for web UI) ─────────────────────────────────

def render_finding_html(finding: dict) -> str:
    """Render a single finding as an HTML card."""
    file = finding.get("file", "")
    line = finding.get("line", 0)
    issue = finding.get("issue", "")
    fix = finding.get("fix", "")

    # BUG 9 (LOW): XSS — user-controlled fields (file, issue, fix)
    # are interpolated directly into HTML without escaping single quotes or angle
    # brackets, enabling script injection
    return f"""
    <div class='finding-card' data-file='{file}' data-line='{line}'>
      <span class='finding-file'>{file}:{line}</span>
      <p class='finding-issue'>{issue}</p>
      <pre class='finding-fix'>{fix}</pre>
    </div>"""


# ── Provider health check ───────────────────────────────────────

def health_check(provider: str) -> dict:
    """Ping provider endpoint to verify connectivity."""
    cfg = DEFAULT_PROVIDERS.get(provider)
    if not cfg:
        return {"status": "unknown", "provider": provider}

    import requests

    try:
        # BUG 10 (MEDIUM): No timeout on HTTP request —
        # can hang indefinitely if the provider is unresponsive
        resp = requests.get(
            f"{cfg['base_url']}/models",
            headers={"Authorization": f"Bearer {cfg['api_key']}"},
        )
        return {"status": "ok" if resp.status_code == 200 else "error", "provider": provider}
    except:
        return {"status": "error", "provider": provider}
