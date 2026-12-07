"""Compatibility layer for Telegram rich-message blocks in getUpdates.

Some Bot API responses include a RichBlock of type ``buttons`` which certain
aiogram builds reject with ``union_tag_invalid``. A single invalid message
otherwise prevents polling the entire batch forever. This session preserves
Telegram updates and ordinary message fields, dropping only unparseable rich
formatting. It is only attached to the Link bot (not the Mirror or Express bot).
"""

from __future__ import annotations

import json
import logging
from typing import Any

from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import ClientDecodeError
from aiogram.methods import GetUpdates

logger = logging.getLogger(__name__)


def _rich_message_error(exc: ClientDecodeError) -> bool:
    """Limit recovery to validation errors inside rich_message, not other failures."""
    original = getattr(exc, "original", None)
    if not callable(getattr(original, "errors", None)):
        return False
    try:
        errors = original.errors(include_input=False)
    except (TypeError, ValueError):
        return False
    return bool(errors) and all(
        "rich_message" in item.get("loc", ())
        and item.get("type") in {"union_tag_invalid", "literal_error", "missing", "model_type"}
        for item in errors
    )


def _remove_button_blocks(value: Any) -> int:
    """Discard only unknown 'buttons' nodes in rich_message.blocks recursively."""
    removed = 0
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "blocks" and isinstance(child, list):
                keep = []
                for block in child:
                    if isinstance(block, dict) and block.get("type") == "buttons":
                        removed += 1
                    else:
                        removed += _remove_button_blocks(block)
                        keep.append(block)
                child[:] = keep
            else:
                removed += _remove_button_blocks(child)
    elif isinstance(value, list):
        for child in value:
            removed += _remove_button_blocks(child)
    return removed


def _get_broken_rich_messages(update: Any) -> list[dict[str, Any]]:
    """Return only containers with rich-message fields requiring repair."""
    candidates: list[dict[str, Any]] = []

    def collect(node: Any) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("rich_message"), dict):
                candidates.append(node)
            for child in node.values():
                collect(child)
        elif isinstance(node, list):
            for child in node:
                collect(child)

    collect(update)
    return candidates


class TolerantPollingSession(AiohttpSession):
    """Repair unsupported rich-message *formatting* on the polling response only."""

    def check_response(self, bot: Any, method: Any, status_code: int, content: str) -> Any:
        try:
            return super().check_response(bot, method, status_code, content)
        except ClientDecodeError as exc:
            if not isinstance(method, GetUpdates) or not _rich_message_error(exc):
                raise

            try:
                payload = json.loads(content)
            except (TypeError, ValueError):
                raise exc from None
            if not isinstance(payload, dict) or payload.get("ok") is not True:
                raise exc from None
            updates = payload.get("result")
            if not isinstance(updates, list):
                raise exc from None

            # Work on a fresh JSON object; do not mutate any shared aiogram state.
            candidates: list[dict[str, Any]] = []
            removed = 0
            for update in updates:
                for container in _get_broken_rich_messages(update):
                    count = _remove_button_blocks(container["rich_message"])
                    if count:
                        candidates.append(container)
                        removed += count
            if not removed:
                raise exc from None

            update_ids = [u.get("update_id") for u in updates if isinstance(u, dict)]
            logger.warning(
                "Telegram polling rich-message compatibility: removed %d unsupported "
                "buttons blocks in batch containing update IDs %s",
                removed,
                update_ids,
            )
            repaired = json.dumps(payload, ensure_ascii=False)
            try:
                return super().check_response(bot, method, status_code, repaired)
            except ClientDecodeError as second_exc:
                # Some future/older schemas also reject the surrounding rich_message.
                # Do not discard the update or any text, reply, chat or callback fields.
                if not _rich_message_error(second_exc):
                    raise
                for container in candidates:
                    container.pop("rich_message", None)
                logger.warning(
                    "Telegram polling rich-message compatibility: stripped unsupported "
                    "rich_message formatting only for batch update IDs %s",
                    update_ids,
                )
                return super().check_response(
                    bot, method, status_code, json.dumps(payload, ensure_ascii=False)
                )
