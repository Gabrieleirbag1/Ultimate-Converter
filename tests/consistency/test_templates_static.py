"""Templates reference only existing static files and endpoints."""
import re

import pytest

import app as app_module
from tests.helpers import SRC_DIR

TEMPLATES = sorted((SRC_DIR / "templates").glob("*.html"))
STATIC_RE = re.compile(r"url_for\(\s*'static'\s*,\s*filename\s*=\s*'([^']+)'")
ENDPOINT_RE = re.compile(r"url_for\(\s*'([a-z_]+)'")


def _static_refs():
    refs = []
    for tpl in TEMPLATES:
        for ref in STATIC_RE.findall(tpl.read_text()):
            refs.append((tpl.name, ref))
    return refs


@pytest.mark.parametrize("template,ref", _static_refs(), ids=lambda v: str(v))
def test_static_reference_exists(template, ref):
    assert (SRC_DIR / "static" / ref).is_file(), f"{template} -> {ref}"


def test_og_image_is_valid_social_card():
    from PIL import Image

    with Image.open(SRC_DIR / "static" / "images" / "og-image.png") as im:
        assert im.format == "PNG"
        assert im.size == (1200, 630)


def test_templates_found():
    names = {t.name for t in TEMPLATES}
    assert {"layout.html", "index.html", "convert.html", "web.html", "download.html"} <= names


@pytest.mark.parametrize("template", TEMPLATES, ids=lambda p: p.name)
def test_endpoints_exist(template):
    endpoints = set(app_module.app.view_functions)
    for ep in ENDPOINT_RE.findall(template.read_text()):
        assert ep in endpoints, f"{template.name} uses unknown endpoint {ep}"


@pytest.mark.parametrize("template", [t for t in TEMPLATES if t.name != "layout.html"], ids=lambda p: p.name)
def test_pages_extend_layout(template):
    assert '{% extends "layout.html" %}' in template.read_text() or "{% extends 'layout.html' %}" in template.read_text()
