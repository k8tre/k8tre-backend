"""HMAC signature for the X-Auth-* forward-auth headers."""

import hashlib
import hmac
import time

from portal.config import AUTH_SIG_SECRET


def _sign(user, project, audience):
    """ Create a unique signature for the header authentication.
    """
    stamp = str(int(time.time()))
    payload = f"{user}|{project}|{audience}|{stamp}".encode()
    signature = hmac.new(AUTH_SIG_SECRET.encode(), payload, hashlib.sha256).hexdigest()
    return stamp, signature, audience
