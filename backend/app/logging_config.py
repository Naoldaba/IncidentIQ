"""Shared logging setup.

Operational logs must never contain secrets or raw credentials (NFR-01, NFR-07).
Keep log statements limited to status, identifiers, latency, and error classes;
do not log env values, tokens, or raw provider payloads.
"""

from __future__ import annotations

import logging


def configure_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-8s %(name)s | %(message)s",
    )


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
