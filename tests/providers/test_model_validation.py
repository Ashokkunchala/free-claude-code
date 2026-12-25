"""Configured model ids are checked against the provider catalog FCC discovered."""

from types import SimpleNamespace

from free_claude_code.application.model_metadata import ProviderModelInfo
from free_claude_code.providers.runtime.model_validation import (
    unknown_configured_models,
)


def _settings(**overrides):
    base = {
        "model": "open_router/moonshotai/kimi-k2.6:free",
        "model_fable": None,
        "model_opus": None,
        "model_sonnet": None,
        "model_haiku": None,
        "model_fallbacks": (),
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _snapshot(model_ids, providers_without_models=()):
    infos = tuple(ProviderModelInfo(model_id=model_id) for model_id in model_ids)

    def cached_model_info(provider_id, model_id):
        prefixed = f"{provider_id}/{model_id}"
        return next((i for i in infos if i.model_id == prefixed), None)

    return SimpleNamespace(
        model_infos=infos,
        cached_model_info=cached_model_info,
        providers_without_models=providers_without_models,
    )


def test_known_model_produces_no_warning():
    snapshot = _snapshot(["open_router/moonshotai/kimi-k2.6:free"])

    assert unknown_configured_models(_settings(), snapshot) == ()


def test_doubled_prefix_is_reported_with_provider_and_id():
    settings = _settings(model="gemini/models/gemini-3.8-flash")
    snapshot = _snapshot(["gemini/gemini-3.8-flash"])

    messages = unknown_configured_models(settings, snapshot)

    assert len(messages) == 1
    assert "gemini/models/gemini-3.8-flash" in messages[0]
    assert "gemini" in messages[0]
    assert "reject" in messages[0]


def test_provider_that_listed_nothing_is_skipped():
    """An unreachable provider must not produce a false warning."""
    settings = _settings(model="gemini/gemini-3.8-flash")
    snapshot = _snapshot(["open_router/moonshotai/kimi-k2.6:free"])

    assert unknown_configured_models(settings, snapshot) == ()


def test_every_configured_role_is_checked():
    settings = _settings(
        model="open_router/moonshotai/kimi-k2.6:free",
        model_haiku="open_router/typo/model:free",
        model_fallbacks=("open_router/another/typo:free",),
    )
    snapshot = _snapshot(["open_router/moonshotai/kimi-k2.6:free"])

    messages = unknown_configured_models(settings, snapshot)

    assert len(messages) == 2
    assert any("typo/model" in message for message in messages)
    assert any("another/typo" in message for message in messages)
