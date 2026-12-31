"""The Cloud Run deployment: each image installs only its own dependency group, and
deploy.sh fills in everything the service files leave to it. The agent runs as one copy
with CPU always on, with two sidecars with no port: the context layer, and the handlers'
Copilot, which has neither key to the app. The backend may read the agent's service and
no other. The demo's Copilot is private, billed only for requests and holds one secret.
No file that holds a secret leaves the laptop."""

import re
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

from agent import checkpoints, forwarding
from agent.copilot import demo
from agent.copilot.entrypoint import CREDENTIALS
from backend import copilot_service, copilot_switch, database, demo_copilot

DEPLOY = Path(__file__).resolve().parents[1]
ROOT = DEPLOY.parent
GROUPS = {"backend": "server", "agent": "runtime", "context": "context"}


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def template_of(service: str) -> dict:
    service_file = yaml.safe_load(text(DEPLOY / f"{service}-service.yaml"))
    return service_file["spec"]["template"]


def values_of(container: dict) -> dict[str, str | None]:
    """A container's settings, each with its value, or none for a secret."""
    return {each["name"]: each.get("value") for each in container.get("env", [])}


def settings_of(container: dict) -> dict[str, str | None]:
    """A container's settings, each with the secret it's read from, if any."""
    return {
        each["name"]: each.get("valueFrom", {}).get("secretKeyRef", {}).get("name")
        for each in container.get("env", [])
    }


@pytest.mark.parametrize(("image", "group"), GROUPS.items())
def test_each_image_installs_only_its_own_group(image, group):
    groups = tomllib.loads(text(ROOT / "pyproject.toml"))["dependency-groups"]
    assert group in groups
    assert re.findall(r"uv sync .*", text(DEPLOY / f"{image}.Dockerfile")) == [
        f"uv sync --frozen --only-group {group} --no-install-project"
    ]


@pytest.mark.parametrize("service", ["agent", "demo-copilot", "backend"])
def test_deploy_sh_fills_in_everything_a_service_file_leaves_to_it(service):
    filled_in = re.search(r"FILLED_IN=\(([^)]*)\)", text(DEPLOY / "deploy.sh"))
    assert filled_in is not None
    left = set(re.findall(r"\$\{(\w+)\}", text(DEPLOY / f"{service}-service.yaml")))
    assert left <= set(filled_in.group(1).split())


def test_the_project_deploy_sh_deploys_is_the_one_the_laptop_is_refused():
    live = re.findall(r"^LIVE_SUPABASE_URL=(.*)$", text(DEPLOY / "deploy.sh"), re.M)
    assert live == [f"https://{database.LIVE_PROJECT}.supabase.co"]
    assert checkpoints.LIVE_PROJECT == database.LIVE_PROJECT


def test_deploy_sh_checks_the_supabase_address_before_anything_else():
    calls = re.findall(r"^check_\w+$", text(DEPLOY / "deploy.sh"), re.M)
    assert calls == ["check_supabase", "check_gcloud", "check_inputs"]


def test_the_agent_is_one_copy_always_working_with_its_two_sidecars():
    template = template_of("agent")
    annotations = template["metadata"]["annotations"]
    assert annotations["autoscaling.knative.dev/minScale"] == "1"
    assert annotations["autoscaling.knative.dev/maxScale"] == "1"
    assert annotations["run.googleapis.com/cpu-throttling"] == "false"
    containers = template["spec"]["containers"]
    assert [each["name"] for each in containers] == ["agent", "copilot", "context"]
    assert sum(float(c["resources"]["limits"]["cpu"]) for c in containers) == 1
    assert [each["name"] for each in containers if "ports" in each] == ["agent"]


def test_the_handlers_copilot_holds_its_two_secrets_and_no_key_to_the_app():
    agent, copilot, context = template_of("agent")["spec"]["containers"]
    settings = settings_of(copilot)
    assert settings == {
        "UNDERCOVER_API": None,
        "DATABASE_URL": "undercover-agent-database-url",
        "OPENROUTER_API_KEY": "undercover-openrouter-api-key",
    }
    assert {name for name, secret in settings.items() if secret} == set(CREDENTIALS)
    assert settings_of(context) == {}
    assert values_of(copilot)["UNDERCOVER_API"] == "${BACKEND_URL}"
    assert copilot["image"] == agent["image"]


def test_the_handlers_copilot_listens_only_where_the_agent_forwards_to():
    _, copilot, _ = template_of("agent")["spec"]["containers"]
    at = urlsplit(forwarding.COPILOT)
    assert copilot["command"] == ["uvicorn"]
    assert copilot["args"] == [
        "agent.copilot.entrypoint:app",
        *("--host", at.hostname),
        *("--port", str(at.port)),
    ]


def test_the_backend_reaches_the_copilot_behind_the_agent_and_knows_when_its_off():
    [backend] = template_of("backend")["spec"]["containers"]
    given = values_of(backend)
    assert given[copilot_service.COPILOT] == "${AGENT_URL}/copilot"
    assert given[copilot_switch.SERVICE] == "${AGENT_FULL_NAME}"
    full_name = '"projects/$PROJECT/locations/$REGION/services/$AGENT"'
    assert f"\nAGENT_FULL_NAME={full_name}\n" in text(DEPLOY / "deploy.sh")


def test_the_backend_may_only_read_the_agents_service():
    script = text(DEPLOY / "deploy.sh")
    [to_read] = re.findall(
        r"^let_the_backend_read_the_agent\(\) \{\n(.*?)^\}", script, re.M | re.S
    )
    assert to_read.split()[4] == '"$AGENT"'
    assert '--member="serviceAccount:$BACKEND_ACCOUNT"' in to_read
    assert sorted(re.findall(r"--role=(\S+)", script)) == [
        "roles/cloudtasks.enqueuer",
        "roles/iam.serviceAccountUser",
        "roles/run.invoker",
        "roles/run.viewer",
        "roles/secretmanager.secretAccessor",
    ]
    assert "gcloud projects add-iam-policy-binding" not in script
    steps = re.findall(r"^(?:deploy_service .*|let_the_backend\w+)$", script, re.M)
    assert steps[:2] == [
        'deploy_service "$AGENT_SERVICE" allUsers',
        "let_the_backend_read_the_agent",
    ]
    assert steps[-1].startswith('deploy_service "$BACKEND_SERVICE"')


def test_the_demos_copilot_costs_nothing_between_requests_and_runs_one_copy():
    template = template_of("demo-copilot")
    annotations = template["metadata"]["annotations"]
    assert annotations["autoscaling.knative.dev/minScale"] == "0"
    assert annotations["autoscaling.knative.dev/maxScale"] == "1"
    assert annotations["run.googleapis.com/cpu-throttling"] == "true"
    assert template["spec"]["containerConcurrency"] == demo_copilot.AT_ONCE
    assert template["spec"]["timeoutSeconds"] == demo_copilot.TURN_SECONDS


def test_the_demos_copilot_holds_its_own_key_and_nothing_else():
    copilot, context = template_of("demo-copilot")["spec"]["containers"]
    assert settings_of(copilot) == {
        "UNDERCOVER_API": None,
        demo.KEY: "undercover-demo-openrouter-key",
    }
    assert copilot["args"][0] == "agent.copilot.demo:app"
    assert settings_of(context) == {}
    assert "ports" not in context


def test_the_backend_is_told_where_the_demos_copilot_and_its_queue_are():
    [backend] = template_of("backend")["spec"]["containers"]
    settings = settings_of(backend)
    named = {demo_copilot.COPILOT, demo_copilot.QUEUE, demo_copilot.QUEUE_ACCOUNT}
    assert named <= set(settings)
    assert demo.KEY not in settings


def test_only_the_queues_account_may_call_the_demos_copilot():
    script = text(DEPLOY / "deploy.sh")
    callers = dict(re.findall(r'^deploy_service "\$(\w+)" (.+)$', script, re.M))
    assert callers == {
        "AGENT_SERVICE": "allUsers",
        "DEMO_COPILOT_SERVICE": '"serviceAccount:$DEMO_QUEUE_ACCOUNT"',
        "BACKEND_SERVICE": "allUsers",
    }
    assert f"--max-concurrent-dispatches={demo_copilot.AT_ONCE} " in script


@pytest.mark.parametrize("ignore", [".dockerignore", ".gcloudignore"])
def test_no_secret_or_local_database_leaves_the_laptop(ignore):
    assert {".env", ".env.*", "*.db", "*.db-*"} <= set(text(ROOT / ignore).splitlines())
