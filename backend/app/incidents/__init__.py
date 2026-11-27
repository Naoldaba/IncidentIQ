"""Incident management subsystem (SRS §7.2 "Incident management service").

Creates incidents, groups events into them using stable signals (FR-07), and
manages validated lifecycle transitions (FR-08). Grouping and lifecycle are
deterministic backend rules — never an LLM decision (SRS §6.8).
"""
