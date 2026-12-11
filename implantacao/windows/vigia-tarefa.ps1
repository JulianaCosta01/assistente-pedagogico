<#
.SYNOPSIS
  Vigia externo do serviço no Windows (D-53), rodado pela tarefa agendada.

.DESCRIPTION
  O vigia interno grava dados\vigia.heartbeat somente depois de verificar a
  trava, a época e os componentes e de gravar os heartbeats no PostgreSQL.
  Se o serviço está rodando há mais que a carência e o arquivo ficou mais
  velho que -LimiteS, o processo está travado: o serviço é reiniciado.

  A carência cobre a partida (espera pelo banco de até 300 s e recuperação),
  quando o arquivo ainda é o da execução anterior.

  NÃO VALIDADO EM WINDOWS REAL: pendência registrada na etapa 2B.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)] [string] $Pasta,
    [string] $Servico = 'assistente-pedagogico',
    [int] $LimiteS = 120,
    [int] $CarenciaS = 420,
    [string] $PastaDados = 'dados'
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$registro = Join-Path $Pasta 'vigia-tarefa.log'
function Registrar([string] $mensagem) {
    $linha = '{0:o} {1}' -f (Get-Date), $mensagem
    Add-Content -Path $registro -Value $linha
}

$svc = Get-CimInstance Win32_Service -Filter "Name='$Servico'"
if ($null -eq $svc -or $svc.State -ne 'Running' -or $svc.ProcessId -eq 0) {
    exit 0  # parado ou reiniciando: o WinSW cuida
}

$inicio = (Get-Process -Id $svc.ProcessId).StartTime
$rodandoHaS = ((Get-Date) - $inicio).TotalSeconds
if ($rodandoHaS -lt $CarenciaS) {
    exit 0
}

$arquivo = Join-Path (Join-Path $Pasta $PastaDados) 'vigia.heartbeat'
if (Test-Path $arquivo) {
    $idadeS = ((Get-Date) - (Get-Item $arquivo).LastWriteTime).TotalSeconds
} else {
    $idadeS = [double]::PositiveInfinity
}

if ($idadeS -gt $LimiteS) {
    Registrar ("heartbeat com {0:N0} s (limite {1} s): reiniciando {2}" -f $idadeS, $LimiteS, $Servico)
    Restart-Service -Name $Servico -Force
}
