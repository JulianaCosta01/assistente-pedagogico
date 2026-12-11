# Execução local e operação do serviço

Este guia cobre como rodar o serviço na máquina da professora, como
acompanhar se ele está saudável e o que fazer em cada tipo de parada. As
decisões que sustentam cada comportamento estão em [`decisoes/`](decisoes/)
(D-34 a D-53).

> **Situação (etapa 2B):** o serviço sobe, recupera tarefas, supervisiona os
> componentes e desliga com segurança. Ainda não existe nenhum tipo de tarefa
> de produção: o catálogo (`tarefas/catalogo.py`) está vazio e ganha tipos a
> partir das próximas etapas.

## 1. Antes de começar

1. Banco instalado e migrado, conforme
   [`desenvolvimento-banco.md`](desenvolvimento-banco.md) (seções 4 e 5). O
   serviço nunca aplica migrações: se a versão do banco não for a esperada, ele
   não inicia (código `12`).
2. Ambiente Python criado com `uv sync` na pasta do projeto.
3. Arquivo `.env` na pasta de trabalho, copiado de `.env.exemplo`, só com as
   variáveis `AP_BANCO_*` (papel `app_assistente`). A credencial de
   `app_migracao` não fica no `.env` do serviço (requisito RI-2). O `.env`
   nunca entra no Git.

## 2. Configuração

Tudo vem de variáveis de ambiente (ou do `.env`):

| Variável | Padrão | Para que serve |
|---|---|---|
| `AP_BANCO_HOST`, `AP_BANCO_PORTA`, `AP_BANCO_NOME` | `127.0.0.1`, `5432`, `assistente` | Onde está o banco |
| `AP_BANCO_USUARIO`, `AP_BANCO_SENHA` | `app_assistente`, sem padrão | Credencial do serviço |
| `AP_RUNTIME_PASTA_DADOS` | `dados` | Logs e arquivo do vigia |
| `AP_RUNTIME_ESPERA_BANCO_MAX_S` | `300` | Quanto esperar o banco na partida |
| `AP_RUNTIME_ESPACO_MINIMO_MB` | `500` | Abaixo disso, alerta crítico (o serviço segue) |
| `AP_RUNTIME_INTERVALO_VIGIA_S` | `5` | Intervalo do vigia |
| `AP_RUNTIME_ESPERA_DESLIGAMENTO_S` | `30` | Desligamento gracioso: espera pelos workers |
| `AP_RUNTIME_GRACA_ENCERRAMENTO_S` | `20` | Encerramento seguro: graça antes de sair |
| `AP_RUNTIME_LIMITE_SALTO_RELOGIO_S` | `120` | Salto de relógio que dispara a recuperação |
| `AP_RUNTIME_COMPONENTES` | tabela 8.2 | Intervalos e limites por componente (JSON) |

## 3. O comando `assistente`

```bash
uv run assistente executar    # roda o serviço em primeiro plano
uv run assistente status      # indicadores de saúde em JSON
uv run assistente verificar   # confere o ambiente sem alterar nada
```

`status` e `verificar` só leem e podem rodar com o serviço ligado.

- **status** mostra a época e a instância atuais, as tarefas abertas por tipo
  e por fila, a idade da tarefa pronta mais antiga, falhas e quarentena,
  incidentes das últimas 24 horas, heartbeats com a idade de cada um e os
  alertas ainda não entregues.
- **verificar** confere a configuração, a conexão com o banco, a versão do
  schema, se a trava de instância está detida, a pasta de dados (existe, aceita
  escrita, espaço livre) e a idade do arquivo do vigia. Sai com `0` se tudo
  estiver certo e `1` se não. Não cria pasta nem arquivo.

## 4. Partida

A ordem é fixa (arquitetura, seção 8):

1. espera o banco (até `ESPERA_BANCO_MAX_S`);
2. obtém a trava de instância e assume a época, antes de qualquer recuperação;
3. confere a versão do schema;
4. confere a pasta de dados e o espaço livre;
5. recuperação: tarefas abandonadas e validade (D-44);
6. só então os workers são criados (barreira, D-43), depois o agendador, o
   vigia e o tratamento de sinais;
7. `READY=1` ao systemd.

Se a recuperação falhar, nenhum worker existe e o processo sai com `13`.

## 5. Códigos de saída

| Código | Significado | Reinicia sozinho? |
|---|---|---|
| `0` | Desligamento normal | Não |
| `10` | Outra instância já está rodando | Não (systemd) |
| `11` | Banco indisponível depois da espera | Sim |
| `12` | Schema incompatível (faltou migrar) | Não (systemd) |
| `13` | Falha na recuperação | Sim |
| `14` | Ambiente local inválido (configuração ou pasta) | Não (systemd) |
| `20` | Componente travado | Sim |
| `21` | Perda da trava ou da época | Sim |

No Windows, o WinSW reinicia em qualquer falha; as esperas crescentes (10 s,
1 min, 5 min) limitam o efeito de `10`, `12` e `14` (D-53).

## 6. Desligamento e encerramento

- **Desligamento gracioso** (`SIGTERM` ou `SIGINT` no Linux; `Ctrl+C` ou
  `Ctrl+Break` no Windows): novas operações param na hora, os workers têm até
  `ESPERA_DESLIGAMENTO_S` para terminar, subprocessos são encerrados e as
  tarefas em andamento voltam para `pronta` sem contar travamento nem consumir
  tentativa. Sai com `0`.
- **Encerramento seguro** (travamento, perda da trava ou da época): registra o
  incidente, encerra subprocessos, dá `GRACA_ENCERRAMENTO_S` aos workers,
  devolve a trava e sai com `20` ou `21`. Num travamento, só a tarefa do
  componente travado fica para contar travamento; as demais voltam para
  `pronta` (D-46).
- **Encerramento abrupto** (queda de energia, `kill -9`): a próxima partida
  encontra a tarefa em `executando`, conta um travamento e a devolve para a
  fila. Com dois travamentos, a tarefa vai para quarentena (`falhou`, erro
  `quarentena`) e espera revisão.

## 7. Supervisão

A cada ciclo, o vigia:

1. confere a trava e a época (a cada 30 s);
2. confere a idade do heartbeat de cada componente ativo;
3. grava todos os heartbeats em `principal.heartbeat_componente`;
4. grava o arquivo `dados/vigia.heartbeat`.

Só depois das quatro etapas ele envia `WATCHDOG=1` ao systemd (D-50). Depois
de qualquer falha, ou de um pedido de encerramento, o watchdog nunca mais é
alimentado. O envio ao systemd não bloqueia: se o socket não aceitar a
mensagem em 1 s, ela é descartada.

**Perda da trava.** Ao perceber que a conexão da trava caiu, o serviço para
novas operações imediatamente e sai com `21`. A proteção contra escritas da
instância antiga passa a valer quando a nova instância incrementa a época;
até lá, o banco ainda aceitaria uma escrita da antiga, por isso o serviço
para de operar assim que detecta a perda (D-47).

**Salto de relógio** (suspensão, ajuste de hora): o agendador detecta e
reexecuta os procedimentos de recuperação marcados para isso, com os workers
ativos (D-45). Falha comum gera alerta; época vencida encerra com `21`.

## 8. Linux com systemd

Modelo em [`implantacao/systemd/assistente.service`](../implantacao/systemd/assistente.service).

```bash
sudo useradd --system --home /var/lib/assistente --shell /usr/sbin/nologin assistente
sudo install -d -o assistente -g assistente -m 700 /var/lib/assistente
sudo install -d -m 755 /etc/assistente
sudo install -m 600 /dev/null /etc/assistente/assistente.env   # preencher AP_BANCO_*
sudo cp implantacao/systemd/assistente.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now assistente
systemctl status assistente
```

Ajuste `ExecStart` para o caminho do ambiente criado com `uv sync`. A unidade
usa `Type=notify`, `WatchdogSec=60`, `Restart=on-failure` e
`RestartPreventExitStatus=10 12 14`.

## 9. Windows com WinSW

> **Não validado em Windows real.** O modelo e os scripts foram escritos e
> conferidos quanto à forma, mas a execução fica pendente.

Arquivos em [`implantacao/windows/`](../implantacao/windows/):

- `assistente.xml`: configuração do WinSW;
- `instalar.ps1`: protege o `.env`, instala o serviço e registra a tarefa
  agendada do vigia externo;
- `vigia-tarefa.ps1`: a cada minuto, reinicia o serviço se ele estiver rodando
  há mais que a carência (420 s) e o arquivo do vigia tiver mais que 120 s.

1. Baixe o WinSW do release oficial (`github.com/winsw/winsw/releases`) e
   confira o checksum publicado. O executável não entra no repositório.
2. Na pasta do projeto: `uv sync` e o `.env` preenchido.
3. Em um PowerShell como Administrador:

   ```powershell
   .\implantacao\windows\instalar.ps1 -Pasta C:\assistente -WinSW C:\Downloads\WinSW-x64.exe
   ```

## 10. Testes de operação

```bash
uv run pytest tests/test_processo.py   # processo real, cada cenário 5 vezes
```

Cobrem: `kill -9` durante a execução (um travamento e a tarefa conclui), dois
`kill -9` (quarentena), componente travado (`20`, só a tarefa travada
penalizada), queda da conexão da trava (`21`), segunda instância (`10`),
`SIGTERM` (`0`, sem travamento), falha forçada na recuperação (`13`, nada
reivindicado), banco sem migrações (`12`), banco fora do ar e religado durante
a espera, banco que não volta (`11`), heartbeats no banco e `assistente
status`. Usam sinais POSIX e `NOTIFY_SOCKET`; no Windows são pulados.

## 11. Pendências conhecidas

- Validar no Windows real: Job Objects (D-41), `tzdata`, cluster PostgreSQL de
  teste, hook do Gitleaks, sinais, WinSW e os scripts PowerShell.
- Nenhum tipo de tarefa de produção ainda (catálogo vazio).
