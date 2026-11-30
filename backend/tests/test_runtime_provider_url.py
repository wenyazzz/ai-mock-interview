import pytest

from app.core.config import settings
from app.core.errors import AppError
from app.core.urls import runtime_provider_url
from app.integrations.speech.realtime import realtime_url


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]"])
def test_docker_maps_loopback_and_preserves_provider_path(host, monkeypatch):
    monkeypatch.setattr(settings, "docker_host_gateway", "host.docker.internal")
    assert runtime_provider_url(f"http://{host}:3425/v1/models?format=json") == "http://host.docker.internal:3425/v1/models?format=json"


def test_host_development_and_remote_providers_keep_saved_addresses(monkeypatch):
    monkeypatch.setattr(settings, "docker_host_gateway", "")
    original = "http://127.0.0.1:3425/v1"
    assert runtime_provider_url(original) == original
    monkeypatch.setattr(settings, "docker_host_gateway", "host.docker.internal")
    for url in ("https://api.example.com/v1", "http://ollama:11434/v1", "http://localhost.example.com/v1"):
        assert runtime_provider_url(url) == url


@pytest.mark.parametrize("url", ["http://user:secret@localhost:3425/v1", "ftp://localhost/file", "http://localhost:bad", "http://localhost/ bad", "http://localhost\\evil/v1"])
def test_gateway_mapping_cannot_bypass_url_validation(url, monkeypatch):
    monkeypatch.setattr(settings, "docker_host_gateway", "host.docker.internal")
    with pytest.raises(AppError) as error:
        runtime_provider_url(url)
    assert error.value.status_code == 422


def test_realtime_uses_host_gateway_after_validating_base_url(monkeypatch):
    monkeypatch.setattr(settings, "docker_host_gateway", "host.docker.internal")
    assert realtime_url("http://127.0.0.1:3425/v1") == "ws://host.docker.internal:3425/v1/realtime?intent=transcription"
    with pytest.raises(AppError):
        realtime_url("http://localhost:3425/v1?unexpected=true")
