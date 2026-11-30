"""Keycloak JWT verification, expiry check, refresh and revocation."""

import os
import time

import httpx
import jwt
from fastapi import HTTPException, Request
from jwt import PyJWKClient

from portal.config import build_service_url, internal_base, jwks_url, keycloak_realm
from portal.core.sessions import (
    get_project_refresh_tokens,
    get_token_for_project,
    set_project_token,
)


async def refresh_access_token(request: Request, project=None):
    """Refresh access token using refresh token."""
    if project:
        project_refresh_tokens = get_project_refresh_tokens(request)
        refresh_token = project_refresh_tokens.get(project)
        if not refresh_token:
            print(f"No refresh token for project {project}, falling back to global", flush=True)
            refresh_token = request.session.get("refresh_token")
    else:
        refresh_token = request.session.get("refresh_token")

    # refresh token is also kept in its own small http only cookie.
    if not refresh_token and project:
        refresh_token = request.cookies.get(f"karectl-refresh-token-{project}")
        if refresh_token:
            print(f"Using refresh token via project cookie: {project}", flush=True)
    if not refresh_token:
        refresh_token = request.cookies.get("karectl-refresh-token")
        if refresh_token:
            print("Using refresh token via global cookie", flush=True)

    if not refresh_token:
        print("No refresh token available", flush=True)
        return None

    try:
        print(
            f"Attempting to refresh access token{' for project ' + project if project else ''}...",
            flush=True,
        )
        async with httpx.AsyncClient(verify=False) as client:
            response = await client.post(
                f"{internal_base}/protocol/openid-connect/token",
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                    "client_id": os.environ["KEYCLOAK_CLIENT_ID"],
                    "client_secret": os.environ["KEYCLOAK_CLIENT_SECRET"],
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )

        if response.status_code == 200:
            token_data = response.json()
            new_access_token = token_data["access_token"]
            new_refresh_token = token_data.get("refresh_token", refresh_token)

            # Store tokens per project
            if project:
                set_project_token(request, project, new_access_token, new_refresh_token)
            else:
                # Legacy way
                request.session["token"] = new_access_token
                request.session["refresh_token"] = new_refresh_token

            # Expose the rotated refresh token for nginx auth subrequests
            request.state.new_refresh_token = new_refresh_token

            # Update user information
            if "id_token" in token_data:
                request.session["id_token"] = token_data["id_token"]

            print(
                f"Token refreshed successfully{' for project ' + project if project else ''}",
                flush=True,
            )
            return new_access_token
        else:
            print(f"Token refresh failed: {response.status_code} - {response.text}", flush=True)

    except Exception as e:
        print(f"Token refresh error: {e}", flush=True)

    return None


def check_token_expiry(token):
    """To check if token is expired or expires soon (within 5 minutes)"""
    if not token:
        return True, 0

    try:
        # Decode without verification to check expiry
        decoded = jwt.decode(token, options={"verify_signature": False})
        exp = decoded.get("exp", 0)
        current_time = int(time.time())

        # Consider expired if expires within 5 minutes (300 seconds)
        expires_soon = (exp - current_time) < 300
        time_left = exp - current_time

        return expires_soon, time_left
    except Exception as e:
        print(f"Token expiry check failed: {e}", flush=True)
        return True, 0


async def ensure_valid_token(request: Request, project=None):
    """Ensure we have a valid access token, refresh if needed."""
    # Get project-specific token
    if project:
        token = get_token_for_project(request, project)
        if not token:
            print(f"No token for project {project}, trying global token", flush=True)
            token = request.session.get("token")
    else:
        token = request.session.get("token")

    if not token:
        print(f"No token in session{' for project ' + project if project else ''}", flush=True)
        return None

    expires_soon, time_left = check_token_expiry(token)

    if expires_soon:
        print(f"Token expires in {time_left} seconds, refreshing...", flush=True)
        new_token = await refresh_access_token(request, project=project)
        if new_token:
            return new_token
        else:
            print("Token refresh failed, user needs to re-login", flush=True)
            return None
    else:
        print(f"Token is valid for {time_left} more seconds", flush=True)
        return token


class TokenExpiredError(HTTPException):
    """Dedicated token error raised when a token is correctly signed but past its expiry."""

    def __init__(self):
        super().__init__(status_code=401, detail="Token expired")


def verify_token(auth_header):
    """Verify token whether it is valid or not."""
    if not auth_header or not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorisation header")

    token = auth_header.split(" ", 1)[1]

    import ssl

    ssl_context = ssl.create_default_context()
    ssl_context.check_hostname = False
    ssl_context.verify_mode = ssl.CERT_NONE

    jwks_client = PyJWKClient(jwks_url, ssl_context=ssl_context)
    signing_key = jwks_client.get_signing_key_from_jwt(token)

    expected_issuer = f"{build_service_url('keycloak')}/realms/{keycloak_realm}"

    try:
        decoded = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=os.environ["KEYCLOAK_CLIENT_ID"],
            issuer=expected_issuer,
        )
        return decoded
    except jwt.ExpiredSignatureError:
        print("Token verification failed as signature expired", flush=True)
        raise TokenExpiredError()
    except Exception as e:
        print(f"Token verification failed: {e}", flush=True)
        raise HTTPException(status_code=401, detail="Invalid token")


async def revoke_user_tokens(username, token=None, refresh_token=None):
    """Revoke tokens for a specific user"""
    try:
        async with httpx.AsyncClient(verify=False) as client:
            if token:
                await client.post(
                    f"{internal_base}/protocol/openid-connect/revoke",
                    data={
                        "token": token,
                        "token_type_hint": "access_token",
                        "client_id": os.environ["KEYCLOAK_CLIENT_ID"],
                        "client_secret": os.environ["KEYCLOAK_CLIENT_SECRET"],
                    },
                )
            if refresh_token:
                await client.post(
                    f"{internal_base}/protocol/openid-connect/revoke",
                    data={
                        "token": refresh_token,
                        "token_type_hint": "refresh_token",
                        "client_id": os.environ["KEYCLOAK_CLIENT_ID"],
                        "client_secret": os.environ["KEYCLOAK_CLIENT_SECRET"],
                    },
                )
    except Exception as e:
        pass
