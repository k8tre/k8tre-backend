"""Guacamole encrypted JSON auth and per-user RDP connections."""

import hashlib
import hmac
import json
import urllib.parse
from base64 import standard_b64encode

import httpx
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from portal.config import GUACAMOLE_HOST, JSON_SECRET_KEY
from portal.core.tls import SSL_CONTEXT
from portal.core.vdi import _list_vdi_instances, get_proj_namespace


def _hmac_sign(hex_key: str, message: bytes):
    """Creation of HMAC headers for signed authentication"""
    key = bytes.fromhex(hex_key)
    return hmac.new(key, message, hashlib.sha256).digest()


def _aes256_cbc_encrypt(hex_key: str, message: bytes):
    """AES 256 encryption logic (standard approach for headers)"""
    # Guacamole's encrypted JSON auth requires an all-zero IV:
    # https://guacamole.apache.org/doc/gug/json-auth.html#generating-encrypted-json
    # The HMAC prepended to the JSON makes the first block differ per payload.
    null_iv = bytes.fromhex("00" * 16)
    key = bytes.fromhex(hex_key)
    # PKCS7 padding
    pad = 16 - (len(message) % 16)
    message += bytes([pad] * pad)
    cipher = Cipher(algorithms.AES256(key), modes.CBC(null_iv))
    encryptor = cipher.encryptor()
    return encryptor.update(message) + encryptor.finalize()


async def _get_guac_auth_token(data: dict):
    """Creating a guacamole token for the authentication headers"""
    # Sign and encrypt (signature + JSON)
    payload = json.dumps(data, separators=(",", ":")).encode()
    sig = _hmac_sign(JSON_SECRET_KEY, payload)
    ct = _aes256_cbc_encrypt(JSON_SECRET_KEY, sig + payload)

    # Push based authentication logic for guacamole json auth-headers
    body = "data=" + urllib.parse.quote(standard_b64encode(ct).decode())
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    async with httpx.AsyncClient(timeout=30, verify=SSL_CONTEXT) as client:
        r = await client.post(f"{GUACAMOLE_HOST}/guacamole/api/tokens", data=body, headers=headers)
        r.raise_for_status()
        return r.json()["authToken"]


def _build_connections_for_user(username):
    """Create vdi connections per user which are already created
    We filter those existing CRDs based on user name
    """
    conns = {}
    vdi_items = _list_vdi_instances()

    for vdi in vdi_items:
        spec = vdi.get("spec", {})
        status = vdi.get("status", {})
        v_user = spec.get("user")
        v_proj = spec.get("project")
        pwd = status.get("password")
        phase = status.get("phase", "Unknown")
        # Get unique linux username
        linux_user = status.get("linuxUser", "ubuntu")
        vdi_name = vdi.get("metadata", {}).get("name", "unknown")
        print(
            f"Checking VDI {vdi_name}: user={v_user}, project={v_proj}, linux_user={linux_user}, phase={phase}, has_password={bool(pwd)}",
            flush=True,
        )
        if v_user == username and pwd and phase in ("Ready", "Running"):
            conn_id = f"{v_proj}-desktop"
            print(
                f"Adding connection: {conn_id} for VDI {vdi_name} with Linux user: {linux_user}",
                flush=True,
            )
            hostname = f"vdi-{v_user}-{v_proj}.{get_proj_namespace(v_proj)}.svc.cluster.local"
            conns[conn_id] = {
                "protocol": "rdp",
                "parameters": {
                    "hostname": hostname,
                    "port": "3389",
                    "username": linux_user,
                    "password": pwd,
                    "ignore-cert": "true",
                    "security": "any",
                    "resize-method": "reconnect",
                    "enable-drive": "false",
                    "create-drive-path": "false",
                    "console": "true",
                    "disable-auth": "true",
                    "color-depth": "32",
                    "disable-copy": "true",
                    "disable-paste": "true",
                },
            }
    return conns
