"""Client for the Deco local web API.

TP-Link publishes no official API. The protocol here follows the open-source
Home Assistant integration amosyuen/ha-tplink-deco (LuCI endpoints, RSA-signed
requests, AES-CBC payloads). Everything protocol-specific lives in this module.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
from typing import Any
from urllib.parse import quote_plus

import httpx
from cryptography.hazmat.primitives import padding as sym_padding
from cryptography.hazmat.primitives.asymmetric import padding as rsa_padding
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .models import Device, Node, normalize_mac

log = logging.getLogger(__name__)

# Error categories (Req 2.4). These are the only error details ever exposed.
UNREACHABLE = "unreachable"
AUTH_FAILED = "auth_failed"
BAD_RESPONSE = "bad_response"

SESSION_EXPIRED_REASON = "SessionExpired"  # DecoError.reason when the session ended twice in a row
ERROR_SESSION_EXPIRED = -5002  # also returned for a rejected password at login

# The firmware reports speeds in kilobits per second (checked against a real Deco:
# a curl download at about 120 Mbit/s showed as 132 Mbit/s). 1 kbit/s = 1000 / 8 =
# 125 bytes/s.
SPEED_UNIT_TO_BYTES_PER_SEC = 125

_AES_MIN = 10**15  # key and IV are 16-digit decimal numbers
_AES_MAX = 10**16 - 1
_PKCS1_OVERHEAD = 11


class DecoError(Exception):
    """Failure talking to the Deco. The message is the category only."""

    def __init__(self, category: str, reason: str | None = None) -> None:
        super().__init__(category)
        self.category = category
        # Exception class name of the underlying failure (for example
        # "ReadTimeout"). Never a message, URL or credential.
        self.reason = reason


class _SessionExpired(Exception):
    pass


# --- crypto helpers (shared with the mock server) ---------------------------

def rsa_block_size(n: int) -> int:
    return (n.bit_length() + 7) // 8


def rsa_encrypt(n: int, e: int, plaintext: bytes) -> str:
    """RSA PKCS#1 v1.5 in chunks, as hex, the way the Deco firmware expects."""
    key = RSAPublicNumbers(e, n).public_key()
    chunk = rsa_block_size(n) - _PKCS1_OVERHEAD
    return "".join(
        key.encrypt(plaintext[i : i + chunk], rsa_padding.PKCS1v15()).hex()
        for i in range(0, len(plaintext), chunk)
    )


def aes_encrypt(key: bytes, iv: bytes, plaintext: bytes) -> bytes:
    padder = sym_padding.PKCS7(128).padder()
    enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    return enc.update(padder.update(plaintext) + padder.finalize()) + enc.finalize()


def aes_decrypt(key: bytes, iv: bytes, ciphertext: bytes) -> bytes:
    dec = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    unpadder = sym_padding.PKCS7(128).unpadder()
    padded = dec.update(ciphertext) + dec.finalize()
    return unpadder.update(padded) + unpadder.finalize()


def parse_connection(wire_type: Any, connection_type: Any) -> str | None:
    """Map the Deco's wire_type and connection_type to wired, wifi_2_4, wifi_5 or None."""
    wire = str(wire_type or "").lower()
    conn = str(connection_type or "").lower()
    if wire == "wired" or conn == "wired":
        return "wired"
    return {"band2_4": "wifi_2_4", "band5": "wifi_5"}.get(conn)


def parse_client_list(raw: list[dict[str, Any]]) -> list[Device]:
    """Parse client entries, leaving out any the Deco reports as not online."""
    return [DecoClient._parse_device(c) for c in raw if c.get("online") is not False]


def decode_name(raw: str) -> str:
    """Names arrive base64-encoded; fall back to the raw value."""
    try:
        return base64.b64decode(raw, validate=True).decode("utf-8")
    except Exception:
        return raw


# --- client -----------------------------------------------------------------

class DecoClient:
    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        *,
        http: httpx.AsyncClient | None = None,
        timeout: float = 20.0,
    ) -> None:
        self._base = host.rstrip("/") if "://" in host else f"http://{host}"
        self._username = username
        self._password = password
        # Deco units use self-signed certificates if they redirect to https.
        self._http = http or httpx.AsyncClient(timeout=timeout, verify=False, follow_redirects=True)
        self._owns_http = http is None
        self._pw_key: tuple[int, int] | None = None
        self._sign_key: tuple[int, int] | None = None
        self._seq: int | None = None
        self._stok: str | None = None
        self._aes_key = b""
        self._aes_iv = b""
        # True once the server has identified itself as the mock Deco. A real Deco never does.
        self.demo = False

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    # -- public API --

    async def login(self) -> None:
        self._clear_session()
        try:
            if self._pw_key is None:
                keys = await self._post("/login", "keys", json.dumps({"operation": "read"}))
                self._pw_key = self._parse_key(keys["result"]["password"])
            auth = (await self._post("/login", "auth", json.dumps({"operation": "read"})))["result"]
            self._sign_key = self._parse_key(auth["key"])
            self._seq = int(auth["seq"])
        except (KeyError, IndexError, TypeError, ValueError):
            raise DecoError(BAD_RESPONSE) from None
        self._aes_key = str(secrets.randbelow(_AES_MAX - _AES_MIN) + _AES_MIN).encode()
        self._aes_iv = str(secrets.randbelow(_AES_MAX - _AES_MIN) + _AES_MIN).encode()

        payload = {
            "operation": "login",
            "params": {"password": rsa_encrypt(*self._pw_key, self._password.encode())},
        }
        try:
            body = await self._post("/login", "login", self._encode(payload), authenticated=False)
            data = self._decrypt(body)
        except _SessionExpired:
            raise DecoError(AUTH_FAILED) from None
        code = data.get("error_code")
        if code == ERROR_SESSION_EXPIRED:
            raise DecoError(AUTH_FAILED)
        stok = (data.get("result") or {}).get("stok") if isinstance(data.get("result"), dict) else None
        if code != 0 or not isinstance(stok, str) or not stok:
            raise DecoError(BAD_RESPONSE)
        self._stok = stok
        log.info("Logged in to Deco")

    async def list_clients(self) -> list[Device]:
        data = await self._read("/admin/client", "client_list", {"device_mac": "default"})
        try:
            return parse_client_list(data["result"]["client_list"])
        except (KeyError, TypeError, ValueError, AttributeError):
            raise DecoError(BAD_RESPONSE) from None

    async def list_nodes(self) -> list[Node]:
        """The Deco units in the mesh (nickname and MAC as reported)."""
        data = await self._read("/admin/device", "device_list", {"device_mac": "default"})
        try:
            return [
                Node(name=decode_name(d["nickname"]) if d.get("nickname") else str(d["mac"]), mac=str(d["mac"]))
                for d in data["result"]["device_list"]
            ]
        except (KeyError, TypeError, ValueError, AttributeError):
            raise DecoError(BAD_RESPONSE) from None

    async def list_node_clients(self, node_mac: str) -> set[str]:
        """MAC addresses of the online clients attached to one Deco unit."""
        data = await self._read("/admin/client", "client_list", {"device_mac": node_mac})
        try:
            return {normalize_mac(str(c["mac"])) for c in data["result"]["client_list"] if c.get("online") is not False}
        except (KeyError, TypeError, ValueError, AttributeError):
            raise DecoError(BAD_RESPONSE) from None

    # -- internals --
    async def _read(self, path: str, form: str, params: dict[str, Any]) -> dict[str, Any]:
        """One authenticated read. Logs in first if needed, and once more if the session expired."""
        if self._stok is None:
            await self.login()
        try:
            return await self._read_once(path, form, params)
        except _SessionExpired:
            log.info("Deco session expired, logging in again")
        await self.login()
        try:
            return await self._read_once(path, form, params)
        except _SessionExpired:
            # Another login (for example the Deco app) ended the session again at once.
            # The password was accepted, so callers must not treat this as a bad password.
            raise DecoError(AUTH_FAILED, SESSION_EXPIRED_REASON) from None

    async def _read_once(self, path: str, form: str, params: dict[str, Any]) -> dict[str, Any]:
        payload = {"operation": "read", "params": params}
        body = await self._post(path, form, self._encode(payload), authenticated=True)
        data = self._decrypt(body)
        if data.get("error_code") == ERROR_SESSION_EXPIRED:
            raise _SessionExpired
        if data.get("error_code") not in (0, None):
            raise DecoError(BAD_RESPONSE)
        result = data.get("result")
        if isinstance(result, dict) and result.get("mock") is True:
            self.demo = True
        return data

    @staticmethod
    def _parse_device(c: dict[str, Any]) -> Device:
        mac = normalize_mac(str(c["mac"]))
        name = decode_name(c["name"]) if c.get("name") else mac
        up = float(c.get("up_speed", 0))
        down = float(c.get("down_speed", 0))
        if not (0 <= up < float("inf") and 0 <= down < float("inf")):
            raise ValueError("bad speed")
        return Device(
            name=name,
            mac=mac,
            up_bps=int(up * SPEED_UNIT_TO_BYTES_PER_SEC),
            down_bps=int(down * SPEED_UNIT_TO_BYTES_PER_SEC),
            connection=parse_connection(c.get("wire_type"), c.get("connection_type")),
        )

    @staticmethod
    def _parse_key(raw: list[str]) -> tuple[int, int]:
        return int(raw[0], 16), int(raw[1], 16)

    def _clear_session(self) -> None:
        self._seq = None
        self._stok = None
        self._http.cookies.clear()

    def _encode(self, payload: dict[str, Any]) -> str:
        assert self._sign_key is not None and self._seq is not None
        data = base64.b64encode(
            aes_encrypt(self._aes_key, self._aes_iv, json.dumps(payload, separators=(",", ":")).encode())
        ).decode()
        auth_hash = hashlib.md5(f"{self._username}{self._password}".encode()).hexdigest()
        sign_text = f"k={self._aes_key.decode()}&i={self._aes_iv.decode()}&h={auth_hash}&s={self._seq + len(data)}"
        sign = rsa_encrypt(*self._sign_key, sign_text.encode())
        return f"sign={sign}&data={quote_plus(data)}"

    def _decrypt(self, body: dict[str, Any]) -> dict[str, Any]:
        raw = body.get("data")
        if raw == "":
            raise _SessionExpired
        try:
            data = json.loads(aes_decrypt(self._aes_key, self._aes_iv, base64.b64decode(raw)))
        except Exception:
            raise DecoError(BAD_RESPONSE) from None
        if not isinstance(data, dict):
            raise DecoError(BAD_RESPONSE)
        return data

    async def _post(self, path: str, form: str, content: str, *, authenticated: bool = False) -> dict[str, Any]:
        stok = self._stok if authenticated else ""
        if authenticated and not stok:
            raise _SessionExpired
        url = f"{self._base}/cgi-bin/luci/;stok={stok}{path}"
        try:
            resp = await self._http.post(
                url, params={"form": form}, content=content, headers={"Content-Type": "application/json"}
            )
        except httpx.HTTPError as exc:
            raise DecoError(UNREACHABLE, type(exc).__name__) from None
        if resp.status_code in (401, 403):
            if authenticated:
                raise _SessionExpired
            raise DecoError(AUTH_FAILED)
        if resp.status_code >= 400:
            raise DecoError(BAD_RESPONSE)
        try:
            body = resp.json()
        except ValueError:
            raise DecoError(BAD_RESPONSE) from None
        if not isinstance(body, dict):
            raise DecoError(BAD_RESPONSE)
        code = body.get("error_code")
        if code == ERROR_SESSION_EXPIRED and authenticated:
            raise _SessionExpired
        if code not in (None, 0, ""):
            raise DecoError(BAD_RESPONSE)
        return body
