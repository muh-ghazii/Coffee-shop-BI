# Menjalankan black box testing dashboard di container Docker (Python 3.12 + library terkunci).
# Dipakai oleh Run Configuration PyCharm "Black box dashboard (Docker)".
# Interpreter lokal (.venv) TIDAK dipakai, karena requirements.txt dikunci untuk Python 3.12.
$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8   # agar tanda seperti "→" tampil benar
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Docker belum berjalan. Buka Docker Desktop, tunggu 'Engine running', lalu jalankan lagi."
    exit 1
}

Write-Host "Menyalakan database..."
cmd /c "docker compose up -d postgres >nul 2>&1"

Write-Host "Menjalankan black box testing (sekitar 30 detik)..."
# Lewat cmd agar pesan progres Docker (stderr) tidak tampil sebagai error merah PowerShell.
cmd /c "docker compose run --rm --no-deps -v ""${root}:/work"" -w /work -e PYTHONPATH=/work/src dashboard python scripts/blackbox_dashboard.py 2>&1" |
    Where-Object { "$_" -notmatch "ScriptRunContext|Container .* (Creating|Created|Starting|Started|Running)" }
exit $LASTEXITCODE
