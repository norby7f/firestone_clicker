# Run the app from source: .\run.ps1
. "$PSScriptRoot\env.ps1"
uv run python "$PSScriptRoot\src\main.py" @args
