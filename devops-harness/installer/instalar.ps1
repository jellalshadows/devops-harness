<#
.SYNOPSIS
  Punto de entrada unico del zip Windows: instala todo el harness.

.DESCRIPTION
  Viene dentro del zip de release, junto a los binarios. Instala la app en
  %USERPROFILE%\.codex-harness\app\<version> (backup previo, prueba de humo,
  rollback si falla, nunca con una sesion codex en marcha), copia
  config.toml a %USERPROFILE%\.codex solo si no existe, y despues instala
  los componentes con devops-harness\installer\install.ps1, que detecta
  Engram/Gentle-AI ya instalados y los reutiliza sin pisar, y pregunta que
  instalar de lo que falta (por defecto todo, nada del trabajo).
  Sin admin, sin PATH global, auth.json no se toca.
  Compatible con Windows PowerShell 5.1 y PowerShell 7 (ASCII).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File instalar.ps1
  powershell -ExecutionPolicy Bypass -File instalar.ps1 -Yes -Exclude trivy
#>
[CmdletBinding()]
param(
    [switch]$Yes,
    [string[]]$Exclude = @()
)
$ErrorActionPreference = 'Stop'

$src = $PSScriptRoot
$versionFile = Join-Path $src 'VERSION'
if (-not (Test-Path -LiteralPath $versionFile)) {
    Write-Host 'Error: falta VERSION junto a instalar.ps1 (zip incompleto).'
    exit 2
}
$version = (Get-Content -LiteralPath $versionFile -Raw).Trim() -replace '^v', ''
$harnessHome = Join-Path $env:USERPROFILE '.codex-harness'
if ($env:DEVOPS_HARNESS_HOME) { $harnessHome = $env:DEVOPS_HARNESS_HOME }
$appDir = Join-Path $harnessHome "app\$version"
$currentPath = Join-Path $harnessHome 'app\current.json'

if (Get-Process -Name 'codex' -ErrorAction SilentlyContinue) {
    Write-Host 'Hay una sesion codex en marcha: no se instala en mitad de sesion. Cierrala y repite.'
    exit 1
}
$lock = Join-Path $harnessHome 'session.lock'
if ((Test-Path -LiteralPath $lock) -and
    ((Get-Date) - (Get-Item -LiteralPath $lock).LastWriteTime).TotalHours -lt 12) {
    Write-Host "Lock de sesion fresco ($lock): no se instala en mitad de sesion."
    exit 1
}

# Backup de la app anterior antes de tocar nada.
$previous = $null
$backupDir = $null
if (Test-Path -LiteralPath $currentPath) {
    $previous = Get-Content -LiteralPath $currentPath -Raw | ConvertFrom-Json
    if ($previous.path -and (Test-Path -LiteralPath $previous.path)) {
        $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
        $backupDir = Join-Path $harnessHome "backups\app-$stamp-$($previous.version)"
        New-Item -ItemType Directory -Force -Path (Split-Path $backupDir -Parent) | Out-Null
        Copy-Item -LiteralPath $previous.path -Destination $backupDir -Recurse
        Write-Host "Copia de seguridad: $backupDir"
    }
}

# Staging + humo antes de activar.
$stage = Join-Path ([IO.Path]::GetTempPath()) ("harness-app-" + [Guid]::NewGuid().ToString('N'))
try {
    New-Item -ItemType Directory -Force -Path $stage | Out-Null
    foreach ($item in (Get-ChildItem -LiteralPath $src -Force)) {
        if ($item.Name -eq 'auth.json') { continue }
        Copy-Item -LiteralPath $item.FullName -Destination (Join-Path $stage $item.Name) -Recurse
    }
    $stagedBinary = Join-Path $stage 'codex.exe'
    if (-not (Test-Path -LiteralPath $stagedBinary)) {
        throw 'codex.exe no encontrado en el zip'
    }
    & $stagedBinary --version | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'prueba de humo fallida en staging; no se activa nada' }

    New-Item -ItemType Directory -Force -Path (Split-Path $appDir -Parent) | Out-Null
    if (Test-Path -LiteralPath $appDir) { Remove-Item -LiteralPath $appDir -Recurse -Force }
    Move-Item -LiteralPath $stage -Destination $appDir
    $binary = Join-Path $appDir 'codex.exe'
    $currentObj = [ordered]@{ version = $version; path = $appDir; binary = $binary }
    [IO.File]::WriteAllText($currentPath,
        ((ConvertTo-Json -InputObject $currentObj -Depth 3) -replace "`r`n", "`n") + "`n",
        (New-Object Text.UTF8Encoding($false)))
    & $binary --version | Out-Null
    if ($LASTEXITCODE -ne 0) {
        # Rollback a la version anterior desde el backup.
        if ($previous -and $backupDir -and (Test-Path -LiteralPath $backupDir)) {
            if (Test-Path -LiteralPath $previous.path) {
                Remove-Item -LiteralPath $previous.path -Recurse -Force
            }
            Copy-Item -LiteralPath $backupDir -Destination $previous.path -Recurse
            $prevObj = [ordered]@{ version = $previous.version; path = $previous.path; binary = $previous.binary }
            [IO.File]::WriteAllText($currentPath,
                ((ConvertTo-Json -InputObject $prevObj -Depth 3) -replace "`r`n", "`n") + "`n",
                (New-Object Text.UTF8Encoding($false)))
            Write-Host "Rollback: vuelta a $($previous.version)."
        }
        throw 'prueba de humo fallida tras activar'
    }
} catch {
    Write-Host "Error instalando la app: $($_.Exception.Message)"
    if ($backupDir) { Write-Host "Copia manual en: $backupDir" }
    exit 1
} finally {
    if (Test-Path -LiteralPath $stage) {
        Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
    }
}
Write-Host "App instalada: $version en $appDir"

# Config por defecto solo si no existe (nunca pisa la tuya ni auth.json).
$codexHome = Join-Path $env:USERPROFILE '.codex'
$configDest = Join-Path $codexHome 'config.toml'
$configSrc = Join-Path $appDir 'devops-harness\config.toml'
if ((Test-Path -LiteralPath $configSrc) -and -not (Test-Path -LiteralPath $configDest)) {
    New-Item -ItemType Directory -Force -Path $codexHome | Out-Null
    Copy-Item -LiteralPath $configSrc -Destination $configDest
    Write-Host "Config inicial creada: $configDest (Luna por defecto, acceso completo)"
}

# Componentes: detecta Engram/Gentle-AI existentes, pregunta lo que falta.
$componentInstaller = Join-Path $appDir 'devops-harness\installer\install.ps1'
$installArgs = @{}
if ($Yes) { $installArgs['Yes'] = $true }
if ($Exclude.Count -gt 0) { $installArgs['Exclude'] = $Exclude }
& $componentInstaller @installArgs
if ($LASTEXITCODE -ne 0) {
    Write-Host 'La app quedo instalada; los componentes fallaron (ver arriba). Repite instalar.ps1 para reintentar.'
    exit $LASTEXITCODE
}
Write-Host "Listo. Binario: $binary"
Write-Host 'Actualizaciones: actualizar.ps1 (entre sesiones; avisa si hay salto mayor).'
exit 0
