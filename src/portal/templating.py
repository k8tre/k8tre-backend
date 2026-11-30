"""The shared Jinja2 templates instance."""

from pathlib import Path

from fastapi.templating import Jinja2Templates

# Resolved from this file, not the working directory, so the templates are
# found wherever the app is started from.
TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

templates = Jinja2Templates(directory=TEMPLATES_DIR)
