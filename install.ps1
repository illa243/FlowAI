$ErrorActionPreference = "Stop"

$flowaiRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvPath = Join-Path $flowaiRoot ".venv"
$pythonPath = Join-Path $venvPath "Scripts\python.exe"

if (-not (Test-Path -LiteralPath $pythonPath)) {
    Write-Host "Creating an isolated Python environment..."
    python -m venv $venvPath
    if ($LASTEXITCODE -ne 0) { throw "Python could not create the virtual environment." }
}

Write-Host "Installing FlowAI and dependencies..."
& $pythonPath -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { Write-Warning "Could not upgrade pip. Using the installed version." }
& $pythonPath -m pip install -e $flowaiRoot
if ($LASTEXITCODE -ne 0) { throw "Could not install FlowAI and its dependencies." }

Write-Host "Creating the FlowAI shortcut..."
$pythonwPath = Join-Path $venvPath "Scripts\pythonw.exe"
$iconDirectory = Join-Path $env:LOCALAPPDATA "FlowAI\assets"
$iconPath = Join-Path $iconDirectory "FlowAI.ico"
New-Item -ItemType Directory -Force -Path $iconDirectory | Out-Null
& $pythonPath -m flowai.ui.branding $iconPath
if ($LASTEXITCODE -ne 0) { throw "Could not generate the FlowAI icon." }
$programs = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
New-Item -ItemType Directory -Force -Path $programs | Out-Null
$targets = @(
    (Join-Path $flowaiRoot "FlowAI.lnk"),
    (Join-Path $programs "FlowAI.lnk")
)
$shell = New-Object -ComObject WScript.Shell
foreach ($shortcutPath in $targets) {
    $shortcut = $shell.CreateShortcut($shortcutPath)
    $shortcut.TargetPath = $pythonwPath
    $shortcut.Arguments = "-m flowai"
    $shortcut.WorkingDirectory = $flowaiRoot
    $shortcut.WindowStyle = 7
    $shortcut.Description = "FlowAI"
    $shortcut.IconLocation = "$iconPath,0"
    $shortcut.Save()
}

$startMenuShortcut = Join-Path $programs "FlowAI.lnk"
& $pythonPath -m flowai.ui.branding --set-app-id $startMenuShortcut "FlowAI.Desktop"
if ($LASTEXITCODE -ne 0) { Write-Warning "Could not set the app ID for Start menu notifications." }

Write-Host ""
Write-Host "FlowAI is installed. Launch FlowAI.lnk or start-flowai.cmd"
