# D-52: Leitura da versão do schema pelo serviço

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2B-11 da etapa 2B

## Contexto

A D-36 exige que o serviço compare a versão do banco com a do código.

## Decisão

Migração concede `SELECT` em `public.alembic_version` ao `app_assistente`.

## Consequências

O serviço continua sem poder alterar a tabela de versão.
