from pathlib import Path

ROOT = Path(__file__).parent.parent


def lines(name):
    return [l.strip() for l in (ROOT / name).read_text().splitlines()]


def test_dockerfile_and_compose_exist():
    assert (ROOT / "Dockerfile").is_file()
    assert (ROOT / "compose.yaml").is_file()


def test_env_file_excluded_from_git_and_image():
    assert ".env" in lines(".gitignore")
    assert ".env" in lines(".dockerignore")


def test_compose_settings():
    text = (ROOT / "compose.yaml").read_text()
    assert "restart: unless-stopped" in text
    assert "env_file: .env" in text
    assert "linux/arm/v7" in text
    assert "container_name: deco-dashboard" in text


def test_dockerfile_settings():
    text = (ROOT / "Dockerfile").read_text()
    assert "FROM python:3.11-slim-bookworm" in text
    assert "piwheels.org/simple" in text
    assert "USER app" in text


def test_usage_data_volume_and_ignores():
    compose = (ROOT / "compose.yaml").read_text()
    assert "deco-data:/data" in compose and "\nvolumes:\n  deco-data:" in compose
    docker = (ROOT / "Dockerfile").read_text()
    assert "chown app /data" in docker and "ENV DATA_DIR=/data" in docker
    assert "data/" in lines(".gitignore") and "data" in lines(".dockerignore")
