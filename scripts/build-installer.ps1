# Construit l'installateur Windows final (NSIS) via electron-builder.
# Suppose que le backend a deja ete fige (voir build-backend.ps1).

$ErrorActionPreference = "Stop"
$electron = Join-Path $PSScriptRoot "..\electron"
Set-Location $electron

Remove-Item Env:\ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue
npx electron-builder

Write-Output "Installateur : $(Join-Path $PSScriptRoot '..\dist')"
