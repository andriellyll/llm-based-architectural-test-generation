# Handoff — Implementação da Etapa de Geração

Documento de continuidade para a sessão seguinte.
Cobre tudo o que foi implementado e discutido **após** `experiment_checkpoint.md`.

---

## 1. O que foi implementado

### 1.1 Abstração do cliente LLM — `experiment/llm/client.py`

Criado módulo `experiment/llm/` com:

- **`ToolCall(id, name, arguments)`** — dataclass para chamadas de ferramenta normalizadas
- **`ChatResponse(content, tool_calls)`** — dataclass de resposta normalizada
- **`LLMClient`** — ABC com método `complete(messages, tools=None) -> ChatResponse`
- **`MistralLLMClient`** — converte o formato normalizado ↔ Mistral API (tool_calls como dicts ↔ JSON string em `function.arguments`)
- **`AnthropicLLMClient`** — converte ferramentas Mistral → Anthropic (`input_schema`); extrai `system` como parâmetro separado; agrupa tool results consecutivos em um único user message
- **`make_client()`** — factory: lê `LLM_PROVIDER` do env ou infere pelo nome do modelo (`claude-*` → anthropic, else → mistral)

**Formato normalizado de mensagens** (usado por todas as abordagens):
```python
{"role": "system"|"user", "content": str}
{"role": "assistant", "content": str, "tool_calls": [{"id": str, "name": str, "arguments": dict}]}
{"role": "tool", "tool_call_id": str, "content": str}
```

**`config.py` atualizado** com:
- `LLM_PROVIDER = os.getenv("LLM_PROVIDER", "")` — deixar vazio para auto-detectar
- `ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")`
- `MAX_TOKENS = int(os.getenv("MAX_TOKENS", "4096"))` — exigido pela API da Anthropic

**`.env` atualizado** com comentários guia:
```env
# ANTHROPIC_API_KEY=sk-ant-...
# MODEL_NAME=claude-sonnet-4-5   ← para usar Claude
# LLM_PROVIDER=anthropic         ← opcional, auto-detectado pelo nome do modelo
```

**`retriever.py` atualizado**: `retrieve_with_hyde` agora aceita `LLMClient` em vez do cliente Mistral bruto:
```python
response = llm_client.complete([{"role": "user", "content": _HYDE_PROMPT.format(query=query)}])
hypothetical_doc = response.content.strip()
```

---

### 1.2 Contexto do projeto via GitHub — `experiment/github_context.py`

Busca contexto do projeto para enriquecer o prompt com informações reais do repositório.

**Estratégia em cascata por tamanho do arquivo:**

```
1. Arquivo completo   → se ≤ 200 linhas
2. Diff do PR         → se arquivo > 200 linhas e diff ≤ 150 linhas
                        (requer comment_id para resolver PR number via API)
3. Header do arquivo  → fallback: primeiras 40 linhas (package + imports)
```

Mais: listagem do diretório avô (e.g., `src/main/java/com/example/`) sempre anexada para mostrar pacotes irmãos (`controller/`, `service/`, `persistence/`, etc.).

**Motivação**: o modelo gerava `resideInAPackage("..service..")` com wildcards genéricos porque não sabia os pacotes reais. Com o contexto, pode escrever `resideInAPackage("com.example.service..")`.

**Detalhes técnicos:**
- Todas as chamadas à API do GitHub são cacheadas com `@lru_cache(maxsize=1024)` — mesmo arquivo com múltiplos comentários = 1 request
- `GITHUB_TOKEN` já estava no `.env` → rate limit 5000 req/h (suficiente para 9k itens com cache)
- `comment_id` vem como float string do pandas (e.g., `"1030214375.0"`) → normalizado para int antes de chamar a API
- Falha silenciosa em 403/404/rede — contexto fica `None` e o prompt continua sem ele

**Funções internas cacheadas:**
```python
_file_content(owner, repo, file_path) -> str | None       # conteúdo completo
_pr_number(owner, repo, comment_id) -> int | None          # resolve comment_id → PR number
_file_diff(owner, repo, pr_num, file_path) -> str | None   # patch do diff do arquivo
_directory_listing(owner, repo, dir_path) -> tuple | None  # itens do diretório
```

**API pública:**
```python
fetch_project_context(owner, repo, file_path, comment_id="") -> str | None
```

---

### 1.3 Atualização das abordagens e interface

**`experiment/approaches/base.py`** — nova assinatura:
```python
def generate(self, design_rule, file_path, topic_id=None, project_context=None) -> str
```

**`prompt_only.py`, `rag.py`, `agent.py`** — todos atualizados:
- Recebem `project_context: str | None`
- Injetam o contexto na mensagem do usuário entre o `file_path` e a seção `Documentation`:
  ```
  Comment: {design_rule}
  File: {file_path}

  Project context:
  {project_context}

  Documentation:
  {docs_text}
  ```
- Usam `make_client()` em vez de instanciar `Mistral(...)` diretamente

**`experiment/run_experiment.py`** — atualizado:
- Novas constantes: `OWNER_COL = "owner"`, `REPO_COL = "repo"`, `COMMENT_ID_COL = "comment_id"`
- Lê `owner`, `repo`, `comment_id` de cada linha do CSV
- Chama `fetch_project_context(owner, repo, file_path, comment_id=comment_id)` antes da geração

---

### 1.4 Ferramenta de debug — `experiment/debug_messages.py`

Script que imprime exatamente o que é enviado ao modelo sem chamar a API:

```powershell
python -m experiment.debug_messages --input sampling\sample_10_mixed.csv --row 0
python -m experiment.debug_messages --input sampling\sample_10_mixed.csv --row 0 --approach rag
```

Mostra: `project_context` buscado no GitHub, exemplo few-shot selecionado pelo `topic_id`, e todas as mensagens finais.

---

## 2. Descobertas do teste piloto

### Problema: todos os 10 comentários retornaram `NO_ARCHITECTURAL_TEST_POSSIBLE`

**Primeira rodada** (`sample_10.csv` — primeiras 10 linhas do CSV):
- Todos os 10 comentários eram do `topic_id = 0` ("factory, subclasses, private, inheritance")
- Comentários de topic 0 são discussões filosóficas de design OOP (herança vs composição, privacidade de campos, etc.) — genuinamente difíceis de expressar como regras ArchUnit verificáveis
- **Conclusão**: o modelo estava correto para esses casos

**Segunda rodada** (`sample_10_mixed.csv` — 1 comentário por tópico):
- Ainda retornou NO_TEST para todos
- **Causa ainda não investigada** — precisa rodar `debug_messages.py` e inspecionar o que está sendo mandado ao modelo

### Arquivo de amostra para testes

`sampling/sample_10_mixed.csv` — 10 linhas com 1 comentário de cada tópico mais testável:
- Topics escolhidos: 5 (bean/config/service), 1 (interface/impl), 4 (query/repository), 7 (exception/validator), 13 (logger), 16 (mvc/controller/domain), 6 (auth/token), 8 (thread/task/cache), 12 (storage/transaction), 17 (aws/plugin)

---

## 3. O que falta fazer

### 3.1 Debug imediato — Por que ainda dá NO_TEST?

**Passo 1**: rodar o debug e inspecionar as mensagens:
```powershell
python -m experiment.debug_messages --input sampling\sample_10_mixed.csv --row 0
```

**Hipóteses a verificar:**
- O `project_context` está sendo buscado e formatado corretamente?
- O few-shot dinâmico (`get_example(topic_id)`) está retornando um exemplo adequado para os tópicos mistos?
- O prompt do sistema está muito restritivo (barra comentários borderline)?
- O modelo (Mistral Small) simplesmente não é capaz o suficiente para esses comentários? → testar com Claude Sonnet ou Codestral

**Passo 2**: testar com modelo mais capaz:
1. Adicionar `ANTHROPIC_API_KEY=sk-ant-...` no `.env`
2. Mudar `MODEL_NAME=claude-sonnet-4-5` no `.env`
3. Rodar novamente o piloto

### 3.2 Etapa de avaliação (não começada)

Conforme definido em `experiment_checkpoint.md`:

- [ ] Baixar ArchUnit JAR e JUnit JAR para `libs/`
- [ ] Implementar `check_archunit_api(code) -> (bool, str)` — compilação com `javac`, filtro de erros por namespace `com.tngtech.archunit.*`
- [ ] Atualizar `evaluate.py`:
  - Critério 1: `javalang` (sintaxe Java)
  - Critério 2: `javac` (uso correto do ArchUnit)
  - Critério 3: LLM-as-Judge apenas para alinhamento semântico (escala 0–2)
- [ ] Revisar o prompt de LLM-as-Judge para avaliar apenas alinhamento semântico

### 3.3 Decisões pendentes

- [ ] Confirmar com orientador se DesignWizard entra como variação de ferramenta-alvo
- [ ] Decidir qual modelo Anthropic usar (Claude Sonnet 4.5 é a sugestão atual)
- [ ] Confirmar lista final de modelos: Mistral Small + Codestral + Claude Sonnet

---

## 4. Como rodar

```powershell
# Debug de mensagens (sem chamar API)
python -m experiment.debug_messages --input sampling\sample_10_mixed.csv --row 0

# Teste piloto — approach único
python -m experiment.run_experiment `
  --approach prompt_only `
  --input sampling\sample_10_mixed.csv `
  --output sampling\results_test\

# Todas as abordagens no piloto
python -m experiment.run_experiment `
  --approach all `
  --input sampling\sample_10_mixed.csv `
  --output sampling\results_test\

# Dataset completo
python -m experiment.run_experiment `
  --approach all `
  --input dataset_collection\classified_enriched_comments.csv `
  --output results\
```

**Nota**: RAG e agente precisam que o PostgreSQL esteja rodando (banco criado por `db_creation.py`).

---

## 5. Estrutura de arquivos relevantes

```
experiment/
  llm/
    __init__.py
    client.py              ← LLMClient, MistralLLMClient, AnthropicLLMClient, make_client()
  approaches/
    base.py                ← GenerationApproach com project_context
    prompt_only.py         ← usa make_client(), fetch_project_context, get_example(topic_id)
    rag.py                 ← idem + retrieve()
    agent.py               ← idem + tool loop normalizado
    examples.py            ← 18 pares (regra, teste) por topic_id, baseados no repo ArchUnit-Examples
  rag/
    retriever.py           ← retrieve(), retrieve_with_hyde(query, LLMClient)
    archunit_examples.py   ← 26 exemplos reais do TNG/ArchUnit-Examples para a tool do agente
  github_context.py        ← fetch_project_context() com cascade full/diff/header
  run_experiment.py        ← runner principal com checkpointing
  debug_messages.py        ← inspeciona mensagens sem chamar API
  config.py                ← MODEL_NAME, LLM_PROVIDER, ANTHROPIC_API_KEY, MAX_TOKENS, ...
sampling/
  sample.csv               ← 412 comentários classificados com topic_id
  sample_10.csv            ← primeiros 10 (todos topic 0 — não usar para piloto)
  sample_10_mixed.csv      ← 10 comentários, 1 por tópico — usar para piloto
  results_test/            ← outputs do piloto
shared/
  prompts.py               ← get_test_generation_prompt(), get_evaluation_prompt()
notes/
  experiment_checkpoint.md       ← decisões de design do experimento (técnicas, avaliação, stats)
  generation_implementation_handoff.md  ← ESTE DOCUMENTO
```
