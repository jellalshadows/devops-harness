<#
.SYNOPSIS
  Auto-actualizacion del harness DevOps en Windows (gemelo de selfupdate.py).

.DESCRIPTION
  Detecta la ultima release en GitHub (jellalshadows/devops-harness),
  descarga harness-devops-windows-x64.zip y su .sha256, verifica el hash,
  copia de seguridad previa, prueba de humo y rollback si falla.
  Nunca en mitad de sesion: se niega si hay un proceso codex en marcha o
  un lock de sesion fresco. -Check solo avisa y es seguro en cualquier
  momento. Salto de version mayor: avisa y pide tu decision (-Yes la da).
  Tras actualizar la app, repasa los componentes con install.ps1
  respetando selection.json. Sin admin, sin PATH global, auth.json intacto.
  Compatible con Windows PowerShell 5.1 y PowerShell 7 (ASCII).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File actualizar.ps1 -Check
  powershell -ExecutionPolicy Bypass -File actualizar.ps1
#>
[CmdletBinding()]
param(
    [switch]$Check,
    [switch]$Yes
)
$ErrorActionPreference = 'Stop'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { }

$repo = 'jellalshadows/devops-harness'
if ($env:DEVOPS_HARNESS_REPO) { $repo = $env:DEVOPS_HARNESS_REPO }
$assetName = 'harness-devops-windows-x64.zip'
$harnessHome = Join-Path $env:USERPROFILE '.codex-harness'
if ($env:DEVOPS_HARNESS_HOME) { $harnessHome = $env:DEVOPS_HARNESS_HOME }
$currentPath = Join-Path $harnessHome 'app\current.json'
$installed = $null
if (Test-Path -LiteralPath $currentPath) {
    $installed = (Get-Content -LiteralPath $currentPath -Raw | ConvertFrom-Json).version
}

function Get-VersionParts([string]$v) {
    $clean = ($v -replace '^v', '') -split '-'
    $nums = @($clean[0] -split '\.' | ForEach-Object { [int]$_ })
    while ($nums.Count -lt 3) { $nums += 0 }
    return $nums
}
function Test-Newer([string]$new, [string]$old) {
    if (-not $old) { return $true }
    $a = Get-VersionParts $new; $b = Get-VersionParts $old
    for ($i = 0; $i -lt 3; $i++) {
        if ($a[$i] -gt $b[$i]) { return $true }
        if ($a[$i] -lt $b[$i]) { return $false }
    }
    return $false
}

$headers = @{ 'User-Agent' = 'devops-harness-selfupdate'; 'Accept' = 'application/vnd.github+json' }
$release = Invoke-RestMethod -Uri "https://api.github.com/repos/$repo/releases/latest" -Headers $headers
$latest = $release.tag_name
if (-not (Test-Newer $latest $installed)) {
    Write-Host "Ya estas en la ultima version: $installed"
    exit 0
}
$majorBump = $installed -and ((Get-VersionParts $latest)[0] -gt (Get-VersionParts $installed)[0])
Write-Host "Version nueva: $installed -> $latest$(if ($majorBump) { ' (salto mayor: puede romper)' })"
if ($Check) {
    Write-Host 'Solo aviso (-Check): actualiza entre sesiones con actualizar.ps1'
    exit 0
}
if (Get-Process -Name 'codex' -ErrorAction SilentlyContinue) {
    Write-Host 'Hay una sesion codex en marcha: no se actualiza en mitad de sesion.'
    exit 1
}
$lock = Join-Path $harnessHome 'session.lock'
if ((Test-Path -LiteralPath $lock) -and
    ((Get-Date) - (Get-Item -LiteralPath $lock).LastWriteTime).TotalHours -lt 12) {
    Write-Host "Lock de sesion fresco ($lock): no se actualiza en mitad de sesion."
    exit 1
}
if ($majorBump -and -not $Yes) {
    $answer = Read-Host 'Salto mayor: actualizar de todas formas? [s/N]'
    if ($answer -notmatch '^(s|si|y|yes)$') {
        Write-Host 'No actualizado (tu decision).'
        exit 0
    }
}
$asset = $release.assets | Where-Object { $_.name -eq $assetName } | Select-Object -First 1
$shaAsset = $release.assets | Where-Object { $_.name -eq "$assetName.sha256" } | Select-Object -First 1
if (-not $asset) {
    Write-Host "Error: la release $latest no trae $assetName"
    exit 1
}

$work = Join-Path ([IO.Path]::GetTempPath()) ("harness-update-" + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $work | Out-Null
try {
    $zipPath = Join-Path $work $assetName
    Invoke-WebRequest -Uri $asset.browser_download_url -Headers $headers -OutFile $zipPath
    if ($shaAsset) {
        $shaPath = Join-Path $work "$assetName.sha256"
        Invoke-WebRequest -Uri $shaAsset.browser_download_url -Headers $headers -OutFile $shaPath
        $expected = $null
        foreach ($line in (Get-Content -LiteralPath $shaPath)) {
            if ($line -match '([0-9a-fA-F]{64})' -and $line -like "*$assetName*") {
                $expected = $Matches[1].ToLowerInvariant(); break
            }
        }
        if (-not $expected) { throw 'no se pudo leer el sha256 publicado; no se actualiza' }
        $digest = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($digest -ne $expected) { throw 'hash del zip no cuadra con el .sha256 publicado' }
    } else {
        Write-Host 'Aviso: la release no publica .sha256; se instala sin verificar hash.'
    }
    $stage = Join-Path $work 'stage'
    Expand-Archive -LiteralPath $zipPath -DestinationPath $stage -Force
    # El instalador del propio zip hace backup, humo, rollback y componentes.
    $newInstaller = Join-Path $stage 'instalar.ps1'
    if (-not (Test-Path -LiteralPath $newInstaller)) {
        throw 'el zip no trae instalar.ps1 (release antigua): descarga e instala a mano una vez'
    }
    if ($Yes -or $majorBump) { & $newInstaller -Yes } else { & $newInstaller }
    exit $LASTEXITCODE
} catch {
    Write-Host "Error actualizando: $($_.Exception.Message)"
    Write-Host 'Tu version actual no se ha tocado (o quedo restaurada por rollback).'
    exit 1
} finally {
    if (Test-Path -LiteralPath $work) {
        Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
    }
}
