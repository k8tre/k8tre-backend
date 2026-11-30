"""Static-resource allowlist for forward-auth."""

import re
from urllib.parse import urlparse


STATIC_ALLOWLIST_PATTERNS = [
    r"^/guacamole/api/patches$",
    r"^/guacamole/api/languages$",
    r"^/guacamole/api/.*",  # Allow all Guacamole API calls
    r"^/guacamole/assets/.*",
    r"^/guacamole/translations/.*",
    r"^/guacamole/fonts/.*",
    r"^/guacamole/images/.*",
    r"^/guacamole/.*\.(js|css|png|svg|woff2?|ico|ttf|map)$",
]
STATIC_RESOURCE_CONFIG = {
    "patterns": [
        "/hub/static/",
        "/static/",
        "/favicon.ico",
        "/hub/favicon.ico",
        "/hub/logo",
    ],
    "extensions": [
        ".css",
        ".js",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".ico",
        ".svg",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
        ".map",
        ".json",
        ".webp",
        ".avif",
        ".webm",
        ".mp4",
    ],
    "enabled": True,
}


def is_static_resource(url, config=None):
    """To identify whether a request is for static, non-authenticated urls
    Eg: Call to access icons, internal API calls etc.
    """
    if config is None:
        config = STATIC_RESOURCE_CONFIG

    if not config.get("enabled", True):
        return False

    # Check patterns first
    for pattern in config.get("patterns", []):
        if pattern in url:
            return True

    # Check file extensions
    for ext in config.get("extensions", []):
        if url.endswith(ext):
            return True

    path = urlparse(url).path
    for pattern in STATIC_ALLOWLIST_PATTERNS:
        if re.match(pattern, path):
            return True

    return False
