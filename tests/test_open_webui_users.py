import httpx
import pandas as pd
import pytest

from whale_auth_tools.open_webui_auth import OpenWebUIUnavailable
from whale_auth_tools.open_webui_users import (
    Account,
    ApprovalOutcome,
    approve_pending_user,
    fetch_accounts,
)

SUBMISSION_ID = "8b7c1f8e-3a52-4d8e-9a43-1d1f2f6a0b11"


def client_for(routes: dict, seen: list | None = None) -> httpx.Client:
    """Answer (method, path) with (status, json); anything else is a test failure."""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        status, body = routes[(request.method, request.url.path)]
        return httpx.Response(status, json=body)

    return httpx.Client(transport=httpx.MockTransport(handler))


def pending_user(submission_id: str | None = SUBMISSION_ID, role: str = "pending") -> dict:
    info = {"scilifelab_questionnaire": {"id": submission_id}} if submission_id else None
    return {"id": "u1", "email": "a@x.org", "name": "A", "role": role, "info": info}


def test_accounts_are_keyed_by_casefolded_email_with_group_names():
    seen: list[httpx.Request] = []
    other = pending_user() | {"id": "u2", "email": "b@x.org"}
    client = client_for(
        {
            ("GET", "/api/v1/users/all"): (200, {"users": [pending_user() | {"email": "A@X.org"}, other], "total": 2}),
            ("GET", "/api/v1/groups/"): (200, [{"id": "g1", "name": "email-verified"}, {"id": "g2", "name": "account-verified"}]),
            ("POST", "/api/v1/groups/id/g1/users"): (200, [{"id": "u1"}, {"id": "u2"}]),
            ("POST", "/api/v1/groups/id/g2/users"): (200, [{"id": "u1"}]),
        },
        seen,
    )
    accounts = fetch_accounts("http://owui/", "jwt", client=client)
    assert accounts == {
        "a@x.org": Account(id="u1", email="A@X.org", role="pending", groups=("account-verified", "email-verified")),
        "b@x.org": Account(id="u2", email="b@x.org", role="pending", groups=("email-verified",)),
    }
    assert all(request.headers["Authorization"] == "Bearer jwt" for request in seen)


@pytest.mark.parametrize(
    "users,groups",
    [
        ((401, None), (200, [])),
        ((500, None), (200, [])),
        ((200, {"users": [{"id": "u1"}]}), (200, [])),
        ((200, {"users": []}), (403, None)),
        ((200, {"users": []}), (200, [{"name": "no id"}])),
    ],
)
def test_account_lookup_fails_closed(users, groups):
    client = client_for({("GET", "/api/v1/users/all"): users, ("GET", "/api/v1/groups/"): groups})
    with pytest.raises(OpenWebUIUnavailable):
        fetch_accounts("http://owui", "jwt", client=client)


def test_pending_linked_account_is_promoted_to_user():
    seen: list[httpx.Request] = []
    client = client_for(
        {
            ("GET", "/api/v1/users/u1"): (200, pending_user()),
            ("POST", "/api/v1/users/u1/update"): (200, pending_user(role="user")),
        },
        seen,
    )
    outcome = approve_pending_user("http://owui", "jwt", "u1", SUBMISSION_ID, client=client)
    assert outcome is ApprovalOutcome.APPROVED
    assert seen[-1].read() == b'{"role":"user"}'


@pytest.mark.parametrize(
    "user,expected",
    [
        (pending_user(role="user"), ApprovalOutcome.NOT_PENDING),
        (pending_user(submission_id=None), ApprovalOutcome.NOT_LINKED),
        (pending_user(submission_id="another-submission"), ApprovalOutcome.NOT_LINKED),
    ],
)
def test_approval_is_refused_without_changing_the_account(user, expected):
    seen: list[httpx.Request] = []
    client = client_for({("GET", "/api/v1/users/u1"): (200, user)}, seen)
    assert approve_pending_user("http://owui", "jwt", "u1", SUBMISSION_ID, client=client) is expected
    assert [request.method for request in seen] == ["GET"]


def test_deleted_account_is_reported_not_found():
    client = client_for({("GET", "/api/v1/users/u1"): (400, {"detail": "not found"})})
    outcome = approve_pending_user("http://owui", "jwt", "u1", SUBMISSION_ID, client=client)
    assert outcome is ApprovalOutcome.NOT_FOUND


def test_unconfirmed_role_change_fails_closed():
    client = client_for(
        {
            ("GET", "/api/v1/users/u1"): (200, pending_user()),
            ("POST", "/api/v1/users/u1/update"): (403, None),
        }
    )
    with pytest.raises(OpenWebUIUnavailable):
        approve_pending_user("http://owui", "jwt", "u1", SUBMISSION_ID, client=client)


def test_dashboard_matches_submissions_to_accounts_by_email():
    from whale_auth_tools.dashboard import NO_ACCOUNT, UNKNOWN, with_account_status

    frame = pd.DataFrame({"contact_email": ["A@x.org", "b@x.org", None]})
    accounts = {"a@x.org": Account(id="u1", email="a@x.org", role="pending", groups=("email-verified",))}
    matched = with_account_status(frame, accounts)
    assert matched["account_status"].tolist() == ["pending", NO_ACCOUNT, NO_ACCOUNT]
    assert matched["account_groups"].tolist() == [["email-verified"], [], []]
    assert matched["account_id"].tolist()[0] == "u1"
    assert with_account_status(frame, None)["account_status"].tolist() == [UNKNOWN] * 3
