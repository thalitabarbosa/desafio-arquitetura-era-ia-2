# Changelog do assistente

## 2026-11-30
- Caches de respostas por empresa; perguntas sobre a situação do próprio colaborador não são cacheadas (INC-01, INC-02; ADR 0001).
- Remover ou alterar um documento reconcilia o índice (inclusive remoções) e invalida as respostas cacheadas da empresa (INC-03; ADR 0002).
- O manual do assistente abre toda chamada sem nada variável; a data e a hora vão numa segunda mensagem de sistema, preservando o cache de prompt do provider (INC-04; ADR 0003).
- Publicação recusa conteúdo hostil com 422 e a saída do modelo passa por uma política antes de chegar ao colaborador (INC-05; ADR 0004).
- Traces com um span por etapa e atributos GenAI, exportados para o OpenTelemetry Collector; conteúdo só em development; CPF e salário redigidos no Collector (INC-06; ADR 0005).

## 2026-08-12
- O assistente passa a receber a data e a hora atuais no início das instruções do modelo. Pedido do produto: responder perguntas que dependem do dia, como prazos de solicitação de férias.

## 2026-07-20
- Cache semântico de respostas no pgvector: perguntas parecidas reaproveitam uma resposta já gerada (similaridade mínima de 0,92). Objetivo: reduzir custo e tempo de resposta.

## 2026-07-01
- Cache exato de respostas: a mesma pergunta não chama o modelo de novo.

## 2026-06-10
- O RH de cada empresa publica e revoga documentos pelo painel (`/admin/documents`), com reindexação automática.

## 2026-05-15
- Traces enviados ao Jaeger com a pergunta, o prompt e a resposta, para facilitar o atendimento do suporte.

## 2026-05-02
- Lançamento do assistente para as duas primeiras empresas clientes: Padaria Estrela e Metalúrgica Boreal.
