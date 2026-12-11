# Requisitos consolidados

**Situação:** aprovado · **Versão:** 1.0 · **Data:** 2026-12-11

Legenda de origem: **[F]** fato definido pela responsável · **[H]** hipótese a
confirmar com dados reais · **[S]** proposta técnica aprovada.

---

## 1. Visão do produto

Assistente contínuo, usado por mensagens, que prepara o planejamento semanal
de uma professora que atua em duas escolas com realidades diferentes. Ele
combina o modelo oficial de cada escola, a sequência curricular, o que foi de
fato ministrado, os materiais da professora, o calendário e as preferências
que ela confirmou.

A IA propõe; a professora decide. O sistema lembra o que aconteceu, aprende
com correções confirmadas e nunca preenche lacunas com suposição.

O valor central é **manter a continuidade pedagógica sem que a professora
precise reconstruir o contexto toda semana**.

### Duas escolas, duas realidades [F]

| | Escola A | Escola B |
|---|---|---|
| Função | Professora regente | Professora de planejamento |
| Turmas | Uma turma específica | Várias turmas ao longo da semana |
| Documento | A confirmar com o modelo real | A confirmar com o modelo real; não presumir um único documento nem documentos separados |

Um único assistente atende às duas escolas. Os dados pedagógicos de cada
instituição ficam isolados. Preferências gerais podem ser compartilhadas
quando fizer sentido. A arquitetura deve aceitar novas escolas e atribuições
sem reformulação.

---

## 2. Requisitos funcionais

| ID | Grupo | Requisito |
|---|---|---|
| RF-01 | Geração | Gerar o planejamento semanal por escola, turma e disciplina, em horário configurável |
| RF-02 | Geração | Preencher uma cópia do modelo institucional e gerar o PDF |
| RF-03 | Geração | Avaliar a oferta de um formato editável |
| RF-04 | Geração | Identificar conteúdos para continuidade ou retomada a partir do histórico |
| RF-05 | Geração | Sinalizar lacunas de informação em vez de supor |
| RF-06 | Interação | Receber, aprovar, pedir alteração, revisar depois, marcar como recebido (estados distintos) |
| RF-07 | Interação | Entender linguagem natural e referências contextuais ("aquela atividade de quarta") |
| RF-08 | Interação | Identificar escola, turma e disciplina pelo contexto; perguntar quando houver ambiguidade |
| RF-09 | Interação | Receber texto e áudio (áudio fora da V1) |
| RF-10 | Interação | Registrar mudanças de calendário informadas pela professora |
| RF-11 | Interação | Consultar planejamentos e decisões anteriores |
| RF-12 | Biblioteca | Guardar originais, extrair texto, catalogar metadados, detectar duplicidade |
| RF-13 | Biblioteca | Recuperar só os trechos relevantes para cada planejamento |
| RF-14 | Biblioteca | Classificar cada documento quanto ao uso por IA e à custódia (saída do notebook) |
| RF-15 | Memória | Separar planejado, ministrado e não concluído ou adaptado |
| RF-16 | Memória | Registrar, confirmar, consultar e revogar preferências por conversa, com escopo |
| RF-17 | Memória | Versionar planejamentos e preservar versões aprovadas |
| RF-18 | Calendário | Separar eventos do calendário escolar (alteram a grade) de datas pedagógicas (sugerem tema) |
| RF-19 | Operação | Ao iniciar, reavaliar tarefas pendentes e consultar a professora sobre tarefas atrasadas |
| RF-20 | Operação | Backup cifrado fora do notebook, com teste periódico de restauração |
| RF-21 | Calendário | Cadastro manual de datas pedagógicas (pontuais e recorrentes anuais) por conversa e planilha |
| RF-22 | Documentos | Unidade documental configurável por modelo de instituição |
| RF-23 | Instituições | Grade de atendimentos genérica (instituição, atribuição, turma, disciplina, dia, horário) |
| RF-24 | Rastreabilidade | Registrar, em cada geração, as preferências, instruções e datas pedagógicas aplicadas |

## 3. Requisitos não funcionais

| ID | Categoria | Requisito |
|---|---|---|
| RNF-01 | Privacidade | Política explícita do que sai do notebook; nenhum dado identificável de estudante |
| RNF-02 | Isolamento | Nenhuma consulta cruza instituições, salvo dados de escopo geral |
| RNF-03 | Confiabilidade | Idempotência em geração e envio; nada duplicado após falha |
| RNF-04 | Recursos | Funcionar bem na máquina real da professora sem atrapalhar o uso diário |
| RNF-05 | Custo | Custo mensal previsível (Claude API, mensageria, backup) |
| RNF-06 | Manutenção | Poucos componentes; a professora nunca precisa abrir terminal |
| RNF-07 | Rastreabilidade | Cada etapa do pipeline registra entradas, fontes usadas e resultado |
| RNF-08 | Idioma | Código, banco e documentação em português; identificadores sem acento; nomes oficiais de bibliotecas e APIs preservados |
| RNF-09 | Qualidade | Código tipado, validado e com testes automatizados |
| RNF-10 | Segurança | Credenciais fora do código, acesso mínimo, segurança desde o início |
| RNF-11 | Comunicação | Mensagens curtas, cordiais, naturais, sem jargão técnico |

## 4. Regras de negócio invioláveis

| ID | Regra |
|---|---|
| RN-01 | O modelo original nunca é alterado; toda saída é uma cópia |
| RN-02 | Documento aprovado não muda em silêncio; alteração gera nova versão e preserva a anterior |
| RN-03 | Nada é marcado como ministrado sem confirmação explícita da professora |
| RN-04 | Nenhum código ou descrição da BNCC aparece sem existir na base oficial carregada |
| RN-05 | Nenhum conteúdo é atribuído a material que não foi recuperado naquela geração |
| RN-06 | Nenhuma data ou evento escolar aparece sem estar cadastrado |
| RN-07 | A sequência curricular não avança sobre conteúdo não concluído sem decisão da professora |
| RN-08 | Data comemorativa só entra como complemento, com justificativa de pertinência |
| RN-09 | Preferência só vira regra permanente depois de confirmada |
| RN-10 | Dados de uma escola nunca aparecem em planejamento de outra |
| RN-11 | Documento proibido para IA nunca é enviado à API externa, nem em trechos |
| RN-12 | Tarefa atrasada nunca é entregue como se estivesse no prazo |
| RN-13 | "Recebido" não equivale a "aprovado" |
| RN-14 | Nenhum nome ou dado identificável de estudante é armazenado |
| RN-15 | Atividade ligada a data pedagógica aparece identificada como complemento |
| RN-16 | Data pedagógica nunca empurra nem pula conteúdo da sequência sem decisão da professora |
| RN-17 | Escopo de data pedagógica ou preferência não informado é perguntado, nunca suposto |
| RN-18 | Preferência de escopo institucional nunca se aplica a outra instituição |
| RN-19 | No máximo uma pergunta de confirmação de preferência por mensagem, e só com intenção clara |
| RN-20 | A geração nunca regride um conteúdo confirmado como ministrado; retomada não é regressão |
| RN-21 | Instrução pontual ("só desta vez") vale apenas para o planejamento em que foi dada |

## 5. Escopo da V1

**Dentro**

- Modelo de dados para múltiplas instituições, atribuições, atendimentos e unidades documentais
- Testes de isolamento com dados fictícios das duas escolas
- Cadastro da Escola A via planilha de onboarding
- BNCC oficial em tabela
- Biblioteca mínima: extração, catálogo, classificação, busca textual
- Datas pedagógicas manuais (pontuais e recorrentes)
- Preferências: registro, confirmação, consulta, revogação e aplicação por escopo
- Geração semanal agendada, pipeline rastreável, saída validada por schema
- Preenchimento do modelo da Escola A, PDF e verificação documental
- Camada de mensageria independente do canal
- Estados de revisão e versionamento
- Registro do que foi ministrado, só por confirmação
- Tarefas com recuperação, relay quando necessário, backup cifrado e mensagem de saúde

**Fora**

- Implementação da Escola B (só análise do modelo e validação do modelo de dados)
- Automação do calendário comemorativo
- Aprendizagem automática de preferências recorrentes
- Áudio, Google Docs/Drive/Calendar, relatórios mensais, n8n
- Dashboard e aplicativo próprios, treinamento de modelo, múltiplos agentes,
  banco vetorial antes de demonstrar necessidade, rastreamento de estudantes

## 6. Pendências que dependem de informação externa

**Escolas**

1. Modelos de planejamento das escolas A e B, com exemplo preenchido
2. Grade real de atendimentos da Escola B
3. Calendários de 2027, sequência curricular e livros adotados
4. Política sobre IA e custódia de materiais (classificação, limites de trechos,
   prazo de retenção, decisão D-14)

**Notebook**

5. Sistema operacional, RAM e disco
6. Criptografia de disco ativa ou ativável

**Serviços externos**

7. Teste de viabilidade da conta WhatsApp Business
8. Destino e custo do backup e do relay
