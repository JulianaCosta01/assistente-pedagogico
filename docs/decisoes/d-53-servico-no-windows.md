# D-53: Serviço no Windows com WinSW

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2B-12 da etapa 2B

## Contexto

O serviço deve iniciar com o Windows, ser reiniciado em falha e ter o vigia supervisionado.

## Decisão

Modelo de configuração do **WinSW** e dois scripts PowerShell (instalação e vigia por tarefa agendada que verifica o arquivo de heartbeat). O executável do WinSW não entra no repositório; a documentação aponta o release oficial e a verificação do checksum. O WinSW reinicia em qualquer falha, sem filtrar por código de saída; esperas crescentes (10 s, 1 min, 5 min) limitam o efeito dos códigos `10`, `12` e `14`.

## Consequências

Nada disso pode ser executado fora do Windows; a validação fica pendente até execução real.
