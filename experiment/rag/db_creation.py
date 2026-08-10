"""
Create (or recreate) the PostgreSQL/PGVector database with ArchUnit documentation.

Drops and recreates the database from scratch, then indexes HTML files
from the ArchUnit Javadoc using LlamaIndex + BAAI/bge-large-en-v1.5.

Only the `lang/` and `library/` subpackages are indexed (176 files):
  - lang/     → the rule DSL: ArchRuleDefinition, noClasses(), classes(), fluent syntax
  - library/  → high-level helpers: layeredArchitecture(), slices(), cycle detection

Chunking strategy — method-level:
  Each <section class="detail"> in the Javadoc HTML becomes one document chunk:
    Class: <class name>
    Package: <package>
    Method: <method name>
    Signature: <clean Java signature>
    Description: <.block text>

  This is much more useful than raw <p> tags because each chunk is semantically
  self-contained (one method = one chunk) and contains the method name that the
  LLM will use in generated tests.

Usage:
    python -m experiment.rag.db_creation [--docs-dir PATH]

    --docs-dir  Path to the archunit/ root HTML docs directory.
                Default: sibling repo llm-architectural-conformance-study.

Requires Docker (PostgreSQL + pgvector) to be running.
"""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(ROOT))

os.environ["CUDA_VISIBLE_DEVICES"] = ""  # force CPU

import psycopg2
from bs4 import BeautifulSoup
from llama_index.core import Document, Settings, StorageContext, VectorStoreIndex
from llama_index.embeddings.huggingface import HuggingFaceEmbedding
from llama_index.vector_stores.postgres import PGVectorStore
from sqlalchemy import make_url

from experiment import config

DEFAULT_DOCS_DIR = (
    ROOT.parent
    / "llm-architectural-conformance-study"
    / "test_generation"
    / "archunit-docs"
    / "archunit"
)

INDEXED_SUBPACKAGES = ["lang", "library"]


# ---------------------------------------------------------------------------
# Custom Javadoc parser
# ---------------------------------------------------------------------------

def _clean_signature(sig_text: str) -> str:
    """Remove @PublicAPI annotation lines from a method signature."""
    return "\n".join(
        line for line in sig_text.splitlines()
        if line.strip() and not line.strip().startswith("@")
    ).strip()


def _parse_file(filepath: Path) -> list[Document]:
    """Parse one Javadoc HTML file into method-level Document chunks."""
    with open(filepath, encoding="utf-8") as f:
        soup = BeautifulSoup(f.read(), "html.parser")

    # Class name and package
    title_el = soup.find("h1", class_="title")
    class_name = title_el.text.strip() if title_el else filepath.stem
    # Remove "Class " / "Interface " prefix that Javadoc adds
    for prefix in ("Class ", "Interface ", "Enum ", "Annotation Interface "):
        if class_name.startswith(prefix):
            class_name = class_name[len(prefix):]
            break

    package_el = soup.select_one(".sub-title a")
    package = package_el.text.strip() if package_el else ""

    detail_sections = soup.select("section.detail")
    documents = []

    if not detail_sections:
        # No method sections — fall back to all .block content as one chunk
        blocks = [b.text.strip() for b in soup.select(".block") if b.text.strip()]
        if blocks:
            text = f"Class: {class_name}\nPackage: {package}\n\n" + "\n\n".join(blocks)
            documents.append(Document(text=text, metadata={"source": str(filepath)}))
        return documents

    for section in detail_sections:
        name_el = section.find("h3")
        sig_el = section.select_one(".member-signature")
        blocks = [b.text.strip() for b in section.select(".block") if b.text.strip()]

        method_name = name_el.text.strip() if name_el else ""
        signature = _clean_signature(sig_el.text) if sig_el else ""
        description = " ".join(blocks)

        parts = [f"Class: {class_name}"]
        if package:
            parts.append(f"Package: {package}")
        if method_name:
            parts.append(f"Method: {method_name}")
        if signature:
            parts.append(f"Signature: {signature}")
        if description:
            parts.append(f"Description: {description}")

        text = "\n".join(parts)
        if text.strip():
            documents.append(Document(
                text=text,
                metadata={"source": str(filepath), "method": method_name},
            ))

    return documents


def parse_javadoc(html_files: list[Path]) -> list[Document]:
    documents = []
    for filepath in html_files:
        documents.extend(_parse_file(filepath))
    return documents


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def run(docs_dir: Path):
    if not docs_dir.exists():
        print(f"Error: docs directory not found: {docs_dir}", file=sys.stderr)
        print("Pass --docs-dir with the correct path to the ArchUnit HTML files.")
        sys.exit(1)

    html_files = []
    for subpkg in INDEXED_SUBPACKAGES:
        subdir = docs_dir / subpkg
        if not subdir.exists():
            print(f"Warning: subpackage directory not found, skipping: {subdir}")
            continue
        found = list(subdir.rglob("*.html"))
        print(f"  {subpkg}/  →  {len(found)} files")
        html_files.extend(found)

    total_available = len(list(docs_dir.rglob("*.html")))
    print(f"Indexing {len(html_files)} / {total_available} HTML files "
          f"(skipping core/, base/, root-level)")

    if not html_files:
        print("Error: no HTML files found to index.", file=sys.stderr)
        sys.exit(1)

    connection_string = (
        f"postgresql://{config.PG_USER}:{config.PG_PASSWORD}"
        f"@{config.PG_HOST}:{config.PG_PORT}"
    )

    # --- Drop and recreate the database ---
    print(f"\nRecreating database '{config.PG_DB}'...")
    conn = psycopg2.connect(connection_string)
    conn.autocommit = True
    with conn.cursor() as c:
        c.execute(f"DROP DATABASE IF EXISTS {config.PG_DB}")
        c.execute(f"CREATE DATABASE {config.PG_DB}")
    conn.close()
    print("Database created.")

    # --- Parse HTML into method-level chunks ---
    print("\nParsing Javadoc HTML into method-level chunks...")
    documents = parse_javadoc(html_files)
    print(f"Total chunks: {len(documents)}  "
          f"(avg {len(documents) / max(len(html_files), 1):.1f} per file)")

    # --- Embed and index ---
    print(f"\nLoading embedding model '{config.EMBEDDING_MODEL}'...")
    Settings.embed_model = HuggingFaceEmbedding(
        model_name=config.EMBEDDING_MODEL,
        device="cpu",
    )

    print("Creating PGVectorStore with HNSW index...")
    url = make_url(connection_string)
    vector_store = PGVectorStore.from_params(
        database=config.PG_DB,
        host=url.host,
        password=url.password,
        port=url.port,
        user=url.username,
        table_name=config.PG_TABLE,
        embed_dim=1024,
        hybrid_search=True,
        hnsw_kwargs={
            "hnsw_m": 16,
            "hnsw_ef_construction": 64,
            "hnsw_ef_search": 40,
            "hnsw_dist_method": "vector_cosine_ops",
        },
    )

    storage_context = StorageContext.from_defaults(vector_store=vector_store)
    VectorStoreIndex.from_documents(documents, storage_context=storage_context, show_progress=True)

    print(f"\nDone! Index created: database='{config.PG_DB}', table='{config.PG_TABLE}'.")


def main():
    parser = argparse.ArgumentParser(description="Create ArchUnit docs PGVector index")
    parser.add_argument(
        "--docs-dir",
        type=Path,
        default=DEFAULT_DOCS_DIR,
        help=(
            f"Path to the archunit/ root HTML docs directory (default: {DEFAULT_DOCS_DIR}). "
            "Only lang/ and library/ subpackages will be indexed."
        ),
    )
    args = parser.parse_args()
    run(args.docs_dir)


if __name__ == "__main__":
    main()
