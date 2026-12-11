# D-15: Backup com restic e teste mensal de restauração

**Situação:** Aprovada · **Data:** 2026-12-11

## Contexto

Backup que nunca foi restaurado não é backup confiável.

## Decisão

restic com criptografia local, deduplicação e retenção (7 diários, 4 semanais, 12 mensais). Teste mensal automático de restauração em ambiente temporário, com resultado na mensagem de saúde. A chave fica guardada fora do notebook.

## Consequências

Sem a chave, o backup é inútil; a custódia da chave é responsabilidade operacional.
