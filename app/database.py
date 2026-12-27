import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "assistant.db"


def get_connection(db_path=DB_PATH):
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _table_exists(conn, table_name):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone() is not None


def _migrate_documents_table(conn):
    """Upgrade the original global document tables to per-session ownership."""
    columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(documents)").fetchall()
    }
    if "owner_id" in columns:
        return

    # Rebuild both tables so filename uniqueness is scoped to an owner.
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.commit()
    conn.executescript(
        """
        BEGIN;
        ALTER TABLE document_chunks RENAME TO document_chunks_old;
        ALTER TABLE documents RENAME TO documents_old;

        CREATE TABLE documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id TEXT NOT NULL,
            filename TEXT NOT NULL,
            uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(owner_id, filename)
        );

        INSERT INTO documents(id, owner_id, filename, uploaded_at)
        SELECT id, 'legacy', filename, uploaded_at FROM documents_old;

        CREATE TABLE document_chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL,
            chunk_index INTEGER NOT NULL,
            page_number INTEGER,
            content TEXT NOT NULL,
            FOREIGN KEY(document_id) REFERENCES documents(id) ON DELETE CASCADE
        );

        INSERT INTO document_chunks(id, document_id, chunk_index, page_number, content)
        SELECT id, document_id, chunk_index, page_number, content
        FROM document_chunks_old;

        DROP TABLE document_chunks_old;
        DROP TABLE documents_old;
        COMMIT;
        """
    )
    conn.execute("PRAGMA foreign_keys = ON")
    conn.commit()


def initialize_database(conn):
    if _table_exists(conn, "documents") and _table_exists(conn, "document_chunks"):
        _migrate_documents_table(conn)

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id TEXT NOT NULL,
            filename TEXT NOT NULL,
            uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(owner_id, filename)
        );

        CREATE TABLE IF NOT EXISTS document_chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL,
            chunk_index INTEGER NOT NULL,
            page_number INTEGER,
            content TEXT NOT NULL,
            FOREIGN KEY(document_id) REFERENCES documents(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS conversations (
            thread_id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            thread_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(thread_id) REFERENCES conversations(thread_id) ON DELETE CASCADE
        );
        """
    )

    # Upgrade conversations created by the original version.
    conversation_columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(conversations)").fetchall()
    }
    if "owner_id" not in conversation_columns:
        conn.execute(
            "ALTER TABLE conversations ADD COLUMN owner_id TEXT NOT NULL DEFAULT 'legacy'"
        )

    conn.commit()


def save_document_chunks(conn, owner_id, filename, chunks):
    with conn:
        old = conn.execute(
            "SELECT id FROM documents WHERE owner_id = ? AND filename = ?",
            (owner_id, filename),
        ).fetchone()

        if old:
            document_id = old["id"]
            conn.execute(
                "DELETE FROM document_chunks WHERE document_id = ?",
                (document_id,),
            )
        else:
            cursor = conn.execute(
                "INSERT INTO documents(owner_id, filename) VALUES (?, ?)",
                (owner_id, filename),
            )
            document_id = cursor.lastrowid

        for index, chunk in enumerate(chunks):
            conn.execute(
                """
                INSERT INTO document_chunks
                    (document_id, chunk_index, page_number, content)
                VALUES (?, ?, ?, ?)
                """,
                (
                    document_id,
                    index,
                    chunk.metadata.get("page"),
                    chunk.page_content,
                ),
            )


def list_documents(conn, owner_id):
    rows = conn.execute(
        """
        SELECT d.filename, COUNT(c.id) AS chunk_count
        FROM documents d
        LEFT JOIN document_chunks c ON d.id = c.document_id
        WHERE d.owner_id = ?
        GROUP BY d.id
        ORDER BY d.uploaded_at DESC
        """,
        (owner_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def load_all_chunks(conn, owner_id):
    rows = conn.execute(
        """
        SELECT d.filename, c.page_number, c.content
        FROM document_chunks c
        JOIN documents d ON d.id = c.document_id
        WHERE d.owner_id = ?
        ORDER BY d.filename, c.chunk_index
        """,
        (owner_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def save_message(conn, owner_id, thread_id, role, content):
    with conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO conversations(thread_id, owner_id)
            VALUES (?, ?)
            """,
            (thread_id, owner_id),
        )
        conn.execute(
            """
            INSERT INTO messages(thread_id, role, content)
            SELECT ?, ?, ?
            WHERE EXISTS (
                SELECT 1 FROM conversations
                WHERE thread_id = ? AND owner_id = ?
            )
            """,
            (thread_id, role, content, thread_id, owner_id),
        )


def get_messages(conn, owner_id, thread_id):
    rows = conn.execute(
        """
        SELECT m.role, m.content
        FROM messages m
        JOIN conversations c ON c.thread_id = m.thread_id
        WHERE c.owner_id = ? AND c.thread_id = ?
        ORDER BY m.id
        """,
        (owner_id, thread_id),
    ).fetchall()
    return [dict(row) for row in rows]


def _delete_checkpoints(conn, thread_ids):
    if not thread_ids:
        return

    placeholders = ",".join("?" for _ in thread_ids)
    for table in ("writes", "checkpoints", "blobs", "checkpoint_writes", "checkpoint_blobs"):
        if _table_exists(conn, table):
            conn.execute(
                f"DELETE FROM {table} WHERE thread_id IN ({placeholders})",
                tuple(thread_ids),
            )


def delete_conversation_messages(conn, owner_id, thread_id):
    with conn:
        owns_thread = conn.execute(
            "SELECT 1 FROM conversations WHERE owner_id=? AND thread_id=?",
            (owner_id, thread_id),
        ).fetchone()
        if not owns_thread:
            return
        _delete_checkpoints(conn, [thread_id])
        conn.execute("DELETE FROM messages WHERE thread_id = ?", (thread_id,))
        conn.execute(
            "DELETE FROM conversations WHERE owner_id=? AND thread_id=?",
            (owner_id, thread_id),
        )


def delete_owner_data(conn, owner_id):
    """Delete this Streamlit session's documents, messages, conversations and checkpoints."""
    thread_rows = conn.execute(
        "SELECT thread_id FROM conversations WHERE owner_id = ?",
        (owner_id,),
    ).fetchall()
    thread_ids = [row["thread_id"] for row in thread_rows]

    with conn:
        _delete_checkpoints(conn, thread_ids)
        conn.execute(
            """
            DELETE FROM document_chunks
            WHERE document_id IN (
                SELECT id FROM documents WHERE owner_id = ?
            )
            """,
            (owner_id,),
        )
        conn.execute("DELETE FROM documents WHERE owner_id = ?", (owner_id,))
        if thread_ids:
            placeholders = ",".join("?" for _ in thread_ids)
            conn.execute(
                f"DELETE FROM messages WHERE thread_id IN ({placeholders})",
                tuple(thread_ids),
            )
        conn.execute("DELETE FROM conversations WHERE owner_id = ?", (owner_id,))
