"""The signed address of Winix's live connection on AWS IoT."""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote

from .const import IOT_HOST, IOT_REGION

_SERVICE = "iotdevicegateway"
_ALGORITHM = "AWS4-HMAC-SHA256"


@dataclass(frozen=True)
class AwsCredentials:
    access_key_id: str
    secret_access_key: str
    session_token: str
    expires_at: datetime


def sign_iot_websocket_url(credentials: AwsCredentials, now: datetime | None = None) -> str:
    timestamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    date = timestamp[:8]
    scope = f"{date}/{IOT_REGION}/{_SERVICE}/aws4_request"

    query = "&".join(
        [
            f"X-Amz-Algorithm={_ALGORITHM}",
            f"X-Amz-Credential={quote(f'{credentials.access_key_id}/{scope}', safe='')}",
            f"X-Amz-Date={timestamp}",
            "X-Amz-SignedHeaders=host",
        ]
    )

    canonical_request = "\n".join(
        ["GET", "/mqtt", query, f"host:{IOT_HOST}", "", "host", _sha256("")]
    )
    string_to_sign = "\n".join([_ALGORITHM, timestamp, scope, _sha256(canonical_request)])

    key = f"AWS4{credentials.secret_access_key}".encode()
    for part in (date, IOT_REGION, _SERVICE, "aws4_request"):
        key = _hmac(key, part)
    signature = _hmac(key, string_to_sign).hex()

    # AWS IoT wants the session token left out of the signature and added after it.
    token = quote(credentials.session_token, safe="")
    return f"wss://{IOT_HOST}/mqtt?{query}&X-Amz-Signature={signature}&X-Amz-Security-Token={token}"


def _hmac(key: bytes, data: str) -> bytes:
    return hmac.new(key, data.encode(), hashlib.sha256).digest()


def _sha256(data: str) -> str:
    return hashlib.sha256(data.encode()).hexdigest()
