"""WSGI entry point for Gunicorn production server."""

from __future__ import annotations

from dotenv import load_dotenv

from nightwatch.api import create_app

load_dotenv()

app = create_app()
