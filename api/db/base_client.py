from typing import Any, Dict, List

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api import constants
from api.constants import DATABASE_URL
from api.db import pool_instrumentation


class BaseDBClient:
    def __init__(self):
        # One engine, so one pool, per process. pool_pre_ping stays on: it is what
        # keeps a connection the server closed from failing a real query.
        self.engine = create_async_engine(
            DATABASE_URL,
            pool_pre_ping=True,
            poolclass=pool_instrumentation.InstrumentedPool,
            pool_size=constants.DB_POOL_SIZE,
            max_overflow=constants.DB_MAX_OVERFLOW,
            pool_timeout=constants.DB_POOL_TIMEOUT_SECONDS,
            pool_recycle=constants.DB_POOL_RECYCLE_SECONDS,
        )
        pool_instrumentation.attach(self.engine)
        self.async_session = async_sessionmaker(bind=self.engine)

    async def execute_raw_query(
        self, query: str, params: Dict[str, Any] = None
    ) -> List[Dict[str, Any]]:
        """
        Execute a raw SQL query and return results as a list of dictionaries.

        Args:
            query: The SQL query to execute
            params: Optional dictionary of query parameters

        Returns:
            List of dictionaries containing the query results
        """
        async with self.async_session() as session:
            result = await session.execute(text(query), params or {})
            rows = result.fetchall()
            if rows:
                # Convert rows to dictionaries
                columns = result.keys()
                return [dict(zip(columns, row)) for row in rows]
            return []
