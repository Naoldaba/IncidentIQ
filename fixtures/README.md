# Mock integration fixtures

These sample payloads let IncidentIQ be developed and demonstrated **without live
providers or a paid plan** (SRS §8.1, AC-20). They are representative shapes, not
captured customer data, and contain **no real secrets or credentials** (§9.2).

| Directory | Purpose | Consumed by (phase) |
|---|---|---|
| `sentry/`  | Example Sentry webhook + error-event payloads | Event intake (Phase 2) |
| `github/`  | Example commits and pull requests | Repository Intelligence (Phase 4/6) |
| `manual/`  | Example manual event-entry request body | Manual intake (Phase 2) |

## How these are used

- **Phase 0 (now):** reference shapes only. No intake endpoint exists yet.
- **Phase 2:** the Sentry webhook endpoint and the manual event-entry endpoint
  reuse the *same* normalization/persistence pipeline (SRS §4.3). These fixtures
  become the inputs for intake tests and local demos. When a live Sentry
  instance is not connected, POST `manual/manual_event.example.json` to the
  manual-entry endpoint to drive an investigation end-to-end.
- **Later phases:** `github/` fixtures back the Repository Intelligence agent
  when no GitHub token is configured.

> Fixtures are deliberately minimal. Signature headers (e.g. Sentry's
> `sentry-hook-signature`) are generated at test time from the configured
> secret — they are **not** stored here.
