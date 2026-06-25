"""Market AI — backend-core.

FastAPI service: ingestion adapters, FSM orchestration, persistence (Postgres +
pgvector), and the REST + WebSocket API. Calls the ``intelligence`` library for
interpretation, analog enrichment, and the confirmation criteria.
"""

__version__ = "0.1.0"
