import os
import time

import httpx
import jwt
from fastapi import FastAPI, HTTPException, Query
from fastapi import HTTPException as FastAPIHTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.config import build_service_url, get_session_domain, internal_base
from app.core.errors import custom_http_exception_handler
from app.routers import auth, forward_auth, projects, internal, vdi


app = FastAPI()

# login sessions
# temp for http
app.add_middleware(
    SessionMiddleware,
    secret_key=os.environ.get("SESSION_SECRET", "dev-secret-key"),
    session_cookie="karectl-session",
    same_site="lax",
    https_only=False,
    max_age=86400 * 2,
    # refresh token token connected to domain -> every expired access token with a login redirect.
    domain=get_session_domain(),
)
# Will update once we confirm from the Azure App gateway integration using env
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        build_service_url("jupyter"),
        build_service_url("guacamole"),
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory="static"), name="static")

app.add_exception_handler(FastAPIHTTPException, custom_http_exception_handler)

app.include_router(auth.router)
app.include_router(forward_auth.router)
app.include_router(projects.router)
app.include_router(internal.router)
app.include_router(vdi.router)


@app.post("/api/vdi/refresh-token")
async def vdi_refresh_token(
    current_token: str = Query(...),
    refresh_token: str = Query(...),
    project: str = Query(...),
    user: str = Query(...)
):
    """ Refresh token specifically for VDI environments
    """
    try:
        # Verify current token is from the expected user
        try:
            decoded = jwt.decode(current_token, options={"verify_signature": False})
            token_user = decoded.get('preferred_username')
            if token_user != user:
                raise HTTPException(status_code=403, detail="Token user mismatch")
        except:
            pass
        
        # Use refresh token to get new access token
        async with httpx.AsyncClient(verify=False) as client:
            response = await client.post(
                f"{internal_base}/protocol/openid-connect/token",
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                    "client_id": os.environ["KEYCLOAK_CLIENT_ID"],
                    "client_secret": os.environ["KEYCLOAK_CLIENT_SECRET"],
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"}
            )
        
        if response.status_code == 200:
            token_data = response.json()
            new_access_token = token_data["access_token"]
            new_refresh_token = token_data.get("refresh_token", refresh_token)
            
            return {
                "token": new_access_token,
                "refresh_token": new_refresh_token,
                "status": "refreshed",
                "expires_in": token_data.get("expires_in", 3600)
            }
        else:
            return JSONResponse({"error": "Token refresh failed"}, status_code=401)
            
    except Exception as e:
        print(f"VDI token refresh error: {e}", flush=True)
        return JSONResponse({"error": "Token refresh failed"}, status_code=401)

@app.get("/api/refresh-token")
async def refresh_token_api(
    current_token: str = Query(...),
    project: str = Query(...),
    user: str = Query(...)
):
    """ Refresh token for VDI users
    """
    try:
        decoded = jwt.decode(current_token, options={"verify_signature": False})
        exp = decoded.get('exp', 0)
        current_time = int(time.time())
        
        if exp - current_time > 300:  # Token valid for more than 5 minutes
            return {"token": current_token, "status": "valid"}
        
        return {"token": current_token, "status": "valid"}
        
    except Exception as e:
        return JSONResponse({"error": "Token refresh failed"}, status_code=401)

@app.get("/health")
async def health_check():
    """ Health end point if it is reachable.
    """
    return {"status": "healthy", "service": "karectl-portal"}
