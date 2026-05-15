from app.main import app


def _route_paths() -> set[str]:
    return {getattr(r, "path", None) for r in app.router.routes if getattr(r, "path", None)}


def test_expected_routes_are_registered() -> None:
    paths = _route_paths()
    expected = {
        "/health",
        "/api/auth/signup",
        "/api/auth/login",
        "/api/auth/me",
        "/api/characters",
        "/api/me/billing",
        "/api/me/export",
    }
    missing = expected - paths
    assert not missing, f"missing routes: {missing}"
