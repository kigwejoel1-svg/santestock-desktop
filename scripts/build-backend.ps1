# Reconstruit le backend Django fige (collectstatic + PyInstaller).
# A executer depuis n'importe quel dossier ; utilise le venv de build existant.

$ErrorActionPreference = "Stop"
$backend = Join-Path $PSScriptRoot "..\backend"
Set-Location $backend

Remove-Item build -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item dist -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item run_desktop_server.spec -ErrorAction SilentlyContinue

$env:DJANGO_SETTINGS_MODULE = "gestion_stock.settings_desktop"
& ".\.venv-build\Scripts\python.exe" manage.py collectstatic --noinput

& ".\.venv-build\Scripts\pyinstaller.exe" --name run_desktop_server --onedir --noconsole `
  --collect-submodules django --collect-submodules stock.migrations --collect-submodules whitenoise `
  --add-data "staticfiles;staticfiles" --add-data "stock\templates;stock\templates" `
  --add-data "db_seed.sqlite3;." `
  run_desktop_server.py

Write-Output "Backend fige : $backend\dist\run_desktop_server\run_desktop_server.exe"
