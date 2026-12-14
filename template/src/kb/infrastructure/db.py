"""PostgreSQL connection pool. Every connection sees Apache AGE (`ag_catalog`) after `public`."""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager

from psycopg import Connection
from psycopg.rows import TupleRow
from psycopg_pool import ConnectionPool, PoolTimeout

GRAPH = "knowledge"


def _configure(connection: Connection[TupleRow]) -> None:
    # AGE must be in shared_preload_libraries (docker/postgres, managed services); LOAD would need superuser.
    connection.execute("SET search_path = public, ag_catalog")
    connection.commit()


class Database:
    def __init__(self, url: str, min_size: int = 1, max_size: int = 10) -> None:
        self._pool = ConnectionPool(
            url, min_size=min_size, max_size=max_size, configure=_configure, open=False, kwargs={"autocommit": False}
        )

    def open(self, *, wait: bool = True) -> None:
        """Open the pool. Long-running processes pass wait=False: they start without the database (liveness
        stays green, readiness reports it) and connect as soon as it is reachable."""
        self._pool.open(wait=wait, timeout=30)

    def close(self) -> None:
        self._pool.close()

    @contextmanager
    def transaction(self) -> Iterator[Connection[TupleRow]]:
        """A connection inside one transaction: committed on success, rolled back on error."""
        with self._pool.connection() as connection, connection.transaction():
            yield connection

    def ping(self, timeout: float = 2.0) -> bool:
        """Readiness: True when a connection answers within `timeout` seconds."""
        try:
            with self._pool.connection(timeout=timeout) as connection:
                return connection.execute("SELECT 1").fetchone() == (1,)
        except PoolTimeout:
            return False


def vector_literal(vector: Sequence[float]) -> str:
    """pgvector text form ('[0.1,0.2]'); cast to halfvec(n) in SQL."""
    return "[" + ",".join(f"{value:.6g}" for value in vector) + "]"
