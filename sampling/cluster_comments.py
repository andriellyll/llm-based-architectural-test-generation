"""
Agrupamento de comentários por tópico usando BERTopic.

Pipeline:
  1. Carrega o CSV do dataset
  2. Gera embeddings semânticos com sentence-transformers (cache em disco)
  3. Roda BERTopic para descobrir tópicos automaticamente
  4. Salva CSV com topic_id, topic_keywords e topic_label por comentário
  5. Exibe sumário dos tópicos descobertos
  6. (Opcional) Extrai amostra estratificada com N comentários por tópico

Uso:
    python cluster_comments.py \\
        --input ../dataset-collection/dataset_filtered_2020.csv \\
        --output clustered.csv \\
        --sample-output sample.csv \\
        --n-per-topic 10

Dependências: bertopic, sentence-transformers, umap-learn, hdbscan, pandas
"""

from __future__ import annotations

import argparse
import logging
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

# -----------------------------------------------------------------------
# CONFIGURACAO
# -----------------------------------------------------------------------

RANDOM_SEED = 42

# Coluna de texto dos comentários
TEXT_COLUMN = "comment_body"

# Modelo de embeddings (leve e rápido para texto técnico em inglês)
DEFAULT_EMBEDDING_MODEL = "all-MiniLM-L6-v2"

# Tamanho mínimo de tópico: tópicos com menos comentários são marcados como outlier
DEFAULT_MIN_TOPIC_SIZE = 50

# Número de palavras-chave exibidas por tópico
N_KEYWORDS = 8

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# Stopwords adicionais para comentários técnicos de code review
# (complementam o stop_words="english" do sklearn; mantido pequeno para não
# remover termos que podem ser discriminativos em contexto arquitetural)
EXTRA_STOPWORDS = [
    "doesn", "don", "isn", "aren", "wasn", "didn", "won", "wouldn",
    "nit", "lgtm", "wdyt", "afaik", "imo", "fyi",
]


# -----------------------------------------------------------------------
# PRE-PROCESSAMENTO PARA KEYWORDS
# -----------------------------------------------------------------------

_CODE_BLOCK_RE = re.compile(r"```[\s\S]*?```")
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_URL_RE = re.compile(r"https?://\S+")
_MENTION_RE = re.compile(r"@\w+")
_ISOLATED_NUMBER_RE = re.compile(r"\b\d+\b")
_WHITESPACE_RE = re.compile(r"\s+")


def preprocess_for_keywords(text: str) -> str:
    """Limpa o texto para melhorar a qualidade das keywords do c-TF-IDF.

    Remove blocos de código, código inline, URLs, @mentions e números soltos —
    elementos que poluem as keywords mas não representam tópicos arquiteturais.
    Usado apenas para o vectorizer/c-TF-IDF; os embeddings usam o texto original.
    """
    if not isinstance(text, str):
        return ""
    text = _CODE_BLOCK_RE.sub(" ", text)
    text = _INLINE_CODE_RE.sub(" ", text)
    text = _URL_RE.sub(" ", text)
    text = _MENTION_RE.sub(" ", text)
    text = _ISOLATED_NUMBER_RE.sub(" ", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    return text


# -----------------------------------------------------------------------
# EMBEDDINGS
# -----------------------------------------------------------------------

def load_or_compute_embeddings(
    texts: list[str],
    model_name: str,
    cache_path: Path,
) -> np.ndarray:
    """Carrega embeddings do cache ou computa e salva.

    O cache evita reprocessar os 41K comentários a cada execução.
    """
    if cache_path.exists():
        log.info("Carregando embeddings do cache: %s", cache_path)
        return np.load(str(cache_path))

    log.info("Gerando embeddings com '%s' para %d textos...", model_name, len(texts))
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(model_name)
    embeddings = model.encode(
        texts,
        show_progress_bar=True,
        batch_size=64,
        convert_to_numpy=True,
    )
    np.save(str(cache_path), embeddings)
    log.info("Embeddings salvos em: %s  shape=%s", cache_path, embeddings.shape)
    return embeddings


# -----------------------------------------------------------------------
# CLUSTERING COM BERTOPIC
# -----------------------------------------------------------------------

def run_bertopic(
    texts_for_keywords: list[str],
    embeddings: np.ndarray,
    min_topic_size: int,
    min_samples: int = 5,
) -> tuple:
    """Roda BERTopic e retorna (topic_model, topics, probs).

    texts_for_keywords deve ser o texto pré-processado (sem código, URLs, etc.)
    para que o c-TF-IDF produza keywords mais limpas. Os embeddings são
    pré-computados a partir do texto original para melhor qualidade semântica.
    """
    from bertopic import BERTopic
    from umap import UMAP
    from hdbscan import HDBSCAN
    from sklearn.feature_extraction.text import CountVectorizer

    umap_model = UMAP(
        n_neighbors=15,
        n_components=5,
        min_dist=0.0,
        metric="cosine",
        random_state=RANDOM_SEED,
    )

    hdbscan_model = HDBSCAN(
        min_cluster_size=min_topic_size,
        min_samples=min_samples,
        metric="euclidean",
        cluster_selection_method="eom",
        prediction_data=True,
    )

    from bertopic.vectorizers import ClassTfidfTransformer

    all_stopwords = list(CountVectorizer(stop_words="english").get_stop_words()) + EXTRA_STOPWORDS
    vectorizer = CountVectorizer(
        stop_words=all_stopwords,
        ngram_range=(1, 2),
        min_df=2,
    )
    # reduce_frequent_words penaliza palavras que aparecem em muitos tópicos (semelhante a IDF)
    ctfidf_model = ClassTfidfTransformer(reduce_frequent_words=True)

    topic_model = BERTopic(
        umap_model=umap_model,
        hdbscan_model=hdbscan_model,
        vectorizer_model=vectorizer,
        ctfidf_model=ctfidf_model,
        top_n_words=N_KEYWORDS,
        verbose=True,
        calculate_probabilities=False,
    )

    log.info("Executando BERTopic (min_topic_size=%d, min_samples=%d)...", min_topic_size, min_samples)
    topics, probs = topic_model.fit_transform(texts_for_keywords, embeddings)
    return topic_model, topics, probs


def reduce_outliers(
    topic_model,
    texts: list[str],
    topics: list[int],
    embeddings: np.ndarray,
    threshold: float = 0.0,
) -> list[int]:
    """Reassocia outliers (topic -1) ao tópico mais próximo por similaridade de embedding.

    threshold: similaridade mínima para aceitar a reassociação (0.0 = aceita sempre).
    Após a reassociação, atualiza as representações dos tópicos.
    """
    log.info("Reduzindo outliers via estratégia 'embeddings' (threshold=%.2f)...", threshold)
    before = topics.count(-1)

    new_topics = topic_model.reduce_outliers(
        texts,
        topics,
        strategy="embeddings",
        embeddings=embeddings,
        threshold=threshold,
    )
    # Não chamamos update_topics: as keywords originais (pré-reassociação) são mais
    # limpas e já refletem bem o conteúdo de cada tópico. update_topics recomputa
    # as representações com os novos membros e pode degradar a qualidade das keywords.

    after = new_topics.count(-1)
    log.info("Outliers: %d -> %d (-%d reassociados)", before, after, before - after)
    return new_topics


# -----------------------------------------------------------------------
# SUMARIO DOS TOPICOS
# -----------------------------------------------------------------------

def print_topic_summary(df: pd.DataFrame) -> None:
    """Exibe sumário dos tópicos usando as keywords já filtradas do dataframe."""
    summary = (
        df.groupby("topic_id")
        .agg(n=("topic_id", "count"), keywords=("topic_keywords", "first"), label=("topic_label", "first"))
        .reset_index()
        .sort_values("topic_id")
    )

    n_topics = (summary["topic_id"] != -1).sum()
    print("\n" + "=" * 70)
    print(f"TOPICOS DESCOBERTOS: {n_topics} topicos + outliers (topic -1)")
    print("=" * 70)

    for _, row in summary.iterrows():
        tid = row["topic_id"]
        label = "OUTLIERS (sem topico)" if tid == -1 else f"Topico {tid}"
        print(f"\n  [{label}]  n={row['n']}")
        print(f"  Palavras-chave: {row['keywords'] or '—'}")

    print("=" * 70 + "\n")


# -----------------------------------------------------------------------
# AMOSTRA ESTRATIFICADA POR TOPICO
# -----------------------------------------------------------------------

def extract_stratified_sample(
    df: pd.DataFrame,
    n_total: int,
    min_per_stratum: int = 5,
    exclude_outliers: bool = True,
) -> pd.DataFrame:
    """Amostragem estratificada proporcional com mínimo garantido por estrato.

    Cada tópico recebe max(min_per_stratum, ceil(n_total * N_h / N)) amostras,
    onde N_h é o tamanho do tópico e N é o total da população.
    Outliers (topic_id == -1) são excluídos por padrão.
    """
    source = df[df["topic_id"] != -1] if exclude_outliers else df
    N = len(source)

    pieces = []
    allocation = {}
    for topic_id, group in source.groupby("topic_id"):
        n_h = max(min_per_stratum, math.ceil(n_total * len(group) / N))
        n_h = min(n_h, len(group))  # não pode exceder o tamanho do estrato
        allocation[topic_id] = n_h
        pieces.append(group.sample(n=n_h, random_state=RANDOM_SEED))

    sampled = pd.concat(pieces, ignore_index=True)

    log.info("Alocacao proporcional (n_total=%d, min=%d):", n_total, min_per_stratum)
    for tid, n_h in sorted(allocation.items()):
        stratum_size = len(source[source["topic_id"] == tid])
        log.info("  Topico %s: %d / %d (%.1f%%)", tid, n_h, stratum_size, 100 * n_h / stratum_size)
    log.info("Amostra total: %d comentarios de %d topicos", len(sampled), sampled["topic_id"].nunique())
    return sampled


# -----------------------------------------------------------------------
# MAIN
# -----------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Agrupa comentários de PR por tópico usando BERTopic."
    )
    parser.add_argument("--input", required=True, help="CSV de entrada (dataset de comentários)")
    parser.add_argument("--output", required=True, help="CSV de saída com topic_id e topic_label")
    parser.add_argument("--sample-output", default=None, help="CSV da amostra estratificada (opcional)")
    parser.add_argument("--n-total", type=int, default=400,
                        help="Tamanho total da amostra para alocacao proporcional (padrão: 400)")
    parser.add_argument("--min-per-stratum", type=int, default=5,
                        help="Mínimo de amostras por tópico (padrão: 5)")
    parser.add_argument("--embedding-model", default=DEFAULT_EMBEDDING_MODEL,
                        help=f"Modelo sentence-transformers (padrão: {DEFAULT_EMBEDDING_MODEL})")
    parser.add_argument("--embeddings-cache", default=None,
                        help="Caminho para cache dos embeddings .npy (padrão: <output>.embeddings.npy)")
    parser.add_argument("--min-topic-size", type=int, default=DEFAULT_MIN_TOPIC_SIZE,
                        help=f"Tamanho mínimo de tópico (padrão: {DEFAULT_MIN_TOPIC_SIZE})")
    parser.add_argument("--text-column", default=TEXT_COLUMN,
                        help=f"Nome da coluna de texto (padrão: {TEXT_COLUMN})")
    parser.add_argument("--include-outliers-in-sample", action="store_true",
                        help="Incluir comentários do tópico -1 (outliers) na amostra")
    parser.add_argument("--min-samples", type=int, default=5,
                        help="min_samples do HDBSCAN — valores menores = menos outliers (padrão: 5)")
    parser.add_argument("--reduce-outliers", action="store_true",
                        help="Reassociar outliers ao tópico mais próximo após o clustering")
    parser.add_argument("--reduce-outliers-threshold", type=float, default=0.0,
                        help="Similaridade mínima para reassociar outlier (0.0=sempre, padrão: 0.0)")
    parser.add_argument("--nr-topics", type=int, default=None,
                        help="Mesclar tópicos até atingir este número (usa reduce_topics do BERTopic)")
    args = parser.parse_args()

    input_path = Path(args.input)
    output_path = Path(args.output)
    embeddings_cache = Path(args.embeddings_cache) if args.embeddings_cache else \
        output_path.with_suffix(".embeddings.npy")

    # ------------------------------------------------------------------
    # Carregar dados
    # ------------------------------------------------------------------
    log.info("Carregando CSV: %s", input_path)
    df = pd.read_csv(input_path, dtype=str, low_memory=False)
    log.info("Linhas: %d | Colunas: %d", len(df), len(df.columns))

    text_col = args.text_column
    if text_col not in df.columns:
        log.error("Coluna '%s' nao encontrada. Colunas disponíveis: %s", text_col, list(df.columns))
        sys.exit(1)

    texts = df[text_col].fillna("").tolist()

    # Texto limpo usado apenas para o vectorizer/c-TF-IDF (keywords)
    # Os embeddings são gerados a partir do texto original para melhor qualidade semântica
    log.info("Pré-processando textos para keywords...")
    texts_clean = [preprocess_for_keywords(t) for t in texts]

    # ------------------------------------------------------------------
    # Embeddings (texto original)
    # ------------------------------------------------------------------
    embeddings_cache.parent.mkdir(parents=True, exist_ok=True)
    embeddings = load_or_compute_embeddings(texts, args.embedding_model, embeddings_cache)

    # ------------------------------------------------------------------
    # BERTopic (texto limpo para keywords, embeddings do texto original)
    # ------------------------------------------------------------------
    topic_model, topics, _ = run_bertopic(
        texts_clean, embeddings, args.min_topic_size, min_samples=args.min_samples
    )

    # ------------------------------------------------------------------
    # Reducao de topicos (opcional) — mescla tópicos similares
    # ------------------------------------------------------------------
    if args.nr_topics:
        original_count = len(set(topics)) - (1 if -1 in topics else 0)
        log.info("Mesclando %d topicos -> %d via reduce_topics...", original_count, args.nr_topics)
        topic_model.reduce_topics(texts_clean, nr_topics=args.nr_topics)
        topics = topic_model.topics_
        final_count = len(set(topics)) - (1 if -1 in topics else 0)
        log.info("Topicos apos mesclagem: %d", final_count)

    # ------------------------------------------------------------------
    # Reducao de outliers (opcional)
    # ------------------------------------------------------------------
    if args.reduce_outliers:
        topics = reduce_outliers(
            topic_model, texts_clean, topics, embeddings,
            threshold=args.reduce_outliers_threshold,
        )

    # ------------------------------------------------------------------
    # Adicionar colunas de tópico ao dataframe
    # ------------------------------------------------------------------
    from sklearn.feature_extraction.text import CountVectorizer as _CV
    _sw = set(_CV(stop_words="english").get_stop_words()) | set(EXTRA_STOPWORDS)

    def _clean_keywords(raw: list[str]) -> list[str]:
        """Remove stopwords residuais das keywords; fallback para raw se tudo for filtrado."""
        filtered = [w for w in raw if w.lower() not in _sw and len(w) > 2]
        return filtered if filtered else [w for w in raw if len(w) > 2]

    topic_info_map = {
        row["Topic"]: _clean_keywords(row.get("Representation", []))
        for _, row in topic_model.get_topic_info().iterrows()
    }

    df["topic_id"] = topics
    df["topic_keywords"] = df["topic_id"].map(
        lambda tid: ", ".join(topic_info_map.get(tid, [])[:5])
    )
    df["topic_label"] = df["topic_id"].map(
        lambda tid: (
            "outlier"
            if tid == -1
            else f"topic_{tid}_" + "_".join(topic_info_map.get(tid, ["?"])[:3])
        )
    )

    # ------------------------------------------------------------------
    # Sumário
    # ------------------------------------------------------------------
    print_topic_summary(df)

    outlier_count = (df["topic_id"] == -1).sum()
    outlier_pct = 100 * outlier_count / len(df)
    log.info("Outliers (topic -1): %d (%.1f%% do total)", outlier_count, outlier_pct)

    # ------------------------------------------------------------------
    # Salvar CSV enriquecido
    # ------------------------------------------------------------------
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)
    log.info("CSV com tópicos salvo em: %s", output_path)

    # ------------------------------------------------------------------
    # Amostra estratificada (opcional)
    # ------------------------------------------------------------------
    if args.sample_output:
        sample_df = extract_stratified_sample(
            df,
            n_total=args.n_total,
            min_per_stratum=args.min_per_stratum,
            exclude_outliers=not args.include_outliers_in_sample,
        )
        Path(args.sample_output).parent.mkdir(parents=True, exist_ok=True)
        sample_df.to_csv(args.sample_output, index=False)
        log.info("Amostra salva em: %s (%d comentários)", args.sample_output, len(sample_df))


if __name__ == "__main__":
    main()
