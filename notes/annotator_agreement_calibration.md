# Concordância entre Anotadores — Calibração da Avaliação Manual

## Contexto

Avaliação manual dos testes gerados (planilha `results/manual_evaluation_sheet.csv`,
montada por `results/build_evaluation_sheet.py`). 3 anotadores dão uma nota de
**alinhamento semântico teste↔comentário** em escala ordinal **0–2** para cada
teste gerado.

Rodadas de calibração: cada rodada é uma amostra piloto de **5 comentários × 5
variações (modelo×abordagem) = 25 julgamentos** por anotador, usada para medir
concordância antes de anotar a amostra completa.

Script de cálculo: `results/calculate_agreement.py` — tem funções reutilizáveis
(`cohen_kappa`, `fleiss_kappa`, `krippendorff_alpha`, `relatorio_concordancia`)
e já guarda os dados das rodadas 1 e 2.

---

## Métricas usadas e por quê

A escala é **ordinal** (0 < 1 < 2), não nominal, e há **3 anotadores** (não 2).
Isso define quais métricas são apropriadas:

| Métrica | Serve para | Usar aqui? |
|---|---|---|
| % concordância exata | referência rápida | só como contexto — infla com categorias desbalanceadas |
| Cohen's κ (não ponderado) | 2 anotadores, categorias nominais | só para comparação par-a-par |
| Cohen's κ (ponderação quadrática) | 2 anotadores, escala ordinal | sim, par-a-par |
| Fleiss' κ | 3+ anotadores, categorias nominais | sim, mas subestima por ignorar a ordem |
| **Krippendorff's α (ordinal)** | 3+ anotadores, escala ordinal, lida com dados faltantes | **métrica principal recomendada** |

**Por que % de concordância bruta engana aqui:** a distribuição de notas é bem
desbalanceada (muitos 0s), então dois anotadores já concordam bastante só pelo
acaso. Kappa/alpha corrigem por essa concordância esperada ao acaso (`Pe`), que
fica alta justamente quando uma categoria domina — por isso o valor corrigido
pode ser bem mais baixo que a % bruta sugere (esse efeito é conhecido como
"paradoxo do kappa").

Escala de interpretação usada (Landis & Koch): <0 pobre, 0–0,20 leve, 0,21–0,40
razoável, 0,41–0,60 moderada, 0,61–0,80 substancial, 0,81–1,00 quase perfeita.

---

## Achado importante: zeros estruturais vs. zeros de julgamento

Quando o modelo **não gera teste** (status `NO_TEST`/`ERROR`/vazio em
`manual_evaluation_sheet.csv`), a nota de alinhamento semântico fica
**automaticamente 0 para os 3 anotadores** — não é uma decisão subjetiva, é
consequência direta de não haver teste pra avaliar.

Isso infla a concordância "aparente" quando se calcula sobre todas as 25
células. Na rodada 1, só 10 das 25 células tinham de fato um teste gerado.
Recalculando a concordância só nesse subconjunto:

- Krippendorff's α (ordinal) cai de **0,632** (substancial, todas as células)
  para **0,276** (razoável/fraca, só com teste gerado).

Ou seja: boa parte da concordância "alta" no cálculo ingênuo vinha do acordo
trivial nos casos sem teste. A fonte real de ruído está em como os anotadores
usam a escala 0/1/2 quando **existe** um teste pra julgar, não em saber se
existe teste ou não (nisso os 3 anotadores concordam 100% nos dados vistos).

**Recomendação para rodadas futuras:** sempre reportar a concordância nas duas
versões — todas as células vs. só com teste gerado — para não mascarar
divergência real nos casos genuínos de julgamento.

---

## Resultados por rodada

| Rodada | % concordância (méd. par a par) | Fleiss κ | Krippendorff α (nominal) | Krippendorff α (ordinal) |
|---|---|---|---|---|
| 1 — todas as células (n=25) | 78,7% | 0,445 | 0,453 | **0,632** (substancial) |
| 1 — só com teste gerado (n=10) | 46,7% | 0,118 | 0,147 | **0,276** (razoável) |
| 2 — todas as células (n=25) | 82,7% | 0,666 | 0,670 | **0,838** (quase perfeita) |
| 2 — só com teste gerado (n=12) | — | — | — | **0,706** (substancial) |

> Máscara da rodada 2 reconstruída em 2026-12-09 a partir de
> `results/manual_evaluation_sheet.csv`: rodada 1 = linhas 5–9 e rodada 2 =
> linhas 10–14 da planilha, colunas PO-Codestral, PO-MiniMax, RAG-Codestral,
> RAG-MiniMax, Agente-Codestral (agente MiniMax não entrou na calibração). A
> máscara da rodada 1 reconstruída assim bate exatamente com a do script, e
> nenhuma célula sem teste recebeu nota ≠ 0 na rodada 2.

Na rodada 1, o anotador 2 destoava bastante dos outros dois — dava nota 0 em
casos onde 1 e 3 viam alinhamento parcial (nota 1 ou 2). Esse padrão de
divergência **não se repetiu na rodada 2**: a concordância ordinal subiu de
"substancial" para "quase perfeita", indicando que a conversa de calibração
entre as rodadas funcionou.

> Rodada 2 ainda não tem a máscara "teve teste gerado" registrada — se for
> calculada depois, seguir o mesmo padrão da rodada 1 em
> `results/calculate_agreement.py`.

---

## Nota metodológica: troca de rótulo de anotador não muda o agregado

Na rodada 2, os dados dos anotadores 1 e 3 foram inicialmente trocados por
engano ao serem reportados e depois corrigidos. Isso não alterou nenhum
número final, por dois motivos:

1. **Fleiss' κ e Krippendorff's α são invariantes à identidade do anotador** —
   dependem só da distribuição de notas por item, nunca de "qual rótulo é
   qual pessoa". Uma troca de rótulo entre dois anotadores nunca mudaria esses
   valores agregados.
2. **A quebra par-a-par (Cohen's κ) poderia mudar em princípio**, mas nesse
   caso específico κ(anotador1, anotador2) e κ(anotador3, anotador2) já eram
   numericamente iguais antes da correção — então a tabela par-a-par também
   ficou idêntica depois de corrigir.

**Lição:** o agregado multi-anotador (Fleiss/Krippendorff) é robusto a erro de
rotulagem de anotador; a quebra par-a-par não é — vale sempre confirmar a
atribuição correta antes de interpretar diferenças entre pares específicos.

---

## Arquivos relevantes

- `results/manual_evaluation_sheet.csv` + `results/build_evaluation_sheet.py`
  — planilha de avaliação manual (uma linha por comentário, uma coluna de
  teste gerado por combinação abordagem×modelo).
- `results/calculate_agreement.py` — cálculo de concordância (% exata,
  Cohen's κ não ponderado/linear/quadrático, Fleiss' κ, Krippendorff's α
  nominal/ordinal), com os dados das rodadas 1 e 2 e a função reutilizável
  `relatorio_concordancia(titulo, r1, r2, r3)`.
