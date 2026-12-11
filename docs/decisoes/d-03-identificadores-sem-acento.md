# D-03: Identificadores em português sem acento

**Situação:** Aprovada · **Data:** 2026-12-11

## Contexto

Tudo deve estar em português. Acentos em nomes de tabelas, colunas, módulos e funções funcionam, mas quebram ferramentas, terminais e codificações.

## Decisão

Identificadores de código e banco em português, sem acento (`instituicao`, `atribuicao`). Textos para pessoas mantêm a acentuação. Nomes oficiais de bibliotecas e APIs são preservados.

## Consequências

Leitura levemente pior nos identificadores, em troca de portabilidade.
