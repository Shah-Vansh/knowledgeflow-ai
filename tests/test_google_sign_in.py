"""Continue with Google: sign in or create an account with a verified Google email, and connect Google at once."""
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest

from app import google_oauth
from tests.conftest import register


class FakeCredentials:
    token = "google-access-from-sign-in"
    refresh_token = "google-refresh-from-sign-in"
    expiry = (datetime.now(timezone.utc) + timedelta(hours=1)).replace(tzinfo=None)
    scopes = google_oauth.SCOPES


@pytest.fixture
def google_says(monkeypatch):
    """Replaces the code exchange with Google; `profile` is what Google reports about the account."""
    profile = {"email": "Ana@Gmail.example", "verified_email": True}

    real_flow = google_oauth._flow

    class FakeFlow:
        """The real flow (it builds the real Google URL), except the code exchange."""
        credentials = FakeCredentials()

        def __init__(self, state):
            object.__setattr__(self, "real", real_flow(state))

        def __getattr__(self, name):
            return getattr(self.real, name)

        def __setattr__(self, name, value):
            setattr(self.real, name, value)

        def fetch_token(self, code):
            assert code == "google-code"

    monkeypatch.setattr(google_oauth, "_flow", lambda state=None: FakeFlow(state))
    monkeypatch.setattr(google_oauth, "_profile_of", lambda credentials: profile)
    return profile


def _start(client):
    response = client.post("/api/auth/google/start")
    assert response.status_code == 200
    url = response.json()["url"]
    assert url.startswith("https://accounts.google.com/") and "code_challenge=" in url
    return parse_qs(urlparse(url).query)["state"][0]


def _come_back(client, state):
    return client.get("/api/google/callback", params={"state": state, "code": "google-code"}, follow_redirects=False)


def _sign_in(client):
    back = _come_back(client, _start(client))
    assert back.status_code == 303 and back.headers["location"].startswith("/google-done.html?login=")
    code = back.headers["location"].split("=", 1)[1]
    return code, client.post("/api/auth/google/finish", json={"code": code})


def test_first_google_sign_in_creates_the_account_and_connects_google(client, google_on, google_says):
    code, finished = _sign_in(client)
    assert finished.status_code == 200
    body = finished.json()
    assert body["user"]["email"] == "ana@gmail.example" and body["user"]["has_password"] is False
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    status = client.get("/api/google/status", headers=headers).json()
    assert status["connected"] and status["google_email"] == "ana@gmail.example"
    # the same Google account signs in to the same app account next time
    _, again = _sign_in(client)
    assert again.json()["user"]["id"] == body["user"]["id"]


def test_google_sign_in_uses_an_existing_account_with_that_email(client, google_on, google_says):
    headers = register(client, email="ana@gmail.example")
    me = client.get("/api/auth/me", headers=headers).json()
    _, finished = _sign_in(client)
    assert finished.json()["user"]["id"] == me["id"]
    assert finished.json()["user"]["has_password"] is True


def test_the_one_time_code_works_once(client, google_on, google_says):
    code, finished = _sign_in(client)
    assert finished.status_code == 200
    assert client.post("/api/auth/google/finish", json={"code": code}).status_code == 401
    assert client.post("/api/auth/google/finish", json={"code": "made-up"}).status_code == 401


def test_an_unverified_google_email_is_refused(client, google_on, google_says):
    google_says["verified_email"] = False
    back = _come_back(client, _start(client))
    assert back.headers["location"] == "/google-done.html?google=login-error"


def test_a_sign_in_state_cannot_be_used_twice(client, google_on, google_says):
    state = _start(client)
    assert _come_back(client, state).headers["location"].startswith("/google-done.html?login=")
    assert _come_back(client, state).headers["location"] == "/google-done.html?google=error"


def test_google_sign_in_needs_google_set_up(client):
    response = client.post("/api/auth/google/start")
    assert response.status_code == 400 and "isn't set up" in response.json()["detail"]


def test_google_only_accounts_have_no_password_and_confirm_deletion_by_email(client, google_on, google_says):
    _, finished = _sign_in(client)
    headers = {"Authorization": f"Bearer {finished.json()['access_token']}"}
    login = client.post("/api/auth/login", json={"email": "ana@gmail.example", "password": google_oauth.NO_PASSWORD})
    assert login.status_code == 401
    wrong = client.request("DELETE", "/api/auth/me", headers=headers, json={"confirm_email": "someone@else.example"})
    assert wrong.status_code == 401
    deleted = client.request("DELETE", "/api/auth/me", headers=headers, json={"confirm_email": "Ana@Gmail.example"})
    assert deleted.status_code == 204
