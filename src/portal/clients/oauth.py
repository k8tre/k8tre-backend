"""Authlib OAuth registry with the Keycloak OIDC client."""

import os

from authlib.integrations.starlette_client import OAuth

from portal.config import external_base, internal_base
from portal.core.tls import SSL_CONTEXT


oauth = OAuth()


oauth.register(
    name="keycloak",
    client_id=os.environ["KEYCLOAK_CLIENT_ID"],
    client_secret=os.environ["KEYCLOAK_CLIENT_SECRET"],
    authorize_url=f"{external_base}/protocol/openid-connect/auth",
    access_token_url=f"{internal_base}/protocol/openid-connect/token",
    userinfo_url=f"{internal_base}/protocol/openid-connect/userinfo",
    jwks_uri=f"{external_base}/protocol/openid-connect/certs",
    end_session_url=f"{external_base}/protocol/openid-connect/logout",
    issuer=external_base,
    client_kwargs={
        "scope": "openid profile email groups offline_access",
        "token_endpoint_auth_method": "client_secret_post",
        # Plain float, not httpx.Timeout: Authlib >= 1.9 builds its client on
        # httpx2, which can't use an httpx.Timeout object (login then fails
        # in authorize_access_token with a TypeError).
        "timeout": 30.0,
        "verify": SSL_CONTEXT,
    },
)
