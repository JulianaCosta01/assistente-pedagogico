# D-25: Cluster PostgreSQL temporário para testes de integração

**Situação:** Aprovada · **Data:** 2026-12-11

## Contexto

A arquitetura previa PostgreSQL de teste em container. O ambiente de
desenvolvimento usado na etapa 1 não tem Docker, e o notebook de execução pode
ser Windows, onde Docker é pesado. Os testes de concorrência e de privilégios
exigem um PostgreSQL real, não uma simulação.

## Decisão

Os testes de integração usam um cluster temporário criado por uma fixture
própria, compatível com Windows e Linux, sem Docker:

- **Binários:** procurados em `AP_PG_BIN`, depois no `PATH`, depois nos caminhos
  padrão de cada sistema operacional. Ausência gera falha com mensagem clara.
- **Versão:** precisa ser PostgreSQL 16 (D-26); outra versão é recusada.
- **Inicialização:** `initdb` em pasta temporária; porta livre escolhida na
  hora; escuta apenas em `127.0.0.1`, sem socket Unix; `pg_ctl start -w` com
  timeout; conexão de verificação.
- **Encerramento:** `pg_ctl stop -m fast`; se falhar, `-m immediate`.
- **Limpeza:** remoção da pasta com novas tentativas (arquivos travados no
  Windows) e verificação de que a pasta foi removida e a porta liberada.
- **Diagnóstico:** em qualquer falha, a mensagem inclui o final do log do servidor.
- **Execução como root (Linux):** o PostgreSQL recusa rodar como root; a
  variável `AP_PG_EXECUTAR_COMO` indica o usuário do sistema que executa o
  servidor (CI e containers).

## Consequências

Rodar os testes de integração exige PostgreSQL 16 instalado localmente. Em
troca, os testes usam o banco real em qualquer sistema operacional, sem
dependência de Docker.
