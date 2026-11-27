"""Anomaly detection service (FR-30, §4.5).

Computes rolling baseline event rates by service, environment, and event
category. Flags statistically unusual increases/deviations and produces
``Anomaly`` records with an anomaly score. An anomaly alert is **not**
automatically an incident — triage/user review decides (§4.5).
"""
