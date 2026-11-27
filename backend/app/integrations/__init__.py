"""Backend-owned integration clients (SRS §8, §12).

External provider access lives here, on the backend, which **retains authority
over credentials**: integration tokens are read from server-side settings and
never handed to agents or returned to the browser (NFR-01, §8.2). Agents receive
only normalized, size-limited, redacted results through the scoped investigation
context (§6.7).
"""
