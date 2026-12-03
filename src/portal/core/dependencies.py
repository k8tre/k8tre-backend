"""FastAPI dependencies: portal session user, same-origin and internal SA token checks."""

from urllib.parse import urlsplit

from fastapi import HTTPException, Header, Request
from kubernetes import client

from portal.clients.k8s import k8s_auth_api
from portal.config import build_service_url


# Service accounts allowed to call /internal/* endpoints
ALLOWED_INTERNAL_SAS = {
    "system:serviceaccount:jupyterhub:hub",
}


def verify_internal_token(authorization=Header(None)):
    """Verify K8s SA token for internal endpoints"""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid authorisation header")

    token = authorization.removeprefix("Bearer ").strip()
    try:
        review = client.V1TokenReview(spec=client.V1TokenReviewSpec(token=token))
        result = k8s_auth_api.create_token_review(review)
        if not result.status.authenticated:
            raise HTTPException(status_code=401, detail="Token not authenticated")

        sa_identity = result.status.user.username
        if sa_identity not in ALLOWED_INTERNAL_SAS:
            print(f"Rejected internal API call from: {sa_identity}", flush=True)
            raise HTTPException(status_code=403, detail="Service account not authorised")
    except HTTPException:
        raise
    except Exception as e:
        print(f"TokenReview failed: {e}", flush=True)
        raise HTTPException(status_code=401, detail="Token verification failed")


def require_user(request: Request):
    """To check whether user is present in a request call or not."""
    user = request.session.get("user")

    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


def require_same_origin(request: Request):
    """Reject a cookie-authenticated POST that didn't come from a portal page.

    SameSite=lax doesn't stop it: the other apps on *.<domain> are the same site.
    """
    source = request.headers.get("origin") or request.headers.get("referer")
    if not source or urlsplit(source).netloc != urlsplit(build_service_url("portal")).netloc:
        raise HTTPException(status_code=403, detail="Cross-origin request")
