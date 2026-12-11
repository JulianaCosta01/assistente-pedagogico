# D-01: Monólito modular em Python, sem n8n

**Situação:** Aprovada · **Data:** 2026-12-11

## Contexto

Uma única usuária e uma única máquina. A proposta inicial previa n8n para orquestração e Python para regras de negócio, o que espalharia lógica em dois lugares.

## Decisão

A aplicação é um monólito modular em Python, com módulos de fronteira clara. O n8n não é usado na V1; agendamento e orquestração ficam na própria aplicação, com estado no PostgreSQL.

## Consequências

Um serviço a menos para manter e nenhuma lógica fora do código versionado e testado. Perde-se a visualização gráfica de fluxos; a rastreabilidade passa para as tabelas de execução. O n8n pode voltar se surgir integração que o justifique.
