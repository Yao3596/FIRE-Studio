$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $studioPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    New-Item -ItemType Directory -Force -Path build | Out-Null
    @'
import sys
sys.path.insert(0, "src")
from fire100_inspector.studio import QApplication, icon
app = QApplication([])
if not icon("fire", "#ffda63", 128).pixmap(256,256).save("build/fire.ico", "ICO"):
    raise RuntimeError("Cannot create icon")
'@ | & $studioPython -B -
    if ($LASTEXITCODE) { throw 'Icon generation failed' }
    $guide = Join-Path $PSScriptRoot 'docs\FIRE-100-guide.pdf'
    $animation = Join-Path $PSScriptRoot 'src\fire100_inspector\silver-fire.gif'
    $resources = @('--add-data', "$animation;fire100_inspector")
    $resources += @('--add-data', "$guide;fire100_inspector")
    & $studioPython -B -m PyInstaller @resources --noconfirm --windowed --onefile --noupx --paths src --specpath build --icon "$PSScriptRoot\build\fire.ico" --name "FIRE Studio 0.7.4" --log-level WARN studio.pyw
    if ($LASTEXITCODE) { throw 'Build failed' }
    Get-Item -LiteralPath 'dist\FIRE Studio 0.7.4.exe' | Select-Object FullName,Length
} finally {
    Pop-Location
}
