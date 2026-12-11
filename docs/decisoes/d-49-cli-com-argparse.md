# D-49: Comando `assistente` com argparse

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2B-8 da etapa 2B

## Contexto

A D-28 definiu os subcomandos; é preciso implementá-los sem dependência nova.

## Decisão

`argparse` da biblioteca padrão, instalado como comando `assistente`. `status` e `verificar` apenas leem: não obtêm a trava nem declaram época, e podem rodar com o serviço ativo. `verificar` informa se outra instância detém a trava.

## Consequências

Sem dependência nova.
