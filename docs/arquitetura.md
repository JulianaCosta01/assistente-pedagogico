# Arquitetura técnica

**Situação:** aprovada (D-01 a D-24; D-14 pendente) · **Versão:** 1.0 · **Data:** 2026-12-11

Decisões individuais e seus trade-offs: [`decisoes/`](decisoes/).
Critérios formais de aceite da D-22: [`criterios-aceite-d22.md`](criterios-aceite-d22.md).

Legenda: **[H]** hipótese a confirmar com dados reais.

---

## 1. Visão geral

```
                         INTERNET
 ┌──────────────┐     ┌───────────────────────────────┐     ┌──────────────┐
 │  Professora  │────▶│  Meta (WhatsApp) / Telegram   │     │  Claude API  │
 │  (celular)   │◀────│                               │     └──────▲───────┘
 └──────────────┘     └───────┬──────────────▲────────┘            │ só dados
                              │ webhook      │ envio direto        │ permitidos
                      ┌───────▼────────┐     │                     │
                      │ RELAY (nuvem)  │     │                     │
                      │ valida, cifra, │     │                     │
                      │ guarda em fila │     │                     │
                      └───────▲────────┘     │                     │
         ─────────────────────┼──────────────┼─────────────────────┼──────────
                              │ busca (pull) │                     │
 NOTEBOOK                     │              │                     │
 ┌────────────────────────────┴──────────────┴─────────────────────┴───────┐
 │               APLICAÇÃO PYTHON (monólito modular, serviço do SO)        │
 │  mensageria · interpretacao · planejamento · ia · privacidade           │
 │  tarefas · curriculo · calendario · memoria · biblioteca · documentos   │
 │  instituicoes · operacao                                                │
 └───────┬─────────────────────────────┬───────────────────────────────────┘
   ┌─────▼──────┐               ┌──────▼─────────────────────┐
   │ PostgreSQL │               │ Arquivos: acervo, derivados│
   │ fonte única│               │ e saídas                   │
   └─────┬──────┘               └──────┬─────────────────────┘
         └──────────────┬──────────────┘
                 ┌──────▼───────────────┐
                 │ Backup cifrado local │──▶ armazenamento externo
                 └──────────────────────┘
```

O notebook **nunca recebe conexões da internet**: só faz requisições de saída
(busca mensagens no relay e chama as APIs).

## 2. Decisões de base

| # | Decisão | Motivo | Trade-off |
|---|---|---|---|
| B1 | Monólito modular em Python | Uma usuária, uma máquina; microserviços só acrescentariam falhas parciais | Escala independente por módulo, que não é necessária |
| B2 | PostgreSQL como fonte única, incluindo fila de tarefas e outbox | Estado de negócio e de execução na mesma transação | Menos vazão que Redis, irrelevante neste volume |
| B3 | Sem n8n | Menos peças; lógica num lugar só | Sem tela visual de fluxos |
| B4 | Relay com pull | Funciona com notebook desligado; nada exposto | Um componente pequeno na nuvem |
| B5 | Busca textual do Postgres (`portuguese`) | Sem infraestrutura extra | Fraca em sinônimos; mede-se antes de mudar |
| B6 | IA sem poder de ação: só devolve JSON validado | Neutraliza prompt injection vinda de materiais e mensagens | Menos autonomia, intencionalmente |
| B7 | Identificadores em português sem acento | Acentos quebram ferramentas e codificações | Leitura um pouco pior |

**Stack:** Python 3.12, `uv`, SQLAlchemy 2 + Alembic, Pydantic v2, psycopg 3,
SDK oficial da Anthropic, httpx, structlog, pytest com Postgres real em
container, LibreOffice headless para PDF. A biblioteca de preenchimento
depende do formato dos modelos (seção 10).

## 3. Módulos e responsabilidades

| Módulo | Responsabilidade | Não faz |
|---|---|---|
| `instituicoes` | Instituições, atribuições, turmas, disciplinas, grade | Planejamento |
| `curriculo` | BNCC, sequências, progressão | Decidir o conteúdo da semana |
| `calendario` | Eventos escolares, datas pedagógicas, recorrências, dias letivos | Avaliar pertinência pedagógica |
| `biblioteca` | Ingestão, deduplicação, extração, catálogo, busca, classificação | Chamar a IA |
| `memoria` | Preferências, instruções pontuais, decisões | Interpretar mensagens |
| `planejamento` | Pipeline, versões, estados, aprovações | Falar com o canal |
| `ia` | Cliente da Claude API, prompts e schemas versionados | Gravar estado de negócio |
| `privacidade` | Anonimização, porteiro de saída, registro do que saiu | |
| `documentos` | `PreenchedorDocumento`, PDF, verificação documental | Escolher conteúdo |
| `mensageria` | `CanalMensageria`, adaptadores, outbox, eventos do canal | Interpretar intenção |
| `interpretacao` | Intenção estruturada, referências, perguntas pendentes | Executar a ação |
| `tarefas` | Agendador, workers, validade, recuperação | |
| `operacao` | Inicialização, vigia, saúde, backup, restauração, alertas | |

Módulos de domínio não importam adaptadores concretos (WhatsApp, Telegram,
Claude).

**Componentes externos:** relay (valida assinatura, cifra com a chave pública
do notebook, guarda em fila com retenção, entrega mediante token; [H]
Cloudflare Worker); canal (Meta Cloud API ou Telegram Bot API); Claude API;
destino de backup (recebe só conteúdo cifrado); SMTP só para alertas. Com
Telegram o relay é dispensável: o Telegram guarda atualizações pendentes por
até 24 h.

## 4. Modelo de dados

### 4.1 Isolamento com escopo geral

| Classe | Regra | Exemplos |
|---|---|---|
| Institucional estrita | `instituicao_id NOT NULL` | turma, atendimento, evento_escolar, sequência, progressão, planejamento, modelo_documento, instrucao_pontual |
| Escopável | `escopo` explícito + chaves anuláveis + `CHECK` | preferencia, data_pedagogica, documento |
| Referência pública | Sem instituição, só leitura | bncc_habilidade |

```
escopo = 'geral'        → instituicao_id IS NULL     e turma_id IS NULL
escopo = 'instituicao'  → instituicao_id NOT NULL    e turma_id IS NULL
escopo = 'turma'        → instituicao_id NOT NULL    e turma_id NOT NULL
```

Proteções: (1) **chaves estrangeiras compostas** `(pai_id, instituicao_id)`,
que fazem o banco recusar referências entre escolas; (2) uma única função
`escopos_aplicaveis(instituicao, turma)` para ler escopáveis; (3) testes de
isolamento com dados fictícios das duas escolas. Itens de escopo geral têm o
texto final mostrado antes da confirmação.

### 4.2 Entidades

**Núcleo institucional:** `instituicao`, `periodo_letivo`, `atribuicao`
(função `regente`, `planejamento`, extensível), `turma`, `disciplina`,
`atendimento` (provisório, ver 4.4).

**Currículo:** `bncc_habilidade`, `sequencia_curricular`, `item_sequencia`,
`item_sequencia_habilidade`, `registro_progressao` (eventos imutáveis),
`estado_progressao` (projeção versionada). Ver 4.6.

**Calendário:** `evento_escolar` (altera a grade), `data_pedagogica` (sugere
tema), `excecao_data_pedagogica`.

**Biblioteca:** `arquivo` (endereçado por sha256), `documento`, `trecho`
(com `tsvector`), `documento_relacao`. Classificação na seção 9.

**Modelos e planejamento:** `modelo_documento` (formato, unidade documental,
`mapa_campos` validado, regiões fixas, âncoras), `planejamento` (único por
`instituicao_id, chave_unidade, semana_inicio`), `planejamento_turma`,
`versao_planejamento` (imutável), `atividade_planejada`,
`historico_estado_planejamento`.

Estados do planejamento: `gerando`, `aguardando_revisao`, `recebido`,
`revisar_depois`, `alteracao_solicitada`, `aprovado`, `substituido`, `cancelado`.

**Memória:** `instrucao_pontual`, `preferencia` (ver 4.5).

**Mensageria e tarefas:** `contato_autorizado`, `mensagem` (id externo
único), `pergunta_pendente`, `entrega`, `envio`, `envio_evento`,
`evento_canal`, `tarefa`, `agendamento_recorrente`, `chamada_ia`,
`execucao_pipeline`, `etapa_execucao`, `heartbeat_componente`,
`controle_instancia`.

**Auditoria:** `registro_saida_dados`, `auditoria`.

### 4.3 Datas pedagógicas pontuais e recorrentes

| `tipo_recorrencia` | Campos | Exemplo |
|---|---|---|
| `pontual` | data_inicio, data_fim | Evento único de uma escola |
| `anual_fixa` | mes, dia, duracao_dias, ano_inicio, ano_fim | Data fixa todo ano |
| `anual_por_regra` | mes, dia_semana, ordinal, duracao_dias, ano_inicio | "2º domingo de maio" |

Ocorrências são calculadas por período; `excecao_data_pedagogica` suprime ou
move a ocorrência de um ano. 29 de fevereiro em ano não bissexto: pergunta ou
pula, sem inventar data. Datas ligadas à Páscoa são cadastradas como
`pontual` a cada ano. Na conversa, o sistema pergunta se a data é só deste ano
ou de todo ano.

### 4.4 Estruturas provisórias da Escola B

`atendimento` (cardinalidade com turmas), `planejamento_turma`,
`chave_unidade`, `modelo_documento.unidade_documental` e `mapa_campos` ficam
**provisórios** até a análise da grade e do modelo reais da Escola B. Contêm
só os campos comprovadamente usados pela Escola A, mais relações N:N que não
fecham possibilidades. Sem `jsonb` genérico. Mudanças entram por migrações
versionadas.

### 4.5 Instrução pontual e preferência permanente

Tabelas **separadas**: o pipeline nunca lê instruções pontuais de outros
planejamentos, porque essa consulta não existe.

| | `instrucao_pontual` | `preferencia` |
|---|---|---|
| Vínculo | `planejamento_id NOT NULL` | Escopo + disciplina opcional |
| Estados | `pendente`, `aplicada`, `descartada` | `proposta`, `confirmada`, `revogada`, `substituida`, `expirada` |
| Quem lê | Só a geração daquele planejamento | Toda geração no escopo |

Fluxo: **[Só desta vez]** cria instrução pontual e nova versão.
**[Sempre]** cria preferência `proposta`, pergunta o escopo, mostra o texto
final e só então confirma; também cria instrução pontual para aplicar já.
Preferência `proposta` nunca entra na geração e expira em 7 dias. Conflito
com preferência ativa: o sistema mostra a existente e pergunta qual vale.

### 4.6 Progressão curricular sem regressão

| De → Para | Quem pode |
|---|---|
| `pendente` → `planejado` | Geração |
| `planejado` → `ministrado` / `parcial` / `nao_realizado` / `adaptado` | Só a professora |
| `parcial` ou `nao_realizado` → `planejado` | Geração (retomada natural) |
| `ministrado` → outro estado | Só a professora, confirmado, registrado como `correcao` |
| `ministrado` → `planejado` pela geração | **Proibido** |

Retomada de conteúdo já dado é atividade do tipo `retomada` e evento
`retomado`, sem alterar o estado principal.

`registro_progressao` guarda estado anterior e novo, tipo (`transicao`,
`retomada`, `correcao`), origem, evidência, `corrige_registro_id` e motivo.
É só acréscimo (trigger contra `UPDATE`/`DELETE`).

**Concorrência:** `estado_progressao` (estado + `versao`) só muda pela função
`registrar_progressao`, na mesma transação do evento. A geração guarda as
versões na seleção; na persistência faz `SELECT … FOR UPDATE` em ordem de
`item_id` e compara. Versão alterada: nada é gravado, a execução vira
`conflito_progressao` e recomeça da seleção (um conflito repetido para e
avisa). A confirmação da professora usa o mesmo lock e sempre prevalece. Um
trigger de última barreira recusa evento de origem `geracao` sobre item
`ministrado`. Um teste reconstrói a projeção a partir dos eventos.

## 5. Pipeline de geração

| # | Etapa | Tipo |
|---|---|---|
| 1 | Semana, instituição e unidades documentais | Determinística |
| 2 | Dias letivos: grade menos eventos que afetam aulas | Determinística |
| 3 | Atendimentos da semana | Determinística |
| 4 | Seleção de conteúdo (retomadas primeiro), guardando versões da progressão | Determinística |
| 5 | Trechos relevantes da biblioteca | Busca textual |
| 6 | Datas pedagógicas, preferências confirmadas, instruções pontuais | Determinística |
| 7 | Porteiro de saída: política efetiva, anonimização, registro | Determinística |
| 8 | Geração em JSON pelo schema | IA |
| 9 | Validação | Determinística |
| 10 | Persistência com controle de concorrência | Transação |
| 11 | Preenchimento, PDF, verificação documental | Documental |
| 12 | Envio no outbox, na mesma transação da mudança de estado | Transação |

Validações da etapa 9: schema; código BNCC existente; fontes citadas entre os
trechos fornecidos; dias letivos e atendimentos existentes; nenhum item da
sequência pulado; atividade sobre item `ministrado` só como `retomada`
pedida; data pedagógica como complemento justificado; nada de outra
instituição. Falha: uma nova tentativa com os erros; persistindo, lacuna
sinalizada. Lacuna crítica bloqueia só a disciplina afetada.

Cada etapa grava o resultado em `etapa_execucao`; a retomada parte da última
etapa concluída. Alterar um planejamento aprovado pede confirmação e gera nova
versão.

## 6. Chamadas à IA

`chamada_ia` (schema `ia_bruto`): execução, etapa, finalidade, modelo, versão
de prompt e schema, payload, `request_id`, estado, resposta bruta, tokens,
tentativa, chamada anterior.

```
preparada → enviada → resposta_gravada → processada
               │                │
               │                └→ invalida
               └→ incerta → repetida            (e erro_api)
```

- `enviada` é gravado antes da requisição HTTP.
- A resposta é gravada **imediatamente**, em transação curta própria, antes de
  qualquer validação.
- Recuperação: `preparada` repete; `resposta_gravada` reprocessa sem nova
  chamada; `enviada` sem resposta vira `incerta` e gera nova chamada ligada.
- No máximo 2 repetições por etapa e teto diário de tokens.
- O `request-id` devolvido em toda resposta da API é registrado (inclusive em
  erros). A documentação oficial não oferece chave de idempotência para a API
  de mensagens; o desenho não depende disso (verificar de novo no início da
  implementação).

**Proteção:** `payload` e `resposta_bruta` cifrados na aplicação (AES-GCM,
chave no cofre do SO), além da criptografia de disco. Papel do serviço com
`INSERT`/`SELECT`; a retenção, executada pelo serviço com época válida, só
pode atualizar essas duas colunas. O schema `ia_bruto` fica **fora do
backup**. Exclusão diária do conteúdo de chamadas em estado final após
`min(90 dias, prazo da política da instituição)`, que pode ser zero. Os
metadados permanecem.

## 7. Mensageria

```
CanalMensageria
  enviar_texto(destino, texto, botoes?)
  enviar_documento(destino, arquivo, legenda)
  enviar_modelo(destino, nome_modelo, parametros)
  janela_aberta(destino) -> bool
  normalizar_entrada(evento_bruto) -> MensagemRecebida
```

Adaptadores `CanalWhatsApp` e `CanalTelegram` (desenvolvimento e testes).

**Entrada:** buscar, decifrar, deduplicar, gravar, anonimizar, interpretar,
resolver referências, perguntar se ambíguo, executar ação, responder pelo
outbox. Botões não passam pela IA. Mensagens fora do escopo pedagógico
recebem redirecionamento curto. Remetentes fora da lista de permissão são
ignorados.

**Eventos do canal:** entrega "pelo menos uma vez"; `evento_canal` com
`chave_evento` única (`ON CONFLICT DO NOTHING`).

**Estado de entrega só avança:** `enviando (0) → aceito (1) → entregue (2) →
lido (3)`. `falhou` só vale antes de `entregue`. Empate pelo timestamp da
plataforma. Todo evento é guardado em `envio_evento`. Status desconhecido
fica como órfão.

**Entrega lógica:** `entrega` agrupa tentativas (`envio` com `tentativa` e
`envio_original_id`). `biz_opaque_callback_data` leva `entrega_id:tentativa`.
O estado da entrega é o melhor entre as tentativas; reenvio confirmado depois
do original vira `duplicata_confirmada`. Botões levam o id da versão, então
ações repetidas não têm efeito.

**Envio incerto:** mensagens críticas esperam reconciliação (~15 min no
WhatsApp); sem status, **um único** reenvio marcado ("Reenviando…, caso a
anterior não tenha chegado"). Normais e descartáveis são abandonadas.
`aceito` sem `entregue` não é reenviado; mensagens críticas geram aviso por
e-mail após 24 h. Erros com código seguem a política do código (template fora
da janela, espera em limite de taxa, alerta em erro permanente).

[H] WhatsApp: máximo de 3 botões de resposta; entrega usa `[Aprovar] [Pedir
alteração] [Mais opções]` ou lista. Fora da janela de 24 h, template utility.

## 8. Execução local

**Sem FastAPI na V1:** nada chega ao notebook por HTTP; saúde exposta por
heartbeats no banco e mensagem semanal.

```
serviço "assistente" (SO; reinicia em falha)
└── processo principal
    ├── trava de instância (advisory lock, conexão dedicada)
    ├── fencing por época (controle_instancia)
    ├── agendador · consumidor de entrada · vigia · verificador da trava
    └── filas (concorrência 1 cada):
        interativa · geracao · envio · pesada(→ subprocesso) · manutencao
```

Threads com código síncrono; trabalho pesado (extração, LibreOffice,
verificação visual, restic) em subprocesso com timeout. Mensagens processadas
em ordem.

**Inicialização automática:** systemd, launchd ou serviço do Windows
(WinSW/NSSM), sem depender de login. Docker Compose com
`restart: unless-stopped` é alternativa (seção 13).

**Rotina de inicialização:** (1) esperar o Postgres com novas tentativas;
(2) obter o advisory lock, senão encerrar; (3) **incrementar a época e obter
o fencing token, antes de qualquer recuperação**; (4) conferir a versão do
schema (migrações só pelo procedimento de atualização); (5)
conferir pastas e disco; (6) recuperação: tarefas de época anterior são
retomadas na hora, leases vencidos, tarefas fora da validade, chamadas
incertas, envios incertos; (7) iniciar componentes.

### 8.1 Exclusão mútua com fencing

`controle_instancia` tem uma linha com `epoca` monotônica. Na subida:
`UPDATE controle_instancia SET epoca = epoca + 1 … RETURNING epoca`.

Toda transação de escrita executa `SET LOCAL app.epoca = <token>`. Um trigger
`verificar_epoca()` em **todas as tabelas de estado** lê a linha com
`FOR SHARE` e recusa a escrita (`EPOCA_VENCIDA`) se a época não estiver
declarada (falha fechada) ou for diferente da atual. Ao receber o erro, a
instância encerra.

O `UPDATE` da nova época precisa de lock exclusivo na mesma linha lida com
`FOR SHARE`: transações antigas em andamento terminam antes da troca (e a
nova instância as enxerga na recuperação); transações antigas posteriores são
recusadas. Tarefas guardam `epoca_dono`.

Efeitos externos não são cercados pelo banco: no máximo uma operação em curso
escapa, tratada como envio incerto (seção 7) ou custo extra de IA (seção 6).

O advisory lock fica numa conexão dedicada, fora do pool, sem transação
aberta, com TCP keepalive e sem `idle_session_timeout`; verificada a cada
30 s. Perda da conexão: encerramento imediato.

Requisitos de implementação (papéis, exceções, cobertura de tabelas) e testes
T1 a T5: [`criterios-aceite-d22.md`](criterios-aceite-d22.md).

### 8.2 Vigia

| Componente | Heartbeat | Operação mais longa | Limite |
|---|---|---|---|
| agendador | 30 s | — | 3 min |
| consumidor de entrada | 15 s | HTTP 60 s | 3 min |
| interativa | 5 s e entre passos | IA 90 s | 5 min |
| geracao | entre etapas | IA 10 min | 15 min |
| envio | 5 s | HTTP 30 s | 3 min |
| pesada | 5 s (sonda subprocesso) | LibreOffice 2 min; extração 15 min/doc | 2 min |
| manutencao | 5 s (sonda subprocesso) | restic 2 h | 2 min |
| verificador da trava | 30 s | — | 2 min |

Toda espera de rede tem timeout menor que o limite.

**Travamento:** flag `encerrando`; registro do incidente (timeout de 5 s);
morte do grupo de subprocessos; até 20 s para threads saudáveis liberarem
leases; `os._exit`. O SO reinicia. Tarefa que derruba o processo duas vezes
vai para quarentena. Limite de reinícios com espera crescente no SO. O vigia
grava heartbeat em arquivo, supervisionado pelo SO (watchdog do systemd; [H]
tarefa agendada no Windows).

**Monitoramento:** backlog por fila, idade da tarefa mais antiga, atraso do
relay, última geração, último backup, último teste de restauração, erros em
24 h, tokens no mês. Alertas críticos imediatos e deduplicados; o resto na
mensagem semanal. Logs JSON locais com rotação, sem conteúdo.

**Validade das tarefas:** geração válida até domingo 18 h antes da semana
(depois, pergunta à professora); entrega até o início da semana; lembretes
algumas horas; ingestão e backup sem prazo. Salto de relógio dispara a
recuperação. Sem internet, filas de rede pausam. Desligamento: para de pegar
tarefas, espera ~30 s, libera leases.

**Atualização:** pull de tag aprovada → backup → migrações → reinício →
verificação de saúde. Nunca automática.

## 9. Política de dados

### 9.1 Classificação de documentos

| Campo | Valores |
|---|---|
| `status_classificacao` | `pendente`, `classificado`, `reclassificacao_pendente` |
| `permissao_ia` | `permitido`, `somente_trechos`, `proibido` (nulo se pendente) |
| `custodia` | `livre`, `backup_externo_cifrado`, `somente_local` (nulo se pendente) |

`CHECK`: classificado exige os dois campos; `somente_local` exige `proibido`.
`politica_efetiva(documento)` devolve `proibido` + `somente_local` enquanto
não classificado, e é a única forma de consulta usada pelo porteiro e pelo
backup. Classificação por regras de instituição e categoria definidas no
onboarding; documento pendente fica em `acervo/somente_local/`.

| | `permitido` | `somente_trechos` |
|---|---|---|
| Recuperação | Seções inteiras no orçamento de contexto | *k* trechos mais relevantes |
| Por trecho | Sem limite próprio | ≤ 1.500 caracteres |
| Por documento e chamada | Orçamento geral | ≤ 6.000 caracteres |
| Trechos contíguos | Permitidos | No máximo 2 seguidos |
| Catalogação por IA | Permitida | Proibida (feita localmente) |

Limites configuráveis por instituição.

**Separação física:** `acervo/compartilhavel/` + schema `principal` entram no
backup externo; `acervo/somente_local/` + schema `restrito` nunca entram
(`pg_dump --exclude-schema=restrito`). Reclassificar move arquivo e trechos,
com auditoria.

### 9.2 O que sai do notebook

| Dado | Claude API | Canal | Relay | Backup externo |
|---|---|---|---|---|
| Mensagens da professora | anonimizadas | inevitável | cifradas | cifradas |
| Documento `permitido` | trechos relevantes | não | não | conforme custódia |
| Documento `somente_trechos` | trechos com limite | não | não | conforme custódia |
| Documento `proibido` | **não** | não | não | conforme custódia |
| Documento `somente_local` | **não** | não | não | **não** |
| Modelos das escolas | só schema de campos | não | não | conforme custódia (D-14) |
| Planejamento gerado | não | entrega | não | cifrado |
| Respostas brutas da IA | — | não | não | **não** |
| Dados de estudantes | não | — | — | não |

Criptografia não autoriza, por si só, o envio de documentos restritos ao
backup externo (D-14, pendente). A anonimização é heurística e imperfeita; a
proteção principal é orientar a professora a não usar nomes de alunos.
`registro_saida_dados` registra os ids exatos do que saiu.

### 9.3 Teste de vazamento no backup

Fixtures fictícias `somente_local` e `pendente` com marcador único. Verifica:
(1) marcador e sha256 ausentes nos arquivos do snapshot; (2) marcador ausente
no dump e schema `restrito` ausente; (3) após restauração temporária,
marcador ausente em tabelas e arquivos, e dados compartilháveis íntegros
(contagens e checksums). Roda na suíte e no teste mensal de produção.

## 10. Documentos

```
PreenchedorDocumento
  preencher(modelo, conteudo_validado) -> ArquivoEditavel
  para_pdf(arquivo_editavel) -> ArquivoPdf
  verificar(modelo, pdf) -> RelatorioVerificacao
```

| Formato [H] | Estratégia candidata | Risco |
|---|---|---|
| `.docx` | Marcadores → preencher → LibreOffice | Diferenças de fonte e layout |
| Google Docs | Copiar → substituir → exportar | Dependência do Google |
| PDF com campos | Preencher campos | Campos pequenos |
| PDF sem campos | Sobreposição por coordenadas | Frágil; último recurso |

A estratégia é fechada só após analisar os modelos das duas escolas.

### 10.1 Verificação documental

Renderização de referência aprovada por uma pessoa no onboarding de cada
modelo. Técnicas combinadas: extração textual com coordenadas, geometria
(caixas, linhas vetoriais, regiões) e renderização. Similaridade visual só em
regiões fixas.

**A. Estrutura fixa:** A1 âncoras na posição ±3 pt; A2 regiões fixas com
similaridade estrutural ≥ 0,98; A3 grade das tabelas (colunas e divisórias
±2 pt); A4 tamanho e orientação da página.

**B. Conteúdo variável:** B1 campos obrigatórios e sem marcadores; B2 texto
completo e em ordem (correspondência ≥ 0,99); B3 glifos dentro da região ou
célula; B4 sem tinta na borda da célula; B5 sem sobreposição entre campos ou
com âncoras; B6 corpo ≥ 8 pt; B7 linhas de tabela coerentes (cabeçalho
repetido: aviso).

**C. Integridade:** C1 PDF válido; C2 páginas no intervalo; C3 sem página em
branco não prevista; C4 fontes embutidas sem substituição (aviso, salvo se
causar falha em B3, B4 ou A1); C5 imagens fixas presentes; C6 tamanho dentro
do limite do canal.

Resultado: aprovado; aprovado com avisos; reprovado (não envia; uma tentativa
de condensação se a causa for excesso de texto; persistindo, aviso de atraso
e relatório técnico). Relatório gravado com a versão. Teste de regressão
visual com fixtures. [H] Limites calibrados com os modelos reais.

## 11. Segurança

| Ameaça | Controle |
|---|---|
| Roubo ou perda do notebook | Criptografia de disco obrigatória + backup externo |
| Exposição de serviços | Nenhuma porta aberta; Postgres só em `localhost` |
| Webhook falso | Validação de assinatura (`X-Hub-Signature-256`) ou token do Telegram |
| Relay comprometido | Conteúdo cifrado com a chave pública do notebook (sealed box) |
| Mensagem de terceiro | Lista de permissão de contatos |
| Credenciais | Fora do repositório, no cofre do SO, acesso mínimo |
| Prompt injection | IA sem ferramentas com efeito + schema + fontes restritas aos trechos fornecidos |
| Logs | Só ids e metadados |
| Banco | Papéis separados; serviço sem permissão de alterar estrutura (D-22) |

## 12. Backups

restic (cifra local, deduplica, incremental). Diário, e na volta do notebook
se o último tiver mais de 24 h. Retenção 7 diários, 4 semanais, 12 mensais.
Inclui dump do schema `principal`, `acervo/compartilhavel/`, saídas e
configuração sem segredos. Exclui `restrito`, `ia_bruto` e
`acervo/somente_local/`. Teste mensal automático de restauração. Perda máxima
aceitável: 24 h. A chave do backup fica guardada fora do notebook.

## 13. Infraestrutura de execução (aberta)

| | Docker Compose | Serviços nativos |
|---|---|---|
| Vantagem | Ambiente idêntico; dependências isoladas | Leve; sobe sem login |
| Desvantagem | No Windows, pesado e só após login | Instalação por SO |

Escolha após conhecer o notebook. O código é o mesmo.

## 14. Trade-offs principais

| Escolha | Ganho | Custo |
|---|---|---|
| Monólito modular | Simplicidade, transação única | Isolamento de falhas entre módulos |
| Postgres como fila | Atomicidade | Vazão desnecessária |
| Sem n8n | Menos peças | Sem tela de fluxos |
| Relay com pull | Nada exposto; tolera desligamento | Componente na nuvem |
| Tabelas separadas pontual/permanente | Vazamento impossível por construção | Mais modelagem |
| FKs compostas | Isolamento garantido pelo banco | Chaves verbosas |
| Validação por código | Custo e latência menores | Não pega problemas pedagógicos sutis |
| Busca textual | Sem infra extra | Sem busca semântica |
| Controle otimista na progressão | Professora nunca bloqueada | Regeneração rara em conflito |
| Fencing no banco | Exclusão mútua garantida pelo Postgres | Trigger em todas as tabelas de estado |
| Estruturas da Escola B provisórias | Não fechar abstração errada | Migrações futuras |
