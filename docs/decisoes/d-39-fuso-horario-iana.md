# D-39: Fuso horário pela base IANA, com `tzdata` no Windows

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2-12 da etapa 2

## Contexto

Agendamentos ("sexta às 14h") são calculados no fuso de São Paulo. O módulo
`zoneinfo` usa a base de fusos do sistema operacional, que o Windows não tem.

## Decisão

Horários são calculados com `ZoneInfo("America/Sao_Paulo")` (ou o fuso
configurado), sempre pela base IANA e **nunca** com deslocamento fixo em
relação ao UTC. O pacote `tzdata` é dependência **apenas no Windows**
(`tzdata; sys_platform == "win32"`); no Linux, a base do sistema é usada.

## Consequências

Mudanças futuras de horário de verão no Brasil são absorvidas pela atualização
da base IANA, sem mudança de código. Testes incluem uma data histórica com
horário de verão para comprovar que a base IANA é usada.
