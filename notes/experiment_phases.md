# Fases do Novo Experimento

## Contexto
Continuação do estudo empírico publicado no ECSA (ver paper PDF).
Experimento anterior usou Codestral. Novo experimento ainda não tem modelo definido.

---

## Fase 1: Reclassificação do Dataset (em andamento)

**Objetivo:** Aumentar a precisão da classificação de design rules de 83.33% para ≥ 90%.

**Abordagem:** Melhorar o prompt `get_design_rule_classification_prompt` em `shared/prompts.py`.

**Baseline de comparação:** `sampling/amostra_anotada.csv` (270 comentários anotados manualmente).

**Métricas a calcular:**
- Precisão contra amostra anotada
- Recall contra amostra anotada
- F1-score

**Arquivos relevantes:**
- `shared/prompts.py` — prompt de classificação (v2 criada nesta sessão)
- `sampling/amostra_anotada.csv` — ground truth para avaliação
- `dataset_collection/classify_comments.py` — script de classificação

**Próximo passo:** Rodar o classificador com o novo prompt e comparar com a amostra anotada.

---

## Fase 2: Geração de Testes

**Objetivo:** Gerar testes ArchUnit para os ~10.500 design rules (após reclassificação).

**Abordagem base:** RAG + LLM (igual ao experimento anterior, mas potencialmente com modelo diferente do Codestral).

**Arquivos relevantes:**
- `shared/prompts.py` — prompt de geração (`get_test_generation_prompt`)
- RAG com documentação ArchUnit (embeddings em PostgreSQL/PGVector)

**Modelo anterior:** Codestral (temperatura=0)
**Modelo candidato para novo experimento:** a definir (possivelmente Claude)

---

## Fase 3: Avaliação

**Avaliação automática (LLM-as-a-Judge):**
- Modelo: Mistral Large (no experimento anterior)
- Critérios: syntactic_validity, correct_archunit_usage, semantic_alignment_score, violation_detection_potential
- Prompt: `get_evaluation_prompt` em `shared/prompts.py`

**Avaliação manual:**
- Amostra representativa de 270 testes (90% confiança, 5% margem de erro)
- Inclui: análise de clareza das regras, execução dos testes, injeção de violações (mutation testing)

---

## Notas Sobre o Dataset

- Dataset original: ~13M comentários de PRs GitHub (45.000 projetos)
- Filtragem por palavras-chave → ~24.000 candidatos
- Classificação LLM (Mistral Small) → ~10.500 design rules de 1.495 projetos Java (2020+)
- Dataset público: https://anonymous.4open.science/r/llm-architectural-conformance-study-4D03/

---

## Decisões de Design do Experimento Anterior

- Temperatura=0 para Codestral (outputs determinísticos)
- RAG: top-2 documentos, estratégia híbrida (dense + keyword)
- Embedding: BAAI/bge-large-en-v1.5
- Armazenamento embeddings: PostgreSQL + PGVector
- Fallback: NO_ARCHITECTURAL_TEST_POSSIBLE quando não há teste possível
- Janela 2020+ para evitar regras de design desatualizadas
