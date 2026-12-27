"""PostgreSQL implementations of the repositories.

The only file that imports psycopg. Driver errors are translated here,
so no other file needs to know about them.
"""
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from .errors import ServiceUnavailableError


@contextmanager
def _connection(database_url):
    # One connection per call, as in Phase 2
    try:
        with psycopg.connect(database_url, connect_timeout=1, row_factory=dict_row) as conn:
            yield conn
    except psycopg.OperationalError as e:
        raise ServiceUnavailableError() from e


class PostgresDocumentRepository:
    def __init__(self, database_url):
        self.database_url = database_url

    def list_by_owner(self, owner_id):
        with _connection(self.database_url) as conn:
            return conn.execute(
                "SELECT id, title, updated_at FROM documents WHERE owner_id = %s ORDER BY updated_at DESC",
                (owner_id,),
            ).fetchall()

    def create(self, owner_id, title):
        with _connection(self.database_url) as conn:
            return conn.execute(
                "INSERT INTO documents (owner_id, title) VALUES (%s, %s) RETURNING *",
                (owner_id, title),
            ).fetchone()

    def get(self, doc_id, owner_id):
        with _connection(self.database_url) as conn:
            return conn.execute(
                "SELECT * FROM documents WHERE id = %s AND owner_id = %s", (doc_id, owner_id)
            ).fetchone()

    def update_content(self, doc_id, owner_id, content, version):
        with _connection(self.database_url) as conn:
            # Optimistic locking: update only if nobody saved since this version
            return conn.execute(
                """
                UPDATE documents
                SET content = %s, version = version + 1, updated_at = now()
                WHERE id = %s AND owner_id = %s AND version = %s
                RETURNING *
                """,
                (content, doc_id, owner_id, version),
            ).fetchone()

    def ping(self):
        try:
            with _connection(self.database_url) as conn:
                conn.execute("SELECT 1")
        except psycopg.Error as e:
            raise ServiceUnavailableError() from e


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
