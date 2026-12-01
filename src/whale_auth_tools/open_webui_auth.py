"""Dashboard access through an existing Open WebUI session.

Open WebUI keeps its session in an HttpOnly ``token`` cookie. When the
dashboard is served on the same hostname, the browser sends that cookie to the
dashboard too; the dashboard asks Open WebUI who the token belongs to and only
admits administrators. Kept free of Streamlit so it can be unit-tested.
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

SESSION_COOKIE = "token"
ADMIN_ROLE = "admin"


class OpenWebUIUnavailable(RuntimeError):
    """Open WebUI could not answer, so access cannot be decided."""


@dataclass(frozen=True)
class SessionUser:
    email: str
    name: str
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == ADMIN_ROLE


def fetch_session_user(
    base_url: str, token: str, *, client: httpx.Client | None = None
) -> SessionUser | None:
    """Return the Open WebUI user for a session token, or None if it is not valid.

    Raises OpenWebUIUnavailable for anything other than a clear yes or no, so
    callers fail closed.
    """

    if not token:
        return None
    http = client or httpx.Client(timeout=10)
    try:
        response = http.get(
            f"{base_url.rstrip('/')}/api/v1/auths/",
            headers={"Authorization": f"Bearer {token}"},
        )
    except httpx.HTTPError as error:
        raise OpenWebUIUnavailable(str(error)) from error
    finally:
        if client is None:
            http.close()

    if response.status_code in (401, 403):
        return None
    if response.status_code != 200:
        raise OpenWebUIUnavailable(f"Open WebUI answered HTTP {response.status_code}")
    try:
        data = response.json()
        return SessionUser(
            email=str(data.get("email") or ""),
            name=str(data.get("name") or ""),
            role=str(data["role"]),
        )
    except (ValueError, KeyError, AttributeError) as error:
        raise OpenWebUIUnavailable("Unexpected Open WebUI session response") from error
