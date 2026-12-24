param(
    [string]$Destination,
    [switch]$NoShortcut,
    [switch]$Quiet  # No window: install where it was installed before, or the default folder.
)
$ErrorActionPreference = 'Stop'
if (-not [Environment]::Is64BitOperatingSystem) { throw 'Windows x64 is required.' }
$remembered = 'HKCU:\Software\kuma-harness\Install'
if (-not $Destination) {
    $start = Join-Path $env:LOCALAPPDATA 'kuma-harness'
    $before = (Get-ItemProperty -LiteralPath $remembered -Name Path -ErrorAction SilentlyContinue).Path
    if ($before -and (Test-Path -LiteralPath (Join-Path $before '.kuma-install'))) { $start = $before }
    if ($Quiet) {
        $Destination = $start
    } else {
        . (Join-Path $PSScriptRoot 'choose.ps1')
        $choice = Show-InstallDialog $start (-not $NoShortcut)
        if (-not $choice) { Write-Host 'Cancelled.'; exit 2 }
        $Destination = $choice.Path
        if (-not $choice.Shortcut) { $NoShortcut = $true }
    }
}
$dest = [IO.Path]::GetFullPath($Destination)
Write-Host ('Installing to ' + $dest)
$app = Join-Path $dest 'Harness'
$marker = Join-Path $dest '.kuma-install'
if ((Test-Path $dest) -and !(Test-Path $marker) -and (Get-ChildItem -LiteralPath $dest -Force | Select-Object -First 1)) {
    throw 'Please select an empty install directory.'
}
$lock = Join-Path $app 'kuma.lock'
if (Test-Path -LiteralPath $lock) {
    # The first line is the owner's process id. A crash can leave the file behind.
    $owner = (Get-Content -LiteralPath $lock -TotalCount 1) -as [int]
    $running = if ($owner) { Get-Process -Id $owner -ErrorAction SilentlyContinue }
    if ($running -and $running.ProcessName -like 'python*') { throw 'Close kuma-harness before updating.' }
    Remove-Item -LiteralPath $lock -Force
}
New-Item -ItemType Directory -Force -Path $app | Out-Null
Set-Content -LiteralPath $marker -Value 'kuma-harness' -Encoding ascii
$cache = Join-Path $dest 'cache'
New-Item -ItemType Directory -Force -Path $cache | Out-Null
foreach ($pkg in (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'downloads.json') -Raw | ConvertFrom-Json)) {
    $archive = Join-Path $cache ($pkg.sha256 + '.zip')
    Write-Host ('Preparing ' + [IO.Path]::GetFileName($pkg.url))
    if (!(Test-Path $archive) -or (Get-FileHash -LiteralPath $archive).Hash -ne $pkg.sha256) {
        & curl.exe --fail --location --silent --show-error --retry 3 -o $archive $pkg.url
        if ($LASTEXITCODE -ne 0) { throw 'Download failed. Rerun Install.cmd to retry.' }
    }
    if ((Get-FileHash -LiteralPath $archive).Hash -ne $pkg.sha256) { throw 'SHA-256 mismatch. Installation stopped.' }
    $target = Join-Path $dest $pkg.dest
    New-Item -ItemType Directory -Force -Path $target | Out-Null
    if ($pkg.file) {
        # Only this file is needed, without the folders it is in.
        $depth = $pkg.file.Split('/').Count - 1
        & tar.exe -xf $archive -C $target --strip-components $depth $pkg.file
    } else {
        & tar.exe -xf $archive -C $target
    }
    if ($LASTEXITCODE -ne 0) { throw 'Extraction failed.' }
}
@('python314.zip','.','Lib\site-packages','..\Harness','import site') | Set-Content -LiteralPath (Join-Path $dest 'python\python314._pth') -Encoding ascii
$source = Split-Path -Parent $PSScriptRoot
# Versions before the src folder kept these next to studio.py.
foreach ($old in 'interface.py','monitor.py','library.py','model_store.py','strata_setup.py','vision.py','history_ui.py','mcp_tools.py','mcp_ui.py','file_tools.py','lang.py','translations.json','krea_edit.dgl') {
    $path = Join-Path $app $old
    if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Force }
}
foreach ($name in 'studio.py','kuma.ico','README.md','README.ko.md','README.zh-CN.md','LICENSE','THIRD_PARTY_NOTICES.md') {
    Copy-Item -LiteralPath (Join-Path $source $name) -Destination $app -Force
}
$code = Join-Path $app 'src'
New-Item -ItemType Directory -Force -Path $code | Out-Null
Get-ChildItem -LiteralPath (Join-Path $source 'src') -File | Copy-Item -Destination $code -Force
$python = Join-Path $dest 'python\python.exe'
& $python -X utf8 -c 'import studio, edit_canvas; a=studio.QApplication([]); w=studio.Studio(); w.close()' -platform offscreen
if ($LASTEXITCODE -ne 0) { throw 'Application check failed. Check Visual C++ Redistributable x64.' }
& (Join-Path $dest 'Image\ffmpeg.exe') -hide_banner -loglevel error -version | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'FFmpeg check failed. Rerun Install.cmd to retry.' }
$launcher = Join-Path $dest 'kuma-harness.cmd'
@('@echo off','cd /d "%~dp0"','start "" "%~dp0python\pythonw.exe" -X utf8 "%~dp0Harness\studio.py"') | Set-Content -LiteralPath $launcher -Encoding ascii
if (!$NoShortcut) {
    $desktop = [Environment]::GetFolderPath('DesktopDirectory')
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desktop 'kuma-harness.lnk'))
    $shortcut.TargetPath = Join-Path $dest 'python\pythonw.exe'
    $shortcut.Arguments = '-X utf8 "' + (Join-Path $app 'studio.py') + '"'
    $shortcut.IconLocation = (Join-Path $app 'kuma.ico') + ',0'
    $shortcut.WorkingDirectory = $app
    $shortcut.Save()
}
# The next run of Install.cmd offers this folder again, to update it.
New-Item -Path $remembered -Force | Out-Null
Set-ItemProperty -LiteralPath $remembered -Name Path -Value $dest
Write-Host ("Installed: " + $launcher)
