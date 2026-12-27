"""Architecture boundary tests for the Day 1 module rules."""

import json
from pathlib import Path

from src.api.main import unhandled_error_handler

ROOT = Path(__file__).resolve().parents[2]


class TestModuleBoundaries:
    def test_agents_never_import_the_llm_package_or_api(self) -> None:
        for path in (ROOT / "src" / "agents").rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            assert "src.llm" not in text, path
            assert "src.api" not in text, path

    def test_api_never_imports_llm_package_or_infrastructure_internals(self) -> None:
        for path in (ROOT / "src" / "api").rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            assert "src.llm" not in text, path
            assert "src.infrastructure" not in text, path

    def test_prod_compose_injects_the_app_revision_key(self) -> None:
        compose = (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
        assert "APP_REVISION: ${IMAGE_TAG}" in compose
        assert "BUILD_SHA" not in compose

    def test_deploy_workflow_passes_deploy_path_and_does_not_redeploy_failed_tag(
        self,
    ) -> None:
        workflow = (ROOT / ".github" / "workflows" / "deploy.yml").read_text(
            encoding="utf-8"
        )
        assert "DEPLOY_PATH='$path' bash deploy/deploy.sh" in workflow
        assert "PREVIOUS_TAG" in workflow
        assert "UPDATE_PREVIOUS_REVISION='false'" in workflow
        assert "bash deploy/rollback.sh" not in workflow
        assert "packages: read" in workflow
        assert "docker login ghcr.io" in workflow
        assert "--password-stdin" in workflow

    def test_prod_compose_runs_idempotent_seed_ingestion_at_startup(self) -> None:
        compose = (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
        assert "python -m src.cli.ingest" in compose
        assert "SEED_INGEST_ON_START" in compose
        assert 'sh -c \'if [ "$${SEED_INGEST_ON_START:-true}" != "false" ];' in compose
        assert 'SEED_INGEST_ON_START: "${SEED_INGEST_ON_START:-true}"' in compose

    def test_production_uses_the_single_repository_env_file(self) -> None:
        compose = (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
        deploy_script = (ROOT / "deploy" / "deploy.sh").read_text(encoding="utf-8")
        check_env = (ROOT / "deploy" / "check-env.sh").read_text(encoding="utf-8")
        assert "env_file:\n      - .env\n" in compose
        assert ".env.production" not in compose
        assert "--env-file ${DEPLOY_PATH}/.env " in deploy_script
        assert ".env.production" not in deploy_script
        assert 'ENV_FILE="${1:-.env}"' in check_env
        assert ".env.production" not in check_env
        assert "CORS_ALLOWED_ORIGINS" in check_env

    def test_production_host_port_avoids_other_vps_projects(self) -> None:
        files = (
            ROOT / "docker-compose.prod.yml",
            ROOT / "deploy" / "nginx" / "retail-support-agent.conf",
            ROOT / "deploy" / "deploy.sh",
            ROOT / ".github" / "workflows" / "deploy.yml",
        )
        for path in files:
            text = path.read_text(encoding="utf-8")
            assert "18010" in text, path
            assert "18000" not in text, path

    def test_nginx_caps_media_uploads_and_rate_limits_media_route(self) -> None:
        site = (ROOT / "deploy" / "nginx" / "retail-support-agent.conf").read_text(
            encoding="utf-8"
        )
        zone = (ROOT / "deploy" / "nginx" / "rate-limit.conf").read_text(
            encoding="utf-8"
        )
        assert "client_max_body_size 2m;" in site
        assert "limit_req zone=media_zone" in site
        assert "zone=media_zone:10m" in zone
        assert "listen 443 ssl http2;" in site
        assert "http2 on;" not in site
        assert ".well-known/acme-challenge/" in site

    def test_dev_compose_sets_the_seed_ingest_flag_and_uvicorn_app_exists(
        self,
    ) -> None:
        compose = (ROOT / "docker-compose.dev.yml").read_text(encoding="utf-8")
        assert "SEED_INGEST_ON_START: ${SEED_INGEST_ON_START:-true}" in compose
        main_source = (ROOT / "src" / "api" / "main.py").read_text(encoding="utf-8")
        assert "app = create_app()" in main_source

    async def test_unhandled_errors_return_the_stable_internal_envelope(self) -> None:
        from starlette.requests import Request

        request = Request({"type": "http", "headers": [], "method": "GET", "path": "/"})
        response = await unhandled_error_handler(request, RuntimeError("boom"))
        assert response.status_code == 500
        payload = json.loads(bytes(response.body))
        assert payload["error"] == "internal_error"
