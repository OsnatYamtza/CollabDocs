"""PostgreSQL implementations of the repositories.

The only file that imports psycopg (and its connection pool). Driver errors are translated here,
so no other file needs to know about them.
"""
import threading
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from .domain.access_level import AccessLevel
from .domain.collaborator import Collaborator
from .domain.document import Document
from .domain.version import Version
from .errors import ServiceUnavailableError


# One pool per database URL, shared by both repositories in this process.
# Connections stay open and are reused, so a request does not pay for a new one.
_pools = {}
_pools_lock = threading.Lock()

POOL_MAX_SIZE = 20       # per app instance; two instances stay well under PostgreSQL's 100
WAIT_SECONDS = 2         # longest wait for a free connection before answering 503


def _pool(database_url):
    with _pools_lock:
        if database_url not in _pools:
            _pools[database_url] = ConnectionPool(
                database_url,
                min_size=2,
                max_size=POOL_MAX_SIZE,
                kwargs={"connect_timeout": 1, "row_factory": dict_row},
                # Checks a connection before handing it out, so connections
                # broken by a database restart are replaced instead of failing
                check=ConnectionPool.check_connection,
                open=True,
            )
        return _pools[database_url]


@contextmanager
def _connection(database_url):
    # Commits when the block ends, or rolls back on an error, as before
    try:
        with _pool(database_url).connection(timeout=WAIT_SECONDS) as conn:
            yield conn
    except (psycopg.OperationalError, PoolTimeout) as e:
        raise ServiceUnavailableError() from e


class PostgresDocumentRepository:
    """Maps rows to domain objects and back. Decides nothing about who may do what."""

    def __init__(self, database_url):
        self.database_url = database_url

    def list_for_user(self, user_id):
        with _connection(self.database_url) as conn:
            return conn.execute(
                """
                SELECT d.id, d.title, d.updated_at,
                       CASE WHEN d.owner_id = %(u)s THEN 'owner' ELSE c.level END AS access
                FROM documents d
                LEFT JOIN collaborators c ON c.document_id = d.id AND c.user_id = %(u)s
                WHERE d.owner_id = %(u)s OR c.user_id = %(u)s
                ORDER BY d.updated_at DESC
                """,
                {"u": user_id},
            ).fetchall()

    def get(self, doc_id):
        with _connection(self.database_url) as conn:
            row = conn.execute("SELECT * FROM documents WHERE id = %s", (doc_id,)).fetchone()
            if row is None:
                return None
            collaborators = conn.execute(
                "SELECT user_id, level FROM collaborators WHERE document_id = %s", (doc_id,)
            ).fetchall()
        return Document(
            row["id"], row["owner_id"], row["title"], row["content"], row["version"],
            [Collaborator(str(c["user_id"]), AccessLevel(c["level"])) for c in collaborators],
            row["created_at"], row["updated_at"],
        )

    def add(self, document, first_version):
        with _connection(self.database_url) as conn:
            conn.execute(
                """
                INSERT INTO documents (id, owner_id, title, content, version, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (document.id, document.owner_id, document.title, document.content,
                 document.version, document.created_at, document.updated_at),
            )
            _insert_version(conn, first_version)

    def save_content(self, document, version, expected_version):
        # One transaction: the connection block commits both statements, or neither
        with _connection(self.database_url) as conn:
            # Optimistic locking: update only if nobody saved since expected_version
            updated = conn.execute(
                """
                UPDATE documents SET content = %s, version = %s, updated_at = %s
                WHERE id = %s AND version = %s
                RETURNING id
                """,
                (document.content, document.version, document.updated_at, document.id, expected_version),
            ).fetchone()
            if updated is None:
                return False
            _insert_version(conn, version)
            return True

    def save_collaborators(self, document):
        with _connection(self.database_url) as conn:
            conn.execute("DELETE FROM collaborators WHERE document_id = %s", (document.id,))
            for c in document.collaborators:
                conn.execute(
                    "INSERT INTO collaborators (document_id, user_id, level) VALUES (%s, %s, %s)",
                    (document.id, c.user_id, c.level.value),
                )

    def list_versions(self, doc_id):
        # Content is not loaded: the list only needs who and when
        with _connection(self.database_url) as conn:
            rows = conn.execute(
                """
                SELECT document_id, number, title, '' AS content, saved_by, saved_at, restored_from
                FROM versions WHERE document_id = %s ORDER BY number DESC
                """,
                (doc_id,),
            ).fetchall()
        return [_to_version(r) for r in rows]

    def get_version(self, doc_id, number):
        with _connection(self.database_url) as conn:
            row = conn.execute(
                "SELECT * FROM versions WHERE document_id = %s AND number = %s", (doc_id, number)
            ).fetchone()
        return None if row is None else _to_version(row)

    def ping(self):
        try:
            with _connection(self.database_url) as conn:
                conn.execute("SELECT 1")
        except (psycopg.Error, PoolTimeout) as e:
            raise ServiceUnavailableError() from e


def _insert_version(conn, v):
    conn.execute(
        """
        INSERT INTO versions (document_id, number, title, content, saved_by, saved_at, restored_from)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (v.document_id, v.number, v.title, v.content, v.saved_by, v.saved_at, v.restored_from),
    )


def _to_version(row):
    return Version(
        str(row["document_id"]), row["number"], row["title"], row["content"],
        None if row["saved_by"] is None else str(row["saved_by"]), row["saved_at"], row["restored_from"],
    )


class PostgresUserRepository:
    def __init__(self, database_url):
        self.database_url = database_url

    def create(self, email, password_hash):
        try:
            with _connection(self.database_url) as conn:
                return conn.execute(
                    "INSERT INTO users (email, password_hash) VALUES (%s, %s) RETURNING id, email",
                    (email, password_hash),
                ).fetchone()
        except psycopg.errors.UniqueViolation:
            return None

    def get_by_email(self, email):
        with _connection(self.database_url) as conn:
            return conn.execute(
                "SELECT id, email, password_hash FROM users WHERE email = %s", (email,)
            ).fetchone()

    def get_by_id(self, user_id):
        with _connection(self.database_url) as conn:
            return conn.execute("SELECT id, email FROM users WHERE id = %s", (user_id,)).fetchone()
