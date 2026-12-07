$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    python tools/build_songs.py
    if ($LASTEXITCODE -ne 0) { throw 'Song build failed' }
    python tools/build_film.py @args
    if ($LASTEXITCODE -ne 0) { throw 'Film build failed' }
} finally { Pop-Location }
