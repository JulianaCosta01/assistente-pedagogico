# D-29: Registro de tipos de tarefa no código

**Situação:** Aprovada · **Data:** 2026-12-11 · **Origem:** decisão E2-2 da etapa 2

## Contexto

Cada tipo de tarefa precisa de fila, validade, timeout, política de tentativas e ação ao vencer. Guardar essa política no banco permitiria alterá-la sem teste.

## Decisão

Os tipos são registrados no código: tipo → fila, timeout, máximo de execuções, esperas entre tentativas, validade padrão e ação ao vencer. Criar tarefa de tipo não registrado é recusado.

## Consequências

Política versionada e testada junto do código que a executa. Mudar uma política exige commit.
