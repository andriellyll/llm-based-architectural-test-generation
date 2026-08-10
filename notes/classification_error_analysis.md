# Análise de Erros de Classificação — Design Rule Classifier

## Contexto

Classificador usado: Mistral Small (prompts.py → `get_design_rule_classification_prompt`)
Amostra anotada manualmente: `sampling/amostra_anotada.csv` (270 comentários, 90% confiança, p=0.5)
Precisão medida: 83.33%

Objetivo desta análise: identificar padrões de falsos positivos e falsos negativos para melhorar o prompt.

---

## Padrões de Falsos Positivos (modelo diz DESIGN_RULE, deveria ser NOT)

Estes são os casos em que o anotador marcou "Não" com justificativa:

### 1. Tipos de Bibliotecas Externas (Set vs HashSet, Map vs HashMap)
**Exemplo:** "Please change this to Set, the interface instead of the HashSet implementation here."
**Anotação:** Não — "quando ta falando de interface de fora do sistema (set/hashset) é detalhe de implementacao"
**Regra:** Sugestões sobre usar interface em vez de implementação para tipos de **bibliotecas externas** (java.util) são detalhe de implementação, não regra de design do sistema.

### 2. Renomeação Pura
**Exemplo:** "Don't think this should be a `JcloudsLocationCustomizer`... A name more fitting... would be `LocationConnectivityResolver`"
**Anotação:** Não — "apenas renomeações"
**Regra:** Quando a sugestão é APENAS renomear (sem mudar responsabilidades, hierarquia ou pacote), não é regra de design.
**Atenção:** Renomeação COM mudança estrutural implícita (ex: "deveria ser chamado de Factory porque herda de BaseFactory") ainda pode ser DESIGN_RULE.

### 3. Sugestão Condicional Sem Posição Clara
**Exemplo:** "I see that the class is non-final... I don't want to see a comment... OR if the class is not meant to be extended, lets forbid it by making the class final. Another thought is that you can probably run the comment out to 80 chars..."
**Anotação:** Não — "não da uma sugestao definitiva, é condicional"
**Regra:** Quando o comentário apresenta múltiplas alternativas (incluindo não-estruturais) sem se comprometer com nenhuma mudança estrutural, é NOT.

### 4. Anotações de Qualidade de Código (@FunctionalInterface)
**Exemplo:** "Annotate the 'Component' interface with the @FunctionalInterface annotation"
**Anotação:** Não
**Regra:** Adicionar anotações como `@FunctionalInterface`, `@Override`, `@NonNull` sem implicar nova relação estrutural é NOT.

### 5. Ciclo de Vida de Deprecação
**Exemplo:** "We should deprecate it instead. A method can only be removed from an interface if it's deprecated"
**Anotação:** Não
**Regra:** Comentários sobre deprecar, remover ou migrar métodos como parte do ciclo de vida da API (sem mudança estrutural) são NOT.

### 6. Comentários de Teste
**Exemplo:** "Why not mock SourcedEurekaRegistry which is an interface?"
**Anotação:** Não
**Regra:** Comentários sobre estratégias de mock, herança em testes, utilitários de teste que não afetam a arquitetura de produção são NOT.

### 7. Detalhes de Implementação Interna
**Exemplos:** sincronização, lógica interna de um método, estado mutável dentro de uma classe
**Regra:** Já coberto pelo prompt, mas necessita reforço.

### 8. Documentação
**Exemplo:** "I'd end the previous line with a period and then say something like..."
**Anotação:** Não — sobre colocação de @author e documentação
**Regra:** Já coberto pelo prompt atual.

---

## Padrões de Falsos Negativos (modelo diz NOT, deveria ser DESIGN_RULE)

Mais difíceis de detectar pela amostra, mas observações:
- Comentários com linguagem incerta ("Perhaps", "How about", "Seems to be") MAS que propõem claramente um elemento estrutural (factory class, novo pacote, nova interface) DEVEM ser DESIGN_RULE.
- Exemplo: "Seems to be a lot going on here. Perhaps better to move into a mockable `GCPCredentialPathFactory`?" → Sim (cria nova classe no sistema)

---

## Casos Limítrofes e Observações

### Linguagem Condicional ≠ NOT automático
A distinção não é simplesmente "tem 'talvez' = NOT". É:
- "Talvez a classe X devesse herdar de Y?" → DESIGN_RULE (proposta estrutural clara, mesmo que incerta)
- "Talvez devêssemos documentar melhor OR deixar a classe final" → NOT (alternativas, sem comprometimento)

### Curtos e Vagos
Comentários muito curtos como `add 'extends IFilter'` foram marcados como NOT — provavelmente por serem vagos demais para constituir uma regra de design explícita.

### Interfaces Externas vs Internas do Sistema
- `Set` (java.util) em vez de `HashSet` (java.util) → NOT (ambas externas)
- `MeuServiço` deve implementar `MeuRepositório` → SIM (ambas do sistema)

---

## Métricas Alvo para o Novo Experimento

- Precisão atual: 83.33% (na amostra de validação)
- Meta: aumentar para ≥ 90%
- Método de avaliação: comparar nova classificação com `sampling/amostra_anotada.csv`

---

## Mudanças Feitas no Prompt (v2)

1. Adicionado: tipos de bibliotecas externas → NOT
2. Adicionado: renomeação pura → NOT
3. Adicionado: anotações de qualidade (@FunctionalInterface, @Override) → NOT
4. Adicionado: ciclo de vida de deprecação → NOT
5. Adicionado: comentários de teste → NOT
6. Melhorado: exemplos de casos limítrofes
7. Adicionado: guia explícito sobre linguagem condicional
8. Adicionado: distinção entre entidades externas e do sistema
