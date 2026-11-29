$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$desktop = [Environment]::GetFolderPath('Desktop')
$shortcutPath = Join-Path $desktop "Notcher.lnk"

$exe = Join-Path $root "Notcher.exe"
if (-not (Test-Path $exe)) {
    throw "Could not find Notcher.exe inside $root."
}

$wsh = New-Object -ComObject WScript.Shell
$shortcut = $wsh.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $exe
$shortcut.WorkingDirectory = $root
$shortcut.Description = "Notcher — Novel Text-to-Speech Video Studio"
$shortcut.IconLocation = "$exe,0"
$shortcut.Save()
Write-Output "Created Desktop shortcut: $shortcutPath -> $exe"
