# D-22: Execução local, vigia e exclusão mútua com fencing

**Situação:** Aprovada com requisitos de implementação · **Data:** 2026-12-11

## Contexto

Sem servidor HTTP necessário na V1. A verificação periódica do advisory lock, sozinha, não impede que uma instância antiga continue gravando depois que outra assumiu.

## Decisão

Sem FastAPI. Serviço do SO com filas, threads, subprocessos para trabalho pesado, vigia com limites por componente, encerramento do processo inteiro em travamento e quarentena. Advisory lock em conexão dedicada mais fencing por época monotônica em `controle_instancia`, verificado por trigger com `FOR SHARE` em todas as tabelas de estado, com falha fechada. Requisitos RI-1 a RI-3 e testes T1 a T5 em `docs/criterios-aceite-d22.md`.

## Consequências

A exclusão mútua é garantida pelo banco. Efeitos externos em curso no momento da troca são tratados por D-19 e D-24.
