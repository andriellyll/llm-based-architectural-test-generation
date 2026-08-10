# Checkpoint do Experimento

## Etapa 1 — Geração dos Testes

### O que foi definido

**Técnicas de geração (eixo principal):**

- Prompt-only com few-shot dinâmico
- RAG (recuperação da documentação ArchUnit)
- Agente (tool-calling com recuperação dinâmica + verificação)

**Modelos:**

- Mistral Small (baseline, atual)
- Codestral (especializado em código; permite comparação direta com experimento anterior)
- Um modelo Anthropic (ex: Claude Sonnet) — a integrar

**Ferramenta-alvo:**

- ArchUnit confirmado
- DesignWizard: a confirmar com orientador (se incluído, comparar ArchUnit vs DesignWizard com a melhor técnica encontrada)
- jQAssistant: descartado (output em Cypher/XML, incomparável com Java)

**Few-shot dinâmico por tópico:**

- O CSV já tem as colunas `topic_id`, `topic_keywords`, `topic_label` (18 clusters BERTopic)
- Em vez de 4 exemplos fixos no prompt, selecionar 1 exemplo relevante pelo `topic_id` do comentário
- Evita ruído de exemplos irrelevantes e não estoura o prompt

**Ferramentas do agente:**

- `search_archunit_docs(query)` — já implementado (HyDE + PGVector)
- `check_java_syntax(code)` — já implementado (javalang)
- `search_archunit_examples(description)` — a implementar (busca em exemplos curados, complementa a doc)

---



### O que falta fazer

- [x] Criar os 18 pares (regra, teste ArchUnit) — um por cluster BERTopic
- [x] Implementar o lookup de few-shot por `topic_id` nas abordagens prompt_only, RAG e agente
- [x] Implementar a tool `search_archunit_examples` no agente
- [ ] Abstrair o cliente de LLM para suportar Mistral e Anthropic no mesmo pipeline
- [ ] Confirmar com orientador se DesignWizard entra como variação de ferramenta
- [x] Rodar `db_creation.py` com sucesso (banco foi recriado com chunking por método; último run falhou por bug corrigido mas ainda não foi verificado)
- [x] Validar o novo prompt na amostra `tmp-validate-prompt/sample.csv` antes de rodar no dataset completo

---



## Etapa 2 — Avaliação



### O que foi definido

Três critérios automatizados. Cada um usa a ferramenta mais adequada para o que mede.

#### 1. Sintaxe Java válida

- **Ferramenta:** `javalang` (Python)
- **Tipo:** binário (válido / inválido)
- **Por quê:** determinístico, sem LLM, 97.75% de concordância com avaliação manual (validado no experimento anterior)



#### 2. Uso correto do ArchUnit

- **Ferramenta:** `javac` com ArchUnit JAR no classpath
- **Tipo:** binário (compila / não compila por erro de API)
- **Como:** compilar o código gerado e filtrar erros no namespace `com.tngtech.archunit.`*; erros em outras classes (do projeto) são ignorados pois são esperados
- **Por quê:** detecta métodos inventados e encadeamentos inválidos; mais confiável que LLM-as-Judge (que tinha 63% de concordância no experimento anterior)



#### 3. Alinhamento semântico

- **Ferramenta:** LLM-as-Judge (Mistral Large ou equivalente)
- **Tipo:** escala 0–2
- **Por quê:** validado com 86.94% de concordância com avaliação manual; é o critério que mede a qualidade da geração em si



#### Critérios descartados

- `violation_detection_capability`: 49.10% de concordância com avaliação manual — pior que aleatório para critério binário
- `correct_archunit_usage` via LLM: 63.06% — substituído pela compilação com `javac`

---



### O que falta fazer

- [ ] Implementar `check_archunit_api()` — compilação com `javac`, filtro de erros por namespace ArchUnit
- [ ] Baixar ArchUnit JAR e JUnit JAR para `libs/` (download único)
- [ ] Atualizar `evaluate.py`: rodar `javalang` e `javac` automaticamente; LLM-as-Judge só para alinhamento semântico
- [ ] Definir o prompt revisado de LLM-as-Judge para alinhamento semântico (critério único)

---



## Análise Estatística

- Dataset completo: ~9k comentários classificados como design rules
- Teste estatístico: Wilcoxon signed-rank test para comparar scores de alinhamento semântico entre abordagens (não paramétrico, adequado para scores 0–2)
- Para critérios binários (sintaxe, ArchUnit): teste qui-quadrado ou McNemar
- Significância: p < 0.05
- Comparações pareadas: todas as combinações (prompt vs RAG, prompt vs agente, RAG vs agente) com correção de Bonferroni

