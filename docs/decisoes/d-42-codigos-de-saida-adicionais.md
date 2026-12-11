# D-42: Códigos de saída 13 e 14

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2B-1 da etapa 2B

## Contexto

A D-34 não cobria falha na recuperação nem pasta de dados inutilizável.

## Decisão

Complementa a D-34: **`13`** falha na recuperação (o sistema operacional reinicia, com limite de reinícios); **`14`** pasta de dados inacessível ou sem permissão de escrita (não reinicia). Disco abaixo do mínimo gera alerta crítico, mas o serviço sobe.

## Consequências

Reiniciar em `14` só criaria loop; `13` costuma ser transitório (banco instável).
