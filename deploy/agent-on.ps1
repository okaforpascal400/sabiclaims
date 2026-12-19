# Keeps one copy of the agent running, CPU always on, ready for a dispatch:
# about $0.07-0.10 an hour (docs/PLAN_CLOUD_RUN.md). Turn it off after.
& "$PSScriptRoot\agent-scale.ps1" -MinInstances 1
