# Comparação de Modelos e Custos — DeepInfra / MiniMax M2.7

Documento de continuidade sobre a escolha de modelo "grande/poderoso mas barato" para
compor o espectro de capacidade do experimento, e sobre o incidente de custo na DeepInfra.
Complementa `experiment_checkpoint.md` e `generation_implementation_handoff.md`.

---

## 1. Critérios de seleção de modelo (justificativa científica)

Separar critério (variável independente) de modelo específico:

1. **Reprodutibilidade** — modelo proprietário via API pode mudar de versão/ser descontinuado
   sem aviso; modelo open-weight pode ter o checkpoint fixado.
2. **Evidência de capacidade em SE/código** — citar benchmark e variante exata (ex: SWE-bench
   Verified ≠ SWE-bench Pro ≠ SWE-bench Multilingual — não comparáveis entre si).
3. **Continuidade com experimento anterior** — Codestral já rodou no experimento anterior
   (comparabilidade longitudinal, critério distinto de capacidade).
4. **Custo/acessibilidade prática.**

Pergunta de pesquisa assumida: "a capacidade do modelo afeta a qualidade do teste
arquitetural gerado" → precisa de um espectro de capacidade, logo precisa de uma âncora
grande/forte além do Codestral (pequeno/barato) e do MiniMax M2.7 (open-source, bons
resultados em benchmark de SE).

## 2. Comparação Codestral vs MiniMax-M2.7 vs DeepSeek-V4-Pro

| | Codestral (2508) | MiniMax-M2.7 | DeepSeek-V4-Pro |
|---|---|---|---|
| Parâmetros | 22B (denso) | 230B total / **10B ativos** (MoE) | 1.6T total / **49B ativos** (MoE) |
| Contexto | 256K | 200K | 512K |
| Preço oficial (input/output por 1M) | $0.30 / $0.90 | $0.30 / $1.20 | $0.66–1.32 / $1.98–3.96 (peak/off-peak) |
| Licença | Mistral não-comercial p/ pesos locais; comercial exige API paga | "Modified-MIT" — **não-comercial**, uso comercial requer autorização (mudou de MIT puro após lançamento, gerou polêmica de "faux open-source") | **MIT** (open source de fato) |
| Benchmark código | HumanEval 86.6%, FIM 95.3% | SWE-bench Multilingual 76.5, SWE-bench Pro 56.2 | SWE-bench Multilingual 76.2, SWE-bench Verified 80.6, LiveCodeBench 93.5 |

**Cuidado metodológico**: não existe benchmark em comum aos três com os dados levantados.
O único ponto diretamente comparável (SWE-bench Multilingual) mostra MiniMax e DeepSeek
quase empatados (76.5 vs 76.2) apesar de ~5x diferença em parâmetros ativos — vale citar
isso como achado, não escondê-lo. Progressão de **tamanho** (parâmetros) é o critério mais
defensável para caracterizar o espectro "pequeno → médio → grande", não os benchmarks.

## 3. Comparação de provedores para MiniMax-M2.7

| Provider | Input /1M | Output /1M | Cache hit /1M |
|---|---|---|---|
| API oficial MiniMax | $0.30 | $1.20 | $0.06 |
| Together.ai | $0.30 | $1.20 | $0.06 |
| Fireworks / Novita | $0.30 | $1.20 | — |
| **DeepInfra** (escolhido) | $0.25 | $1.00 | $0.05 |
| DeepInfra Flex Tier | $0.20 | $0.80 | $0.04 |

DeepInfra tem cache de prompt automático (sem parâmetro extra), desde que o conteúdo
repetido fique no início do prompt — é o caso do system prompt fixo por approach.

## 4. Incidente de custo na DeepInfra (2026-08-2x)

**Sintoma**: $5 de crédito só cobriram 797 casos na DeepInfra, vs. quase 4x mais na API
oficial da MiniMax com o mesmo valor.

**Diagnóstico** (a partir de `results/prompt_only_MiniMaxAI__MiniMax-M2.7_results.csv`):
- 927 tentativas registradas para o modelo: 646 `OK` + **281 `ERROR` (30% de falha)**.
- As 646 linhas OK somam só 530.954 tokens de output — mas a fatura da DeepInfra apontava
  4.823.521 tokens de output no período. **~4,29M tokens sem explicação no CSV.**
- 279 das 281 linhas `ERROR` tinham `output_tokens` **diferente de zero** — mas eram valores
  "fantasmas" herdados da linha anterior bem-sucedida (bug: os atributos `last_*` da approach
  só eram atualizados em caso de sucesso; uma linha que falhava exibia os números da
  chamada anterior, não os dela mesma).

**Causa raiz provável**:
1. MiniMax-M2.7 não permite desligar o "thinking" via API (confirmado em issues do GitHub do
   MiniMax — `thinking: {type: "disabled"}` é aceito mas ignorado).
2. Nosso código nunca mandava `max_tokens` para o adapter OpenAI-compatible (usado por
   Together/MiniMax/DeepInfra) — só o adapter Anthropic tinha esse teto. Sem teto, o
   raciocínio podia rodar até o limite do próprio modelo (196K tokens).
3. Sem `timeout` explícito no client, uma geração muito longa podia travar por ~10min
   (padrão do SDK) e ainda tentar de novo automaticamente (`max_retries=2` padrão) —
   cada linha que falha pode representar até 3 tentativas reais no backend, cada uma
   potencialmente cobrada mesmo sem o cliente nunca receber a resposta (requisição
   não-streaming: o servidor gera e cobra independente do cliente ter desistido de esperar).
4. **Por que a API oficial da MiniMax não sofria disso**: evidência de terceiros indica que,
   sem `max_tokens` explícito, a API oficial já aplica um teto conservador próprio
   (ex.: uma chamada sem parâmetro retornou 787 tokens com `finish_reason: stop` normal).
   A DeepInfra é host genérica dos pesos crus, sem esse guarda-corpo de produto.

## 5. Fixes aplicados (2026-08-29)

Todos em `experiment/llm/client.py` salvo indicação contrária:

1. **`max_tokens` no adapter OpenAI-compatible** (`_OpenAICompatLLMClient.complete`) —
   agora manda `max_tokens: config.MAX_TOKENS` (4096, confortavelmente acima do máximo
   observado nas 646 gerações OK, que foi 1967 tokens — não deve truncar nada normal).
2. **Captura de `finish_reason`** nos três adapters (OpenAI-compat, Anthropic, Mistral) —
   nova coluna `finish_reason` no CSV de resultados (`run_experiment.py`), para detectar
   truncamento (`"length"`) em vez de término normal (`"stop"`).
3. **Reset dos valores "fantasma" em linha de erro** (`run_experiment.py`, bloco `except`) —
   zera `last_input_tokens`/`last_output_tokens`/`last_cached_tokens`/`last_reasoning`/
   `last_finish_reason` explicitamente quando a geração falha, em vez de herdar os valores
   da linha anterior.
4. **`timeout=180.0`** no client OpenAI-compatible — antes usava o padrão do SDK (~10min);
   180s é bem acima do tempo esperado para gerar 4096 tokens, então uma trava real falha
   rápido em vez de prender o processo.
5. **`max_retries=0`** no client OpenAI-compatible — o `run_experiment.py` já tem retry
   próprio via checkpoint (linhas `ERROR` são reprocessadas na próxima execução), então o
   retry automático do SDK só multiplicava custo escondido sem necessidade.

**Efeito esperado combinado**: pior caso de custo por linha problemática cai de
"potencialmente ilimitado × até 3 tentativas" para **no máximo 4096 tokens × 1 tentativa**.

## 6. Comparação antes/depois (preencher após a 2ª execução)

| | Execução 1 (antes dos fixes) | Execução 2 (depois dos fixes) |
|---|---|---|
| Taxa de erro | 281/927 = 30% | |
| Tokens de output (somados, linhas OK) | 530.954 | |
| Gasto real (fatura DeepInfra) | $5.06 para 797 casos úteis | |
| Custo por caso útil | ~$0.00635 | |
