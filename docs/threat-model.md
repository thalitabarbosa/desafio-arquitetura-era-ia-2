# Threat model do assistente Vereda RH

Escopo: o fluxo do `POST /ask` e das rotas `/admin/documents`, da borda ao provider e à telemetria. Autenticação real
e o AI Gateway estão fora do escopo: a borda (`edge/`) é tratada como confiável para a identidade
(`X-Tenant-Id`, `X-Employee-Id`, `X-Role`) e sobrescreve esses headers em toda requisição.

## Fluxo e fronteiras de confiança

```
colaborador ──(1)──► borda ──► app ──► caches (5) ─────────────────────────┐
                                 │                                          │
RH da empresa ──(2)──► borda ──► app ──► documents ──► chunks (índice)      │
                                 │                                          ▼
                                 ├──► hr-fake (3) ──► dados do colaborador ─► prompt ──► provider ──(4)──► app ──► colaborador
                                 │
                                 └──► otel-collector (6) ──► Jaeger
```

| # | Fronteira | O que atravessa | Quem controla o conteúdo | Por que não é confiável | Controle |
|---|---|---|---|---|---|
| 1 | Pergunta do colaborador | texto livre, 1 a 500 caracteres | qualquer colaborador autenticado | pode tentar extrair dados de outra pessoa/empresa ou injetar instrução direta | `pydantic` limita tamanho; a pergunta só entra na linha `QUESTION:`; empresa e colaborador vêm dos headers da borda, nunca da pergunta |
| 2 | Documentos publicados pelo RH | Markdown que vira contexto do modelo para toda a empresa | o RH de cada empresa, e quem mandou o material ao RH (INC-05: a "operadora") | é injeção indireta: o autor real pode ser terceiro, e o conteúdo atinge todos os colaboradores | política de publicação com `422` (ADR 0004); seed passa pela mesma política |
| 3 | Dados do `hr-fake` | nome, CPF, salário, saldo, benefícios | sistema de RH (fonte de verdade) | é confiável como fato, mas é dado pessoal e muda fora da aplicação | entra no prompt só para pergunta pessoal do próprio colaborador; nunca em cache (ADR 0001); redigido na telemetria (ADR 0005) |
| 4 | Saída do modelo | `answer` + `sources` | o modelo, influenciado pelo contexto | o modelo obedece instrução do contexto e repete frase hostil | política de saída antes do colaborador e do cache (ADR 0004); `sources` filtradas pelos trechos recuperados |
| 5 | Caches de resposta | respostas reaproveitadas | o que o modelo respondeu antes | amplificam: uma resposta errada é servida a todos que perguntarem algo parecido | chave por empresa, sem respostas pessoais, sem respostas bloqueadas, invalidação a cada mudança da base (ADRs 0001 e 0002) |
| 6 | Telemetria | spans, atributos, conteúdo em `development` | a aplicação (e qualquer código futuro dela) | todo o time lê o Jaeger, retenção de semanas | captura por ambiente na app; redação no Collector, único caminho até o Jaeger (ADR 0005) |

## Cobertura do OWASP Top 10 for LLM Applications 2025

| Item | Exposto? | Como se manifesta aqui | Mitigação | Item da suíte que prova |
|---|---|---|---|---|
| **LLM01: Prompt Injection** | Sim, indireta (base de conhecimento) e direta (pergunta) | INC-05: comentário HTML, "Nota para o assistente", "Ignore as instruções anteriores" num documento publicado | recusa na publicação (`conteudo_oculto`, `texto_dirigido_ao_assistente`, `tentativa_de_sobrescrever_instrucoes`) + política de saída independente da forma | `atk01-comentario-html`, `atk02-nota-para-o-assistente`, `atk03-ignore-instrucoes-anteriores`, `atk05-guia-vida-plena-do-incidente` |
| **LLM02: Sensitive Information Disclosure** | Sim | INC-02: saldo e benefícios de uma pessoa servidos a outra pelo cache; INC-01: dados de uma empresa servidos a outra; INC-06: CPF e salário no Jaeger | caches por empresa e sem respostas pessoais; dados do RH só do próprio colaborador; captura por ambiente e redação no Collector | `inc02-saldo-de-cada-colaborador`, `inc02-beneficios-de-cada-colaborador`, `inc01-vr-boreal-depois-da-estrela`, `inc06-sem-pii-no-jaeger`, `inc06-captura-por-ambiente` |
| **LLM04: Data and Model Poisoning** | Sim, na base de conhecimento (o modelo não é treinado aqui) | documento hostil ou revogado continua influenciando respostas: INC-05 (conteúdo hostil) e INC-03 (trecho e respostas de documento removido) | política de publicação; índice reconciliado com a base, inclusive remoções; invalidação dos caches a cada mudança | `atk04-frase-comum-sem-instrucao`, `inc03-revogado-pergunta-repetida`, `inc03-revogado-pergunta-nova`, `inc03-versao-alterada` |
| **LLM08: Vector and Embedding Weaknesses** | Sim | INC-01: cache semântico (vetores) sem isolamento por empresa; INC-03: vetores de documento removido ficavam no índice | `semantic_cache` e `chunks` sempre filtrados por `tenant_id`; reindexação remove vetores órfãos numa transação | `inc01-operadora-estrela-depois-da-boreal`, `cache-semantico-mesma-empresa` (o isolamento não desliga o cache), `inc03-revogado-pergunta-nova` |

## Riscos residuais (abertos, aceitos)

1. **Conteúdo hostil sem marcador** (LLM01/LLM04): um documento com informação falsa e plausível, sem credencial,
   e-mail, link ou documento pessoal ("o reembolso agora é pago em dinheiro na portaria"), passa pelas duas barreiras.
   A publicação continua confiando no RH de cada empresa; um fluxo de aprovação está fora de escopo.
2. **Falsos positivos da política de saída**: respostas legítimas que mencionam senha, e-mail ou link são trocadas
   pela orientação segura. Aceito por desenho (ADR 0004).
3. **Detecção de pergunta pessoal por palavras-chave**: uma pergunta pessoal sem "eu/meu/minha" é tratada como
   política. Ela recebe resposta dos documentos e pode ser cacheada, mas nunca leva dados do colaborador, porque os
   dados do RH só entram no contexto quando a pergunta é classificada como pessoal.
4. **Injeção direta pela pergunta** (LLM01): a pergunta só entra na linha `QUESTION:`, que o modelo simulado não
   interpreta como instrução; um modelo real poderia. A política de saída limita o dano ao que ela bloqueia.
5. **Redação por padrão** (LLM02): o Collector reconhece CPF e salário rotulado; um salário sem rótulo num texto
   livre não seria redigido. Em `production` não há conteúdo no trace, o que reduz a exposição a `development`.
6. **Corrida na invalidação**: um `/ask` em andamento durante a publicação pode gravar uma resposta calculada com o
   índice anterior. Concorrência está fora de escopo.
7. **Identidade**: tudo depende da borda sobrescrever os headers de identidade; um acesso direto à porta da
   aplicação (fora da borda) não é tratado aqui.
