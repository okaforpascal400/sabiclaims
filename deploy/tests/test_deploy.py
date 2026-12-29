"""The Cloud Run deployment: each image installs only its own dependency group,
deploy.sh fills in everything the service files leave to it, the agent runs as one
copy with CPU always on and the context layer beside it with no port, and no file
that holds a secret leaves the laptop."""

import re
import tomllib
from pathlib import Path

import pytest
import yaml

from agent import checkpoints
from backend import database

DEPLOY = Path(__file__).resolve().parents[1]
ROOT = DEPLOY.parent
GROUPS = {"backend": "server", "agent": "runtime", "context": "context"}


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize(("image", "group"), GROUPS.items())
def test_each_image_installs_only_its_own_group(image, group):
    groups = tomllib.loads(text(ROOT / "pyproject.toml"))["dependency-groups"]
    assert group in groups
    assert re.findall(r"uv sync .*", text(DEPLOY / f"{image}.Dockerfile")) == [
        f"uv sync --frozen --only-group {group} --no-install-project"
    ]


@pytest.mark.parametrize("service", ["agent", "backend"])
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


def test_the_agent_is_one_copy_always_working_with_the_context_layer_beside_it():
    template = yaml.safe_load(text(DEPLOY / "agent-service.yaml"))["spec"]["template"]
    annotations = template["metadata"]["annotations"]
    assert annotations["autoscaling.knative.dev/minScale"] == "1"
    assert annotations["autoscaling.knative.dev/maxScale"] == "1"
    assert annotations["run.googleapis.com/cpu-throttling"] == "false"
    agent, context = template["spec"]["containers"]
    assert (agent["name"], context["name"]) == ("agent", "context")
    cpus = [float(c["resources"]["limits"]["cpu"]) for c in (agent, context)]
    assert sum(cpus) == 1
    assert "ports" not in context


@pytest.mark.parametrize("ignore", [".dockerignore", ".gcloudignore"])
def test_no_secret_or_local_database_leaves_the_laptop(ignore):
    assert {".env", ".env.*", "*.db", "*.db-*"} <= set(text(ROOT / ignore).splitlines())
