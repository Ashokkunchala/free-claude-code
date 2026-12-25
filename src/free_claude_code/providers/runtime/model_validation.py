"""Warn when a configured model is missing from its provider's model list.

A wrong or doubled model id otherwise surfaces as a dead turn with a provider
error. Checking the id against the catalog that FCC already discovered turns
that into one clear line naming the provider and the id.
"""

from loguru import logger

from free_claude_code.application.ports import ModelCatalogSnapshot
from free_claude_code.config.model_refs import configured_chat_model_refs
from free_claude_code.config.settings import Settings


def unknown_configured_models(
    settings: Settings, snapshot: ModelCatalogSnapshot
) -> tuple[str, ...]:
    """Return one message per configured model its provider does not offer.

    Providers that returned no models in the snapshot are skipped, so an
    unreachable or unlisted provider never produces a false warning about a
    model that is fine.
    """
    listed_providers = {info.model_id.split("/", 1)[0] for info in snapshot.model_infos}
    messages: list[str] = []
    for ref in configured_chat_model_refs(settings):
        if ref.provider_id not in listed_providers:
            continue
        if snapshot.cached_model_info(ref.provider_id, ref.model_id) is not None:
            continue
        messages.append(
            f"{ref.model_ref} is not offered by {ref.provider_id}. Check the model "
            f"name in Admin: {ref.provider_id} will reject turns that use it."
        )
    return tuple(messages)


def warn_unknown_configured_models(
    settings: Settings, snapshot: ModelCatalogSnapshot
) -> tuple[str, ...]:
    """Log one warning per configured model the provider does not offer."""
    messages = unknown_configured_models(settings, snapshot)
    for message in messages:
        logger.warning(message)
    return messages
