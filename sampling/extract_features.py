"""
Extração de features objetivas e reproduzíveis para amostragem estratificada.

Uso:
    python extract_features.py --input ../dataset-collection/dataset_filtered_2020.csv \\
                               --output enriched.csv \\
                               [--cache-dir .cache] \\
                               [--summary summary.txt] \\
                               [--normalize]

Requer a variável de ambiente GITHUB_TOKEN (via arquivo .env).
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import time
from itertools import combinations
from pathlib import Path
from typing import Optional

import dotenv
import pandas as pd

# -----------------------------------------------------------------------
# CONFIGURAÇÃO
# -----------------------------------------------------------------------

RANDOM_SEED = 42

# Sobrescrever mapeamento automático de colunas se necessário (None = detectar automaticamente)
COLUMN_OVERRIDES: dict[str, Optional[str]] = {
    "text": None,
    "repository": None,
    "url": None,
    "file_path": None,
    "author": None,
    "comment_id": None,
}

# Candidatos ordenados por prioridade para detecção de colunas
COLUMN_CANDIDATES: dict[str, list[str]] = {
    "text": ["comment_body", "body", "text", "content", "message", "discussion", "description"],
    "repository": ["repository", "full_name", "repo", "project", "project_name"],
    "url": ["comment_url", "url", "html_url", "pull_request_url", "pr_url"],
    "file_path": ["file_path", "filename", "file", "path"],
    "author": ["author", "user", "login", "participant", "commenter"],
    "comment_id": ["comment_id", "id", "uid"],
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# -----------------------------------------------------------------------
# DETECÇÃO DE SCHEMA
# -----------------------------------------------------------------------

def detect_schema(df: pd.DataFrame) -> dict[str, Optional[str]]:
    """Detecta o significado semântico das colunas do CSV por correspondência de nomes.

    Retorna um dicionário mapeando papel semântico → nome real da coluna.
    """
    cols_lower = {c.lower(): c for c in df.columns}
    mapping: dict[str, Optional[str]] = {}

    for role, candidates in COLUMN_CANDIDATES.items():
        override = COLUMN_OVERRIDES.get(role)
        if override and override in df.columns:
            mapping[role] = override
            continue
        found = next((cols_lower[c] for c in candidates if c in cols_lower), None)
        mapping[role] = found

    print("\n=== Schema detectado ===")
    for role, col in mapping.items():
        status = "✓" if col else "✗ NÃO ENCONTRADO"
        print(f"  {role:20s} -> {col or status}")
    print()

    return mapping


# -----------------------------------------------------------------------
# EXTRAÇÃO DE PR KEY
# -----------------------------------------------------------------------

_PR_RE = re.compile(r"github\.com/([^/]+)/([^/]+)/pull/(\d+)", re.IGNORECASE)


def extract_pr_key(url: str) -> Optional[tuple[str, str, str]]:
    """Extrai (owner, repo, pr_number) de uma URL do GitHub.

    Retorna None se o padrão não for encontrado.
    """
    if not isinstance(url, str):
        return None
    m = _PR_RE.search(url)
    if not m:
        return None
    return m.group(1), m.group(2), m.group(3)


# -----------------------------------------------------------------------
# FEATURES TEXTUAIS
# -----------------------------------------------------------------------

_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def extract_textual_features(text: str) -> dict[str, float]:
    """Extrai features textuais objetivas de um comentário.

    Features: num_characters, num_words, num_sentences, avg_sentence_length.
    """
    if not isinstance(text, str) or not text.strip():
        return {
            "num_characters": 0,
            "num_words": 0,
            "num_sentences": 0,
            "avg_sentence_length": 0.0,
        }

    text = text.strip()
    num_characters = len(text)
    words = text.split()
    num_words = len(words)
    sentences = [s for s in _SENTENCE_RE.split(text) if s.strip()]
    num_sentences = max(len(sentences), 1)
    avg_sentence_length = num_words / num_sentences

    return {
        "num_characters": num_characters,
        "num_words": num_words,
        "num_sentences": num_sentences,
        "avg_sentence_length": round(avg_sentence_length, 4),
    }


# -----------------------------------------------------------------------
# FEATURES ESTRUTURAIS DE PATHS
# -----------------------------------------------------------------------

def path_depth(path: str) -> int:
    """Retorna a profundidade de diretórios de um caminho de arquivo (exclui o filename)."""
    if not isinstance(path, str) or not path.strip():
        return 0
    return max(len(Path(path.replace("\\", "/")).parts) - 1, 0)


def path_distance(p1: str, p2: str) -> int:
    """Distância entre dois caminhos baseada puramente na estrutura de diretórios.

    Equivale ao número de saltos na árvore de diretórios para ir de p1 até p2.
    Não usa interpretação semântica dos nomes dos pacotes/módulos.
    """
    dirs1 = Path(p1.replace("\\", "/")).parts[:-1]
    dirs2 = Path(p2.replace("\\", "/")).parts[:-1]
    # comprimento do prefixo comum
    common = 0
    for a, b in zip(dirs1, dirs2):
        if a == b:
            common += 1
        else:
            break
    return (len(dirs1) - common) + (len(dirs2) - common)


def extract_structural_features(file_paths: list[str]) -> dict[str, float]:
    """Extrai features estruturais a partir de uma lista de caminhos de arquivos alterados.

    Features: num_unique_directories, avg_path_depth, max_path_depth,
              avg_path_distance, max_path_distance.
    """
    if not file_paths:
        return {
            "num_unique_directories": 0,
            "avg_path_depth": 0.0,
            "max_path_depth": 0,
            "avg_path_distance": 0.0,
            "max_path_distance": 0,
        }

    paths = [p for p in file_paths if isinstance(p, str) and p.strip()]
    if not paths:
        return {
            "num_unique_directories": 0,
            "avg_path_depth": 0.0,
            "max_path_depth": 0,
            "avg_path_distance": 0.0,
            "max_path_distance": 0,
        }

    dirs = {str(Path(p.replace("\\", "/")).parent) for p in paths}
    num_unique_directories = len(dirs)

    depths = [path_depth(p) for p in paths]
    avg_path_depth = round(sum(depths) / len(depths), 4)
    max_path_depth = max(depths)

    pairs = list(combinations(paths, 2))
    if pairs:
        distances = [path_distance(a, b) for a, b in pairs]
        avg_path_distance = round(sum(distances) / len(distances), 4)
        max_path_distance = max(distances)
    else:
        avg_path_distance = 0.0
        max_path_distance = 0

    return {
        "num_unique_directories": num_unique_directories,
        "avg_path_depth": avg_path_depth,
        "max_path_depth": max_path_depth,
        "avg_path_distance": avg_path_distance,
        "max_path_distance": max_path_distance,
    }


# -----------------------------------------------------------------------
# CLIENTE GITHUB COM CACHE EM DISCO
# -----------------------------------------------------------------------

class GitHubClient:
    """Cliente para a API REST do GitHub com cache em disco e rate-limit handling."""

    BASE_URL = "https://api.github.com"

    def __init__(self, token: str, cache_dir: Path) -> None:
        import requests  # importação local para não exigir em contextos sem rede

        self._session = requests.Session()
        self._session.headers.update({
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        self._cache_dir = cache_dir
        (cache_dir / "prs").mkdir(parents=True, exist_ok=True)
        (cache_dir / "pr_files").mkdir(parents=True, exist_ok=True)
        (cache_dir / "repos").mkdir(parents=True, exist_ok=True)
        self._request_count = 0

    # ------------------------------------------------------------------
    # API pública
    # ------------------------------------------------------------------

    def get_pr(self, owner: str, repo: str, pr_number: str) -> dict:
        """Retorna metadados do PR (additions, deletions, changed_files, etc.)."""
        key = f"{owner}__{repo}__{pr_number}"
        cache_file = self._cache_dir / "prs" / f"{key}.json"
        return self._cached_get(cache_file, f"/repos/{owner}/{repo}/pulls/{pr_number}")

    def get_pr_files(self, owner: str, repo: str, pr_number: str) -> list[dict]:
        """Retorna lista de arquivos alterados no PR (com paginação)."""
        key = f"{owner}__{repo}__{pr_number}"
        cache_file = self._cache_dir / "pr_files" / f"{key}.json"
        if cache_file.exists():
            return json.loads(cache_file.read_text(encoding="utf-8"))

        all_files: list[dict] = []
        page = 1
        while True:
            url = f"{self.BASE_URL}/repos/{owner}/{repo}/pulls/{pr_number}/files"
            data = self._request(url, params={"per_page": 100, "page": page})
            if not data:
                break
            all_files.extend(data)
            if len(data) < 100:
                break
            page += 1

        cache_file.write_text(json.dumps(all_files, ensure_ascii=False), encoding="utf-8")
        return all_files

    def get_repo(self, owner: str, repo: str) -> dict:
        """Retorna metadados do repositório."""
        key = f"{owner}__{repo}"
        cache_file = self._cache_dir / "repos" / f"{key}.json"
        return self._cached_get(cache_file, f"/repos/{owner}/{repo}")

    def get_repo_root_contents(self, owner: str, repo: str) -> list[dict]:
        """Retorna conteúdo raiz do repositório para detectar build files."""
        key = f"{owner}__{repo}__contents"
        cache_file = self._cache_dir / "repos" / f"{key}.json"
        return self._cached_get(cache_file, f"/repos/{owner}/{repo}/contents/")

    # ------------------------------------------------------------------
    # Helpers internos
    # ------------------------------------------------------------------

    def _cached_get(self, cache_file: Path, endpoint: str) -> dict | list:
        if cache_file.exists():
            return json.loads(cache_file.read_text(encoding="utf-8"))
        data = self._request(f"{self.BASE_URL}{endpoint}")
        cache_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return data

    def _request(self, url: str, params: Optional[dict] = None, retries: int = 3) -> dict | list:
        import requests

        for attempt in range(retries):
            try:
                resp = self._session.get(url, params=params, timeout=30)
                self._request_count += 1

                remaining = int(resp.headers.get("X-RateLimit-Remaining", 1))
                if remaining <= 5:
                    reset_ts = int(resp.headers.get("X-RateLimit-Reset", time.time() + 60))
                    wait = max(reset_ts - int(time.time()), 0) + 2
                    log.warning("Rate limit próximo do limite — aguardando %ds", wait)
                    time.sleep(wait)

                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code in (403, 429):
                    wait = int(resp.headers.get("Retry-After", 60))
                    log.warning("Rate limit atingido (HTTP %d) — aguardando %ds", resp.status_code, wait)
                    time.sleep(wait)
                    continue
                if resp.status_code >= 500:
                    wait = 2 ** attempt
                    log.warning("Erro do servidor (HTTP %d) — tentativa %d/%d, aguardando %ds",
                                resp.status_code, attempt + 1, retries, wait)
                    time.sleep(wait)
                    continue
                if resp.status_code == 404:
                    log.debug("Recurso não encontrado: %s", url)
                    return {}
                log.warning("HTTP %d para %s", resp.status_code, url)
                return {}

            except Exception as exc:
                wait = 2 ** attempt
                log.warning("Exceção na requisição (%s) — tentativa %d/%d, aguardando %ds",
                             exc, attempt + 1, retries, wait)
                time.sleep(wait)

        log.error("Todas as tentativas falharam para %s", url)
        return {}


# -----------------------------------------------------------------------
# FEATURES DE PR (via GitHub API)
# -----------------------------------------------------------------------

def fetch_pr_features(
    owner: str, repo: str, pr_number: str, client: GitHubClient
) -> dict[str, Optional[float]]:
    """Busca features do PR via API do GitHub.

    Features: pr_additions, pr_deletions, pr_total_lines_changed,
              pr_changed_files_count, pr_commits, pr_review_comments,
              pr_total_comments.
    """
    pr = client.get_pr(owner, repo, pr_number)
    if not pr or not isinstance(pr, dict):
        return {k: None for k in [
            "pr_additions", "pr_deletions", "pr_total_lines_changed",
            "pr_changed_files_count", "pr_commits", "pr_review_comments",
            "pr_total_comments",
        ]}

    additions = pr.get("additions")
    deletions = pr.get("deletions")
    total = (additions or 0) + (deletions or 0) if additions is not None and deletions is not None else None

    return {
        "pr_additions": additions,
        "pr_deletions": deletions,
        "pr_total_lines_changed": total,
        "pr_changed_files_count": pr.get("changed_files"),
        "pr_commits": pr.get("commits"),
        "pr_review_comments": pr.get("review_comments"),
        "pr_total_comments": (pr.get("comments") or 0) + (pr.get("review_comments") or 0),
    }


def fetch_pr_structural_features(
    owner: str, repo: str, pr_number: str, client: GitHubClient
) -> dict[str, float]:
    """Busca lista de arquivos do PR e extrai features estruturais."""
    files = client.get_pr_files(owner, repo, pr_number)
    if not files or not isinstance(files, list):
        return {k: None for k in [
            "num_unique_directories", "avg_path_depth", "max_path_depth",
            "avg_path_distance", "max_path_distance",
        ]}
    file_paths = [f["filename"] for f in files if "filename" in f]
    return extract_structural_features(file_paths)


# -----------------------------------------------------------------------
# FEATURES DE PROJETO (via GitHub API)
# -----------------------------------------------------------------------

def fetch_project_features(
    owner: str, repo: str, client: GitHubClient
) -> dict[str, object]:
    """Busca features do repositório via API do GitHub.

    Features: project_size_kb, project_stars, project_forks,
              project_open_issues, project_primary_language,
              project_watchers, project_has_pom, project_has_gradle.
    """
    repo_data = client.get_repo(owner, repo)
    if not repo_data or not isinstance(repo_data, dict):
        return {k: None for k in [
            "project_size_kb", "project_stars", "project_forks",
            "project_open_issues", "project_primary_language",
            "project_watchers", "project_has_pom", "project_has_gradle",
        ]}

    contents = client.get_repo_root_contents(owner, repo)
    root_files: set[str] = set()
    if isinstance(contents, list):
        root_files = {item.get("name", "").lower() for item in contents}

    return {
        "project_size_kb": repo_data.get("size"),
        "project_stars": repo_data.get("stargazers_count"),
        "project_forks": repo_data.get("forks_count"),
        "project_open_issues": repo_data.get("open_issues_count"),
        "project_primary_language": repo_data.get("language"),
        "project_watchers": repo_data.get("watchers_count"),
        "project_has_pom": "pom.xml" in root_files,
        "project_has_gradle": any(
            f in root_files for f in ("build.gradle", "settings.gradle", "gradle.properties")
        ),
    }


# -----------------------------------------------------------------------
# SUMÁRIO E NORMALIZAÇÃO
# -----------------------------------------------------------------------

def generate_summary(df: pd.DataFrame, feature_cols: list[str]) -> str:
    """Gera relatório de estatísticas descritivas das features extraídas."""
    numeric_cols = [c for c in feature_cols if pd.api.types.is_numeric_dtype(df[c])]
    stats = df[numeric_cols].describe().T
    stats["null_count"] = df[numeric_cols].isnull().sum()
    lines = ["=== Sumário das features ===\n", stats.to_string(), "\n"]

    corr = df[numeric_cols].corr()
    lines.append("\n=== Matriz de correlação ===\n")
    lines.append(corr.to_string())
    return "\n".join(lines)


def normalize_features(df: pd.DataFrame, feature_cols: list[str], output_path: Path) -> None:
    """Salva CSV normalizado (StandardScaler) das features numéricas."""
    from sklearn.preprocessing import StandardScaler

    numeric_cols = [c for c in feature_cols if pd.api.types.is_numeric_dtype(df[c])]
    scaler = StandardScaler()
    normalized = df.copy()
    normalized[numeric_cols] = scaler.fit_transform(df[numeric_cols].fillna(0))
    normalized.to_csv(output_path, index=False)
    log.info("CSV normalizado salvo em: %s", output_path)


# -----------------------------------------------------------------------
# MAIN
# -----------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extrai features objetivas do dataset para amostragem estratificada."
    )
    parser.add_argument("--input", required=True, help="Caminho do CSV de entrada")
    parser.add_argument("--output", required=True, help="Caminho do CSV de saída enriquecido")
    parser.add_argument("--cache-dir", default=".cache", help="Diretório de cache das chamadas à API")
    parser.add_argument("--summary", default=None, help="Caminho para o arquivo de sumário (opcional)")
    parser.add_argument("--normalize", action="store_true", help="Gerar CSV normalizado adicional")
    parser.add_argument("--no-github", action="store_true",
                        help="Pular chamadas à API do GitHub (apenas features textuais e de path)")
    args = parser.parse_args()

    input_path = Path(args.input)
    output_path = Path(args.output)
    cache_dir = Path(args.cache_dir)

    # ------------------------------------------------------------------
    # Carregar CSV
    # ------------------------------------------------------------------
    log.info("Carregando CSV: %s", input_path)
    df = pd.read_csv(input_path, dtype=str, low_memory=False)
    log.info("Linhas carregadas: %d | Colunas: %d", len(df), len(df.columns))
    print(f"\nColunas encontradas: {list(df.columns)}\n")

    col_map = detect_schema(df)

    # ------------------------------------------------------------------
    # Features textuais (por linha)
    # ------------------------------------------------------------------
    log.info("Extraindo features textuais...")
    text_col = col_map.get("text")
    if text_col:
        textual_features = df[text_col].apply(
            lambda t: extract_textual_features(t)
        )
        textual_df = pd.DataFrame(list(textual_features))
        df = pd.concat([df, textual_df], axis=1)
        log.info("✓ Features textuais extraídas")
    else:
        log.warning("Coluna de texto não encontrada — features textuais ignoradas")

    # ------------------------------------------------------------------
    # Depth do arquivo comentado (por linha, sem API)
    # ------------------------------------------------------------------
    file_col = col_map.get("file_path")
    if file_col:
        df["comment_file_path_depth"] = df[file_col].apply(path_depth)
        log.info("✓ comment_file_path_depth extraído")

    if args.no_github:
        log.info("Flag --no-github ativo: pulando chamadas à API do GitHub")
    else:
        # ------------------------------------------------------------------
        # Inicializar cliente GitHub
        # ------------------------------------------------------------------
        dotenv.load_dotenv()
        token = dotenv.get_key(dotenv.find_dotenv(), "GITHUB_TOKEN")
        if not token:
            log.error("GITHUB_TOKEN não encontrado no .env — use --no-github para pular chamadas à API")
            raise SystemExit(1)

        client = GitHubClient(token=token, cache_dir=cache_dir)
        log.info("Cliente GitHub inicializado (cache: %s)", cache_dir)

        url_col = col_map.get("url")
        if not url_col:
            log.warning("Coluna de URL não encontrada — features de PR e projeto ignoradas")
        else:
            # Extrair PR keys
            df["_pr_key"] = df[url_col].apply(extract_pr_key)

            unique_pr_keys = df["_pr_key"].dropna().unique()
            log.info("PRs únicos detectados: %d", len(unique_pr_keys))

            # ------------------------------------------------------------------
            # Features de PR e estruturais (por PR)
            # ------------------------------------------------------------------
            pr_feature_rows = []
            for i, pr_key in enumerate(unique_pr_keys, 1):
                owner, repo, pr_number = pr_key
                if i % 100 == 0 or i == len(unique_pr_keys):
                    log.info("  PR features: %d/%d (req. API: %d)", i, len(unique_pr_keys), client._request_count)

                pr_feats = fetch_pr_features(owner, repo, pr_number, client)
                struct_feats = fetch_pr_structural_features(owner, repo, pr_number, client)
                pr_feature_rows.append({"_pr_key": pr_key, **pr_feats, **struct_feats})

            pr_features_df = pd.DataFrame(pr_feature_rows)
            # Converter _pr_key para string para merge
            df["_pr_key_str"] = df["_pr_key"].apply(lambda k: str(k) if k else None)
            pr_features_df["_pr_key_str"] = pr_features_df["_pr_key"].apply(str)
            df = df.merge(pr_features_df.drop(columns=["_pr_key"]), on="_pr_key_str", how="left")
            log.info("✓ Features de PR e estruturais extraídas")

            # ------------------------------------------------------------------
            # Features de projeto (por repositório)
            # ------------------------------------------------------------------
            repo_col = col_map.get("repository")
            if repo_col:
                unique_repos = df[repo_col].dropna().unique()
                log.info("Repositórios únicos detectados: %d", len(unique_repos))

                project_feature_rows = []
                for i, repository in enumerate(unique_repos, 1):
                    if "/" in str(repository):
                        parts = str(repository).split("/", 1)
                        owner_r, repo_r = parts[0], parts[1]
                    else:
                        log.debug("Repositório sem owner: %s — ignorado", repository)
                        continue

                    if i % 50 == 0 or i == len(unique_repos):
                        log.info("  Projeto features: %d/%d (req. API: %d)", i, len(unique_repos), client._request_count)

                    proj_feats = fetch_project_features(owner_r, repo_r, client)
                    project_feature_rows.append({repo_col: repository, **proj_feats})

                project_features_df = pd.DataFrame(project_feature_rows)
                df = df.merge(project_features_df, on=repo_col, how="left")
                log.info("✓ Features de projeto extraídas")

            # Remover colunas auxiliares
            df = df.drop(columns=["_pr_key", "_pr_key_str"], errors="ignore")

        log.info("Total de chamadas à API do GitHub: %d", client._request_count)

    # ------------------------------------------------------------------
    # Salvar CSV enriquecido
    # ------------------------------------------------------------------
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)
    log.info("✓ CSV enriquecido salvo em: %s (%d linhas, %d colunas)", output_path, len(df), len(df.columns))

    # Colunas de features (todas além das originais do CSV)
    original_cols = list(pd.read_csv(input_path, nrows=0).columns)
    feature_cols = [c for c in df.columns if c not in original_cols]
    log.info("Features extraídas (%d): %s", len(feature_cols), feature_cols)

    # ------------------------------------------------------------------
    # Sumário (opcional)
    # ------------------------------------------------------------------
    if args.summary:
        summary_text = generate_summary(df, feature_cols)
        Path(args.summary).write_text(summary_text, encoding="utf-8")
        log.info("✓ Sumário salvo em: %s", args.summary)
        print(summary_text)

    # ------------------------------------------------------------------
    # Normalização (opcional)
    # ------------------------------------------------------------------
    if args.normalize:
        normalized_path = output_path.with_name(output_path.stem + "_normalized.csv")
        normalize_features(df, feature_cols, normalized_path)


if __name__ == "__main__":
    main()
