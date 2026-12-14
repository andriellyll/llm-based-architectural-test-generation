# Handoff: Violation Detection

## Contexto do projeto

Este é um estudo empírico sobre geração automática de testes arquiteturais com LLMs.
O fluxo completo é:

1. **Dataset**: comentários de revisão de código de pull requests reais no GitHub que expressam regras de design arquitetural
2. **Geração**: LLMs geram testes ArchUnit a partir de cada comentário (3 abordagens: prompt-only, RAG, agente)
3. **Avaliação estática** *(concluída)*: valida sintaxe Java (javalang) e uso correto da API ArchUnit (javac)
4. **Violation detection** ← *você está aqui*: roda os testes nos projetos reais para ver se detectam violações

## Objetivo desta etapa

Executar cada teste ArchUnit válido contra o código real do projeto em que o comentário foi feito, e registrar o resultado:

- **violation_detected = true** → o teste falhou (ArchUnit encontrou uma violação arquitetural no código real)
- **violation_detected = false** → o teste passou (a regra está sendo seguida no código)
- **violation_detected = error** → não foi possível executar (erro de compilação, clone falhou, etc.)

## Arquivo de entrada

`results/valid_tests_for_violation_detection.csv`

844 linhas. Colunas relevantes:

| coluna | descrição |
|--------|-----------|
| `comment_url` | URL do comentário no GitHub (identifica o PR e o repo) |
| `comment_body` | texto do comentário (a regra arquitetural) |
| `repository` | `owner/repo` no GitHub (ex: `apache/ozone`) |
| `file_path` | caminho do arquivo Java comentado |
| `approach` | `prompt_only`, `rag`, ou `agent` |
| `model` | `codestral-latest`, `MiniMax-M2.7`, ou `MiniMaxAI/MiniMax-M2.7` |
| `generated_test` | código Java do teste ArchUnit gerado |

São ~190 repositórios distintos, com 1 a 15 testes cada.

## Stack técnica

- **Java**: JDK 21 (Temurin, instalado em `C:\Program Files\Eclipse Adoptium\jdk-21.0.12.101-hotspot`)
- **ArchUnit**: 1.3.0
- **JUnit**: 4.13.2
- **JARs disponíveis** em `experiment/lib/`:
  - `archunit-1.3.0.jar`
  - `junit-4.13.2.jar`
  - `hamcrest-core-1.3.jar`
  - `slf4j-api-2.0.9.jar`

## Principal desafio: substituição de pacotes

Os testes gerados usam `importPackages("com.example")` ou nomes genéricos porque os modelos não têm acesso ao código real. Para rodar contra o projeto real, é necessário:

1. Clonar o repositório
2. Compilar o projeto (Maven/Gradle) para obter os `.class` do projeto
3. **Descobrir o pacote raiz real** do projeto (ex: `org.apache.hadoop.ozone`)
4. **Substituir** o `importPackages("com.example")` pelo pacote real no teste
5. Compilar o teste com ArchUnit + classes do projeto no classpath
6. Executar o teste e capturar se passou, falhou (violação detectada) ou deu erro

A substituição de pacote é a parte mais crítica. Estratégias possíveis:
- Inferir o pacote raiz a partir do `file_path` da coluna (ex: `src/main/java/org/apache/ozone/...` → `org.apache.ozone`)
- Usar `importClasspath()` em vez de `importPackages()` para importar tudo do classpath
- Usar `new ClassFileImporter().importPath("target/classes")` apontando para o diretório compilado

## Estrutura sugerida de saída

Gerar `results/violation_detection_results.csv` com as colunas originais mais:

| coluna nova | valores |
|-------------|---------|
| `violation_detected` | `true`, `false`, `error` |
| `violation_detail` | mensagem de erro ou de falha do ArchUnit (truncada) |

## Abordagem recomendada

Como são ~190 repos, clonar e compilar todos é caro. Sugestão de priorização:

1. Começar pelos repos com mais testes (hashgraph/hedera-services: 15, hibernate/hibernate-orm: 14, apache/ozone: 13...)
2. Agrupar por repositório para clonar uma vez só e rodar todos os testes daquele repo
3. Para cada repo: tentar compilar com Maven (`mvn compile`) e usar `target/classes` como classpath

## Projetos com mais testes (top 10)

| repositório | comentários únicos | testes válidos |
|-------------|-------------------|----------------|
| hashgraph/hedera-services | 7 | 15 |
| hibernate/hibernate-orm | 5 | 14 |
| apache/ozone | 5 | 13 |
| open-telemetry/opentelemetry-java | 5 | 13 |
| ldtteam/minecolonies | 4 | 11 |
| vaadin/flow | 5 | 11 |
| debezium/debezium | 4 | 11 |
| openmrs/openmrs-module-fhir2 | 3 | 11 |
| questdb/questdb | 4 | 11 |
| dhis2/dhis2-core | 4 | 10 |

## Distribuição por abordagem/modelo

| approach | model | testes válidos |
|----------|-------|---------------|
| agent | codestral-latest | 263 |
| rag | codestral-latest | 239 |
| prompt_only | codestral-latest | 208 |
| rag | MiniMax-M2.7 | 67 |
| prompt_only | MiniMax-M2.7 | 34 |
| prompt_only | MiniMaxAI/MiniMax-M2.7 | 33 |

## Notebook de apoio

`analysis_manual_eval.ipynb` (na raiz do projeto) — já carrega e cruza os dados,
mostra a distribuição por projeto e exportou o CSV de entrada desta etapa.

## Avaliação estática já feita

Os campos `syntactic_validity` e `correct_archunit_usage` no CSV já são `True` para todas
as linhas (é por isso que estão neste arquivo — só os que passaram nos dois critérios).
Não é necessário re-validar sintaxe ou API.

## O que NÃO fazer

- Não re-rodar a geração de testes
- Não re-rodar a avaliação estática
- Não avaliar alinhamento semântico (isso é feito separadamente por `experiment/evaluate.py` via LLM)
