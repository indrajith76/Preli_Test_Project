"""Local development entry point for Night Watch."""

from __future__ import annotations

import os

from dotenv import load_dotenv

from nightwatch.api import create_app

load_dotenv()

app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    app.run(host="0.0.0.0", port=port, threaded=True)
