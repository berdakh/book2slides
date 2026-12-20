[CmdletBinding()]
param([switch]$NoLaunch, [switch]$WithVideo, [switch]$WithOllama)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT' -or -not [Environment]::Is64BitOperatingSystem) {
    throw 'This installer targets 64-bit Windows 10/11.'
}
if (($env:PROCESSOR_ARCHITECTURE -ne 'AMD64') -and ($env:PROCESSOR_ARCHITEW6432 -ne 'AMD64')) {
    throw 'This preview requires x64 Windows. ARM64 is not validated.'
}
. (Join-Path $PSScriptRoot 'tool-paths.ps1')
$root = Join-Path $env:LOCALAPPDATA 'Book2Slides\4.0-windows'
$venv = Join-Path $root 'venv'
$logs = Join-Path $root 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$log = Join-Path $logs "install-$stamp.log"
Start-Transcript -Path $log | Out-Null
$exitCode = 0
function Invoke-Checked {
    param([string]$Exe, [string[]]$Arguments)
    if (-not $Exe) { throw 'Executable not found.' }
    # Native utilities may write successful diagnostics to stderr. Check the actual exit code.
    $ErrorActionPreference = 'Continue'
    & $Exe @Arguments 2>&1 | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed with exit code $LASTEXITCODE." }
}

function Install-Winget {
    param([string]$Id)
    if (-not $script:winget) {
        throw 'Windows Package Manager (winget) is missing. Install/update App Installer from Microsoft Store and rerun.'
    }
    Write-Host "Installing $Id (Windows may show a UAC or installer prompt)."
    # Let installer/license prompts appear; never override administrator controls.
    $ErrorActionPreference = 'Continue'
    & $script:winget install --id $Id --exact --source winget --no-upgrade --accept-source-agreements 2>&1 | Out-Host
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    Refresh-Book2SlidesPath
    if ($code -ne 0) { Write-Warning "winget for $Id returned $code. Checking actual executable next." }
}

function Ensure-Tool {
    param([string]$Name, [string]$Id, [string]$VersionArg = '--version')
    Refresh-Book2SlidesPath
    $exe = Find-Book2SlidesTool $Name
    if (-not $exe) {
        Install-Winget $Id
        $exe = Find-Book2SlidesTool $Name
    }
    if (-not $exe) { throw "$Name was not found after installing $Id. Open a new terminal and rerun, or repair the application." }
    Invoke-Checked $exe @($VersionArg)
    return $exe
}

function Find-Python312 {
    $candidates = @(
        "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
        "$env:ProgramFiles\Python312\python.exe"
    )
    $launcher = Find-Book2SlidesTool 'py.exe'
    if ($launcher) {
        try {
            $found = & $launcher -3.12 -I -c 'import sys; print(sys.executable)' 2>$null
            if ($LASTEXITCODE -eq 0 -and $found) { $candidates = @([string]$found) + $candidates }
        } catch {}
    }
    foreach ($candidate in $candidates) {
        if ((Test-Path -LiteralPath $candidate -PathType Leaf)) {
            try {
                & $candidate -I -c "import sys,struct; sys.exit(not(sys.version_info[:2]==(3,12) and struct.calcsize('P')==8))" 2>$null
                if ($LASTEXITCODE -eq 0) { return $candidate }
            } catch {}
        }
    }
    return $null
}

try {
    Write-Host "Book2Slides 4.0 Windows preview. Internet and possibly administrator approval are needed."
    Write-Host "Install location: $root"
    Write-Host "Log: $log"
    Write-Host "Existing projects and credential stores will not be deleted or migrated."
    foreach ($name in @('PYTHONHOME','PYTHONPATH','QT_PLUGIN_PATH','QT_QPA_PLATFORM_PLUGIN_PATH','QT_QPA_PLATFORM')) {
        Remove-Item "Env:$name" -ErrorAction SilentlyContinue
    }
    Refresh-Book2SlidesPath
    $script:winget = Find-Book2SlidesTool 'winget.exe'

    $vcPath = 'HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64'
    $vc = Get-ItemProperty -LiteralPath $vcPath -Name Installed -ErrorAction SilentlyContinue
    if (-not $vc -or $vc.Installed -ne 1) {
        Install-Winget 'Microsoft.VCRedist.2015+.x64'
        $vc = Get-ItemProperty -LiteralPath $vcPath -Name Installed -ErrorAction SilentlyContinue
        if (-not $vc -or $vc.Installed -ne 1) { throw 'Microsoft Visual C++ x64 runtime not detected. Install or repair it and rerun.' }
    }
    Write-Host 'Microsoft Visual C++ x64 runtime detected.'

    $base = Find-Python312
    if (-not $base) {
        Install-Winget 'Python.Python.3.12'
        $base = Find-Python312
    }
    if (-not $base) { throw '64-bit Python 3.12 not detected. Install it from python.org, then rerun.' }
    Write-Host "Python: $base"

    # Install only missing CLI programs. Git enables future repository updates.
    $null = Ensure-Tool 'git' 'Git.Git'
    $quarto = Ensure-Tool 'quarto' 'Posit.Quarto'
    $null = Ensure-Tool 'soffice' 'TheDocumentFoundation.LibreOffice'
    $null = Ensure-Tool 'pdftoppm' 'oschwartz10612.Poppler' '-v'
    $null = Ensure-Tool 'ffmpeg' 'Gyan.FFmpeg' '-version'
    $null = Ensure-Tool 'ffprobe' 'Gyan.FFmpeg' '-version'
    if ($WithOllama) { $null = Ensure-Tool 'ollama' 'Ollama.Ollama' }

    if (-not (Find-Book2SlidesTool 'pdflatex')) {
        Invoke-Checked $quarto @('install','tinytex','--update-path')
        Refresh-Book2SlidesPath
    }
    $latex = Find-Book2SlidesTool 'pdflatex'
    if (-not $latex) { throw 'TeX/PDF compiler unavailable after installing TinyTeX. Restart terminal and rerun.' }
    Invoke-Checked $latex @('--version')
    # Only supplement Quarto-managed TinyTeX, not another existing TeX distribution.
    $tlmgr = Find-Book2SlidesTool 'tlmgr'
    if ($tlmgr -and ($tlmgr -match '(?i)tinytex')) {
        Invoke-Checked $tlmgr @('install','beamer','pgf','xcolor','lm','amsmath','amsfonts','booktabs','longtable','tools','microtype','geometry','hyperref','iftex','etoolbox','bookmark','xurl','fancyvrb','listings','upquote','graphics','adjustbox','parskip','caption','colortbl','fontspec','unicode-math','babel-english')
    }

    $python = Join-Path $venv 'Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $venv)) {
        Invoke-Checked $base @('-I','-m','venv',$venv)
    }
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        throw "Existing environment is incomplete at $venv. Move that environment aside manually and rerun."
    }
    Refresh-Book2SlidesPath -Venv $venv
    Invoke-Checked $python @('-I','-c',"import sys,struct; sys.exit(not(sys.version_info[:2]==(3,12) and struct.calcsize('P')==8 and sys.prefix!=sys.base_prefix))")
    $wheel = Get-Item -LiteralPath (Join-Path $PSScriptRoot 'book2slides-4.0.0-py3-none-any.whl')
    $checksum = (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'wheel.sha256') -Raw).Trim()
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $wheel.FullName).Hash.ToLowerInvariant() -ne $checksum.ToLowerInvariant()) {
        throw 'Installer wheel checksum mismatch. Re-download the package.'
    }
    $extras = if ($WithVideo) { '[desktop,video]' } else { '[desktop]' }
    Invoke-Checked $python @('-I','-m','pip','install','--upgrade','--only-binary=:all:','pip')
    Invoke-Checked $python @('-I','-m','pip','install','--only-binary=:all:',($wheel.FullName+$extras),'pypandoc_binary==1.17')
    # Reinstall the reviewed app wheel on reruns even if version 4.0.0 already exists.
    Invoke-Checked $python @('-I','-m','pip','install','--no-deps','--force-reinstall',$wheel.FullName)
    Invoke-Checked $python @('-I','-c',"from importlib.metadata import distribution; from pathlib import Path; import shutil,sys; binary=Path(distribution('pypandoc_binary').locate_file('pypandoc/files/pandoc.exe')); assert binary.is_file(), 'Pandoc executable missing'; shutil.copy2(binary, Path(sys.prefix)/'Scripts'/'pandoc.exe')")
    Refresh-Book2SlidesPath -Venv $venv
    Invoke-Checked (Join-Path $venv 'Scripts\pandoc.exe') @('--version')
    Invoke-Checked $python @('-I','-m','pip','check')
    if ($WithVideo) {
        # Optional model download; only when explicitly selected.
        Invoke-Checked $python @('-I','-m','book2slides','video','--install-models')
    }
    Invoke-Checked $python @('-I',(Join-Path $PSScriptRoot 'test_windows_port.py'),'-v')
    Invoke-Checked $python @('-I',(Join-Path $PSScriptRoot 'windows-smoke.py'),(Join-Path $root "validation\$stamp"))

    foreach ($file in @('Launch-Book2Slides.cmd','launch-windows.ps1','launch-windows.py','tool-paths.ps1')) {
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination (Join-Path $root $file) -Force
    }
    $shell = New-Object -ComObject WScript.Shell
    foreach ($folder in @([Environment]::GetFolderPath('DesktopDirectory'),[Environment]::GetFolderPath('Programs'))) {
        if ($folder -and (Test-Path -LiteralPath $folder)) {
            $shortcut = $shell.CreateShortcut((Join-Path $folder 'Book2Slides 4.0.lnk'))
            $shortcut.TargetPath = Join-Path $root 'Launch-Book2Slides.cmd'
            $shortcut.WorkingDirectory = $root
            $shortcut.Description = 'Book2Slides 4.0 - textbook-to-course studio'
            $shortcut.Save()
        }
    }
    Write-Host "SUCCESS: installation and local rendering checks passed. Report: $log"
    if (-not $NoLaunch) { & (Join-Path $root 'launch-windows.ps1') }
} catch {
    $exitCode = 1
    Write-Host "INSTALLATION INCOMPLETE: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Log: $log"
} finally {
    Stop-Transcript | Out-Null
}
exit $exitCode
