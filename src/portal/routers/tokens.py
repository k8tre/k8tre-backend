"""Token refresh endpoints used from VDI sessions."""

import os

import httpx
from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from portal.config import internal_base
from portal.core.tls import SSL_CONTEXT
from portal.core.tokens import verify_token


router = APIRouter()


def _token_error(token, user, verify_exp=True):
    """The error response if token isn't a Keycloak-signed token for user."""
    try:
        claims = verify_token(f"Bearer {token}", verify_exp=verify_exp)
    except Exception:
        return JSONResponse({"error": "Token refresh failed"}, status_code=401)
    if claims.get("preferred_username") != user:
        return JSONResponse({"error": "Token user mismatch"}, status_code=403)
    return None


@router.post("/api/vdi/refresh-token")
async def vdi_refresh_token(
    current_token: str = Query(...),
    refresh_token: str = Query(...),
    project: str = Query(...),
    user: str = Query(...),
):
    """Refresh token specifically for VDI environments"""
    # Expiry isn't checked: an expired token is why the caller refreshes.
    if error := _token_error(current_token, user, verify_exp=False):
        return error

    try:
        # Use refresh token to get new access token
        async with httpx.AsyncClient(verify=SSL_CONTEXT) as client:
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
            # The refresh token must be user's own, not one taken from
            # someone else, so check whose access token Keycloak issued.
            if error := _token_error(new_access_token, user):
                return error
            new_refresh_token = token_data.get("refresh_token", refresh_token)

            return {
                "token": new_access_token,
                "refresh_token": new_refresh_token,
                "status": "refreshed",
                "expires_in": token_data.get("expires_in", 3600),
            }
        else:
            return JSONResponse({"error": "Token refresh failed"}, status_code=401)

    except Exception as e:
        print(f"VDI token refresh error: {e}", flush=True)
        return JSONResponse({"error": "Token refresh failed"}, status_code=401)


@router.get("/api/refresh-token")
async def refresh_token_api(
    current_token: str = Query(...), project: str = Query(...), user: str = Query(...)
):
    """Refresh token for VDI users"""
    if error := _token_error(current_token, user):
        return error
    return {"token": current_token, "status": "valid"}
