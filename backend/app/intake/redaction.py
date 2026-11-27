"""Secret redaction for normalized/stored values (SRS §9.2).

Stack traces, error messages, and payloads can contain secrets or PII. Before any
normalized value is stored (and later shown in the UI or referenced from an agent
prompt), common secret patterns are masked here. This is a defense-in-depth
heuristic, not a guarantee: the raw payload is stored separately with restricted
access (§9.2), and agents reference evidence by id rather than receiving raw
content.

The patterns target high-signal, low-false-positive shapes: ``key=value`` secret
assignments, bearer/authorization headers, URL credentials, and a handful of
well-known token formats (AWS access keys, Slack tokens, GitHub tokens, JWTs,
private-key blocks). Redaction replaces the secret with ``[REDACTED]`` while
leaving surrounding context intact so the message stays useful.
"""

from __future__ import annotations

import re

_PLACEHOLDER = "[REDACTED]"

# Keys whose assigned value should be masked, e.g. password=..., api_key: ...,
# "secret": "...", authorization=Bearer xyz. Captures the value up to a delimiter.
_SECRET_KEYS = (
    "password",
    "passwd",
    "pwd",
    "secret",
    "api[_-]?key",
    "apikey",
    "access[_-]?token",
    "auth[_-]?token",
    "refresh[_-]?token",
    "client[_-]?secret",
    "authorization",
    "token",
    "private[_-]?key",
)

# key <sep> value  — <sep> is : or =, optionally quoted value. Value runs until a
# quote, comma, semicolon, whitespace, or end. Case-insensitive.
_KV_PATTERN = re.compile(
    r"(?i)\b(" + "|".join(_SECRET_KEYS) + r")"  # the key
    r"(\s*[=:]\s*)"                               # separator
    r'(["\']?)'                                    # optional opening quote
    r"([^\s,;\"'}{]+)",                            # the value
)

# Standalone, self-identifying token formats that can appear without a key.
_STANDALONE_PATTERNS = (
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]+"),          # Bearer <token>
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),                      # AWS access key id
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),          # Slack tokens
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),            # GitHub tokens
    re.compile(r"\bghs_[A-Za-z0-9]{20,}\b"),                  # GitHub server token
    re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"),  # JWT
    # Credentials embedded in a URL: scheme://user:pass@host
    re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://)[^\s:/@]+:[^\s:/@]+@"),
    # PEM private key blocks.
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
        re.DOTALL,
    ),
)


def _mask_kv(match: re.Match[str]) -> str:
    key, sep, quote, _value = match.groups()
    return f"{key}{sep}{quote}{_PLACEHOLDER}"


def redact(value: str | None) -> str | None:
    """Return ``value`` with common secret patterns masked. ``None`` passes through."""
    if not value:
        return value
    redacted = value
    # Standalone, self-identifying tokens first, so multi-word secrets like
    # "Bearer <token>" are masked whole before the key=value pass would clip them
    # at the first space.
    for pattern in _STANDALONE_PATTERNS:
        if pattern.pattern.endswith("@"):
            # URL-credential pattern keeps the scheme + host, drops the userinfo.
            redacted = pattern.sub(lambda m: f"{m.group(1)}{_PLACEHOLDER}@", redacted)
        else:
            redacted = pattern.sub(_PLACEHOLDER, redacted)
    redacted = _KV_PATTERN.sub(_mask_kv, redacted)
    return redacted
