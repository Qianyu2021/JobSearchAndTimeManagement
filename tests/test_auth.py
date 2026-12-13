from typing import Annotated

import pytest
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import auth
from app.config import Settings
from app.db import get_session, init_db, make_engine
from app.models import Job, User

PASSWORD = "a strong test password"


@pytest.fixture
def api(monkeypatch):
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    settings = Settings(session_secret="test-only-secret-not-used-outside-this-suite")
    monkeypatch.setattr(auth, "get_settings", lambda: settings)
    clock = [1_900_000_000]
    monkeypatch.setattr(auth, "_now", lambda: clock[0])

    app = FastAPI()

    def sessions():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = sessions

    @app.get("/auth-form")
    def auth_form(request: Request, response: Response):
        return {"csrf_token": auth.auth_form_csrf(request, response)}

    @app.post("/signup")
    def signup(
        body: dict,
        request: Request,
        response: Response,
        session: Annotated[Session, Depends(get_session)],
    ):
        auth.check_csrf(request)
        user = auth.sign_up(session, body["email"], body["password"])
        auth.set_session_cookie(response, user.id)
        return {"id": user.id}

    @app.post("/login")
    def login(
        body: dict,
        request: Request,
        response: Response,
        session: Annotated[Session, Depends(get_session)],
    ):
        auth.check_csrf(request)
        user = auth.log_in(session, body["email"], body["password"])
        auth.set_session_cookie(response, user.id)
        return {"id": user.id}

    @app.post("/logout")
    def logout(
        request: Request,
        response: Response,
        user: Annotated[User, Depends(auth.get_current_user)],
    ):
        auth.check_csrf(request)
        auth.log_out(response)
        return {"id": user.id}

    @app.get("/me")
    def whoami(request: Request, user: Annotated[User, Depends(auth.get_current_user)]):
        return {
            "id": user.id,
            "email": user.email,
            "csrf_token": auth.get_csrf_token(request),
        }

    @app.get("/jobs/{job_id}")
    def get_job(
        job_id: int,
        user: Annotated[User, Depends(auth.get_current_user)],
        session: Annotated[Session, Depends(get_session)],
    ):
        row = session.scalar(
            select(Job).where(Job.user_id == user.id, Job.id == job_id)
        )
        if row is None:
            raise HTTPException(404)
        return {"title": row.title}

    @app.post("/jobs/{job_id}")
    def update_job(
        job_id: int,
        request: Request,
        user: Annotated[User, Depends(auth.get_current_user)],
        session: Annotated[Session, Depends(get_session)],
    ):
        auth.check_csrf(request)
        row = session.scalar(
            select(Job).where(Job.user_id == user.id, Job.id == job_id)
        )
        if row is None:
            raise HTTPException(404)
        row.title = "Updated"
        session.commit()
        return {"title": row.title}

    try:
        yield app, engine, clock
    finally:
        engine.dispose()


def _post_auth(
    client, endpoint="/signup", email="person@example.invalid", password=PASSWORD
):
    token = client.get("/auth-form").json()["csrf_token"]
    return client.post(
        endpoint,
        json={"email": email, "password": password},
        headers={auth.CSRF_HEADER: token},
    )


def test_password_format_has_unique_salts_and_rejects_wrong_values():
    first = auth.hash_password(PASSWORD)
    second = auth.hash_password(PASSWORD)
    method, iterations, salt, digest = first.split("$")
    assert method == "pbkdf2_sha256"
    assert int(iterations) >= 600_000
    assert len(bytes.fromhex(salt)) == 16 and len(bytes.fromhex(digest)) == 32
    assert first.split("$")[2] != second.split("$")[2]
    assert auth.verify_password(PASSWORD, first)
    assert not auth.verify_password("incorrect", first)
    assert not auth.verify_password(PASSWORD, "broken")
    assert not auth.verify_password("\U0001f680" * 1024, first)


def test_signup_login_cookie_attributes_and_wrong_password(api):
    app, _engine, _clock = api
    with TestClient(app, base_url="https://example.invalid") as client:
        response = _post_auth(client, email="  PERSON@Example.Invalid ")
        assert response.status_code == 200
        cookie = response.headers["set-cookie"].lower()
        assert all(
            flag in cookie
            for flag in (
                "secure",
                "httponly",
                "samesite=lax",
                "path=/",
                "max-age=604800",
            )
        )
        assert client.get("/me").json()["email"] == "person@example.invalid"
        assert _post_auth(client).status_code == 409
        client.cookies.clear()
        assert _post_auth(client, "/login", password="incorrect").status_code == 401
        assert _post_auth(client, "/login", email="nobody@example.invalid").json() == {
            "detail": "Invalid email or password"
        }
        assert _post_auth(client, "/login").status_code == 200


def test_missing_tampered_and_expired_cookie_are_not_authenticated(api):
    app, _engine, clock = api
    with TestClient(app, base_url="https://example.invalid") as client:
        assert client.get("/me").status_code == 401
        assert _post_auth(client).status_code == 200
        original = client.cookies.get(auth.SESSION_COOKIE)
        assert client.get("/me").status_code == 200
        client.cookies.clear()
        head, tail = original.rsplit(".", 1)
        tampered = f"{head}.{'a' if tail[0] != 'a' else 'b'}{tail[1:]}"
        assert (
            client.get(
                "/me", headers={"Cookie": f"{auth.SESSION_COOKIE}={tampered}"}
            ).status_code
            == 401
        )
        clock[0] += auth.SESSION_MAX_AGE
        assert (
            client.get(
                "/me", headers={"Cookie": f"{auth.SESSION_COOKIE}={original}"}
            ).status_code
            == 401
        )


def test_csrf_is_bound_to_session_and_rotates_on_login(api):
    app, _engine, _clock = api
    with (
        TestClient(app, base_url="https://example.invalid") as first,
        TestClient(app, base_url="https://example.invalid") as second,
    ):
        anonymous = first.get("/auth-form").json()["csrf_token"]
        credentials = {"email": "person@example.invalid", "password": PASSWORD}
        assert first.post("/signup", json=credentials).status_code == 403
        assert first.get("/me").status_code == 401
        assert (
            first.post(
                "/signup", headers={auth.CSRF_HEADER: anonymous}, json=credentials
            ).status_code
            == 200
        )
        first_token = first.get("/me").json()["csrf_token"]
        assert first_token != anonymous
        assert _post_auth(second, "/login").status_code == 200
        assert second.get("/me").json()["csrf_token"] != first_token
        assert (
            second.post("/logout", headers={auth.CSRF_HEADER: first_token}).status_code
            == 403
        )
        assert (
            first.post("/logout", headers={auth.CSRF_HEADER: anonymous}).status_code
            == 403
        )
        assert (
            first.post("/logout", headers={auth.CSRF_HEADER: first_token}).status_code
            == 200
        )
        assert first.get("/me").status_code == 401
        assert second.get("/me").status_code == 200


def test_authenticated_user_cannot_read_or_write_another_users_job(api):
    app, engine, _clock = api
    with (
        TestClient(app, base_url="https://example.invalid") as first,
        TestClient(app, base_url="https://example.invalid") as second,
    ):
        owner_id = _post_auth(first).json()["id"]
        _post_auth(second, email="other@example.invalid")
        with Session(engine) as session, session.begin():
            session.add(
                Job(
                    id=5,
                    user_id=owner_id,
                    title="Private role",
                    company="Example",
                    url="https://example.invalid",
                )
            )
        second_csrf = second.get("/me").json()["csrf_token"]
        assert second.get("/jobs/5").status_code == 404
        assert (
            second.post("/jobs/5", headers={auth.CSRF_HEADER: second_csrf}).status_code
            == 404
        )
        assert first.get("/jobs/5").json()["title"] == "Private role"
        first_csrf = first.get("/me").json()["csrf_token"]
        assert (
            first.post("/jobs/5", headers={auth.CSRF_HEADER: first_csrf}).json()[
                "title"
            ]
            == "Updated"
        )
