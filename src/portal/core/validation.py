"""Validation of redirect targets and project names."""

import re
import urllib.parse

from portal.config import KARECTL_EXTERNAL_DOMAIN, SESSION_HTTPS_ONLY


def _safe_internal_redirect(target):
    """Validate a post login redirect target inside our own domain."""
    if not target:
        return None
    try:
        parsed = urllib.parse.urlparse(target)
    except Exception:
        return None

    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower()
    domain = KARECTL_EXTERNAL_DOMAIN.lower()
    if host == domain or host.endswith(f".{domain}"):
        if parsed.scheme == "http" and SESSION_HTTPS_ONLY:
            return urllib.parse.urlunparse(parsed._replace(scheme="https"))
        return target

    # Without the query string, which can carry a token.
    shown = urllib.parse.urlunparse(parsed._replace(query="", fragment=""))
    print(f"Rejected unsafe post login redirect: {shown}", flush=True)
    return None


def _safe_project_name(project):
    """Prevents user-supplied input from injecting cookie syntax"""
    if not project:
        return False
    return re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?", project) is not None
