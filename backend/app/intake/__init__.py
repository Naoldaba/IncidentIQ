"""Event intake subsystem (SRS §7.2 "Event intake service", §4.1, §4.3).

Validates Sentry webhooks and manual submissions, verifies webhook signatures,
redacts secret-looking values, normalizes payloads into a common shape, and
durably persists accepted events *before* any asynchronous dispatch (NFR-02).
Incident grouping and lifecycle live in ``app.incidents``.
"""
