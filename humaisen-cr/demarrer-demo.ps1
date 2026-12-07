param([int]$Port = 8010)
$ErrorActionPreference = 'Stop'
$racineProjet = Split-Path -Parent $PSScriptRoot
$pythonProjet = Join-Path $racineProjet '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonProjet)) {
    throw 'Installer les dépendances avec les commandes du README avant de lancer la démonstration.'
}
$env:DJANGO_SETTINGS_MODULE = 'compte_rendu.settings'
$env:DJANGO_DEBUG = '1'
$env:CR_SERVICES_MODE = 'demo'
$env:CR_SQLITE_PATH = Join-Path $PSScriptRoot 'demo.sqlite3'
$env:POSTGRES_DB = ''
$env:PYTHONUTF8 = '1'
Push-Location (Join-Path $racineProjet 'pipeline-audio\backend')
try {
    & $pythonProjet manage.py migrate --noinput
    if ($LASTEXITCODE -ne 0) { throw 'Création des tables impossible.' }
    & $pythonProjet manage.py preparer_demo_cr
    if ($LASTEXITCODE -ne 0) { throw 'Préparation de la consultation fictive impossible.' }
    Write-Host "Ouvrir http://127.0.0.1:$Port/comptes-rendus/"
    & $pythonProjet manage.py runserver "127.0.0.1:$Port" --noreload
} finally {
    Pop-Location
}
