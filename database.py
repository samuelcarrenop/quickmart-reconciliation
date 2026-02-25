import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "quickmart.db")


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.executescript("""
        CREATE TABLE IF NOT EXISTS orders (
            order_id     TEXT PRIMARY KEY,
            amount       REAL NOT NULL,
            currency     TEXT NOT NULL,
            created_at   TEXT NOT NULL,
            customer_id  TEXT NOT NULL,
            reference    TEXT,
            status       TEXT DEFAULT 'pending'
        );

        CREATE TABLE IF NOT EXISTS payments (
            payment_id   TEXT PRIMARY KEY,
            amount       REAL NOT NULL,
            currency     TEXT NOT NULL,
            paid_at      TEXT NOT NULL,
            processor    TEXT NOT NULL,
            reference    TEXT,
            customer_id  TEXT
        );

        CREATE TABLE IF NOT EXISTS matches (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id        TEXT NOT NULL,
            payment_id      TEXT NOT NULL,
            confidence      INTEGER NOT NULL,
            status          TEXT NOT NULL,
            match_reasons   TEXT,
            created_at      TEXT DEFAULT (datetime('now')),
            UNIQUE(order_id),
            UNIQUE(payment_id)
        );
    """)

    conn.commit()
    conn.close()


def reset_db():
    """Clear all tables to allow re-running reconciliation."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.executescript("""
        DELETE FROM matches;
        DELETE FROM payments;
        DELETE FROM orders;
    """)
    conn.commit()
    conn.close()
