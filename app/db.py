"""Acesso a dados: PostgreSQL (psycopg2) em produção, SQLite para testes locais."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from flask import current_app, g

sqlite3.register_adapter(datetime, lambda d: d.isoformat(" "))
sqlite3.register_converter("TIMESTAMP", lambda b: datetime.fromisoformat(b.decode()))

try:
    import psycopg2
    import psycopg2.extras
    INTEGRITY_ERRORS = (sqlite3.IntegrityError, psycopg2.IntegrityError)
except ImportError:  # psycopg2 só é necessário com PostgreSQL
    psycopg2 = None
    INTEGRITY_ERRORS = (sqlite3.IntegrityError,)

DATABASE_OPERATION_ERRORS = (sqlite3.OperationalError,)
if psycopg2 is not None:
    DATABASE_OPERATION_ERRORS += (psycopg2.OperationalError,)


class DatabaseUnavailable(RuntimeError):
    """A conexão ou consulta ao banco não pôde ser concluída."""


def is_pg():
    return current_app.config["DATABASE_URL"].startswith(("postgres://", "postgresql://"))


def get_conn():
    if "db" not in g:
        url = current_app.config["DATABASE_URL"]
        if is_pg():
            if psycopg2 is None:
                raise RuntimeError("Instale psycopg2-binary para usar PostgreSQL.")
            try:
                conn = psycopg2.connect(
                    url,
                    cursor_factory=psycopg2.extras.RealDictCursor,
                    connect_timeout=5,
                    sslmode="require",
                )
            except psycopg2.OperationalError as exc:
                current_app.logger.exception("PostgreSQL connection failed.")
                raise DatabaseUnavailable from exc
        else:
            try:
                path = url.replace("sqlite:///", "", 1)
                if path != ":memory:":
                    Path(path).parent.mkdir(parents=True, exist_ok=True)
                conn = sqlite3.connect(path, detect_types=sqlite3.PARSE_DECLTYPES, isolation_level=None)
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA foreign_keys=ON")
            except sqlite3.OperationalError as exc:
                current_app.logger.exception("SQLite connection failed.")
                raise DatabaseUnavailable from exc
        g.db = conn
    return g.db


def close_conn(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        if is_pg():
            conn.rollback()
        conn.close()


def _sql(sql):
    sql = sql.replace("{LOCK}", " FOR UPDATE" if is_pg() else "")
    return sql.replace("?", "%s") if is_pg() else sql


def execute(sql, params=()):
    try:
        cur = get_conn().cursor()
        cur.execute(_sql(sql), params)
    except DATABASE_OPERATION_ERRORS as exc:
        current_app.logger.exception("Database query failed.")
        raise DatabaseUnavailable from exc
    return cur


def one(sql, params=()):
    return execute(sql, params).fetchone()


def all_(sql, params=()):
    return execute(sql, params).fetchall()


def insert(sql, params=()):
    return execute(sql + " RETURNING id", params).fetchone()["id"]


@contextmanager
def transaction():
    """Transação atômica. No SQLite usa BEGIN IMMEDIATE (escritor único)."""
    conn = get_conn()
    if is_pg():
        try:
            yield
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    else:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise


def init_db():
    schema = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")
    pk = "SERIAL PRIMARY KEY" if is_pg() else "INTEGER PRIMARY KEY AUTOINCREMENT"
    schema = schema.replace("{PK}", pk)
    conn = get_conn()
    for stmt in schema.split(";"):
        if stmt.strip():
            conn.cursor().execute(stmt)
    if is_pg():
        execute("ALTER TABLE usuario ADD COLUMN IF NOT EXISTS matricula VARCHAR(30)")
        execute("ALTER TABLE usuario ADD COLUMN IF NOT EXISTS curso VARCHAR(120)")
        execute("ALTER TABLE usuario ADD COLUMN IF NOT EXISTS sem_senha BOOLEAN NOT NULL DEFAULT FALSE")
    else:
        user_columns = {row["name"] for row in execute("PRAGMA table_info(usuario)").fetchall()}
        for column, definition in (
            ("matricula", "VARCHAR(30)"),
            ("curso", "VARCHAR(120)"),
            ("sem_senha", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ):
            if column not in user_columns:
                execute(f"ALTER TABLE usuario ADD COLUMN {column} {definition}")
    if is_pg():
        conn.commit()
