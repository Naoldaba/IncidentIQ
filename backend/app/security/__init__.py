"""Security primitives: password hashing, session tokens, credential encryption.

These are deterministic backend concerns — never delegated to an LLM (SRS §6.8).
Key material is derived from ``APP_SECRET`` and stays server-side (NFR-01, §8.2).
"""
