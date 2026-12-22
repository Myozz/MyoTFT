# Dot-source to load functions; execute directly to build and publish.
function Test-DesktopBundle {
    [CmdletBinding()]
    param([Parameter(Mandatory)][string]$DistDirectory)
    $distRoot = [IO.Path]::GetFullPath($DistDirectory).TrimEnd('\')
    $assetsRoot = Join-Path $distRoot 'assets'
    $html = [IO.File]::ReadAllText((Join-Path $distRoot 'index.html'))
    $entry = [regex]::Match($html, 'src="(/assets/[^"<>]+\.js)"').Groups[1].Value
    if (-not $entry) { throw 'Production bundle reference missing' }
    $entryPath = [IO.Path]::GetFullPath((Join-Path $distRoot $entry.TrimStart('/')))
    if (-not $entryPath.StartsWith($assetsRoot + '\', [StringComparison]::OrdinalIgnoreCase)) { throw 'Bundle escaped assets directory' }
    $bundle = [IO.File]::ReadAllText($entryPath)
    $buildId = [regex]::Match($bundle, 'auto-data-\d{14}').Value
    if (-not $buildId) { throw 'Anonymous-auto-data build identity missing' }
    foreach ($asset in Get-ChildItem -LiteralPath $assetsRoot -Recurse -File | Where-Object { $_.Extension -in '.js', '.mjs' }) {
        $text = [IO.File]::ReadAllText($asset.FullName)
        $decoded = [regex]::Replace($text, '\\u([0-9a-fA-F]{4})', { param($match) [string][char][Convert]::ToInt32($match.Groups[1].Value, 16) })
        if ($decoded -match 'K\u1ebft n\u1ed1i d\u1eef li\u1ec7u|M\u00e3 truy c\u1eadp d\u1eef li\u1ec7u|load_service_token') {
            throw "Retired credential flow found in emitted JavaScript: $($asset.Name)"
        }
    }
    [pscustomobject]@{ BuildId = $buildId; BundleFile = $entry; BundlePath = $entryPath }
}

function Remove-DesktopStage {
    param([Parameter(Mandatory)]$Stage)
    $stagePath = [IO.Path]::GetFullPath($Stage.Path)
    $parentPath = [IO.Path]::GetFullPath($Stage.Root).TrimEnd('\')
    if (-not $stagePath.StartsWith($parentPath + '\', [StringComparison]::OrdinalIgnoreCase) -or
        -not ([IO.Path]::GetFileName($stagePath)).StartsWith('.myotft-stage-')) { throw 'Unsafe staging cleanup path' }
    if (Test-Path -LiteralPath $stagePath) { Remove-Item -LiteralPath $stagePath -Recurse -Force -ErrorAction Stop }
}

function Publish-DesktopFiles {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Executable,
        [Parameter(Mandatory)][string[]]$Destinations,
        [Parameter(Mandatory)][System.Collections.IDictionary]$Manifest
    )
    $ErrorActionPreference = 'Stop'
    $source = (Resolve-Path -LiteralPath $Executable).Path
    $digest = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash
    $publishedManifest = [ordered]@{}
    foreach ($key in $Manifest.Keys) { $publishedManifest[$key] = $Manifest[$key] }
    $publishedManifest['sha256'] = $digest
    $manifestText = $publishedManifest | ConvertTo-Json -Depth 6
    $directories = @($Destinations | ForEach-Object { [IO.Path]::GetFullPath($_).TrimEnd('\') } | Sort-Object -Unique)
    if ($directories.Count -eq 0) { throw 'At least one release destination is required' }
    $stages = New-Object 'System.Collections.Generic.List[object]'
    $records = New-Object 'System.Collections.Generic.List[object]'
    $leases = New-Object 'System.Collections.Generic.List[System.IDisposable]'
    $committed = $false
    $preserveRecovery = $false
    $names = @('MyoTFT-overlay.exe', 'MyoTFT-overlay.sha256', 'release.json', 'SHA256SUMS.txt')
    try {
        # Stage and verify every destination before moving any current file.
        foreach ($directory in $directories) {
            New-Item -ItemType Directory -Force -Path $directory | Out-Null
            $lease = [IO.File]::Open((Join-Path $directory '.myotft-publish.lock'), [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
            $leases.Add($lease)
            $stage = [pscustomobject]@{ Root = $directory; Path = (Join-Path $directory ('.myotft-stage-' + [guid]::NewGuid().ToString('N'))) }
            $stages.Add($stage)
            New-Item -ItemType Directory -Path $stage.Path | Out-Null
            New-Item -ItemType Directory -Path (Join-Path $stage.Path 'backups') | Out-Null
            Copy-Item -LiteralPath $source -Destination (Join-Path $stage.Path 'MyoTFT-overlay.exe.new') -ErrorAction Stop
            if ((Get-FileHash -LiteralPath (Join-Path $stage.Path 'MyoTFT-overlay.exe.new') -Algorithm SHA256).Hash -ne $digest) { throw 'Staged executable checksum mismatch' }
            Set-Content -LiteralPath (Join-Path $stage.Path 'MyoTFT-overlay.sha256.new') -Value "$digest  MyoTFT-overlay.exe" -Encoding ascii
            Set-Content -LiteralPath (Join-Path $stage.Path 'SHA256SUMS.txt.new') -Value "$digest  MyoTFT-overlay.exe" -Encoding ascii
            Set-Content -LiteralPath (Join-Path $stage.Path 'release.json.new') -Value $manifestText -Encoding utf8
            $stagedManifest = Get-Content -Raw -LiteralPath (Join-Path $stage.Path 'release.json.new') | ConvertFrom-Json
            if ($stagedManifest.sha256 -ne $digest) { throw 'Staged manifest checksum mismatch' }
        }
        foreach ($stage in $stages) {
            $targetExe = Join-Path $stage.Root 'MyoTFT-overlay.exe'
            foreach ($instance in Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $targetExe }) {
                if (-not $instance.CloseMainWindow() -or -not $instance.WaitForExit(5000)) { throw "MyoTFT did not close normally: $targetExe" }
            }
        }
        foreach ($stage in $stages) {
            foreach ($name in $names) {
                $record = [pscustomobject]@{
                    Target = (Join-Path $stage.Root $name)
                    Backup = (Join-Path (Join-Path $stage.Path 'backups') ($name + '.retired'))
                    Staged = (Join-Path $stage.Path ($name + '.new'))
                    HadOriginal = (Test-Path -LiteralPath (Join-Path $stage.Root $name))
                }
                $records.Add($record)
                if ($record.HadOriginal) { Move-Item -LiteralPath $record.Target -Destination $record.Backup -ErrorAction Stop }
                Move-Item -LiteralPath $record.Staged -Destination $record.Target -ErrorAction Stop
            }
        }
        foreach ($stage in $stages) {
            if ((Get-FileHash -LiteralPath (Join-Path $stage.Root 'MyoTFT-overlay.exe') -Algorithm SHA256).Hash -ne $digest) { throw 'Published binary checksum mismatch' }
            $checkManifest = Get-Content -Raw -LiteralPath (Join-Path $stage.Root 'release.json') | ConvertFrom-Json
            if ($checkManifest.sha256 -ne $digest) { throw 'Published metadata checksum mismatch' }
        }
        $committed = $true
    } catch {
        $publicationFailure = $_
        $rollbackErrors = New-Object 'System.Collections.Generic.List[string]'
        for ($i = $records.Count - 1; $i -ge 0; $i--) {
            $record = $records[$i]
            try {
                if (Test-Path -LiteralPath $record.Backup) {
                    if (Test-Path -LiteralPath $record.Target) { Remove-Item -LiteralPath $record.Target -Force -ErrorAction Stop }
                    Move-Item -LiteralPath $record.Backup -Destination $record.Target -ErrorAction Stop
                } elseif (-not $record.HadOriginal -and (Test-Path -LiteralPath $record.Target)) {
                    Remove-Item -LiteralPath $record.Target -Force -ErrorAction Stop
                }
            } catch { $rollbackErrors.Add($record.Target) }
        }
        if ($rollbackErrors.Count -gt 0) {
            $preserveRecovery = $true
            throw ('Publication failed and rollback was incomplete; staging backups retained for: ' + ($rollbackErrors -join ', '))
        }
        throw $publicationFailure
    } finally {
        foreach ($lease in $leases) { $lease.Dispose() }
        if (-not $committed -and -not $preserveRecovery) {
            foreach ($stage in $stages) { Remove-DesktopStage -Stage $stage }
        }
    }
    # Archive housekeeping cannot invalidate already-verified releases.
    foreach ($stage in $stages) {
        try {
            $archive = Join-Path $stage.Root 'archive'
            New-Item -ItemType Directory -Force -Path $archive | Out-Null
            Move-Item -LiteralPath $stage.Path -Destination (Join-Path $archive ([IO.Path]::GetFileName($stage.Path))) -ErrorAction Stop
        } catch { Write-Warning "Release published; retired backup retained at $($stage.Path)" }
    }
    $publishedManifest
}

function Invoke-DesktopPublication {
    $ErrorActionPreference = 'Stop'
    $root = Split-Path -Parent $PSScriptRoot
    $buildDirectory = 'D:\Temp\MyoTFT\cargo-target'
    $oldTarget = $env:CARGO_TARGET_DIR
    Push-Location $root
    try {
        $env:CARGO_TARGET_DIR = $buildDirectory
        & npm.cmd run tauri build -- --debug --no-bundle
        if ($LASTEXITCODE -ne 0) { throw 'Tauri build failed; release files unchanged' }
        $bundle = Test-DesktopBundle -DistDirectory (Join-Path $root 'dist')
        $sourceHashes = [ordered]@{}
        foreach ($relative in @('src/serviceStats.ts', 'src/ServiceStatsPanel.tsx', 'src/App.tsx', 'src/GameAssets.tsx', 'src/Overlay.tsx', 'src/MetaTable.tsx', 'src/CompDetail.tsx', 'src/strategy.ts', 'src/metaGuides.tsx', 'src/SourceGuide.tsx', 'src/AugmentPicker.tsx', 'src/SemiAutoControls.tsx', 'src/data/meta-guides.json', 'src/style.css', 'src-tauri/src/main.rs', 'src-tauri/src/overlay.rs', 'src-tauri/src/assist.rs', 'src-tauri/src/assist_windows.rs', 'src-tauri/src/shop_ocr.ps1', 'src-tauri/Cargo.toml')) {
            $sourceHashes[$relative] = (Get-FileHash -LiteralPath (Join-Path $root $relative) -Algorithm SHA256).Hash
        }
        $manifest = [ordered]@{
            schemaVersion = 1; buildId = $bundle.BuildId; builtAt = [DateTime]::UtcNow.ToString('o')
            canonicalExecutable = 'D:\Project\MetaTFT\MyoTFT-overlay.exe'; clientContract = 'anonymous-auto-data-v1'
            apiUrl = 'https://tft.myo-manw.cloud/v1/stats'; webUiDeployed = $false
            bundleFile = $bundle.BundleFile; bundleSha256 = (Get-FileHash -LiteralPath $bundle.BundlePath -Algorithm SHA256).Hash
            sourceSha256 = $sourceHashes
        }
        $published = Publish-DesktopFiles -Executable (Join-Path $buildDirectory 'debug/myotft.exe') -Destinations @('D:\Project\MetaTFT', (Join-Path $root 'desktop-dist')) -Manifest $manifest
        Write-Output "Published $($published.buildId)"
        Write-Output "Canonical and mirror SHA256: $($published.sha256)"
    } finally { $env:CARGO_TARGET_DIR = $oldTarget; Pop-Location }
}

if ($MyInvocation.InvocationName -ne '.') { Invoke-DesktopPublication }
