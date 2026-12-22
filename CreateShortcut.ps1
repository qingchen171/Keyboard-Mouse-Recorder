$ErrorActionPreference = 'Stop'
$shortcutShell = New-Object -ComObject WScript.Shell
$shortcut = $shortcutShell.CreateShortcut((Join-Path $PSScriptRoot '键鼠录制器.lnk'))
$target = Join-Path $PSScriptRoot 'KeyboardMouseRecorder.exe'
if (-not (Test-Path -LiteralPath $target)) { $target = Join-Path $PSScriptRoot 'Start.cmd' }
$shortcut.TargetPath = $target
$shortcut.WorkingDirectory = $PSScriptRoot
$icon = Join-Path $PSScriptRoot 'recorder.ico'
if (Test-Path -LiteralPath $icon) { $shortcut.IconLocation = "$icon,0" }
$shortcut.Save()
