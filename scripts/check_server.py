"""Validate the effective server Compose configuration without printing secrets."""

import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


def check(services):
    env = services["backend"]["environment"]
    db = services["database"]["environment"]
    api = urlsplit(services["frontend"]["build"]["args"]["NEXT_PUBLIC_API_BASE_URL"])
    errors = []
    if (
        not api.hostname
        or not re.fullmatch(r"[a-z0-9.-]+", api.hostname)
        or api.netloc.lower() != f"{api.hostname}:8000"
        or api.path
        or api.query
        or api.fragment
    ):
        errors.append("Set SERVER_HOST to a hostname or IPv4 address without scheme or port.")
    if env.get("CORS_ORIGINS") != json.dumps([f"http://{api.hostname}:3000"]):
        errors.append("PUBLIC_FRONTEND_ORIGIN must match http://SERVER_HOST:3000.")
    if env.get("API_V1_PREFIX", "/api/v1") != "/api/v1":
        errors.append("API_V1_PREFIX must be /api/v1 for this frontend.")
    secret = env.get("JWT_SECRET_KEY", "")
    if len(secret) < 32 or secret.startswith(("replace-", "development-only")):
        errors.append("Set a random JWT_SECRET_KEY of at least 32 characters in backend/.env.")
    password = db["POSTGRES_PASSWORD"]
    if password.startswith("replace-") or not password:
        errors.append("Set a random POSTGRES_PASSWORD in server.env.")
    if not all(re.fullmatch(r"[A-Za-z0-9._~-]+", value) for value in db.values()):
        errors.append("Use URL-safe PostgreSQL credentials in server.env.")
    if env.get("OFFLINE_MODE", "").lower() in ("1", "true", "yes", "on"):
        errors.append("Disable OFFLINE_MODE for the server.")
    return errors


def main():
    compose = ROOT / "infrastructure/compose"
    try:
        result = subprocess.run(
            [
                "docker",
                "compose",
                "--env-file",
                str(compose / "server.env"),
                "-f",
                str(compose / "docker-compose.server.yml"),
                "config",
                "--format",
                "json",
            ],
            cwd=ROOT,
            capture_output=True,
            check=True,
            timeout=30,
        )
        errors = check(json.loads(result.stdout)["services"])
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        print("Cannot validate Compose. Check Docker Compose v2, server.env and backend/.env.")
        return 1
    for error in errors:
        print(error)
    if errors:
        return 1
    print("Server configuration OK. Runtime services were not contacted.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
