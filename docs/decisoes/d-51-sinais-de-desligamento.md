# D-51: Sinais de desligamento

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2B-10 da etapa 2B

## Contexto

O systemd e o WinSW param o serviço por sinais diferentes.

## Decisão

SIGTERM e SIGINT (POSIX); SIGINT e SIGBREAK (Windows) disparam o desligamento gracioso.

## Consequências

Os sinais do Windows só podem ser validados no Windows.
