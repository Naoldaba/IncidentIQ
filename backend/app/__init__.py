"""IncidentIQ backend package.

Modules are kept separated by responsibility (NFR-06): configuration, database,
API, and the background worker. The API and worker processes are independently
startable while sharing this codebase (SRS §7.4).
"""

__version__ = "0.0.0"
