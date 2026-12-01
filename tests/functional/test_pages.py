"""GET pages render with the expected forms."""
import pytest


@pytest.mark.parametrize("path", ["/", "/convert/", "/web/"])
def test_pages_render(client, path):
    r = client.get(path)
    assert r.status_code == 200
    assert r.mimetype == "text/html"
    assert b"<html" in r.data.lower()


def test_home_links_to_tools(client):
    html = client.get("/").get_data(as_text=True)
    assert "/convert/" in html
    assert "/web/" in html


def test_convert_form(client):
    html = client.get("/convert/").get_data(as_text=True)
    assert 'action="/convert/"' in html
    assert 'method="post"' in html
    assert 'enctype="multipart/form-data"' in html
    assert 'name="file"' in html
    assert 'name="file-format"' in html


def test_web_form(client):
    html = client.get("/web/").get_data(as_text=True)
    assert 'action="/web/"' in html
    for field in ("url", "file-format", "resolution", "codec"):
        assert f'name="{field}"' in html


@pytest.mark.parametrize("path", ["/convert", "/web"])
def test_trailing_slash_redirect(client, path):
    r = client.get(path)
    assert r.status_code in (301, 308)
    assert r.headers["Location"].endswith(path + "/")


@pytest.mark.parametrize("path", ["/nope", "/download/", "/download_page/"])
def test_unknown_routes_404(client, path):
    assert client.get(path).status_code == 404


@pytest.mark.parametrize("path", ["/", "/download/abc/"])
def test_post_not_allowed(client, path):
    assert client.post(path).status_code == 405


def test_flash_message_is_rendered(client):
    with client.session_transaction() as s:
        s["_flashes"] = [("error", "Something bad")]
    html = client.get("/").get_data(as_text=True)
    assert "Something bad" in html


@pytest.mark.parametrize(
    "asset",
    ["styles/main.css", "styles/media.css", "styles/modal.css", "scripts/utils.js",
     "scripts/convert.js", "scripts/web.js", "images/ultimate-converter-icon.png"],
)
def test_static_assets_served(client, asset):
    r = client.get(f"/static/{asset}")
    assert r.status_code == 200
    r.close()
