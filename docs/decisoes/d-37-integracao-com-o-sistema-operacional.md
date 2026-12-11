# D-37: Integração com systemd e serviço do Windows

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2-10 (com ajuste) da etapa 2

## Contexto

O serviço deve iniciar com o computador, ser reiniciado em falha e ter o vigia supervisionado pelo sistema operacional. O sistema do notebook ainda não é conhecido.

## Decisão

Modelos para **systemd** (com watchdog nativo via `sd_notify`, sem dependência) e para **serviço do Windows** (WinSW mais tarefa agendada que verifica o arquivo de heartbeat do vigia). A integração com Windows é implementada, mas só pode ser **validada no Windows**, e essa limitação consta nos relatórios. launchd e Docker ficam para quando o notebook for conhecido.

## Consequências

Implementação na etapa 2B.
