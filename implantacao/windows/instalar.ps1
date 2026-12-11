<#
.SYNOPSIS
  Instala o Assistente Pedagógico como serviço do Windows (WinSW) e registra a
  tarefa agendada que vigia o arquivo de heartbeat (D-53).

.DESCRIPTION
  Pré-requisitos (docs/operacao.md): projeto em -Pasta com o ambiente criado
  por "uv sync", arquivo .env preenchido nessa pasta e o executável do WinSW
  (release oficial, checksum conferido) informado em -WinSW.

  NÃO VALIDADO EM WINDOWS REAL: pendência registrada na etapa 2B.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)] [string] $Pasta,
    [Parameter(Mandatory = $true)] [string] $WinSW,
    [string] $Servico = 'assistente-pedagogico',
    [int] $LimiteHeartbeatS = 120
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Pasta = (Resolve-Path $Pasta).Path
$arquivoEnv = Join-Path $Pasta '.env'
if (-not (Test-Path $arquivoEnv)) {
    throw "Arquivo .env não encontrado em $Pasta. Crie-o antes de instalar."
}
if (-not (Test-Path (Join-Path $Pasta '.venv\Scripts\assistente.exe'))) {
    throw "Ambiente não encontrado. Rode 'uv sync' em $Pasta antes de instalar."
}

# .env: somente SYSTEM e Administradores leem.
icacls $arquivoEnv /inheritance:r /grant:r 'SYSTEM:(R)' 'Administrators:(F)' | Out-Null

# WinSW: o executável e o XML precisam ter o mesmo nome-base.
Copy-Item $WinSW (Join-Path $Pasta 'assistente.exe') -Force
Copy-Item (Join-Path $PSScriptRoot 'assistente.xml') (Join-Path $Pasta 'assistente.xml') -Force

& (Join-Path $Pasta 'assistente.exe') install
if ($LASTEXITCODE -ne 0) { throw "WinSW install falhou ($LASTEXITCODE)." }

# Tarefa agendada: a cada minuto, como SYSTEM, verifica o heartbeat.
$vigia = Join-Path $PSScriptRoot 'vigia-tarefa.ps1'
$acao = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument (
    "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$vigia`" " +
    "-Pasta `"$Pasta`" -Servico $Servico -LimiteS $LimiteHeartbeatS")
$gatilho = New-ScheduledTaskTrigger -Once -At (Get-Date) `
    -RepetitionInterval (New-TimeSpan -Minutes 1)
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$ajustes = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 2)
Register-ScheduledTask -TaskName "$Servico-vigia" -Action $acao -Trigger $gatilho `
    -Principal $principal -Settings $ajustes -Force | Out-Null

Start-Service $Servico
Write-Host "Serviço $Servico instalado e iniciado; tarefa $Servico-vigia registrada."
