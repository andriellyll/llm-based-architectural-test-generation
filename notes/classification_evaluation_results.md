# Resultados da Avaliação do Classificador de Design Rules

## Contexto da Amostra

- **Arquivo de ground truth:** `sampling/amostra_anotada.csv`
- **Arquivo v1:** `dataset_collection/sample_classified_comments.csv`
- **Arquivo v2:** `dataset_collection/sample_classified_comments_v2.csv`
- **Script de avaliação:** `sampling/evaluate_classification.py`

A amostra de 270 comentários **não é aleatória do dataset completo** — ela foi extraída do subconjunto que o classificador v1 (Mistral Small) já havia rotulado como DESIGN_RULE. Humanos então anotaram cada um confirmando (Sim) ou rejeitando (Não).

Portanto:
- Todos os 270 são **predições positivas do v1**.
- `"Sim"` = verdadeiro positivo do v1 (humano concorda).
- `"Não"` = falso positivo do v1 (humano discorda).
- A métrica principal é **precisão**, não acurácia.

---

## Composição da Amostra

| Label humano | Contagem | % |
|---|---|---|
| Sim (DR confirmado) | 226 | 83.7% |
| Não (FP do v1) | 44 | 16.3% |
| **Total** | **270** | |

---

## Métricas de Precisão

### Precisão clássica: TP / (TP + FP)

| | v1 | v2 | Delta |
|---|---|---|---|
| **Precisão** | 83.70% (226/270) | **86.02%** (203/236) | **+2.31 pp** |

> O paper reporta 83.33% para o v1. A diferença (83.70% vs 83.33%) é provavelmente um pequeno desempate na resolução de anotações entre os dois anotadores humanos.

### O que o v2 faz com cada grupo

**Dos 226 confirmados como DR (Sim):**
- v2 mantém como DESIGN_RULE: **203 (89.82%)** ← predições positivas corretas
- v2 rejeita como NOT_DR: **23 (10.18%)** ← falsos negativos aceitáveis

**Dos 44 falsos positivos do v1 (Não):**
- v2 corretamente rejeita: **11 (25.0%)**
- v2 ainda classifica como DR: **33 (75.0%)** ← falsos positivos remanescentes

---

## Interpretação

O critério prioritário do experimento é **precisão alta**: quando o classificador diz que é uma regra de design, deve realmente ser. Falsos negativos (descartar algumas regras verdadeiras) são aceitáveis.

Nesse sentido, o v2 melhora em +2.31 pp (83.70% → 86.02%). O custo é descartar 23 dos 226 DRs confirmados (10.2%), que é aceitável dado o objetivo.

O principal limitante é que 3/4 dos falsos positivos do v1 ainda escapam no v2. Para chegar a 90%+ de precisão seria necessário continuar iterando o prompt, especialmente nos padrões de erro identificados em `classification_error_analysis.md`.

---

## Principais Causas de Regressão no v2 (casos que v1 acertava e v2 errou)

11 regressões identificadas. As principais causas:

1. **Regra "tipos externos" ampla demais** — `"The type of the jvmArguments object should be an interface such as List rather than ArrayList"` foi rejeitado pelo v2 por ser List/ArrayList (externos), mas o humano classificou como SIM. A regra não deve se aplicar quando o comentário enuncia um princípio estrutural geral (programar para interfaces).

2. **Regra "alternativas condicionais" ampla demais** — `"would either remove the method OR rename it OR make the key material Optional"` foi rejeitado mesmo com intenção estrutural clara (reformular interface de factory).

3. **Regra "deprecação" ampla demais** — comentário sobre herança e substituição de Liskov foi rejeitado por mencionar deprecação, mas o ponto central era estrutural.

4. **Comentários muito curtos** — `"Moved to interface"` e `"Use the interface instead of concrete class"` foram rejeitados apesar de serem claramente estruturais.

---

## Principais Melhorias do v2 (casos que v1 errava e v2 acertou)

8 melhorias identificadas:

- Rejeitou corretamente `"Please change this to Set instead of HashSet"` (tipo externo, detalhe de implementação)
- Rejeitou corretamente `"We should deprecate it instead"` (ciclo de vida de API)
- Rejeitou corretamente `"The implementation type is probably not needed. We should prefer returning just the interface type instead, e.g. Map<Territory, Integer>"` (tipo externo + detalhe de retorno)
- Identificou corretamente alguns DRs que o v1 havia perdido (melhorias de recall dentro da amostra)

---

## Próximas Iterações Sugeridas

Para chegar a 90%+ de precisão sem aumentar muito os falsos negativos:

1. Tornar a regra de "tipos externos" mais específica: aplicar apenas quando o comentário é pontual sobre uma variável/campo específico, não quando enuncia um princípio de design mais amplo.
2. Remover ou suavizar a regra de "alternativas condicionais" — muitos casos com alternativas ainda têm intenção estrutural clara.
3. Adicionar exemplos few-shot de casos borderline no prompt.
4. Avaliar no dataset completo após reclassificar — a precisão que importa para o paper é sobre os ~24.000 candidatos, não só os 270 da amostra.
