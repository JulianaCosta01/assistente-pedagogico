# D-38: Limites e intervalos configuráveis

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2-11 da etapa 2

## Contexto

Os limites da tabela 8.2 da arquitetura precisam ser ajustáveis e os testes precisam rodar em segundos.

## Decisão

Todos os limites, intervalos e pastas do runtime são configuráveis por variáveis `AP_RUNTIME_*`, com os valores da tabela 8.2 como padrão. Configurações incoerentes (limite menor que o intervalo) são recusadas.

## Consequências

Os testes usam limites curtos sem alterar o código.
