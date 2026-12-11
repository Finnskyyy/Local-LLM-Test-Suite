$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Check-Setup { if ($LASTEXITCODE -ne 0) { throw "Setup fehlgeschlagen (Exit $LASTEXITCODE)." } }
if (!(Test-Path '.venv/Scripts/python.exe')) {
    uv venv --python 3.11 .venv
    Check-Setup
}
uv pip install --python .venv/Scripts/python.exe 'lm_eval[ifeval]==0.4.13' 'requests>=2.32,<3' 'pyarrow==26.0.1' huggingface_hub scikit-learn
Check-Setup
if (!(Test-Path '.cache/benchy-env/Scripts/python.exe')) {
    uv venv --python 3.11 .cache/benchy-env
    Check-Setup
}
uv pip install --python .cache/benchy-env/Scripts/python.exe llama-benchy==0.4.0
Check-Setup
wsl -e bash -lc 'set -e; dir="$HOME/.local/share/lllm-bench/swe"; test -x "$dir/bin/python" || uv venv --python python3 "$dir"; uv pip install --python "$dir/bin/python" swebench==4.1.0; docker version --format "{{.Server.Version}}"'
Check-Setup
wsl -e docker build -t lllm-livecode:28fef95 ./grader
Check-Setup

