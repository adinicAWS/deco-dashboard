"""Mock Deco server that speaks the same protocol as DecoClient.

Run with `python -m mock_deco`, then point DECO_HOST at it (for example
`DECO_HOST=localhost:8099`). It accepts DECO_USERNAME / DECO_PASSWORD from the
environment (default admin / admin), so the same .env works for both sides.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import random
import secrets
from urllib.parse import parse_qs

from cryptography.hazmat.primitives.asymmetric import padding as rsa_padding
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Request, Response

from deco_dashboard.deco_client import ERROR_SESSION_EXPIRED, aes_decrypt, aes_encrypt, rsa_block_size

NODES = [("Living Room", "master"), ("Kitchen", "slave"), ("Bedroom", "slave")]
NODE_MACS = [f"AA-BB-CC-11-00-{i:02X}" for i in range(len(NODES))]
CONNECTIONS = [("wireless", "band5"), ("wireless", "band2_4"), ("wired", "wired")]
DEVICE_NAMES = [
    "Laptop", "Phone", "Smart TV", "Games Console", "Tablet", "Desktop PC",
    "Thermostat", "Camera", "Speaker", "Printer", "NAS", "Watch", "E-reader",
]


class _Keypair:
    def __init__(self) -> None:
        self.private = rsa.generate_private_key(public_exponent=65537, key_size=1024)
        nums = self.private.public_key().public_numbers()
        self.n, self.e = nums.n, nums.e

    def hex_pair(self) -> list[str]:
        return [format(self.n, "x"), format(self.e, "x")]

    def decrypt(self, hex_text: str) -> bytes:
        step = rsa_block_size(self.n) * 2
        return b"".join(
            self.private.decrypt(bytes.fromhex(hex_text[i : i + step]), rsa_padding.PKCS1v15())
            for i in range(0, len(hex_text), step)
        )


class MockDeco:
    def __init__(self, username: str, password: str, seed: int | None = None) -> None:
        self.username, self.password = username, password
        self.pw_key, self.sign_key = _Keypair(), _Keypair()
        self.seq = random.randint(100_000, 999_999)
        self.sessions: dict[str, str] = {}  # stok -> cookie
        self.rng = random.Random(seed)
        macs = [f"AA-BB-CC-00-00-{i:02X}" for i in range(len(DEVICE_NAMES))]
        # Typical rate per device in kbit/s (the unit the Deco reports); varies per request.
        self.devices = [(m, n, self.rng.choice([2, 30, 400, 4_000, 20_000]))
                        for m, n in zip(macs, DEVICE_NAMES)]

    def expire_sessions(self) -> None:
        self.sessions.clear()

    def _parse_signed(self, raw_body: bytes) -> tuple[dict, bytes, bytes]:
        form = parse_qs(raw_body.decode())
        data_b64 = form["data"][0]
        sign = dict(p.split("=", 1) for p in self.sign_key.decrypt(form["sign"][0]).decode().split("&"))
        key, iv = sign["k"].encode(), sign["i"].encode()
        expected_hash = hashlib.md5(f"{self.username}{self.password}".encode()).hexdigest()
        if sign["h"] != expected_hash or int(sign["s"]) != self.seq + len(data_b64):
            raise ValueError("bad signature")
        payload = json.loads(aes_decrypt(key, iv, base64.b64decode(data_b64)))
        return payload, key, iv

    @staticmethod
    def _reply(key: bytes, iv: bytes, body: dict) -> dict:
        return {"data": base64.b64encode(aes_encrypt(key, iv, json.dumps(body).encode())).decode()}

    def node_list(self) -> list[dict]:
        return [
            {
                "mac": mac, "role": role, "device_model": "X20", "group_status": "connected",
                "nickname": base64.b64encode(name.encode()).decode(),
            }
            for (name, role), mac in zip(NODES, NODE_MACS)
        ]

    def client_list(self, node_mac: str | None = None) -> list[dict]:
        out = []
        for index, (mac, name, typical) in enumerate(self.devices):
            node_index = index % len(NODES)
            if node_mac not in (None, "default") and node_mac.upper().replace(":", "-") != NODE_MACS[node_index]:
                continue
            wire_type, connection_type = CONNECTIONS[index % len(CONNECTIONS)]
            down = int(typical * self.rng.uniform(0.2, 1.8))
            up = int(down * self.rng.uniform(0.02, 0.3))
            out.append({
                "mac": mac.replace("-", ":").lower(),
                "name": base64.b64encode(name.encode()).decode(),
                "online": True,
                "wire_type": wire_type,
                "connection_type": connection_type,
                "access_host": "1",
                "up_speed": up,
                "down_speed": down,
            })
        return out


def create_app(username: str | None = None, password: str | None = None, seed: int | None = None) -> FastAPI:
    mock = MockDeco(
        username or os.environ.get("DECO_USERNAME", "admin"),
        password or os.environ.get("DECO_PASSWORD", "admin"),
        seed,
    )
    app = FastAPI(title="Mock Deco")
    app.state.mock = mock

    @app.post("/cgi-bin/luci/;stok=/login")
    async def login(request: Request, form: str) -> Response:
        raw = await request.body()
        if form == "keys":
            return _json({"error_code": 0, "result": {"password": mock.pw_key.hex_pair()}})
        if form == "auth":
            return _json({"error_code": 0, "result": {"key": mock.sign_key.hex_pair(), "seq": mock.seq}})
        if form == "login":
            try:
                payload, key, iv = mock._parse_signed(raw)
                supplied = mock.pw_key.decrypt(payload["params"]["password"]).decode()
            except Exception:
                return Response(status_code=403)
            if supplied != mock.password:
                return _json(mock._reply(key, iv, {"error_code": ERROR_SESSION_EXPIRED, "result": {"attemptsAllowed": 9}}))
            stok, cookie = secrets.token_hex(16), secrets.token_hex(8)
            mock.sessions[stok] = cookie
            resp = _json(mock._reply(key, iv, {"error_code": 0, "result": {"stok": stok}}))
            resp.set_cookie("sysauth", cookie, path="/")
            return resp
        return Response(status_code=404)

    @app.post("/cgi-bin/luci/;stok={stok}/admin/client")
    async def clients(stok: str, request: Request, form: str) -> Response:
        if mock.sessions.get(stok) is None or request.cookies.get("sysauth") != mock.sessions[stok]:
            return _json({"error_code": ERROR_SESSION_EXPIRED})
        try:
            payload, key, iv = mock._parse_signed(await request.body())
        except Exception:
            return Response(status_code=403)
        node_mac = (payload.get("params") or {}).get("device_mac")
        return _json(mock._reply(key, iv, {"error_code": 0, "result": {"mock": True, "client_list": mock.client_list() if node_mac in (None, "default") else mock.client_list(node_mac)}}))

    @app.post("/cgi-bin/luci/;stok={stok}/admin/device")
    async def devices(stok: str, request: Request, form: str) -> Response:
        if mock.sessions.get(stok) is None or request.cookies.get("sysauth") != mock.sessions[stok]:
            return _json({"error_code": ERROR_SESSION_EXPIRED})
        try:
            _, key, iv = mock._parse_signed(await request.body())
        except Exception:
            return Response(status_code=403)
        return _json(mock._reply(key, iv, {"error_code": 0, "result": {"mock": True, "device_list": mock.node_list()}}))

    return app


def _json(body: dict) -> Response:
    return Response(json.dumps(body), media_type="application/json")
