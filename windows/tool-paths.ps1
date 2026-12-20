# Loaded by the installer and launcher. Changes process PATH only.
function Refresh-Book2SlidesPath {
    param([string]$Venv = '')
    $roots = @(
        "$env:ProgramFiles\Quarto\bin",
        "$env:ProgramFiles\LibreOffice\program",
        "$env:LOCALAPPDATA\Programs\Quarto\bin",
        "$env:LOCALAPPDATA\Microsoft\WinGet\Links",
        "$env:LOCALAPPDATA\Pandoc",
        "$env:APPDATA\TinyTeX\bin\windows",
        "$env:APPDATA\TinyTeX\bin\win32",
        "$env:LOCALAPPDATA\TinyTeX\bin\windows",
        "$env:LOCALAPPDATA\Programs\Ollama"
    )
    if (${env:ProgramFiles(x86)}) {
        $roots += "${env:ProgramFiles(x86)}\LibreOffice\program"
    }
    if ($Venv) { $roots = @(Join-Path $Venv 'Scripts') + $roots }
    $paths = @($roots | Where-Object { Test-Path -LiteralPath $_ -PathType Container })
    $paths += ([Environment]::GetEnvironmentVariable('Path', 'Machine') -split ';')
    $paths += ([Environment]::GetEnvironmentVariable('Path', 'User') -split ';')
    $paths += ($env:Path -split ';')
    $env:Path = (($paths | Where-Object { $_ } | Select-Object -Unique) -join ';')
}

function Find-Book2SlidesTool {
    param([string]$Name)
    $cmd = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }
    return $null
}
