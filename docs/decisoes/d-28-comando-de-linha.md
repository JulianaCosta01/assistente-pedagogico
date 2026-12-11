# D-28: Comando de linha `assistente`

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2-1 da etapa 2

## Contexto

O sistema operacional precisa de um executável para iniciar o serviço, e é preciso diagnosticar o estado sem servidor HTTP (D-22 exclui FastAPI na V1).

## Decisão

Um comando `assistente` com três subcomandos: `executar` (o serviço), `status` (indicadores de saúde em JSON) e `verificar` (confere pré-condições sem iniciar componentes). Nenhum servidor HTTP.

## Consequências

Diagnóstico local sem superfície de rede. Implementação na etapa 2B.
