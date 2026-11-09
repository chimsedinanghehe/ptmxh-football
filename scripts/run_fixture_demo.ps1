$ErrorActionPreference = "Stop"
$env:PYTHONPATH = if ($env:PYTHONPATH) { "$env:PYTHONPATH;src" } else { "src" }
python -m football_kg.cli demo fixture --output outputs/demo

