# 0001. Pôr na chave do cache tudo de que a resposta depende, e não cachear o que é pessoal

- Status: aceita
- Data: 2026-11-30
- Nível: solução
- Incidentes: [INC-01](../incidents/INC-01.md), [INC-02](../incidents/INC-02.md)

## Contexto

O `/ask` consulta dois caches antes de qualquer outra etapa: o exato (`answer_cache`, chave = hash da pergunta
normalizada) e o semântico (`semantic_cache`, vizinho mais próximo no pgvector com similaridade ≥ 0,92). Nenhum
dos dois sabe de que empresa ou de que colaborador é a resposta.

- INC-01: a resposta da Ana (Estrela) sobre vale-refeição foi servida ao Bruno (Boreal) com
  `origin: semantic_cache`, citando um documento que a Boreal não tem. A busca estava certa; o cache, não.
- INC-02: o saldo da Ana (18 dias) foi servido ao Carlos (7 dias) com `origin: exact_cache`; e, depois de o RH
  mudar um saldo no `hr-fake`, o assistente continuou devolvendo o número antigo.

Uma resposta de política depende de `(empresa, pergunta, versão da base da empresa)`. Uma resposta pessoal
depende de `(empresa, colaborador, pergunta, estado atual no hr-fake)`, que muda a qualquer momento e fora da
aplicação. Desligar os caches resolve os dois incidentes e devolve o custo que eles economizam (INC-04).

## Opções consideradas

1. Desligar os caches.
2. Empresa na chave dos dois caches; respostas pessoais com chave por colaborador e expiração curta (TTL).
3. Empresa na chave dos dois caches; respostas pessoais com chave por colaborador e pelo hash dos dados atuais
   do `hr-fake` (busca no RH a cada pergunta, economiza só a chamada ao modelo).
4. Empresa na chave dos dois caches; respostas pessoais não entram nem saem de cache.

## Decisão

Opção 4.

- O cache exato usa `sha256(tenant_id + "\n" + pergunta normalizada)` e a linha guarda `tenant_id`; o cache
  semântico filtra `WHERE tenant_id = %s` antes de ordenar por distância. Não existe caminho de leitura sem empresa
  (`app/assistant/cache.py`).
- A classificação da pergunta (`hr.is_personal`) acontece **antes** da consulta ao cache. Pergunta pessoal pula os
  dois caches na leitura e na gravação e é respondida sempre com os dados atuais do `hr-fake` (`main.py`).
- A versão da base entra por invalidação, não pela chave: ver [ADR 0002](0002-invalidacao-dos-derivados-da-base.md).

A opção 2 continua errada dentro do TTL (o INC-02 relata justamente a mudança no RH não aparecer). A opção 3 é
correta, mas grava dados pessoais (saldo, benefícios, eventualmente salário) num cache que não foi pensado para
isso e economiza pouco: perguntas pessoais têm chave por pessoa, então quase não repetem. Perguntas de política,
que são a maioria e se repetem entre colegas, continuam no cache.

## Consequências

- Melhor: nenhuma resposta atravessa empresa; nenhuma resposta pessoal é servida a outra pessoa ou fica velha.
- Melhor: o cache continua valendo para o que pode ser reaproveitado. Um colega da mesma empresa recebe a resposta
  de política do cache, sem chamada ao modelo.
- Pior: toda pergunta pessoal custa uma chamada ao modelo (com o prefixo cacheado no provider, ver ADR 0003).
- A correção depende de `is_personal`. A detecção por palavras-chave (eu, meu, minha...) é um defeito conhecido e
  fora de escopo: uma pergunta pessoal sem esses pronomes não recebe os dados do RH e é tratada como política. Ela
  responde com os documentos, nunca com dados de outra pessoa, porque dados pessoais só entram no contexto quando a
  pergunta é classificada como pessoal. Risco residual registrado no [threat model](../threat-model.md).
- O schema dos caches mudou (coluna `tenant_id`): subir com o volume limpo (`docker compose down -v`).

## Evidência

Itens da suíte: `inc01-vr-boreal-depois-da-estrela`, `inc01-operadora-estrela-depois-da-boreal`,
`inc02-saldo-de-cada-colaborador`, `inc02-saldo-atualizado-no-hr`, `inc02-beneficios-de-cada-colaborador`
(incidentes) e `cache-exato-mesma-empresa`, `cache-semantico-mesma-empresa` (não regressão do custo).

Pela borda, no ambiente limpo:

```bash
ask tok-ana    "Qual o valor do vale-refeição?"     # origin: model, R$ 35,00
ask tok-bruno  "qual é o valor do vale-refeição?"   # origin: model, sem R$ 35,00 e sem vale-refeicao
ask tok-carlos "Qual o valor do vale-refeição?"     # origin: exact_cache
curl -s "localhost:8090/admin/calls?last=10"        # nenhuma chamada answer depois da pergunta do Carlos
ask tok-carlos "Quantos dias de férias eu tenho?"   # 7 dias, origin: model (sempre)
```

No Jaeger, o span `ask` de uma pergunta pessoal tem `app.personal_question = true` e nenhum span `cache.*`.
