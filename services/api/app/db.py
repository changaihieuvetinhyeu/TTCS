import psycopg

from app.config import settings


def get_conn():
    return psycopg.connect(settings.DATABASE_URL)
