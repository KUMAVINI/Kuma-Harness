param(
    [string]$Destination = (Join-Path $env:LOCALAPPDATA 'kuma-harness'),
    [switch]$NoShortcut
)
$ErrorActionPreference = 'Stop'
if (-not [Environment]::Is64BitOperatingSystem) { throw 'Windows x64 is required.' }
$dest = [IO.Path]::GetFullPath($Destination)
$app = Join-Path $dest 'Harness'
$marker = Join-Path $dest '.kuma-install'
if ((Test-Path $dest) -and !(Test-Path $marker) -and (Get-ChildItem -LiteralPath $dest -Force | Select-Object -First 1)) {
    throw 'Please select an empty install directory.'
}
if (Test-Path (Join-Path $app 'kuma.lock')) { throw 'Close kuma-harness before updating.' }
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
    & tar.exe -xf $archive -C $target
    if ($LASTEXITCODE -ne 0) { throw 'Extraction failed.' }
}
@('python314.zip','.','Lib\site-packages','..\Harness','import site') | Set-Content -LiteralPath (Join-Path $dest 'python\python314._pth') -Encoding ascii
foreach ($name in 'studio.py','interface.py','monitor.py','library.py','vision.py','README.md','kuma.ico') {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $app -Force
}
$python = Join-Path $dest 'python\python.exe'
& $python -X utf8 -c 'import studio; a=studio.QApplication([]); w=studio.Studio(); w.close()' -platform offscreen
if ($LASTEXITCODE -ne 0) { throw 'Application check failed. Check Visual C++ Redistributable x64.' }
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
Write-Host ("Installed: " + $launcher)
