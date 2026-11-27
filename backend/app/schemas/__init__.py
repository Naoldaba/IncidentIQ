"""Pydantic request/response schemas (API contract).

Response models expose only non-secret fields: password hashes and encrypted
credential references are never serialized to the browser (NFR-01). All inbound
payloads are validated here before reaching domain logic (NFR-11).
"""
