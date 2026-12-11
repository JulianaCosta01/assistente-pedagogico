# D-19: Recuperação, retenção e proteção das chamadas à IA

**Situação:** Aprovada · **Data:** 2026-12-11

## Contexto

A aplicação pode cair depois de receber a resposta da IA e antes de gravar o resultado. A documentação oficial não oferece chave de idempotência para a API de mensagens.

## Decisão

`chamada_ia` com estados `preparada`, `enviada`, `resposta_gravada`, `processada`, `invalida`, `incerta`, `repetida`, `erro_api`. `enviada` gravado antes da requisição; resposta gravada imediatamente, antes da validação; recuperação reprocessa a resposta salva sem nova chamada. `request-id` registrado. No máximo 2 repetições por etapa e teto diário de tokens. Schema `ia_bruto` cifrado na aplicação, com acesso por papéis e fora do backup. Exclusão automática do conteúdo após `min(90 dias, política da instituição)`.

## Consequências

Custo duplicado só no caso raro de perda da resposta em trânsito. Respostas brutas não sobrevivem a um desastre, o que é aceitável.
