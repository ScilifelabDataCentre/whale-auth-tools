import httpx
import pytest

from whale_auth_tools.open_webui_auth import OpenWebUIUnavailable, fetch_session_user


def client_returning(status: int, json=None, seen: list | None = None) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=json)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_admin_session_is_recognised_and_token_sent_as_bearer():
    seen: list[httpx.Request] = []
    client = client_returning(200, {"email": "a@x.org", "name": "A", "role": "admin"}, seen)
    user = fetch_session_user("http://owui:8080/", "jwt", client=client)
    assert user is not None and user.is_admin and user.email == "a@x.org"
    assert str(seen[0].url) == "http://owui:8080/api/v1/auths/"
    assert seen[0].headers["Authorization"] == "Bearer jwt"


@pytest.mark.parametrize("role", ["user", "pending"])
def test_non_admin_roles_are_not_admin(role):
    user = fetch_session_user("http://owui", "jwt", client=client_returning(200, {"role": role}))
    assert user is not None and not user.is_admin


@pytest.mark.parametrize("status", [401, 403])
def test_invalid_session_returns_none(status):
    assert fetch_session_user("http://owui", "jwt", client=client_returning(status)) is None


def test_missing_token_does_not_call_open_webui():
    seen: list = []
    assert fetch_session_user("http://owui", "", client=client_returning(200, {}, seen)) is None
    assert seen == []


@pytest.mark.parametrize("status,json", [(500, None), (200, {"email": "a@x.org"}), (200, ["x"])])
def test_unclear_answers_fail_closed(status, json):
    with pytest.raises(OpenWebUIUnavailable):
        fetch_session_user("http://owui", "jwt", client=client_returning(status, json))


def test_connection_error_fails_closed():
    def handler(request):
        raise httpx.ConnectError("refused")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(OpenWebUIUnavailable):
        fetch_session_user("http://owui", "jwt", client=client)
