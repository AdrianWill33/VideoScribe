$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
Set-Location -LiteralPath (Join-Path $PSScriptRoot '..')
if (Test-Path .lab/python) { throw 'Refusing to overwrite an existing build runtime.' }
[void](New-Item -ItemType Directory .lab -Force)
$url='https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.11.18%2B20261215-x86_64-pc-windows-msvc-install_only.tar.gz'
Invoke-WebRequest $url -OutFile .lab/python.tar.gz
if ((Get-FileHash .lab/python.tar.gz).Hash -ne '5a58e2f6b1dae96d8c6494b9d6452ef428498a6513a6097a157a6569f7aeb489') { throw 'Runtime hash mismatch.' }
tar.exe -xf .lab/python.tar.gz -C .lab
if ($LASTEXITCODE) { throw 'Could not extract runtime.' }
.\.lab\python\python.exe -m pip install --disable-pip-version-check --only-binary=:all: -r requirements-win311.lock --no-compile
if ($LASTEXITCODE) { throw 'Could not install runtime dependencies.' }
.\.lab\python\python.exe -m pip check
if ($LASTEXITCODE) { throw 'Runtime has an unmet dependency.' }
