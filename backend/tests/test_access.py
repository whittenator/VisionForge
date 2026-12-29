"""Signing in, one-time links, roles and account management."""

from __future__ import annotations

import re
import uuid

import pytest
from fastapi.routing import APIRoute
from tests.conftest import PASSWORD, Client, make_project

from app.api import (
    auth,
    images,
    jobs,
    models,
    projects,
    rounds,
    system,
    training,
    users,
    videos,
    workers,
)
from app.models import ROLES
from app.security import COOKIE, Needs, current_worker
from app.settings import Settings

MODULES = (auth, users, projects, images, videos, training, models, rounds, jobs, workers, system)
PUBLIC = {
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/logout"),
    ("GET", "/api/auth/links/{token}"),
    ("POST", "/api/auth/links/{token}"),
    ("GET", "/api/workers/install.sh"),
    ("GET", "/api/health"),
    ("GET", "/api/ready"),
    ("GET", "/metrics"),  # reachable on the internal network only
}


def _routes() -> list[tuple[str, str, str | None]]:
    found = []
    for module in MODULES:
        for route in module.router.routes:
            assert isinstance(route, APIRoute)
            roles = [d.call.role for d in route.dependant.dependencies if isinstance(d.call, Needs)]
            for method in route.methods:
                found.append((method, route.path, roles[0] if roles else None))
    return found


ROUTES = _routes()


def test_every_route_is_public_on_purpose_or_needs_a_role() -> None:
    assert len(ROUTES) > 50
    assert {(m, p) for m, p, role in ROUTES if role is None} == PUBLIC


def test_roles_are_enforced_on_every_route(people: dict[str, Client], anonymous: Client) -> None:
    wrong = []
    for method, path, role in ROUTES:
        if role is None:
            continue
        url = re.sub(
            r"\{\w+\}", str(uuid.uuid4()), path.replace("{kind}", "onnx").replace("{number}", "0")
        )
        if anonymous.request(method, url).status_code != 401:
            wrong.append(("anonymous", method, path))
        for name in ROLES:
            allowed = ROLES.index(name) >= ROLES.index(role)
            body = None if method == "GET" else {}
            status = people[name].request(method, url, json=body).status_code
            if (status != 403) != allowed:
                wrong.append((name, method, path))
    assert wrong == []


def test_worker_routes_need_a_worker_token(people: dict[str, Client]) -> None:
    from app.api import worker_api

    for route in worker_api.router.routes:
        assert isinstance(route, APIRoute)
        url = route.path.replace("{kind}", "onnx").replace("{name}", "model.pt")
        url = url.replace("{part}", "0").replace("{number}", "0")
        url = re.sub(r"\{\w+\}", str(uuid.uuid4()), url)
        for method in route.methods:
            response = people["admin"].request(method, url, headers={"X-Attempt": "1"})
            assert response.status_code == 401, url
    assert current_worker is not None


def test_login_logout_ends_the_session(people: dict[str, Client]) -> None:
    client = people["viewer"]
    token = client.cookies[COOKIE]
    client.ok("POST", "/api/auth/logout")
    client.cookies.set(COOKIE, token)
    assert client.get("/api/auth/me").status_code == 401


def test_cookie_is_protected(people: dict[str, Client]) -> None:
    body = {"email": "viewer@example.com", "password": PASSWORD}
    header = Client().post("/api/auth/login", json=body).headers["set-cookie"].lower()
    for flag in ("httponly", "secure", "samesite=strict"):
        assert flag in header


def test_changes_need_the_custom_header(people: dict[str, Client]) -> None:
    client = people["admin"]
    del client.headers["X-Requested-With"]
    assert client.get("/api/projects").status_code == 200
    assert client.post("/api/projects", json={"name": "x", "task": "detect"}).status_code == 403


def test_repeated_failures_are_slowed_down(people: dict[str, Client], anonymous: Client) -> None:
    wrong = {"email": "viewer@example.com", "password": "nope"}
    codes = [anonymous.post("/api/auth/login", json=wrong).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]
    right = {"email": "viewer@example.com", "password": PASSWORD}
    assert anonymous.post("/api/auth/login", json=right).status_code == 429
    # Colleagues behind the same address, and people already signed in, are not affected.
    other = {"email": "admin@example.com", "password": PASSWORD}
    assert anonymous.post("/api/auth/login", json=other).status_code == 200
    assert all(people["viewer"].get("/api/auth/me").status_code == 200 for _ in range(50))


def test_invite_flow(people: dict[str, Client], anonymous: Client) -> None:
    invite = {"email": "New@Example.com", "role": "annotator"}
    url = people["admin"].ok("POST", "/api/invites", json=invite)["url"]
    link = "/api/auth/links/" + url.rsplit("/", 1)[1]
    assert anonymous.ok("GET", link) == {"email": "new@example.com", "kind": "invite"}
    assert anonymous.post(link, json={"name": "N", "password": "short"}).status_code == 422
    joined = anonymous.ok("POST", link, json={"name": "Nia", "password": PASSWORD})
    assert (joined["role"], joined["name"]) == ("annotator", "Nia")
    assert anonymous.ok("GET", "/api/auth/me")["email"] == "new@example.com"
    assert Client().post(link, json={"name": "X", "password": PASSWORD}).status_code == 404


def test_withdrawn_invite_stops_working(people: dict[str, Client], anonymous: Client) -> None:
    admin = people["admin"]
    url = admin.ok("POST", "/api/invites", json={"email": "a@b.co", "role": "viewer"})["url"]
    invite = admin.ok("GET", "/api/invites")[0]
    admin.ok("DELETE", f"/api/invites/{invite['id']}")
    assert anonymous.get("/api/auth/links/" + url.rsplit("/", 1)[1]).status_code == 404


def _user_id(admin: Client, role: str) -> str:
    return next(u["id"] for u in admin.ok("GET", "/api/users") if u["role"] == role)


def test_disabling_signs_out_at_once(people: dict[str, Client]) -> None:
    admin = people["admin"]
    admin.ok("PATCH", f"/api/users/{_user_id(admin, 'viewer')}", json={"is_active": False})
    assert people["viewer"].get("/api/auth/me").status_code == 401
    body = {"email": "viewer@example.com", "password": PASSWORD}
    assert Client().post("/api/auth/login", json=body).status_code == 401


def test_role_change_applies_at_once(people: dict[str, Client]) -> None:
    admin = people["admin"]
    admin.ok("PATCH", f"/api/users/{_user_id(admin, 'viewer')}", json={"role": "developer"})
    make_project(people["viewer"])


def test_last_admin_is_kept(people: dict[str, Client]) -> None:
    admin = people["admin"]
    me = _user_id(admin, "admin")
    assert admin.patch(f"/api/users/{me}", json={"role": "viewer"}).status_code == 409
    assert admin.patch(f"/api/users/{me}", json={"is_active": False}).status_code == 409


def test_reset_link_replaces_password_and_sessions(people: dict[str, Client]) -> None:
    admin = people["admin"]
    url = admin.ok("POST", f"/api/users/{_user_id(admin, 'viewer')}/reset-link")["url"]
    fresh = Client()
    fresh.ok(
        "POST", "/api/auth/links/" + url.rsplit("/", 1)[1], json={"password": "another long one"}
    )
    assert fresh.ok("GET", "/api/auth/me")["role"] == "viewer"
    assert people["viewer"].get("/api/auth/me").status_code == 401


def test_change_password_keeps_only_this_browser(people: dict[str, Client]) -> None:
    here, other = people["viewer"], Client()
    other.ok("POST", "/api/auth/login", json={"email": "viewer@example.com", "password": PASSWORD})
    assert (
        here.post("/api/auth/password", json={"current": "x", "new": "y" * 12}).status_code == 400
    )
    here.ok("POST", "/api/auth/password", json={"current": PASSWORD, "new": "y" * 12})
    assert here.get("/api/auth/me").status_code == 200
    assert other.get("/api/auth/me").status_code == 401


def test_admin_actions_are_logged(people: dict[str, Client]) -> None:
    admin = people["admin"]
    admin.ok("POST", "/api/invites", json={"email": "a@b.co", "role": "viewer"})
    entry = admin.ok("GET", "/api/audit")[0]
    assert (entry["actor"], entry["action"]) == ("admin@example.com", "user.invite")


@pytest.mark.parametrize("value", ["", "change-me-please-now", "short"])
def test_production_refuses_weak_secrets(value: str) -> None:
    strong = "k3v9" * 8
    good = {"postgres_password": strong, "s3_secret_key": strong, "worker_token": strong}
    Settings(environment="production", **good)
    for name in ("postgres_password", "s3_secret_key"):
        with pytest.raises(ValueError, match="weak secrets"):
            Settings(environment="production", **{**good, name: value})


def test_links_are_not_written_to_the_log(
    anonymous: Client, capsys: pytest.CaptureFixture[str]
) -> None:
    anonymous.get("/api/auth/links/very-secret-link")
    printed = capsys.readouterr().out
    assert "/api/auth/links/{token}" in printed and "very-secret-link" not in printed
