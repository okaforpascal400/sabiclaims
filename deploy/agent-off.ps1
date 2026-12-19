# Lets the agent scale to zero, so it costs nothing while idle. Start no
# dispatch while it's off: a copy started by a request can be stopped once
# requests end, mid-run (docs/PLAN_CLOUD_RUN.md).
& "$PSScriptRoot\agent-scale.ps1" -MinInstances 0
