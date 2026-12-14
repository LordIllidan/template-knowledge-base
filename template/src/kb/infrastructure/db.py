"""PostgreSQL connection pool. Every connection sees Apache AGE (`ag_catalog`) after `public`."""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager

from psycopg import Connection
from psycopg.rows import TupleRow
from psycopg_pool import ConnectionPool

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

    def open(self) -> None:
        self._pool.open(wait=True, timeout=30)

    def close(self) -> None:
        self._pool.close()

    @contextmanager
    def transaction(self) -> Iterator[Connection[TupleRow]]:
        """A connection inside one transaction: committed on success, rolled back on error."""
        with self._pool.connection() as connection, connection.transaction():
            yield connection

    def ping(self) -> bool:
        with self.transaction() as connection:
            return connection.execute("SELECT 1").fetchone() == (1,)


def vector_literal(vector: Sequence[float]) -> str:
    """pgvector text form ('[0.1,0.2]'); cast to halfvec(n) in SQL."""
    return "[" + ",".join(f"{value:.6g}" for value in vector) + "]"
