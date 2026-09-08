# Genesis CLI wrapper (Windows PowerShell 5.1).
# Forwards all arguments to apps/cli/genesis.py (stdlib only, no deps).
python "$PSScriptRoot/../apps/cli/genesis.py" @args
exit $LASTEXITCODE
