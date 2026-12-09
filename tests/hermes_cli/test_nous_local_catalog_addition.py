"""Local Nous additions survive remote catalog refreshes and offline fallback."""
import pytest

from hermes_cli import model_catalog, models


@pytest.mark.parametrize("remote", [["existing/model"], None, ["nvidia/nemotron-3.5-super-vl"], [f"existing/model-{i}" for i in range(60)]])
def test_local_nemotron_preserves_catalog_and_is_unique(monkeypatch, remote):
    monkeypatch.setattr(model_catalog, "get_curated_nous_models", lambda: remote)
    monkeypatch.setitem(models._PROVIDER_MODELS, "nous", ["fallback/model"])
    result = models.get_curated_nous_model_ids()
    expected = remote or ["fallback/model"]
    local_model = "nvidia/nemotron-3.5-super-vl"
    assert result[0] == local_model
    assert result[1:] == [m for m in expected if m != local_model]
    assert result.count("nvidia/nemotron-3.5-super-vl") == 1
    assert len(result) == len(set(expected) | {"nvidia/nemotron-3.5-super-vl"})
