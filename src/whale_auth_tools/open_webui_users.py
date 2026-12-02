"""Open WebUI account lookups and approvals for the dashboard.

Calls are made with the signed-in administrator's own Open WebUI session
token, so Open WebUI enforces the admin role and records who approved whom.
Kept free of Streamlit so it can be unit-tested.

Submissions are linked to accounts by the ``registration_questionnaire``
Open WebUI Function: it sends the account email as ``contactEmail`` and stores
the submission ID in the user's ``info`` under ``QUESTIONNAIRE_INFO_KEY``. The
email match is used for display; an approval additionally requires the stored
submission ID to match, so a hand-typed or reused email can never approve the
wrong account.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

import httpx

from whale_auth_tools.open_webui_auth import OpenWebUIUnavailable

PENDING_ROLE = "pending"
APPROVED_ROLE = "user"
# Key in an Open WebUI user's info set by the registration_questionnaire Function.
QUESTIONNAIRE_INFO_KEY = "scilifelab_questionnaire"
# Group the account_approval_notification Function adds approved users to.
ACCOUNT_VERIFIED_GROUP = "account-verified"


@dataclass(frozen=True)
class Account:
    id: str
    email: str
    role: str
    groups: tuple[str, ...] = field(default=())


class ApprovalOutcome(str, Enum):
    APPROVED = "approved"
    NOT_PENDING = "not pending"
    NOT_LINKED = "questionnaire not linked to this account"
    NOT_FOUND = "account not found"


def _request(
    method: str,
    base_url: str,
    path: str,
    token: str,
    *,
    client: httpx.Client | None,
    json: dict | None = None,
) -> httpx.Response:
    http = client or httpx.Client(timeout=15)
    try:
        return http.request(
            method,
            f"{base_url.rstrip('/')}{path}",
            headers={"Authorization": f"Bearer {token}"},
            json=json,
        )
    except httpx.HTTPError as error:
        raise OpenWebUIUnavailable(str(error)) from error
    finally:
        if client is None:
            http.close()


def _json(response: httpx.Response, what: str):
    if response.status_code in (401, 403):
        raise OpenWebUIUnavailable("Open WebUI refused the session; sign in again as an administrator")
    if response.status_code != 200:
        raise OpenWebUIUnavailable(f"Open WebUI answered HTTP {response.status_code} for {what}")
    try:
        return response.json()
    except ValueError as error:
        raise OpenWebUIUnavailable(f"Unexpected Open WebUI response for {what}") from error


def fetch_accounts(
    base_url: str, token: str, *, client: httpx.Client | None = None
) -> dict[str, Account]:
    """Return all Open WebUI accounts, with their group names, keyed by lower-cased email."""

    data = _json(_request("GET", base_url, "/api/v1/users/all", token, client=client), "users")
    groups = _json(_request("GET", base_url, "/api/v1/groups/", token, client=client), "groups")
    try:
        names_by_user: dict[str, list[str]] = {}
        for group in groups:
            members = _json(
                _request("POST", base_url, f"/api/v1/groups/id/{group['id']}/users", token, client=client),
                "group members",
            )
            for member in members:
                names_by_user.setdefault(str(member["id"]), []).append(str(group["name"]))
        accounts = [
            Account(
                id=str(item["id"]),
                email=str(item["email"]),
                role=str(item["role"]),
                groups=tuple(sorted(names_by_user.get(str(item["id"]), []))),
            )
            for item in data["users"]
        ]
    except (KeyError, TypeError) as error:
        raise OpenWebUIUnavailable("Unexpected Open WebUI user or group list") from error
    return {account.email.casefold(): account for account in accounts}


def approve_pending_user(
    base_url: str,
    token: str,
    user_id: str,
    submission_id: str,
    *,
    client: httpx.Client | None = None,
) -> ApprovalOutcome:
    """Promote a pending account to ``user`` if it owns the given submission.

    The account is re-read first, so a stale table never approves an account
    that was meanwhile approved, demoted or deleted.
    """

    response = _request("GET", base_url, f"/api/v1/users/{user_id}", token, client=client)
    if response.status_code in (400, 404):
        return ApprovalOutcome.NOT_FOUND
    user = _json(response, "user")
    if not isinstance(user, dict):
        raise OpenWebUIUnavailable("Unexpected Open WebUI user response")
    if user.get("role") != PENDING_ROLE:
        return ApprovalOutcome.NOT_PENDING
    record = (user.get("info") or {}).get(QUESTIONNAIRE_INFO_KEY)
    if not isinstance(record, dict) or str(record.get("id")) != submission_id:
        return ApprovalOutcome.NOT_LINKED

    updated = _json(
        _request(
            "POST",
            base_url,
            f"/api/v1/users/{user_id}/update",
            token,
            client=client,
            json={"role": APPROVED_ROLE},
        ),
        "role update",
    )
    if not isinstance(updated, dict) or updated.get("role") != APPROVED_ROLE:
        raise OpenWebUIUnavailable("Open WebUI did not confirm the role change")
    return ApprovalOutcome.APPROVED
