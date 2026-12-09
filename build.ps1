# Build dist\firestone_clicker.exe: .\build.ps1
. "$PSScriptRoot\env.ps1"
Set-Location $PSScriptRoot
uv run pyinstaller --onefile --name firestone_clicker `
  --distpath dist --workpath "$PSScriptRoot\.tools\build" --specpath "$PSScriptRoot\.tools\build" `
  --add-data "$PSScriptRoot\input_data\currencies;input_data\currencies" `
  --add-data "$PSScriptRoot\input_data\oracle;input_data\oracle" `
  --add-data "$PSScriptRoot\input_data\detection;input_data\detection" `
  --add-data "$PSScriptRoot\config;config" `
  src\main.py
# The exe reads config\ next to itself and only seeds it when missing; keep the dist copy in sync with the project.
New-Item -ItemType Directory -Force dist\config | Out-Null
Copy-Item config\navigation.toml dist\config\navigation.toml -Force
