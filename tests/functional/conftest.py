import pytest


@pytest.fixture
def flashes(client):
    """Return the (category, message) flashes currently stored in the session."""

    def _get():
        with client.session_transaction() as sess:
            return list(sess.get("_flashes", []))

    return _get
