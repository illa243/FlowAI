from __future__ import annotations

import json
import logging
import math
import os
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

from .codex_process import create_codex

LOGGER = logging.getLogger(__name__)
# A fresh installation may not have a local Codex catalog yet.
RECENT_MODELS = (
    "gpt-6.3-astra",
    "gpt-6.2-astra",
    "gpt-6.2-sol",
    "gpt-6.1-terra",
    "gpt-6.1-sol",
    "gpt-6-astra",
    "gpt-6-sol",
    "gpt-6-luna",
)
LEGACY_NODE_MODELS = ("gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna")
FALLBACK_MODELS = ("gpt-5.6-terra", "gpt-5.6-terra-max", "gpt-5.6-flex", *RECENT_MODELS)


class CodexAuthError(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _read_model_catalog(
    path: Path, _mtime_ns: int, _size: int
) -> tuple[tuple[str, bool], ...]:
    """Keep only model IDs and visibility flags in memory."""
    payload = json.loads(path.read_bytes())
    models = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(models, list):
        return ()
    catalog: dict[str, bool] = {}
    for item in models:
        if not isinstance(item, dict):
            continue
        slug = item.get("slug")
        if not isinstance(slug, str) or not (name := slug.strip()):
            continue
        if not name.isprintable() or any(c.isspace() for c in name):
            continue
        visible = item.get("visibility", "list") == "list" and not item.get("hidden")
        catalog[name] = visible and catalog.get(name, True)
    return tuple(catalog.items())


def _local_catalog() -> dict[str, bool]:
    try:
        configured = os.environ.get("CODEX_HOME")
        root = Path(configured).expanduser() if configured else Path.home() / ".codex"
        if not root.is_absolute() or str(root).startswith(("\\\\", "//")):
            return {}
        path = root / "models_cache.json"
        info = path.stat()
        if 0 < info.st_size <= 8 * 1024 * 1024:
            return dict(_read_model_catalog(path, info.st_mtime_ns, info.st_size))
    except (OSError, ValueError, RuntimeError):
        # Codex may be rewriting the catalog. Retry when the menu next opens.
        pass
    return {}


def node_models() -> list[str]:
    """List node and calibration models without starting the SDK on the UI thread."""
    catalog = _local_catalog()
    names = [name for name, visible in catalog.items() if visible]
    if not names:
        names = [name for name in RECENT_MODELS if catalog.get(name, True)]
    names.extend(name for name in LEGACY_NODE_MODELS if name not in catalog)
    return names


def available_models() -> list[str]:
    """Return account models, falling back to the known composer set."""
    catalog = _local_catalog()
    cached = [name for name, visible in catalog.items() if visible]
    if cached:
        return cached
    try:
        import openai_codex

        with create_codex(codex_module=openai_codex) as codex:
            response = codex.models()
            items = getattr(response, "models", None)
            if items is None:
                items = getattr(response, "data", [])
            names = [
                str(
                    getattr(item, "id", "")
                    or getattr(item, "model", "")
                    or getattr(item, "name", "")
                ).strip()
                for item in items
                if not getattr(item, "hidden", False)
            ]
            cleaned = list(
                dict.fromkeys(
                    name for name in names if name and catalog.get(name, True)
                )
            )
            if cleaned:
                return cleaned
    except Exception:
        LOGGER.info("Could not retrieve the model list", exc_info=True)
    return [name for name in FALLBACK_MODELS if catalog.get(name, True)]


@dataclass(frozen=True, slots=True)
class CodexRateLimit:
    limit_id: str
    limit_name: str
    window_kind: str
    used_percent: float
    window_duration_mins: int | None = None
    resets_at: int | None = None

    @property
    def remaining_percent(self) -> int:
        remaining = max(0.0, min(100.0, 100.0 - self.used_percent))
        return round(remaining)

    @property
    def display_name(self) -> str:
        return self.limit_name or (
            "Codex" if self.limit_id == "codex" else self.limit_id
        )


@dataclass(frozen=True, slots=True)
class CodexUser:
    email: str
    plan_type: str = ""
    account_type: str = "chatgpt"
    rate_limits: tuple[CodexRateLimit, ...] = ()

    @property
    def nickname(self) -> str:
        if "@" in self.email:
            local = self.email.split("@", 1)[0].strip()
            if local:
                return local
        return self.email.strip() or "Codex"

    @property
    def initial(self) -> str:
        return self.nickname[:1].upper() or "C"

    @property
    def remaining_percent(self) -> int | None:
        if not self.rate_limits:
            return None
        return min(limit.remaining_percent for limit in self.rate_limits)


def _json_payload(response: Any, *, description: str) -> dict[str, Any]:
    if hasattr(response, "model_dump"):
        payload = response.model_dump(mode="json")
    elif isinstance(response, dict):
        payload = response
    else:
        raise CodexAuthError(f"Codex returned an unexpected {description} format")
    if not isinstance(payload, dict):
        raise CodexAuthError(f"Codex returned an unexpected {description} format")
    return payload


def _value(mapping: dict[str, Any], camel_case: str, snake_case: str) -> Any:
    return mapping.get(camel_case, mapping.get(snake_case))


def _optional_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def rate_limits_from_response(response: Any) -> tuple[CodexRateLimit, ...]:
    if response is None:
        return ()
    payload = _json_payload(response, description="rate limits")
    buckets = _value(payload, "rateLimitsByLimitId", "rate_limits_by_limit_id")
    if not isinstance(buckets, dict) or not buckets:
        single_bucket = _value(payload, "rateLimits", "rate_limits")
        buckets = {"codex": single_bucket} if isinstance(single_bucket, dict) else {}

    limits: list[CodexRateLimit] = []
    for fallback_id, bucket in buckets.items():
        if not isinstance(bucket, dict):
            continue
        limit_id = str(_value(bucket, "limitId", "limit_id") or fallback_id)
        limit_name = str(_value(bucket, "limitName", "limit_name") or "")
        for window_kind in ("primary", "secondary"):
            window = bucket.get(window_kind)
            if not isinstance(window, dict):
                continue
            used_value = _value(window, "usedPercent", "used_percent")
            if isinstance(used_value, bool):
                continue
            try:
                used_percent = float(used_value)
            except (TypeError, ValueError, OverflowError):
                continue
            if not math.isfinite(used_percent):
                continue
            limits.append(
                CodexRateLimit(
                    limit_id=limit_id,
                    limit_name=limit_name,
                    window_kind=window_kind,
                    used_percent=used_percent,
                    window_duration_mins=_optional_int(
                        _value(window, "windowDurationMins", "window_duration_mins")
                    ),
                    resets_at=_optional_int(_value(window, "resetsAt", "resets_at")),
                )
            )
    return tuple(limits)


def user_from_account_response(response: Any) -> CodexUser | None:
    if response is None:
        return None
    payload = _json_payload(response, description="profile")

    account = payload.get("account")
    if not isinstance(account, dict):
        return None
    account_type = str(account.get("type") or "")
    if account_type != "chatgpt":
        return None
    return CodexUser(
        email=str(account.get("email") or ""),
        plan_type=str(account.get("plan_type") or account.get("planType") or ""),
        account_type=account_type,
    )


def _rate_limits_response(codex: Any) -> Any:
    public_method = getattr(codex, "rate_limits", None)
    if callable(public_method):
        return public_method()

    # openai-codex 0.147 does not expose this App Server method yet.
    client = getattr(codex, "_client", None)
    raw_request = getattr(client, "_request_raw", None)
    if not callable(raw_request):
        raise CodexAuthError(
            "The installed Codex SDK cannot read rate limits"
        )
    return raw_request("account/rateLimits/read")


def read_codex_user_from_client(
    codex: Any, *, refresh_token: bool = False
) -> CodexUser | None:
    user = user_from_account_response(codex.account(refresh_token=refresh_token))
    if user is None:
        return None
    try:
        limits = rate_limits_from_response(_rate_limits_response(codex))
    except Exception:
        LOGGER.warning("Could not read Codex rate limits", exc_info=True)
        return user
    return replace(user, rate_limits=limits)


def read_codex_user(*, refresh_token: bool = False) -> CodexUser | None:
    try:
        import openai_codex
    except ImportError as exc:
        raise CodexAuthError("The official Codex SDK is not installed") from exc

    try:
        with create_codex(codex_module=openai_codex) as codex:
            return read_codex_user_from_client(codex, refresh_token=refresh_token)
    except Exception as exc:
        raise CodexAuthError(str(exc)) from exc


def logout_codex_user() -> None:
    try:
        import openai_codex
    except ImportError as exc:
        raise CodexAuthError("The official Codex SDK is not installed") from exc

    try:
        with create_codex(codex_module=openai_codex) as codex:
            codex.logout()
    except Exception as exc:
        raise CodexAuthError(str(exc)) from exc
