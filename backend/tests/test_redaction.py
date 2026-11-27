"""Secret-redaction unit tests (§9.2)."""

from __future__ import annotations

from app.intake.redaction import redact


def test_redacts_key_value_secrets():
    out = redact("db password=hunter2 while connecting")
    assert "hunter2" not in out
    assert "[REDACTED]" in out
    assert "while connecting" in out  # surrounding context preserved


def test_redacts_bearer_and_authorization_header():
    out = redact("Authorization: Bearer abcdef123456 sent")
    assert "abcdef123456" not in out


def test_redacts_known_token_formats():
    samples = {
        "aws": "key AKIAIOSFODNN7EXAMPLE here",
        "github": "token ghp_0123456789abcdefghijABCDEFGHIJ0123 ok",
        "slack": "xoxs-FAKE000000-FAKE000000 set",
        "jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.abcDEF123 token",
    }
    for value in samples.values():
        out = redact(value)
        assert "[REDACTED]" in out


def test_redacts_url_credentials_keeps_scheme_and_host():
    out = redact("postgresql://user:s3cr3t@db.internal:5432/app")
    assert "s3cr3t" not in out
    assert "postgresql://" in out
    assert "@db.internal:5432/app" in out


def test_plain_text_untouched_and_none_passthrough():
    assert redact("just a normal error message") == "just a normal error message"
    assert redact(None) is None
    assert redact("") == ""
