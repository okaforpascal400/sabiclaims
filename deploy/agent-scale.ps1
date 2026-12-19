# Sets how many copies of the agent's Cloud Run service stay running: 1 keeps it
# on, ready for a dispatch, and 0 lets it scale to zero, costing nothing while
# idle. agent-on.ps1 and agent-off.ps1 call it; it refuses unless gcloud's
# active configuration is undercover and its project undercover-live-pascal.
param(
    [Parameter(Mandatory)]
    [ValidateSet(0, 1)]
    [int]$MinInstances
)
$ErrorActionPreference = 'Stop'

$Project = 'undercover-live-pascal'
$Configuration = 'undercover'
$Region = 'europe-west3'
$Service = 'undercover-agent'

$active = gcloud config configurations list --filter=is_active:true --format='value(name)'
$project = gcloud config get-value project 2>$null
if ($active -ne $Configuration) {
    throw "The active gcloud configuration is '$active', not '$Configuration'"
}
if ($project -ne $Project) {
    throw "The active project is '$project', not '$Project'"
}

gcloud run services update $Service --project=$Project --region=$Region --min-instances=$MinInstances
if ($LASTEXITCODE -ne 0) {
    throw "gcloud couldn't set the agent's minimum to $MinInstances"
}
$now = gcloud run services describe $Service --project=$Project --region=$Region `
    --format="value(spec.template.metadata.annotations['autoscaling.knative.dev/minScale'])"
Write-Output "The agent's minimum copies: $(if ($now) { $now } else { 0 })"
