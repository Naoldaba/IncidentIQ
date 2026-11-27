"""Metrics/alert intake adapter (FR-41, §8).

Provider-neutral webhook/adapter interface that normalizes supported alert
signals and associates them with services and incidents. Unsupported sources
are rejected or marked unsupported.
"""
