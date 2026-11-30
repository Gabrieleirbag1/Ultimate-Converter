"""Gunicorn entry point used by the Docker image: ``gunicorn --chdir src wsgi:app``

Apache proxies the requests to the container (see deploy/apache-ultimate-converter-le-ssl.conf):
ProxyFix restores the client scheme and IP, so ``request.url_root`` (share links) stays in https.
Trust exactly one proxy hop: the container port must only be reachable through Apache.
"""
from werkzeug.middleware.proxy_fix import ProxyFix

from app import app, main

app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

# Creates the tables and starts the cleanup scheduler: run gunicorn with a single worker,
# or every worker would start its own scheduler.
main()
