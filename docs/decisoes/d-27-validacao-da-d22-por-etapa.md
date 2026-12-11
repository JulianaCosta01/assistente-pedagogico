# D-27: Validação da D-22 distribuída por etapa

**Situação:** Aprovada · **Data:** 2026-12-11 ·
Complementa: [D-22](d-22-execucao-local-e-fencing.md) e
[critérios de aceite da D-22](../criterios-aceite-d22.md)

## Contexto

Os critérios de aceite da D-22 pedem RI-1 a RI-3 e T1 a T5 na etapa que criar o
banco. Parte desses testes depende de tabelas que só existem em etapas
posteriores: T4 usa `envio` (mensageria), parte de T5 usa a projeção da
progressão (currículo) e a parte de RI-2 sobre a retenção usa
`ia_bruto.chamada_ia`.

## Decisão

| Critério | Etapa 1 (fundação do banco) | Completado em |
|---|---|---|
| RI-1 | Integral | — |
| RI-2 | Isenção exclusiva de `app_migracao`; credencial fora da configuração do serviço; papel `app_retencao` criado **sem isenção de fencing** | Etapa que criar `ia_bruto.chamada_ia` (privilégio por coluna da retenção) |
| RI-3 | Integral | — |
| T1, T2, T3 | Integrais | — |
| T4 | — | Etapa da mensageria |
| T5 | Invariantes de tarefas: nenhuma concluída duas vezes; nada gravado por época vencida | Etapa do currículo (projeção da progressão igual à reconstrução pelos eventos) |

**A D-22 só é considerada integralmente validada quando todos os testes T1 a
T5, e todas as partes de RI-1 a RI-3, estiverem concluídos nas respectivas
etapas.** Até lá, consta como *parcialmente validada*, e cada relatório de
etapa informa o que já foi coberto e o que falta.

## Consequências

A etapa 1 pode ser aprovada sem tabelas de etapas futuras. As etapas da
mensageria, do currículo e da IA passam a ter como critério de aceite
obrigatório a parte correspondente da D-22.
