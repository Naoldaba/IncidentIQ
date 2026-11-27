"""Deterministic investigation state-machine helpers (SRS §6.5, §6.8).

State transitions are backend rules, never an LLM decision (§6.8). The allowed
moves are declared on the model (``VALID_INVESTIGATION_TRANSITIONS``); this module
wraps them in a guarded ``transition_investigation`` that rejects illegal moves so
every caller — orchestrator, runner, worker, API — shares one enforcement point.
"""

from __future__ import annotations

from app.models.investigation import (
    Investigation,
    can_transition_investigation,
)


class InvalidInvestigationTransition(ValueError):
    """Raised when a requested investigation state move is not permitted (§6.5)."""


def transition_investigation(investigation: Investigation, target: str) -> None:
    """Validate and apply ``investigation.status -> target`` in place (§6.5).

    Raises ``InvalidInvestigationTransition`` for a disallowed move. The caller
    commits and records the change in the audit trail (FR-34).
    """
    current = investigation.status
    if target == current:
        return
    if not can_transition_investigation(current, target):
        raise InvalidInvestigationTransition(
            f"Cannot move an investigation from '{current}' to '{target}'."
        )
    investigation.status = target
