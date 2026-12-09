# Dot-source to scope uv to this folder:  . .\env.ps1
$root = $PSScriptRoot
$env:UV_PYTHON_INSTALL_DIR = "$root\.tools\python"
$env:UV_CACHE_DIR          = "$root\.tools\cache"
$env:UV_PROJECT_ENVIRONMENT = "$root\.venv"
$env:UV_PYTHON_PREFERENCE  = "only-managed"
$env:Path = "$root\.tools;$env:Path"
