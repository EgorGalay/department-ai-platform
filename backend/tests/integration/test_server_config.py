import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.skipif(not shutil.which("docker"), reason="Docker Compose required")
def test_server_preflight(tmp_path, monkeypatch):
    for key in (
        "SERVER_HOST",
        "PUBLIC_FRONTEND_ORIGIN",
        "POSTGRES_PASSWORD",
        "POSTGRES_DB",
        "POSTGRES_USER",
        "COMPOSE_FILE",
    ):
        monkeypatch.delenv(key, raising=False)
    compose = tmp_path / "infrastructure/compose"
    compose.mkdir(parents=True)
    (tmp_path / "backend").mkdir()
    (tmp_path / "frontend").mkdir()
    (tmp_path / "scripts").mkdir()
    script = Path(shutil.copy(ROOT / "scripts/check_server.py", tmp_path / "scripts"))
    source = ROOT / "infrastructure/compose"
    config = shutil.copy(source / "docker-compose.server.yml", compose)
    server = compose / "server.env"
    backend = tmp_path / "backend/.env"
    shutil.copy(ROOT / "backend/.env.example", backend)
    shutil.copy(source / "server.env.example", server)

    def run():
        return subprocess.run([sys.executable, str(script)], capture_output=True, text=True)

    invalid = run()
    assert invalid.returncode == 1
    assert "JWT_SECRET_KEY" in invalid.stdout and "POSTGRES_PASSWORD" in invalid.stdout
    secret = "private-test-only-" * 3
    backend.write_text("JWT_SECRET_KEY=" + secret)
    server.write_text(server.read_text().replace("replace-with-a-hex-secret", "a" * 48))
    good = run()
    assert good.returncode == 0, good.stdout
    assert secret not in good.stdout + good.stderr
    services = json.loads(
        subprocess.check_output(
            [
                "docker",
                "compose",
                "--env-file",
                str(server),
                "-f",
                config,
                "config",
                "--format",
                "json",
            ]
        )
    )["services"]
    assert services["backend"]["environment"]["ENVIRONMENT"] == "production"
    assert "/api/v1/ready" in services["backend"]["healthcheck"]["test"][-1]
    assert services["frontend"]["depends_on"]["backend"]["condition"] == "service_healthy"
    for service in services.values():
        assert service["logging"]["options"]["max-size"] == "10m"
    server.write_text(server.read_text().replace(":3000", ":3001"))
    bad = run()
    assert bad.returncode == 1 and "PUBLIC_FRONTEND_ORIGIN" in bad.stdout
    assert secret not in bad.stdout + bad.stderr
