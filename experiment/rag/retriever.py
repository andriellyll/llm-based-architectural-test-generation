"""Retrieval from the existing LlamaIndex/PGVector store (set up by db_creation.py).

Uses the same PGVectorStore + HNSW + hybrid search config from the original
experiment so we query the exact same index.

HyDE (Hypothetical Document Embeddings):
  retrieve_with_hyde(query, llm_client) generates a hypothetical ArchUnit
  documentation paragraph for the query before embedding, bridging the
  vocabulary gap between short PR comments and API documentation.
  Used only in the agent approach; the RAG approach uses plain retrieve().

Environment variables (set in .env):
  POSTGRES_USER      (default: postgres)
  POSTGRES_PASSWORD  (default: mysecretpassword)
  POSTGRES_HOST      (default: localhost)
  POSTGRES_PORT      (default: 5432)
  POSTGRES_DB        (default: archunit_docs)
  POSTGRES_TABLE     (default: docs)
"""

from __future__ import annotations

import os

from llama_index.core import VectorStoreIndex, Settings
from llama_index.embeddings.huggingface import HuggingFaceEmbedding
from llama_index.vector_stores.postgres import PGVectorStore
from sqlalchemy import make_url

from experiment import config

_index: VectorStoreIndex | None = None


def _get_index() -> VectorStoreIndex:
    global _index
    if _index is None:
        os.environ["CUDA_VISIBLE_DEVICES"] = ""  # force CPU, same as original

        Settings.embed_model = HuggingFaceEmbedding(
            model_name=config.EMBEDDING_MODEL,
            device="cpu",
        )

        vector_store = PGVectorStore.from_params(
            database=config.PG_DB,
            host=config.PG_HOST,
            password=config.PG_PASSWORD,
            port=int(config.PG_PORT),
            user=config.PG_USER,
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
        _index = VectorStoreIndex.from_vector_store(vector_store=vector_store)
    return _index


def retrieve(query: str, k: int | None = None) -> list[str]:
    """Return top-k ArchUnit documentation chunks most relevant to query."""
    k = k or config.RAG_TOP_K
    retriever = _get_index().as_retriever(
        similarity_top_k=k,
        vector_store_query_mode="hybrid",
        sparse_top_k=2,
    )
    nodes = retriever.retrieve(query)
    return [node.get_content() for node in nodes]


_HYDE_PROMPT = """\
Write a short paragraph (3-5 sentences) from ArchUnit documentation that explains \
how to write an ArchUnit test for the following architectural constraint.
Include specific ArchUnit API method names (e.g. noClasses(), resideInAPackage, \
dependOnClassesThat, implement, etc.).
Write ONLY the documentation paragraph — no preamble, no explanation.

Architectural constraint: {query}"""


def retrieve_with_hyde(query: str, llm_client, k: int | None = None) -> list[str]:
    """HyDE retrieval: embed a hypothetical documentation passage instead of the raw query."""
    response = llm_client.complete(
        [{"role": "user", "content": _HYDE_PROMPT.format(query=query)}]
    )
    hypothetical_doc = response.content.strip()
    return retrieve(hypothetical_doc, k)


if __name__ == "__main__":
    import sys

    query = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else input("Query: ")
    k = 3

    print(f"\nQuery: {query!r}")
    print(f"Top {k} chunks:\n" + "=" * 60)
    for i, chunk in enumerate(retrieve(query, k=k), 1):
        print(f"\n[{i}]\n{chunk}\n" + "-" * 60)
