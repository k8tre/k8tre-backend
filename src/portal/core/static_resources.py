"""Static-resource allowlist for forward-auth."""

import re
from urllib.parse import urlsplit


STATIC_ALLOWLIST_PATTERNS = [
    r"^/guacamole/api/patches$",
    r"^/guacamole/api/languages$",
    r"^/guacamole/assets/.*",
    r"^/guacamole/translations/.*",
    r"^/guacamole/fonts/.*",
    r"^/guacamole/images/.*",
    r"^/guacamole/(?!api/).*\.(js|css|png|svg|woff2?|ico|ttf|map)$",
]
STATIC_RESOURCE_CONFIG = {
    # A pattern ending in "/" matches the start of the path, any other the
    # whole path.
    "patterns": [
        "/hub/static/",
        "/static/",
        "/favicon.ico",
        "/hub/favicon.ico",
        "/hub/logo",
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

    path = urlsplit(url).path
    # Upstreams resolve percent-encoding, ";" and dot segments differently.
    # Static URLs don't use them, so such a path is never allowlisted.
    if "%" in path or ";" in path or {".", ".."} & set(path.split("/")):
        return False

    # Not anywhere in the path: "/static/" or ".json" elsewhere (for
    # example /user/<name>/files/x.json) isn't a static file.
    for pattern in config.get("patterns", []):
        if path == pattern or (pattern.endswith("/") and path.startswith(pattern)):
            return True

    for pattern in STATIC_ALLOWLIST_PATTERNS:
        if re.match(pattern, path):
            return True

    return False
