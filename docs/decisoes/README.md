# Registros de decisão

Cada arquivo registra uma decisão aprovada da arquitetura. Uma decisão
aprovada não é editada para mudar de sentido: uma mudança gera um novo
registro que substitui o anterior.

| ID | Decisão | Situação |
|---|---|---|
| D-01 | [Monólito modular em Python, sem n8n](d-01-monolito-modular-sem-n8n.md) | Aprovada |
| D-02 | [PostgreSQL como fonte única](d-02-postgresql-fonte-unica.md) | Aprovada |
| D-03 | [Identificadores em português sem acento](d-03-identificadores-sem-acento.md) | Aprovada |
| D-04 | [Isolamento entre instituições com escopo explícito](d-04-isolamento-por-escopo.md) | Aprovada |
| D-05 | [Instrução pontual e preferência permanente em tabelas separadas](d-05-instrucao-pontual-e-preferencia.md) | Aprovada |
| D-06 | [Expiração de preferências não confirmadas](d-06-expiracao-de-preferencias.md) | Aprovada |
| D-07 | [Datas pedagógicas pontuais e recorrentes](d-07-recorrencia-de-datas-pedagogicas.md) | Aprovada |
| D-08 | [Estruturas da Escola B provisórias](d-08-escola-b-provisoria.md) | Aprovada |
| D-09 | [Validação por código na V1, sem IA revisora](d-09-validacao-por-codigo.md) | Aprovada |
| D-10 | [Lacuna crítica bloqueia só a disciplina afetada](d-10-politica-de-lacunas.md) | Aprovada |
| D-11 | [Reenviar sempre em caso de incerteza no envio](d-11-reenvio-em-incerteza.md) | Substituída pela D-24 |
| D-12 | [Janelas de validade das tarefas](d-12-validade-das-tarefas.md) | Aprovada |
| D-13 | [Criptografia de disco como pré-requisito](d-13-criptografia-de-disco.md) | Aprovada |
| D-14 | [Backup externo de documentos restritos](d-14-backup-de-documentos-restritos.md) | Pendente |
| D-15 | [Backup com restic e teste mensal de restauração](d-15-backup-restic.md) | Aprovada |
| D-16 | [Mensagem de saúde semanal](d-16-mensagem-de-saude.md) | Aprovada |
| D-17 | [Processo de versionamento](d-17-versionamento.md) | Aprovada |
| D-18 | [Branch por etapa; aprovação controla o merge](d-18-branch-por-etapa.md) | Aprovada |
| D-19 | [Recuperação, retenção e proteção das chamadas à IA](d-19-chamadas-a-ia.md) | Aprovada |
| D-20 | [Classificação de documentos e custódia](d-20-classificacao-de-documentos.md) | Aprovada |
| D-21 | [Progressão curricular sem regressão](d-21-progressao-sem-regressao.md) | Aprovada |
| D-22 | [Execução local, vigia e exclusão mútua com fencing](d-22-execucao-local-e-fencing.md) | Aprovada com requisitos de implementação |
| D-23 | [Verificação documental](d-23-verificacao-documental.md) | Aprovada |
| D-24 | [Envios incertos e eventos do canal](d-24-envios-e-eventos-do-canal.md) | Aprovada |
| D-25 | [Cluster PostgreSQL temporário para testes de integração](d-25-cluster-temporario-para-testes.md) | Aprovada |
| D-26 | [PostgreSQL 16](d-26-postgresql-16.md) | Aprovada |
| D-27 | [Validação da D-22 distribuída por etapa](d-27-validacao-da-d22-por-etapa.md) | Aprovada |
| D-28 | [Comando de linha `assistente`](d-28-comando-de-linha.md) | Aprovada |
| D-29 | [Registro de tipos de tarefa no código](d-29-registro-de-tipos-de-tarefa.md) | Aprovada |
| D-30 | [Política padrão de tentativas](d-30-politica-de-tentativas.md) | Aprovada |
| D-31 | [Tarefa vencida sem antecipar a mensageria](d-31-tarefa-vencida.md) | Aprovada |
| D-32 | [Registro de incidentes com alternativa local](d-32-registro-de-incidentes.md) | Aprovada |
| D-33 | [Alertas registrados e deduplicados, sem entrega](d-33-alertas-deduplicados.md) | Aprovada |
| D-34 | [Códigos de saída do serviço](d-34-codigos-de-saida.md) | Aprovada |
| D-35 | [Quarentena de tarefas que derrubam o processo](d-35-quarentena.md) | Aprovada |
| D-36 | [Verificação da versão do schema na inicialização](d-36-versao-do-schema.md) | Aprovada |
| D-37 | [Integração com systemd e serviço do Windows](d-37-integracao-com-o-sistema-operacional.md) | Aprovada |
| D-38 | [Limites e intervalos configuráveis](d-38-configuracao-do-runtime.md) | Aprovada |
| D-39 | [Fuso horário pela base IANA, com `tzdata` no Windows](d-39-fuso-horario-iana.md) | Aprovada |
| D-40 | [Barreira entre a recuperação e os workers](d-40-barreira-de-recuperacao.md) | Aprovada |
| D-41 | [Encerramento de descendentes no Windows com Job Objects](d-41-job-objects-no-windows.md) | Aprovada |
| D-42 | [Códigos de saída 13 e 14](d-42-codigos-de-saida-adicionais.md) | Aprovada |
| D-43 | [Barreira de recuperação por construção](d-43-barreira-por-construcao.md) | Aprovada |
| D-44 | [Procedimentos de recuperação extensíveis](d-44-procedimentos-de-recuperacao.md) | Aprovada |
| D-45 | [Salto de relógio reexecuta a recuperação](d-45-gancho-de-salto.md) | Aprovada |
| D-46 | [Encerramento por travamento penaliza só a tarefa travada](d-46-encerramento-por-travamento.md) | Aprovada |
| D-47 | [Perda da trava e troca de época](d-47-perda-da-trava-e-troca-de-epoca.md) | Aprovada |
| D-48 | [Catálogo de tipos de produção fixo no código](d-48-catalogo-de-tipos.md) | Aprovada |
| D-49 | [Comando `assistente` com argparse](d-49-cli-com-argparse.md) | Aprovada |
| D-50 | [Heartbeats persistidos e watchdog do sistema](d-50-heartbeats-e-watchdog.md) | Aprovada |
| D-51 | [Sinais de desligamento](d-51-sinais-de-desligamento.md) | Aprovada |
| D-52 | [Leitura da versão do schema pelo serviço](d-52-leitura-da-versao-do-schema.md) | Aprovada |
| D-53 | [Serviço no Windows com WinSW](d-53-servico-no-windows.md) | Aprovada |
