Book2Slides 4.0 - Windows x64 PREVIEW
====================================

Requirements: 64-bit Windows 10/11 on an Intel or AMD processor, internet,
Windows Package Manager (winget / Microsoft's App Installer), permission
to install dependencies, and several GB of free disk space.
This is a bootstrap installer, not an offline MSI or a signed EXE.

QUICK START
1. Extract the entire ZIP into a normal folder (not inside the ZIP preview).
2. Close Book2Slides if it is already running, then double-click
   Install-Book2Slides.cmd.
3. Approve any genuine Windows package installer or UAC prompts you choose.
   Do not change system execution policy or disable antivirus.
4. Wait for the setup to say SUCCESS. It launches Book2Slides and adds
   desktop and Start menu shortcuts.
5. If installation fails, keep the log and send it to us. Rerun the installer
   after resolving the reported problem. Do not delete your existing projects.

Setup installs a private Python virtual environment and a pinned Pandoc.
It detects existing Microsoft Visual C++ runtime, Python 3.12 x64, Git,
Quarto, LibreOffice, Poppler,
FFmpeg and TeX; installs missing components with WinGet; and uses
Quarto's TinyTeX installer if no pdflatex is found. This may take a while.
It leaves other Python environments alone. Setup uses the current-user
Windows Credential Manager for optional API key storage. API keys are not
requested by the installer. No cloud AI calls are made during validation.

Optional local features (run these in Command Prompt in the extracted folder):
  Install-Book2Slides.cmd -WithOllama
  Install-Book2Slides.cmd -WithVideo
  Install-Book2Slides.cmd -WithVideo -WithOllama
Kokoro narration model downloads occur only when -WithVideo is requested.
Ollama models are not automatically downloaded. Native SlideStudio
integration is not certified on Windows.
For an install without opening the GUI:
  Install-Book2Slides.cmd -NoLaunch

Install location:
  %LOCALAPPDATA%\Book2Slides\4.0-windows
Logs:
  %LOCALAPPDATA%\Book2Slides\4.0-windows\logs
Actual smoke-test outputs:
  %LOCALAPPDATA%\Book2Slides\4.0-windows\validation

VALIDATION
Setup checks Python dependencies, native course locking, dummy credential
storage and deletion, the bundled textbook reader, desktop startup,
Pandoc and Quarto PowerPoint/Beamer/Reveal.js exports, a mathematical
equation, a synthetic figure, notes and rendered LibreOffice/Poppler
previews. It reports failure if a required check fails. Reveal.js browser
playback and the complete 500-page textbook still require manual testing.

This preview is a Windows adaptation of merged Book2Slides 4.0 (31e3625).
The changes have NOT been published to GitHub. No textbook, user project,
key, generated slides or model weights are in the package. The code
and regression tests were built/tested on Linux; real Windows installation,
WinGet, PowerShell, UAC, Qt, exports and the native credential vault
have not been run on a Windows computer. The installer includes checks
to perform these operations on the target machine.

If the installer is blocked by organizational policy, ask your IT
administrator. The .cmd only sets the PowerShell policy for its own process,
not the machine or your user account.

Official dependency references:
 https://learn.microsoft.com/en-us/windows/package-manager/winget/install
 https://quarto.org/docs/getting-started/installation.html
 https://quarto.org/docs/output-formats/pdf-engine.html
 https://pypi.org/project/pypandoc-binary/1.17/
