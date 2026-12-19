"""One SDK transport policy for catalog and authenticated operations."""

import asyncio
from contextlib import asynccontextmanager

from .errors import CliError

COOLDOWN_SECONDS = 30


def upstream_code(error) -> dict:
    code = getattr(error, "code", None)
    return {"upstream_code": code} if type(code) is int else {}


@asynccontextmanager
async def client_scope(credential=None, *, qr=False, timeout=25):
    try:
        from niquests import AsyncSession
        from pydantic import ValidationError
        from qqmusic_api import (
            ApiDataError, BaseApiException, Client, Credential, CredentialExpiredError,
            CredentialInvalidError, CredentialRefreshError, HTTPError, LoginAuthExpiredError,
            LoginError, LoginRateLimitError, NetworkError, RatelimitedError, TimeoutNetworkError,
        )
        from qqmusic_api.core.transport import NiquestsTransport
    except ImportError:
        raise CliError("CATALOG_UNAVAILABLE") from None

    session = AsyncSession(multiplexed=True, retries=0, allow_incoming_cookies=qr)
    session.trust_env = False
    transport = NiquestsTransport(session=session, timeout=(8, 15), max_concurrency=1)
    try:
        async with asyncio.timeout(timeout), Client(
            credential=credential if credential is not None else Credential(),
            transport=transport, max_concurrency=1,
        ) as client:
            yield client
    except (TimeoutError, TimeoutNetworkError):
        raise CliError("UPSTREAM_TIMEOUT") from None
    except (CredentialExpiredError, CredentialInvalidError, LoginAuthExpiredError) as exc:
        raise CliError("AUTH_REQUIRED", reason="credential_invalid", **upstream_code(exc)) from None
    except CredentialRefreshError:
        raise CliError("AUTH_REFRESH_FAILED") from None
    except (RatelimitedError, LoginRateLimitError) as exc:
        if getattr(exc, "code", None) == 2001:
            raise CliError("AUTH_REQUIRED", upstream_code=2001, reason="verification_required") from None
        raise CliError("RATE_LIMITED", source="upstream", retry_after_seconds=COOLDOWN_SECONDS, **upstream_code(exc)) from None
    except HTTPError as exc:
        if exc.status_code in {401, 403}:
            raise CliError("AUTH_REQUIRED", http_status=exc.status_code) from None
        if exc.status_code == 429:
            raise CliError("RATE_LIMITED", source="upstream", http_status=429, retry_after_seconds=COOLDOWN_SECONDS) from None
        raise CliError("UPSTREAM_ERROR", **upstream_code(exc)) from None
    except NetworkError:
        raise CliError("NETWORK_UNAVAILABLE") from None
    except (ApiDataError, ValidationError):
        raise CliError("UPSTREAM_SCHEMA_CHANGED") from None
    except LoginError as exc:
        raise CliError("AUTH_REQUEST_FAILED", **upstream_code(exc)) from None
    except BaseApiException as exc:
        raise CliError("UPSTREAM_ERROR", **upstream_code(exc)) from None
