# D-48: Catálogo de tipos de produção fixo no código

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2B-7 da etapa 2B

## Contexto

O serviço precisa do registro de tipos. Carregar módulos indicados por variável de ambiente abriria caminho para executar código arbitrário.

## Decisão

O catálogo de produção é fixo (`tarefas/catalogo.py`, vazio por enquanto). Testes com processo real usam um lançador próprio que monta o runtime com tipos de teste. Não existe carga de módulo por configuração.

## Consequências

Cada etapa que criar tipos os acrescenta ao catálogo.
