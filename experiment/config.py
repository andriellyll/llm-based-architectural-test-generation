import os
from pathlib import Path
import dotenv

dotenv.load_dotenv(Path(__file__).parent.parent / ".env")

# Model used for generation (same for all 3 approaches).
# Change MODEL_NAME in .env to swap the model across the entire experiment.
MODEL_NAME = os.getenv("MODEL_NAME", "mistral-small-latest")
TEMPERATURE = 0
MAX_TOKENS = int(os.getenv("MAX_TOKENS", "4096"))

# Judge model for LLM-as-Judge evaluation (matches the paper: Mistral Large)
JUDGE_MODEL = os.getenv("JUDGE_MODEL", "mistral-large-latest")

# Provider: "mistral", "anthropic", or "together". Inferred from MODEL_NAME if not set:
#   starts with "claude"  → anthropic
#   contains "/"          → together  (Together.ai uses "Org/model-name" format)
#   otherwise             → mistral
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "")

# API keys
MISTRAL_API_KEY = os.getenv("MISTRAL_API_KEY")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
TOGETHER_API_KEY = os.getenv("TOGETHER_API_KEY")
MINIMAX_API_KEY = os.getenv("MINIMAX_API_KEY")
DEEPINFRA_API_KEY = os.getenv("DEEPINFRA_API_KEY")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")

# PostgreSQL / LlamaIndex PGVectorStore settings
# Matches constants.py from the original experiment (db_creation.py)
PG_USER = os.getenv("POSTGRES_USER", "postgres")
PG_PASSWORD = os.getenv("POSTGRES_PASSWORD", "mysecretpassword")
PG_HOST = os.getenv("POSTGRES_HOST", "localhost")
PG_PORT = os.getenv("POSTGRES_PORT", "5432")
PG_DB = os.getenv("POSTGRES_DB", "archunit_docs")
PG_TABLE = os.getenv("POSTGRES_TABLE", "docs")

EMBEDDING_MODEL = "BAAI/bge-large-en-v1.5"

RAG_TOP_K = 2

# Agent settings
AGENT_MAX_ITERATIONS = 8       # max LLM round-trips per row
AGENT_MAX_GITHUB_FETCHES = 2   # max fetch_github_file calls per row
