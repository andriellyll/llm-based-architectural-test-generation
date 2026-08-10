# Handoff: Setup do Experimento de Geração de Testes ArchUnit

## Contexto do projeto

Experimento empírico que compara 3 abordagens para geração de testes ArchUnit a partir de
design rules extraídas de comentários de PRs do GitHub. Continuação do paper ECSA
(experimento anterior usava Codestral + RAG com LlamaIndex).

Dataset de entrada: `dataset_collection/classified_enriched_comments.csv`
(~10.500 design rules, coluna `is_design_restriction_2 == "DESIGN_RULE"`)

---

## As 3 abordagens implementadas

Todas em `experiment/approaches/`. Todas implementam `GenerationApproach.generate(design_rule, file_path) -> str`.

### 1. `prompt_only` — `experiment/approaches/prompt_only.py`
- System prompt: `get_test_generation_prompt()` de `shared/prompts.py`
- 4 exemplos few-shot como turns user/assistant antes do input real
- User message: `Comment: {rule}\nFile: {file_path}\n\nDocumentation:\nNone provided.`
- Sem retrieval de nenhum tipo

### 2. `rag` — `experiment/approaches/rag.py`
- System prompt: `get_test_generation_prompt()` de `shared/prompts.py`
- User message: `Comment: {rule}\nFile: {file_path}\n\nDocumentation:\n{docs_recuperados}`
- Retrieval: `experiment/rag/retriever.py` → LlamaIndex PGVectorStore, top-2 híbrido
- A query é o comentário original diretamente

### 3. `agent` — `experiment/approaches/agent.py`
- System prompt customizado com instruções de uso das ferramentas
- Mistral tool-calling com 2 tools:
  - `search_archunit_docs(query)` → usa **HyDE**: gera parágrafo hipotético de doc ArchUnit
    a partir da query e embeda esse parágrafo (não o comentário original)
  - `check_java_syntax(code)` → valida sintaxe Java com `javalang`
- Loop de até `AGENT_MAX_ITERATIONS = 5` iterações
- `_call_tool` é método de instância (precisa de `self._client` para o HyDE)

**Diferença metodológica entre RAG e Agent:**
- RAG: o código controla o retrieval (sempre top-2, query = comentário)
- Agent: o LLM decide quando e o que buscar (query gerada pelo HyDE)

---

## Configuração central — `experiment/config.py`

Todas as variáveis vêm do `.env` na raiz:

```env
MODEL_NAME=mistral-small-latest        # modelo para geração (todas as 3 abordagens)
JUDGE_MODEL=mistral-large-latest       # juiz para avaliação
MISTRAL_API_KEY=...

# PostgreSQL (mesmos valores do constants.py do paper original)
POSTGRES_USER=postgres
POSTGRES_PASSWORD=mysecretpassword
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=archunit_docs
POSTGRES_TABLE=docs
```

Para trocar o modelo para as 3 abordagens, basta mudar `MODEL_NAME` no `.env`.

---

## Infraestrutura RAG

### Banco de dados
- PostgreSQL com pgvector, rodando via **Docker Desktop**
- Banco: `archunit_docs`, tabela: `docs` (LlamaIndex cria como `data_docs` internamente)
- Embedding: `BAAI/bge-large-en-v1.5` (1024 dims), HNSW index, hybrid search

### Documentação indexada
- Fonte: HTMLs do Javadoc ArchUnit em:
  `../llm-architectural-conformance-study/test_generation/archunit-docs/archunit/`
- **Apenas `lang/` + `library/`** (176/386 arquivos) — `core/` excluído por ser modelo de domínio
  (JavaClass, JavaMethod, etc.) que adiciona ruído sem ajudar na geração
- Chunking: **nível de método** — cada `<section class="detail">` do Javadoc vira um chunk:
  ```
  Class: ClassesShould
  Package: com.tngtech.archunit.lang.syntax.elements
  Method: resideInAPackage
  Signature: ClassesShouldConjunction resideInAPackage(String packageIdentifier)
  Description: Asserts that classes reside in a package matching...
  ```
  Resultado: ~1206 chunks (média 6.9 por arquivo)

### Retriever — `experiment/rag/retriever.py`
- Usa LlamaIndex `VectorStoreIndex.as_retriever(vector_store_query_mode="hybrid", sparse_top_k=2)`
- `retrieve(query, k=2)` → query direta (usado pela abordagem RAG)
- `retrieve_with_hyde(query, llm_client, k=2)` → HyDE antes do retrieval (usado pelo agente)
- O index é lazy-loaded e cacheado em `_index` (módulo-level singleton)

---

## Como (re)criar o banco

**Pré-requisito: Docker Desktop rodando.**

```bash
python -m experiment.rag.db_creation
```

O script:
1. Dropa e recria o banco `archunit_docs`
2. Parseia os HTMLs de `lang/` e `library/` em chunks por método
3. Embeda com `BAAI/bge-large-en-v1.5` (CPU)
4. Indexa no PGVectorStore com HNSW

Para apontar para outro diretório de docs:
```bash
python -m experiment.rag.db_creation --docs-dir "C:\outro\caminho\archunit-docs\archunit"
```

---

## Como rodar o experimento

### Geração
```bash
# Uma abordagem
python -m experiment.run_experiment \
  --approach [prompt_only | rag | agent] \
  --input dataset_collection/classified_enriched_comments.csv \
  --output results/

# Todas as 3
python -m experiment.run_experiment --approach all --input ... --output results/

# Amostra de validação (sem filtro por coluna de classificação)
python -m experiment.run_experiment \
  --approach rag \
  --input tmp-validate-prompt/sample.csv \
  --output tmp-validate-prompt/results \
  --no-filter
```

**Output:** `results/<approach>_results.csv` com colunas originais + `generated_test`, `approach`, `model`

**Checkpoint:** linhas com `ERROR` são reprocessadas automaticamente no próximo run.
Linhas com `NO_ARCHITECTURAL_TEST_POSSIBLE` são consideradas "done" (não repetidas).

### Avaliação (LLM-as-Judge)
```bash
# Avalia um arquivo
python -m experiment.evaluate \
  --input results/rag_results.csv \
  --output results/evaluated/rag_evaluated.csv

# Avalia todos de uma vez
python -m experiment.evaluate --input results/ --output results/evaluated/

# Só exibir métricas (sem chamar o juiz)
python -m experiment.evaluate --input results/ --output results/evaluated/ --summary-only
```

Usa `JUDGE_MODEL` (Mistral Large) e o prompt `get_evaluation_prompt()` de `shared/prompts.py`.
Métricas: `syntactic_validity`, `correct_archunit_usage`, `semantic_alignment_score` (0-2),
`violation_detection_potential` (0-2).

---

## Estado atual no momento deste handoff

- [x] Estrutura de código das 3 abordagens criada e revisada
- [x] `db_creation.py` criado com chunking por método e indexação apenas de `lang/` + `library/`
- [x] Bug corrigido: `VectorStoreIndex(documents=...)` → `VectorStoreIndex.from_documents(...)`
- [ ] **`db_creation.py` ainda não rodou com sucesso até o fim** — estava sendo rodado quando o
  handoff foi feito. Precisa rodar e confirmar que termina sem erro.
- [ ] Validação do RAG na amostra `tmp-validate-prompt/sample.csv` ainda não foi concluída
  (os runs anteriores falharam por Docker/banco parado)
- [ ] Abordagem `prompt_only` ainda não foi testada na amostra

**Próximo passo imediato:**
```bash
# 1. Confirmar que o banco foi criado com sucesso
python -m experiment.rag.db_creation

# 2. Rodar validação do RAG na amostra
python -m experiment.run_experiment \
  --approach rag \
  --input tmp-validate-prompt/sample.csv \
  --output tmp-validate-prompt/results \
  --no-filter

# 3. Comparar coluna generated_test (novo) com coluna test (Codestral, experimento anterior)
#    em tmp-validate-prompt/results/rag_results.csv
```

---

## Estrutura de arquivos criados

```
experiment/
├── config.py                    # ponto único de configuração
├── approaches/
│   ├── base.py                  # interface abstrata GenerationApproach
│   ├── prompt_only.py           # Abordagem 1: few-shot, sem retrieval
│   ├── rag.py                   # Abordagem 2: RAG com LlamaIndex
│   └── agent.py                 # Abordagem 3: Mistral tool-calling + HyDE
├── rag/
│   ├── retriever.py             # retrieve() e retrieve_with_hyde()
│   ├── db_creation.py           # indexação do Javadoc ArchUnit
│   └── chunker.py               # (não usado — chunking agora é por método no db_creation)
├── run_experiment.py            # runner com checkpoint e --no-filter
└── evaluate.py                  # LLM-as-Judge + summary stats
```

## Dependências instaladas no venv

```
mistralai, psycopg2-binary, pgvector, sentence-transformers, javalang,
llama-index-vector-stores-postgres, llama-index-embeddings-huggingface, llama-index-core
```
