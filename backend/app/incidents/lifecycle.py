"""Incident lifecycle transitions (FR-08).

A thin, deterministic wrapper over the transition table declared on the model.
Keeping the rule here (not in a route handler, and never in an LLM) makes it
reusable by the API, the orchestrator's recalculation hooks (later phases), and
the test suite.
"""

from __future__ import annotations

from app.models.incident import VALID_STATUSES, can_transition
from app.models.incident import Incident


class InvalidTransition(ValueError):
    """Raised when a requested lifecycle move is not permitted (FR-08)."""


def apply_transition(incident: Incident, target: str) -> None:
    """Validate and apply ``incident.status -> target`` in place.

    Raises ``InvalidTransition`` for an unknown target or a disallowed move; the
    caller is responsible for committing and for recording the change in the
    audit trail (added in Phase 3).
    """
    if target not in VALID_STATUSES:
        raise InvalidTransition(f"Unknown status '{target}'.")
    if target == incident.status:
        raise InvalidTransition(f"Incident is already '{target}'.")
    if not can_transition(incident.status, target):
        raise InvalidTransition(
            f"Cannot move an incident from '{incident.status}' to '{target}'."
        )
    incident.status = target
