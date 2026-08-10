"""
One-time migration: split full-page ArchUnit docs into smaller chunks and
re-index them in a new PostgreSQL/PGVector table (archunit_chunks).

Run once before starting the experiment:

    python -m experiment.rag.rechunk [--dry-run] [--batch-size 32]

What it does:
  1. Reads every row from PGVECTOR_TABLE (the original full-page table).
  2. Splits each page with chunker.split_text().
  3. Embeds each chunk with BAAI/bge-large-en-v1.5.
  4. Writes chunks to a new table  archunit_chunks
     (id, source_id, chunk_index, content, embedding).
  5. Creates a pgvector index on the embedding column.

The original table is left untouched.
After this script, set in .env:
    PGVECTOR_TABLE=archunit_chunks
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import psycopg2
from pgvector.psycopg2 import register_vector
from sentence_transformers import SentenceTransformer

ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(ROOT))

from experiment import config
from experiment.rag.chunker import split_text

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS archunit_chunks (
    id            SERIAL PRIMARY KEY,
    source_id     INTEGER,
    chunk_index   INTEGER,
    content       TEXT NOT NULL,
    embedding     VECTOR(1024)
);
"""

CREATE_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS archunit_chunks_embedding_idx
    ON archunit_chunks
    USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);
"""


def _load_source_docs(conn) -> list[tuple[int, str]]:
    """Return [(id, content)] from the original full-page table."""
    table = config.PGVECTOR_TABLE
    content_col = config.PGVECTOR_CONTENT_COL
    with conn.cursor() as cur:
        cur.execute(f"SELECT id, {content_col} FROM {table} ORDER BY id")
        return cur.fetchall()


def _insert_chunks(conn, rows: list[tuple]):
    """Insert (source_id, chunk_index, content, embedding) rows."""
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO archunit_chunks (source_id, chunk_index, content, embedding) "
            "VALUES (%s, %s, %s, %s::vector)",
            rows,
        )
    conn.commit()


def run(dry_run: bool = False, batch_size: int = 32):
    print(f"Connecting to database...")
    conn = psycopg2.connect(config.DATABASE_URL)
    register_vector(conn)

    if not dry_run:
        with conn.cursor() as cur:
            cur.execute(CREATE_TABLE_SQL)
        conn.commit()
        print("Table archunit_chunks: ready.")

    print(f"Loading source documents from '{config.PGVECTOR_TABLE}'...")
    source_docs = _load_source_docs(conn)
    print(f"Found {len(source_docs)} source documents.")

    # Split all pages into chunks first
    all_chunks: list[tuple[int, int, str]] = []  # (source_id, chunk_index, content)
    for source_id, page_text in source_docs:
        chunks = split_text(page_text)
        for idx, chunk in enumerate(chunks):
            all_chunks.append((source_id, idx, chunk))

    print(f"Total chunks after splitting: {len(all_chunks)}")
    avg = len(all_chunks) / max(len(source_docs), 1)
    print(f"Average chunks per page: {avg:.1f}")

    if dry_run:
        print("[dry-run] Skipping embedding and insertion.")
        conn.close()
        return

    print(f"Loading embedding model '{config.EMBEDDING_MODEL}'...")
    model = SentenceTransformer(config.EMBEDDING_MODEL)

    # Embed in batches
    texts = [c[2] for c in all_chunks]
    rows_to_insert = []

    for i in range(0, len(texts), batch_size):
        batch_texts = texts[i : i + batch_size]
        batch_meta = all_chunks[i : i + batch_size]

        embeddings = model.encode(batch_texts, normalize_embeddings=True, show_progress_bar=False)

        for (source_id, chunk_idx, content), emb in zip(batch_meta, embeddings):
            rows_to_insert.append((source_id, chunk_idx, content, emb.tolist()))

        done = min(i + batch_size, len(texts))
        print(f"  Embedded {done}/{len(texts)} chunks...", end="\r")

    print(f"\nInserting {len(rows_to_insert)} rows into archunit_chunks...")
    _insert_chunks(conn, rows_to_insert)

    print("Creating IVFFlat index (this may take a moment)...")
    with conn.cursor() as cur:
        cur.execute(CREATE_INDEX_SQL)
    conn.commit()

    conn.close()
    print("\nDone! Update your .env:")
    print("  PGVECTOR_TABLE=archunit_chunks")


def main():
    parser = argparse.ArgumentParser(description="Rechunk ArchUnit docs into PGVector")
    parser.add_argument("--dry-run", action="store_true", help="Show chunk counts without writing to DB")
    parser.add_argument("--batch-size", type=int, default=32, help="Embedding batch size (default: 32)")
    args = parser.parse_args()
    run(dry_run=args.dry_run, batch_size=args.batch_size)


if __name__ == "__main__":
    main()
