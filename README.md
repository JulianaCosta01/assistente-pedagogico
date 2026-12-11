# Assistente Pedagógico

Assistente de planejamento semanal para uma professora que atua em duas
escolas. O sistema prepara planejamentos a partir do modelo oficial de cada
escola, da sequência curricular, do histórico do que foi ministrado, dos
materiais da professora e do calendário escolar. A IA sugere e organiza;
a professora decide.

> **Situação:** etapa 1 (fundação do banco). Ainda não há funcionalidade para a professora.

## Princípios

- Nada é inventado: conteúdos de livros, habilidades da BNCC, datas e
  eventos só aparecem quando vêm de uma fonte cadastrada.
- Os dados de cada escola ficam isolados.
- O sistema não é totalmente local: parte do conteúdo é enviada à Claude API,
  conforme uma política de dados explícita.
- Documentos aprovados nunca são alterados em silêncio.

## Documentação

A documentação técnica aprovada fica em [`docs/`](docs/). Para preparar o banco e rodar
os testes, veja [`docs/desenvolvimento-banco.md`](docs/desenvolvimento-banco.md).

## Estrutura

```
src/assistente_pedagogico/   código da aplicação
tests/                       testes automatizados
docs/                        requisitos, arquitetura e decisões
```
