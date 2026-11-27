"""HTTP API layer (routers + shared dependencies).

Routers are thin: they validate input via Pydantic schemas, enforce
authentication/authorization through the shared dependencies, and delegate
persistence to the ORM session. Every protected route is scoped to the
requesting user's workspace (§12).
"""
