"""TLS settings for outbound HTTPS calls."""

import ssl


# Verifies against the system CA bundle. OpenSSL reads SSL_CERT_FILE and
# SSL_CERT_DIR, which is how a deployment adds an internal CA.
SSL_CONTEXT = ssl.create_default_context()
