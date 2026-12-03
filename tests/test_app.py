from pathlib import Path

from altcha import Challenge, Payload, Solution, solve_challenge
from fastapi.testclient import TestClient

from whale_auth_tools.app import create_app
from whale_auth_tools.settings import Settings


def make_client(tmp_path: Path, *, altcha_required: bool = False) -> TestClient:
    settings = Settings(
        WHALE_AUTH_API_TOKEN="test-api-token",
        ALTCHA_HMAC_SECRET="test-signing-secret",
        ALTCHA_HMAC_KEY_SECRET="test-key-signing-secret",
        DATABASE_PATH=tmp_path / "questionnaires.sqlite3",
        ALTCHA_REQUIRED=altcha_required,
        ALTCHA_COST=1,
    )
    return TestClient(create_app(settings))


def headers() -> dict[str, str]:
    return {"Authorization": "Bearer test-api-token"}


def valid_submission() -> dict:
    return {
        "organisation": "SciLifeLab",
        "positions": ["Bioinformatician"],
        "scilifelabAffiliation": "Infrastructure unit staff",
        "plannedUses": ["Research and data analysis"],
        "addToSlack": False,
    }


def test_api_routes_require_a_token(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/api/v1/questionnaire/schema").status_code == 401
        assert client.get(
            "/api/v1/questionnaire/schema", headers={"X-API-Token": "test-api-token"}
        ).status_code == 401
        assert client.get("/api/v1/questionnaire/schema", headers=headers()).status_code == 200


def test_questionnaire_is_persisted(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        created = client.post(
            "/api/v1/questionnaire/submissions", json=valid_submission(), headers=headers()
        )
        assert created.status_code == 201
        response_id = created.json()["id"]

        listed = client.get("/api/v1/questionnaire/submissions", headers=headers())
        assert listed.status_code == 200
        assert listed.json()[0]["id"] == response_id
        assert listed.json()[0]["organisation"] == "SciLifeLab"


def test_other_and_slack_answers_need_details(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        invalid = valid_submission() | {
            "positions": ["Other"],
            "addToSlack": True,
        }
        response = client.post(
            "/api/v1/questionnaire/submissions", json=invalid, headers=headers()
        )
        assert response.status_code == 422


def test_altcha_can_be_required_for_questionnaire_submission(tmp_path: Path) -> None:
    with make_client(tmp_path, altcha_required=True) as client:
        response = client.post(
            "/api/v1/questionnaire/submissions", json=valid_submission(), headers=headers()
        )
        assert response.status_code == 422
        assert response.json()["detail"] == "altchaPayload is required."


def test_altcha_endpoint_generates_and_verifies_official_payload(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        challenge_response = client.post("/api/v1/altcha/challenge", headers=headers())
        assert challenge_response.status_code == 200
        challenge = Challenge.from_dict(challenge_response.json())

        # Cost=1 gives a fast deterministic test; production defaults to 5000.
        solution = solve_challenge(challenge)
        assert isinstance(solution, Solution)
        payload = Payload(challenge, solution).to_base64()
        verified = client.post(
            "/api/v1/altcha/verify", json={"altchaPayload": payload}, headers=headers()
        )
        assert verified.status_code == 200
        assert verified.json()["verified"] is True


def test_submissions_are_deleted_by_open_webui_user(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        for user_id in ("user-1", "user-1", "user-2", None):
            body = valid_submission() | ({"openWebUIUserId": user_id} if user_id else {})
            created = client.post("/api/v1/questionnaire/submissions", json=body, headers=headers())
            assert created.status_code == 201

        url = "/api/v1/questionnaire/submissions"
        assert client.delete(url, headers=headers()).status_code == 422
        assert client.delete(url, params={"openWebUIUserId": " "}, headers=headers()).status_code == 422
        assert client.delete(url, params={"openWebUIUserId": "user-1"}).status_code == 401

        deleted = client.delete(url, params={"openWebUIUserId": "user-1"}, headers=headers())
        assert deleted.status_code == 200
        assert deleted.json() == {"deleted": 2}
        repeated = client.delete(url, params={"openWebUIUserId": "user-1"}, headers=headers())
        assert repeated.json() == {"deleted": 0}

        remaining = client.get(url, headers=headers()).json()
        assert sorted(item["openWebUIUserId"] or "" for item in remaining) == ["", "user-2"]


def test_rows_stored_without_open_webui_user_id_still_list(tmp_path: Path) -> None:
    import json
    import sqlite3

    with make_client(tmp_path) as client:
        client.post("/api/v1/questionnaire/submissions", json=valid_submission(), headers=headers())
        with sqlite3.connect(tmp_path / "questionnaires.sqlite3") as connection:
            (raw,) = connection.execute("SELECT response_json FROM questionnaire_submissions").fetchone()
            legacy = json.loads(raw)
            legacy.pop("openWebUIUserId")
            connection.execute("UPDATE questionnaire_submissions SET response_json = ?", (json.dumps(legacy),))

        listed = client.get("/api/v1/questionnaire/submissions", headers=headers())
        assert listed.status_code == 200
        assert listed.json()[0]["openWebUIUserId"] is None
