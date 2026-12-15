"""HTTP requests to Winix, sent the way the Winix app sends them."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import aiohttp
from aiohttp import hdrs

from .const import MOBILE_USER_AGENT, REQUEST_TIMEOUT_SECONDS

_TIMEOUT = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)
_APP_HEADERS = {hdrs.USER_AGENT: MOBILE_USER_AGENT}
_BINARY_HEADERS = {
    **_APP_HEADERS,
    hdrs.CONTENT_TYPE: "application/octet-stream",
    hdrs.ACCEPT: "application/octet-stream",
}


@asynccontextmanager
async def get(session: aiohttp.ClientSession, url: str) -> AsyncIterator[aiohttp.ClientResponse]:
    """GET a Winix endpoint."""
    async with session.get(url, headers=_APP_HEADERS, timeout=_TIMEOUT) as resp:
        yield resp


@asynccontextmanager
async def post_binary(
    session: aiohttp.ClientSession, url: str, data: bytes
) -> AsyncIterator[aiohttp.ClientResponse]:
    """POST an encrypted payload to a Winix mobile endpoint."""
    async with session.post(url, data=data, headers=_BINARY_HEADERS, timeout=_TIMEOUT) as resp:
        yield resp
