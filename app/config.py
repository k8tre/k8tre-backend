"""Environment-driven settings (env var names and defaults) and URL helpers."""

import os

from dotenv import load_dotenv


# Load env variables
load_dotenv()

KARECTL_ENV = os.environ.get("KARECTL_ENV", "dev")
KARECTL_EXTERNAL_DOMAIN = os.environ.get("KARECTL_EXTERNAL_DOMAIN", "karectl.internal")
KARECTL_PLATFORM = os.environ.get("KARECTL_PLATFORM", "k3s")

def build_service_url(service, path=""):
    """ Build service URL using configured environment and domain """
    return f"https://{service}.{KARECTL_EXTERNAL_DOMAIN}{path}"

def get_session_domain():
    """ Get cookie domain for session management """
    return f".{KARECTL_EXTERNAL_DOMAIN}"


GUACAMOLE_HOST = os.environ.get("GUACAMOLE_HOST", build_service_url("guacamole"))
KARECTL_BACKEND = os.environ.get("KARECTL_BACKEND", build_service_url("portal"))

JSON_SECRET_KEY = os.environ["JSON_SECRET_KEY"]
AUTH_SIG_SECRET = os.environ.get("AUTH_SIG_SECRET", "change-me")
AUTH_SIG_TTL = int(os.environ.get("AUTH_SIG_TTL", "60"))
ACCESS_COOKIE_MAX_AGE = int(os.environ.get("ACCESS_COOKIE_MAX_AGE", "12600"))
REFRESH_COOKIE_MAX_AGE = int(os.environ.get("REFRESH_COOKIE_MAX_AGE", "28800"))
MAX_RETRIES = 10


keycloak_internal_url = os.environ.get(
    "KEYCLOAK_INTERNAL_URL", 
    "http://keycloak.keycloak"
)
keycloak_external_url = os.environ.get("KEYCLOAK_EXTERNAL_URL", build_service_url("keycloak"))
keycloak_realm = os.environ.get("KEYCLOAK_REALM", "karectl-app")

internal_base = f"{keycloak_internal_url}/realms/{keycloak_realm}"
external_base = f"{keycloak_external_url}/realms/{keycloak_realm}"
jwks_url = f"{keycloak_internal_url}/realms/{keycloak_realm}/protocol/openid-connect/certs"


NAMESPACE = os.environ.get("KARECTL_NAMESPACE", "default")
