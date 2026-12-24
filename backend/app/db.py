import psycopg

from app.config import settings


def connect() -> psycopg.Connection:
    # ponytail: new connection per request; add psycopg_pool if latency shows it matters.
    return psycopg.connect(
        host="127.0.0.1",
        port=settings.postgres_port,
        user="rag",
        dbname="rag",
        password=settings.postgres_password,
        connect_timeout=3,
    )
