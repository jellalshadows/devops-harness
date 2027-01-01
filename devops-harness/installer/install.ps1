<#
.SYNOPSIS
  Instalador Windows del harness DevOps, con seleccion de componentes.

.DESCRIPTION
  Instala en carpeta propia (%USERPROFILE%\.codex-harness), sin admin y sin
  tocar el PATH global. Nunca lee ni escribe auth.json.

  Seleccion: por defecto todo lo del manifiesto salvo componentes de trabajo
  (work/trabajo = true), que nunca vienen marcados. -Exclude desmarca,
  -Include marca, -Interactive deja cambiar la seleccion antes de instalar.
  Lo desmarcado no se descarga ni se configura. La seleccion efectiva queda
  en selection.json y una pasada posterior la respeta.

  Politica de actualizacion: la misma que devops-harness/tools.py (aviso si
  el salto es de version mayor y exige -Yes, copia de seguridad fechada
  antes de escribir, prueba de humo antes de activar, rollback del
  componente si algo falla). Se implementa aqui en PowerShell porque en el
  PC Windows no se asume Python; el estado en disco (tools/<nombre>/
  <version>, current.json, selection.json) es el mismo que usa tools.py,
  asi que ambos gestores comparten instalacion.

  Descargas: solo URLs https del manifiesto y solo de los hosts oficiales
  conocidos (lista en el preflight). Si el manifiesto da sha256 para la
  version fijada, se verifica antes de tocar el destino. Un componente sin
  asset windows-amd64 (hoy gentle-ai) no se descarga de terceros ni se
  inventa binario: se avisa y queda la via oficial marcada (go install,
  ver docs-windows.md).

  Compatible con Windows PowerShell 5.1 y PowerShell 7: ASCII, CRLF y sin
  sintaxis exclusiva de pwsh 7.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File install.ps1 -DryRun
  powershell -ExecutionPolicy Bypass -File install.ps1 -Exclude trivy,gitleaks
  powershell -ExecutionPolicy Bypass -File install.ps1 -Interactive
#>
[CmdletBinding()]
param(
    [string[]]$Exclude = @(),
    [string[]]$Include = @(),
    [switch]$Interactive,
    [switch]$DryRun,
    [switch]$Yes,
    [switch]$List,
    [string]$ManifestPath,
    [string]$InstallRoot,
    [string]$PlatformKey = 'windows-amd64',
    # Solo para pruebas locales con fixtures file://. Nunca en uso real:
    # sin este interruptor, cualquier fuente que no sea https oficial se
    # rechaza en el preflight.
    [switch]$AllowLocalSources
)

$ErrorActionPreference = 'Stop'

# Hosts oficiales de los que el manifiesto puede descargar. Anadir un
# componente de otro host exige anadirlo aqui a proposito.
$script:OfficialHosts = @(
    'github.com',
    'get.helm.sh',
    'dl.k8s.io',
    'releases.hashicorp.com'
)

function Get-Prop {
    param($Obj, [string]$Name, $Default = $null)
    if ($null -eq $Obj) { return $Default }
    $prop = $Obj.PSObject.Properties[$Name]
    if ($null -eq $prop) { return $Default }
    return $prop.Value
}

function Split-Names {
    param([string[]]$Values)
    $out = @()
    foreach ($v in $Values) {
        foreach ($part in ($v -split ',')) {
            $name = $part.Trim()
            if ($name) { $out += $name }
        }
    }
    return $out
}

function Get-Major {
    param([string]$Version)
    $clean = $Version -replace '^v', ''
    $first = ($clean -split '[.\-]')[0]
    $n = 0
    if ([int]::TryParse($first, [ref]$n)) { return $n }
    return 0
}

function Assert-NotAuth {
    param([string]$Path)
    if ([IO.Path]::GetFileName($Path) -eq 'auth.json') {
        throw "Ruta prohibida (auth.json no se toca): $Path"
    }
}

function Write-Utf8NoBom {
    param([string]$Path, [string]$Text)
    Assert-NotAuth $Path
    $enc = New-Object Text.UTF8Encoding($false)
    [IO.File]::WriteAllText($Path, $Text, $enc)
}

function ConvertTo-JsonText {
    param($Obj)
    $json = ConvertTo-Json -InputObject $Obj -Depth 5
    $json = $json -replace "`r`n", "`n"
    return $json + "`n"
}

function Copy-TreeNoAuth {
    # Copia recursiva que nunca copia auth.json, este donde este.
    param([string]$Source, [string]$Dest)
    New-Item -ItemType Directory -Force -Path $Dest | Out-Null
    foreach ($item in (Get-ChildItem -LiteralPath $Source -Force)) {
        if ($item.Name -eq 'auth.json') { continue }
        $target = Join-Path $Dest $item.Name
        if ($item.PSIsContainer) {
            Copy-TreeNoAuth -Source $item.FullName -Dest $target
        } else {
            Copy-Item -LiteralPath $item.FullName -Destination $target -Force
        }
    }
}

function Remove-TreeNoAuth {
    # Borra un arbol propio del harness sin borrar nunca un auth.json.
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return }
    Assert-NotAuth $Path
    foreach ($item in (Get-ChildItem -LiteralPath $Path -Force)) {
        if ($item.Name -eq 'auth.json') { continue }
        if ($item.PSIsContainer) {
            Remove-TreeNoAuth -Path $item.FullName
            if (-not (Get-ChildItem -LiteralPath $item.FullName -Force)) {
                Remove-Item -LiteralPath $item.FullName -Force
            }
        } else {
            Remove-Item -LiteralPath $item.FullName -Force
        }
    }
    if (-not (Get-ChildItem -LiteralPath $Path -Force)) {
        Remove-Item -LiteralPath $Path -Force
    }
}

function Invoke-Smoke {
    param([string]$BinaryPath, [string[]]$SmokeArgs, [string]$WorkDir)
    $outFile = Join-Path $WorkDir 'smoke-out.txt'
    $errFile = Join-Path $WorkDir 'smoke-err.txt'
    $startParams = @{
        FilePath               = $BinaryPath
        PassThru               = $true
        NoNewWindow            = $true
        RedirectStandardOutput = $outFile
        RedirectStandardError  = $errFile
    }
    if ($SmokeArgs -and $SmokeArgs.Count -gt 0) {
        $startParams['ArgumentList'] = $SmokeArgs
    }
    $proc = Start-Process @startParams
    $null = $proc.Handle
    if (-not $proc.WaitForExit(30000)) {
        try { $proc.Kill() } catch { }
        return $false
    }
    return ($proc.ExitCode -eq 0)
}

function Get-SelectionText {
    param($Components, $Selection)
    $ordered = [ordered]@{}
    foreach ($comp in $Components) {
        $ordered[$comp.name] = [bool]$Selection[$comp.name]
    }
    return ConvertTo-JsonText $ordered
}

# ---------------------------------------------------------------- preflight
# Todo lo que puede fallar por configuracion se comprueba aqui, antes de
# escribir nada. Si el preflight falla, no se ha tocado el disco.

try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
} catch { }

if (-not $ManifestPath) {
    $candidate = Join-Path (Split-Path $PSScriptRoot -Parent) 'manifest.json'
    if (Test-Path -LiteralPath $candidate) {
        $ManifestPath = $candidate
    } else {
        $ManifestPath = Join-Path $PSScriptRoot 'manifest.json'
    }
}
if (-not (Test-Path -LiteralPath $ManifestPath)) {
    Write-Host "Error: no existe el manifiesto: $ManifestPath"
    exit 2
}
try {
    $manifest = Get-Content -LiteralPath $ManifestPath -Raw | ConvertFrom-Json
} catch {
    Write-Host "Error: manifiesto no valido: $($_.Exception.Message)"
    exit 2
}
$components = @(Get-Prop $manifest 'components' @())
if ($components.Count -eq 0) {
    Write-Host 'Error: el manifiesto no tiene componentes.'
    exit 2
}

if (-not $InstallRoot) {
    if ($env:USERPROFILE) {
        $InstallRoot = Join-Path $env:USERPROFILE '.codex-harness'
    } elseif ($HOME) {
        $InstallRoot = Join-Path $HOME '.codex-harness'
    } else {
        Write-Host 'Error: sin USERPROFILE; pasa -InstallRoot.'
        exit 2
    }
}
Assert-NotAuth $InstallRoot

foreach ($cmd in @('Expand-Archive', 'Get-FileHash', 'ConvertFrom-Json')) {
    if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) {
        Write-Host "Error: falta el cmdlet $cmd (PowerShell 5.1 o superior)."
        exit 2
    }
}

$names = @()
foreach ($comp in $components) {
    $name = Get-Prop $comp 'name'
    $version = Get-Prop $comp 'version'
    if (-not $name -or -not $version) {
        Write-Host 'Error: componente sin name o version en el manifiesto.'
        exit 2
    }
    if ($names -contains $name) {
        Write-Host "Error: componente duplicado en el manifiesto: $name"
        exit 2
    }
    $names += $name
}

$excludeNames = Split-Names $Exclude
$includeNames = Split-Names $Include
foreach ($n in ($excludeNames + $includeNames)) {
    if ($names -notcontains $n) {
        Write-Host "Error: componente desconocido: $n"
        Write-Host ("Validos: " + ($names -join ', '))
        exit 2
    }
}

# Seleccion: defecto del manifiesto, trabajo nunca por defecto, luego lo
# guardado en selection.json, luego -Include/-Exclude.
$selection = @{}
foreach ($comp in $components) {
    $isWork = [bool](Get-Prop $comp 'work' $false) -or
              [bool](Get-Prop $comp 'trabajo' $false) -or
              ((Get-Prop $comp 'category' '') -in @('work', 'trabajo'))
    $default = [bool](Get-Prop $comp 'default' $true)
    if ($isWork) { $default = $false }
    $selection[$comp.name] = $default
}
$selectionPath = Join-Path $InstallRoot 'selection.json'
if (Test-Path -LiteralPath $selectionPath) {
    try {
        $saved = Get-Content -LiteralPath $selectionPath -Raw | ConvertFrom-Json
    } catch {
        Write-Host "Error: selection.json no valido: $($_.Exception.Message)"
        exit 2
    }
    foreach ($prop in $saved.PSObject.Properties) {
        if ($selection.ContainsKey($prop.Name)) {
            $selection[$prop.Name] = [bool]$prop.Value
        }
    }
}
foreach ($n in $includeNames) { $selection[$n] = $true }
foreach ($n in $excludeNames) { $selection[$n] = $false }

$firstRun = -not (Test-Path -LiteralPath $selectionPath)
if ($firstRun -and -not $Yes -and -not $List -and -not $DryRun) { $Interactive = $true }
if ($Interactive -and -not $List) {
    while ($true) {
        Write-Host 'Componentes (todo marcado salvo trabajo):'
        for ($i = 0; $i -lt $components.Count; $i++) {
            $c = $components[$i]
            $mark = '[ ]'
            if ($selection[$c.name]) { $mark = '[x]' }
            Write-Host ("  {0,2}. {1} {2} {3} - {4}" -f ($i + 1), $mark, $c.name, $c.version, (Get-Prop $c 'description' ''))
        }
        $answer = Read-Host 'Numeros a cambiar, separados por comas (Enter = aceptar)'
        if (-not $answer -or -not $answer.Trim()) { break }
        foreach ($part in ($answer -split ',')) {
            $idx = 0
            if ([int]::TryParse($part.Trim(), [ref]$idx) -and $idx -ge 1 -and $idx -le $components.Count) {
                $n = $components[$idx - 1].name
                $selection[$n] = -not $selection[$n]
            } else {
                Write-Host "Ignorado: $($part.Trim())"
            }
        }
    }
}

# Plan por componente, con validacion de fuente y hash. Nada escrito aun.
$plan = @()
foreach ($comp in $components) {
    $entry = @{
        Comp     = $comp
        Name     = $comp.name
        Version  = $comp.version
        Action   = ''
        Url      = ''
        Binary   = ''
        Sha256   = ''
        Previous = $null
        Breaking = $false
    }
    if (-not $selection[$comp.name]) {
        $entry.Action = 'excluido'
        $plan += $entry
        continue
    }
    # Ya instalado en el sistema (p. ej. Engram/Gentle-AI de Adrián): se
    # reutiliza tal cual, sin reinstalar ni tocar su config/memoria.
    $sysNames = @($comp.name)
    $assetsAll = Get-Prop $comp 'assets'
    if ($assetsAll) {
        foreach ($prop in $assetsAll.PSObject.Properties) {
            $b = Get-Prop $prop.Value 'binary'
            if ($b) { $sysNames += ($b -replace '\.exe$', '') }
        }
    }
    $sysCmd = $null
    foreach ($n in ($sysNames | Select-Object -Unique)) {
        $found = Get-Command $n -ErrorAction SilentlyContinue
        if ($found -and $found.Source -and ($found.Source -notlike "$InstallRoot*")) {
            $sysCmd = $found; break
        }
    }
    $currentCheck = Join-Path $InstallRoot "tools\$($comp.name)\current.json"
    if ($sysCmd -and -not (Test-Path -LiteralPath $currentCheck)) {
        $entry.Action = 'sistema'
        $entry.Binary = $sysCmd.Source
        $plan += $entry
        continue
    }
    $assets = Get-Prop $comp 'assets'
    $asset = Get-Prop $assets $PlatformKey
    if ($null -eq $asset) {
        $entry.Action = 'sin-binario'
        $plan += $entry
        continue
    }
    $binary = Get-Prop $asset 'binary'
    if (-not $binary -or $binary -match '[\\/]') {
        Write-Host "Error: binary no valido para $($comp.name)."
        exit 2
    }
    $entry.Binary = $binary
    $urlTemplate = Get-Prop $asset 'url'
    if (-not $urlTemplate) {
        Write-Host "Error: sin url para $($comp.name) en $PlatformKey."
        exit 2
    }
    $versionNov = $comp.version -replace '^v', ''
    $url = $urlTemplate.Replace('{version_nov}', $versionNov).Replace('{version}', $comp.version)
    $entry.Url = $url
    $uri = $null
    try { $uri = [Uri]$url } catch {
        Write-Host "Error: url no valida para $($comp.name): $url"
        exit 2
    }
    if ($uri.Scheme -eq 'file') {
        if (-not $AllowLocalSources) {
            Write-Host "Error: fuente local no permitida para $($comp.name) (solo pruebas con -AllowLocalSources)."
            exit 2
        }
    } elseif ($uri.Scheme -ne 'https' -or $script:OfficialHosts -notcontains $uri.Host) {
        Write-Host "Error: fuente no oficial para $($comp.name): $url"
        Write-Host ("Hosts oficiales: " + ($script:OfficialHosts -join ', '))
        exit 2
    }
    $hashes = Get-Prop $asset 'sha256'
    $expected = Get-Prop $hashes $comp.version
    if ($expected) {
        if ($expected -notmatch '^[0-9a-fA-F]{64}$') {
            Write-Host "Error: sha256 no valido en el manifiesto para $($comp.name)."
            exit 2
        }
        $entry.Sha256 = $expected.ToLowerInvariant()
    }
    $smokeArgs = @(Get-Prop $comp 'smoke' @('--version'))
    foreach ($a in $smokeArgs) {
        if ($a -notmatch '^[A-Za-z0-9._=\-]+$') {
            Write-Host "Error: argumento de humo no seguro para $($comp.name): $a"
            exit 2
        }
    }
    $entry.Smoke = [string[]]$smokeArgs

    $currentPath = Join-Path $InstallRoot "tools\$($comp.name)\current.json"
    $installedVersion = $null
    $installedBinary = $null
    if (Test-Path -LiteralPath $currentPath) {
        try {
            $current = Get-Content -LiteralPath $currentPath -Raw | ConvertFrom-Json
        } catch {
            Write-Host "Error: current.json no valido para $($comp.name); no se toca nada."
            exit 2
        }
        $installedVersion = Get-Prop $current 'version'
        $installedBinary = Get-Prop $current 'binary'
        $entry.Previous = $current
    }
    if ($installedVersion -eq $comp.version) {
        $binaryOk = $false
        if ($installedBinary -and (Test-Path -LiteralPath $installedBinary)) {
            $binaryOk = $true
        } else {
            $versionDir = Join-Path $InstallRoot "tools\$($comp.name)\$($comp.version)"
            if (Test-Path -LiteralPath $versionDir) {
                $found = Get-ChildItem -LiteralPath $versionDir -Recurse -File -Filter $binary |
                    Select-Object -First 1
                if ($found) { $binaryOk = $true }
            }
        }
        if ($binaryOk) {
            $entry.Action = 'ya-instalado'
        } else {
            $entry.Action = 'instalar'
        }
    } elseif ($installedVersion) {
        $entry.Action = 'actualizar'
        if ((Get-Major $comp.version) -gt (Get-Major $installedVersion)) {
            $entry.Breaking = $true
        }
    } else {
        $entry.Action = 'instalar'
    }
    $plan += $entry
}

function Show-Plan {
    foreach ($entry in $plan) {
        switch ($entry.Action) {
            'excluido'     { Write-Host "[ ] $($entry.Name) $($entry.Version): excluido, no se descarga" }
            'sin-binario'  { Write-Host "[x] $($entry.Name) $($entry.Version): sin binario Windows oficial en el manifiesto; via marcada: go install (docs-windows.md). No se descarga nada" }
            'ya-instalado' { Write-Host "[x] $($entry.Name) $($entry.Version): ya instalado" }
            'sistema'      { Write-Host "[x] $($entry.Name): ya en tu sistema ($($entry.Binary)), se reutiliza sin tocarlo" }
            'instalar'     { Write-Host "[x] $($entry.Name) $($entry.Version): instalar" }
            'actualizar'   {
                $prev = Get-Prop $entry.Previous 'version'
                $extra = ''
                if ($entry.Breaking) { $extra = ' (salto mayor: puede romper)' }
                Write-Host "[x] $($entry.Name): actualizar $prev -> $($entry.Version)$extra"
            }
        }
        if ($entry.Action -in @('instalar', 'actualizar') -and -not $entry.Sha256) {
            Write-Host "    Aviso: el manifiesto no da sha256 para $($entry.Name) $($entry.Version); se instalara sin verificar hash."
        }
    }
}

if ($List) {
    Show-Plan
    exit 0
}

$breaking = @($plan | Where-Object { $_.Breaking })
if ($breaking.Count -gt 0 -and -not $Yes -and -not $DryRun) {
    Show-Plan
    Write-Host 'Parado antes de escribir: salto de version mayor puede romper.'
    Write-Host 'Repite con -Yes si lo aceptas.'
    exit 2
}

$selectionText = Get-SelectionText $components $selection
$selectionChanged = $true
if (Test-Path -LiteralPath $selectionPath) {
    $existingText = [IO.File]::ReadAllText($selectionPath)
    if ($existingText -eq $selectionText) { $selectionChanged = $false }
}
$toInstall = @($plan | Where-Object { $_.Action -in @('instalar', 'actualizar') })
$systemEntries = @($plan | Where-Object { $_.Action -eq 'sistema' })
$needsWrite = ($toInstall.Count -gt 0) -or ($systemEntries.Count -gt 0) -or $selectionChanged

if ($DryRun) {
    Show-Plan
    Write-Host "Destino: $InstallRoot"
    if ($breaking.Count -gt 0 -and -not $Yes) {
        Write-Host 'Aviso: hay salto mayor; la instalacion real exigira -Yes.'
    }
    Write-Host 'Simulacion: no se ha escrito nada.'
    exit 0
}

if (-not $needsWrite) {
    Show-Plan
    Write-Host 'Nada que hacer: ya esta todo como pide la seleccion.'
    exit 0
}

# ------------------------------------------------------------------ escritura
# A partir de aqui: copia fechada de lo existente, luego cada componente se
# descarga, verifica y prueba en una zona temporal antes de activarse.

$backupDir = $null
try {
    if (Test-Path -LiteralPath $InstallRoot) {
        $existing = @(Get-ChildItem -LiteralPath $InstallRoot -Force |
            Where-Object { $_.Name -ne 'backups' -and $_.Name -ne 'auth.json' })
        if ($existing.Count -gt 0) {
            $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
            $backupDir = Join-Path $InstallRoot "backups\install-$stamp"
            $suffix = 2
            while (Test-Path -LiteralPath $backupDir) {
                $backupDir = Join-Path $InstallRoot "backups\install-$stamp-$suffix"
                $suffix++
            }
            New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
            foreach ($item in $existing) {
                $target = Join-Path $backupDir $item.Name
                if ($item.PSIsContainer) {
                    Copy-TreeNoAuth -Source $item.FullName -Dest $target
                } else {
                    Copy-Item -LiteralPath $item.FullName -Destination $target -Force
                }
            }
            Write-Host "Copia de seguridad: $backupDir"
        }
    }
    New-Item -ItemType Directory -Force -Path $InstallRoot | Out-Null
} catch {
    Write-Host "Error preparando la instalacion, sin cambios activados: $($_.Exception.Message)"
    exit 1
}

$installed = 0
foreach ($entry in $toInstall) {
    $comp = $entry.Comp
    $stage = Join-Path ([IO.Path]::GetTempPath()) ("harness-" + [Guid]::NewGuid().ToString('N'))
    $destTouched = $false
    try {
        New-Item -ItemType Directory -Force -Path $stage | Out-Null
        $urlPath = ([Uri]$entry.Url).AbsolutePath
        $fileName = [IO.Path]::GetFileName($urlPath)
        if (-not $fileName) { $fileName = $entry.Binary }
        $archive = Join-Path $stage $fileName
        if (([Uri]$entry.Url).Scheme -eq 'file') {
            Copy-Item -LiteralPath ([Uri]$entry.Url).LocalPath -Destination $archive -Force
        } else {
            $client = New-Object Net.WebClient
            $client.Headers.Add('User-Agent', 'devops-harness-installer')
            try { $client.DownloadFile($entry.Url, $archive) }
            finally { $client.Dispose() }
        }
        $digest = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($entry.Sha256 -and $digest -ne $entry.Sha256) {
            throw "hash no cuadra para $($entry.Name): $digest"
        }
        $extractDir = Join-Path $stage 'extracted'
        New-Item -ItemType Directory -Force -Path $extractDir | Out-Null
        if ($fileName -like '*.zip') {
            Expand-Archive -LiteralPath $archive -DestinationPath $extractDir -Force
        } else {
            # Binario suelto (p. ej. kubectl.exe).
            Copy-Item -LiteralPath $archive -Destination (Join-Path $extractDir $entry.Binary) -Force
        }
        $found = Get-ChildItem -LiteralPath $extractDir -Recurse -File -Filter $entry.Binary |
            Select-Object -First 1
        if (-not $found) {
            throw "binario $($entry.Binary) no encontrado en el paquete de $($entry.Name)"
        }
        # Solo para poder probar el instalador fuera de Windows.
        if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT -and (Test-Path '/bin/chmod')) {
            & /bin/chmod +x $found.FullName
        }
        if (-not (Invoke-Smoke -BinaryPath $found.FullName -SmokeArgs $entry.Smoke -WorkDir $stage)) {
            throw "prueba de humo fallida para $($entry.Name); no se activa"
        }

        # Activacion: el arbol verificado pasa a tools/<nombre>/<version>.
        $toolDir = Join-Path $InstallRoot "tools\$($entry.Name)"
        $versionDir = Join-Path $toolDir $entry.Version
        New-Item -ItemType Directory -Force -Path $toolDir | Out-Null
        if (Test-Path -LiteralPath $versionDir) {
            $oldDir = Join-Path $stage 'old-version'
            Move-Item -LiteralPath $versionDir -Destination $oldDir
        }
        $destTouched = $true
        Move-Item -LiteralPath $extractDir -Destination $versionDir
        $finalBinary = Get-ChildItem -LiteralPath $versionDir -Recurse -File -Filter $entry.Binary |
            Select-Object -First 1
        $currentObj = [ordered]@{
            version       = $entry.Version
            binary        = $finalBinary.FullName
            sha256        = $digest
            hash_verified = [bool]$entry.Sha256
        }
        Write-Utf8NoBom -Path (Join-Path $toolDir 'current.json') -Text (ConvertTo-JsonText $currentObj)
        $installed++
        Write-Host "OK $($entry.Name) $($entry.Version)"
    } catch {
        Write-Host "Error en $($entry.Name): $($_.Exception.Message)"
        if ($destTouched) {
            # Rollback del componente desde la copia fechada, si la habia.
            try {
                $toolDir = Join-Path $InstallRoot "tools\$($entry.Name)"
                Remove-TreeNoAuth -Path $toolDir
                if ($backupDir) {
                    $savedTool = Join-Path $backupDir "tools\$($entry.Name)"
                    if (Test-Path -LiteralPath $savedTool) {
                        New-Item -ItemType Directory -Force -Path (Split-Path $toolDir -Parent) | Out-Null
                        Copy-TreeNoAuth -Source $savedTool -Dest $toolDir
                        Write-Host "Rollback: $($entry.Name) restaurado desde la copia."
                    }
                }
            } catch {
                Write-Host "Rollback de $($entry.Name) tambien fallo: $($_.Exception.Message)"
                if ($backupDir) { Write-Host "Copia manual en: $backupDir" }
            }
        } else {
            Write-Host "$($entry.Name) sin cambios: no se llego a activar nada."
        }
        Write-Host 'Parado. Lo ya instalado y verificado se queda; repite para reintentar el resto.'
        exit 1
    } finally {
        if (Test-Path -LiteralPath $stage) {
            Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

foreach ($entry in $systemEntries) {
    $toolDir = Join-Path $InstallRoot "tools\$($entry.Name)"
    New-Item -ItemType Directory -Force -Path $toolDir | Out-Null
    $currentObj = [ordered]@{ version = 'system'; binary = $entry.Binary; source = 'system' }
    Write-Utf8NoBom -Path (Join-Path $toolDir 'current.json') -Text (ConvertTo-JsonText $currentObj)
    Write-Host "OK $($entry.Name): reutilizado del sistema, sin reinstalar"
}
if ($selectionChanged) {
    Write-Utf8NoBom -Path $selectionPath -Text $selectionText
}

$already = @($plan | Where-Object { $_.Action -eq 'ya-instalado' }).Count
$excluded = @($plan | Where-Object { $_.Action -eq 'excluido' }).Count
$noBinary = @($plan | Where-Object { $_.Action -eq 'sin-binario' }).Count
foreach ($entry in $plan) {
    if ($entry.Action -eq 'sin-binario') {
        Write-Host "$($entry.Name): sin binario Windows oficial; via marcada: go install (docs-windows.md). No se ha descargado nada."
    }
    if ($entry.Action -eq 'excluido') {
        Write-Host "$($entry.Name): excluido, no descargado."
    }
}
Write-Host "Listo: $installed instalados, $already ya estaban, $excluded excluidos, $noBinary sin binario Windows."
Write-Host "Carpeta: $InstallRoot (sin admin, sin PATH global, auth.json intacto)."
exit 0
