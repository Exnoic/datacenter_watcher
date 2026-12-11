import pytest

import auth
import main
from models import AppUser


@pytest.fixture(autouse=True)
def logged_in(request):
    """API tests run as a logged-in user; a module sets REAL_AUTH = True to test login itself."""
    if getattr(request.module, "REAL_AUTH", False):
        yield
        return
    main.app.dependency_overrides[auth.current_user] = lambda: AppUser(
        id=1, username="tester", password_hash="x")
    yield
    main.app.dependency_overrides.pop(auth.current_user, None)
