# Unico script PowerShell do setup: garante winget + mise + Python e entrega para o setup.py.
#
# Funciona de dois jeitos (sempre em PowerShell como Administrador):
#   irm https://raw.githubusercontent.com/lfaoliveira/FERRAMETAS/main/init.ps1 | iex
#   powershell -ExecutionPolicy Bypass -File .\init.ps1 -Perfil work   # com o repo ja baixado
#
# Cuidados para rodar via iex:
#   - sem `exit`: fecharia o PowerShell do usuario;
#   - sem ValidateSet no param: via iex o $Perfil nasce vazio e o ValidateSet rejeita.
#     Quem valida o perfil e o setup.py.
param([string]$Perfil)

$Repo = 'lfaoliveira/FERRAMETAS'
$Destino = Join-Path $HOME 'app-life-saver'

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).
IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { throw 'Abra o PowerShell como Administrador e rode de novo.' }

function Sync-Path {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
    [Environment]::GetEnvironmentVariable('Path', 'User')
}

function Install-UniGetUI {
    winget install --id Devolutions.UniGetUI --exact --source winget --silent `
        --accept-package-agreements --accept-source-agreements --disable-interactivity
    Sync-Path
}

# Login do GitHub pela CLI do UniGetUI (device flow). O flow precisa de uma sessao do app:
# usa a aberta ou sobe uma --headless e encerra no fim.
function Connect-UniGetUI {
    $uniget = (Get-Command uniget -ErrorAction SilentlyContinue).Source
    if (-not $uniget) { Write-Warning 'uniget nao encontrado no PATH.'; return }

    $app = Join-Path (Split-Path $uniget) 'UniGetUI.exe'
    $sessao = $null
    & $uniget app status *> $null
    if ($LASTEXITCODE -ne 0) {
        $sessao = Start-Process $app '--headless' -PassThru -WindowStyle Hidden
        for ($i = 0; $i -lt 24; $i++) {
            Start-Sleep 5
            & $uniget app status *> $null
            if ($LASTEXITCODE -eq 0) { break }
        }
    }

    & $uniget backup github login start --launch-browser
    if ($LASTEXITCODE -eq 0) {
        for ($i = 1; $i -le 3; $i++) {
            Read-Host '  autorize o codigo no navegador e pressione Enter' | Out-Null
            & $uniget backup github login complete
            if ($LASTEXITCODE -eq 0) { break }
            Write-Host '  ainda nao autorizado; tente de novo.'
        }
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Warning 'Login do GitHub falhou; rode: uniget backup github login start --launch-browser'
    }

    if ($sessao) {
        & $uniget app quit *> $null
        $sessao | Wait-Process -Timeout 10 -ErrorAction SilentlyContinue
    }
}

# 1. Repo: usa a pasta do script; via irm (sem arquivo local) baixa o zip - nao precisa de git
if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot 'setup.py'))) {
    $Raiz = $PSScriptRoot
}
else {
    $Raiz = $Destino
    if (-not (Test-Path (Join-Path $Raiz 'setup.py'))) {
        Write-Host "Baixando $Repo para $Raiz ..." -ForegroundColor Cyan
        $zip = Join-Path $env:TEMP 'app-life-saver.zip'
        $tmp = Join-Path $env:TEMP 'app-life-saver-src'
        $ProgressPreference = 'SilentlyContinue'   # deixa o download ~10x mais rapido no PS 5.1
        Invoke-WebRequest "https://github.com/$Repo/archive/refs/heads/main.zip" -OutFile $zip -UseBasicParsing
        Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
        Expand-Archive $zip $tmp -Force
        Move-Item (Get-ChildItem $tmp -Directory | Select-Object -First 1).FullName $Raiz
        Remove-Item $zip, $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
}
Set-Location $Raiz

# 2. winget
if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    Add-AppxPackage -RegisterByFamilyName -MainPackage Microsoft.DesktopAppInstaller_8wekyb3d8bbwe
    Sync-Path
}

# 3. mise
if (-not (Get-Command mise -ErrorAction SilentlyContinue)) {
    winget install --id jdx.mise --exact --source winget --silent `
        --accept-package-agreements --accept-source-agreements --disable-interactivity
    Sync-Path
}

# 4. Runtimes do mise.toml (python, node, java, go, chezmoi...)
mise trust
mise install
$python = mise which python
if (-not $python) { throw 'mise nao conseguiu instalar o Python.' }

# 5. UniGetUI antes do resto, para gerenciar as instalacoes por ele. O mise pergunta
#    (task com `confirm`); recusar ou falhar nao interrompe o setup.
Write-Host "`n== UniGetUI" -ForegroundColor Cyan
if ((mise run uniget) -match 'CONFIRMADO') {
    Install-UniGetUI
    Connect-UniGetUI
}
else { Write-Host '  pulado.' }

# 6. Daqui pra frente e tudo Python (sem perfil, ele pergunta)
if ($Perfil) { & $python setup.py $Perfil } else { & $python setup.py }
