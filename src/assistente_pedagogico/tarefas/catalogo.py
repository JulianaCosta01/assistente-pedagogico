"""Catálogo de tipos de tarefa de produção (D-48).

Fixo no código: não existe carga de módulo por configuração. Cada etapa que
criar tipos de tarefa os registra aqui. Por enquanto, o catálogo é vazio.
"""

from assistente_pedagogico.tarefas.tipos import RegistroDeTipos


def registro_de_producao() -> RegistroDeTipos:
    return RegistroDeTipos()
