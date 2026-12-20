$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'tool-paths.ps1')
$venv = Join-Path $PSScriptRoot 'venv'
Refresh-Book2SlidesPath -Venv $venv
foreach ($name in @('PYTHONHOME','PYTHONPATH','QT_PLUGIN_PATH','QT_QPA_PLATFORM_PLUGIN_PATH','QT_QPA_PLATFORM')) {
    Remove-Item "Env:$name" -ErrorAction SilentlyContinue
}
$python = Join-Path $venv 'Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Book2Slides is not installed. Run Install-Book2Slides.cmd.' }
# The GUI bridge hides the console without hiding the Qt main window.
$launcher = Join-Path $PSScriptRoot 'launch-windows.py'
Start-Process -FilePath $python -ArgumentList ('-I "{0}"' -f $launcher) -WorkingDirectory $PSScriptRoot
