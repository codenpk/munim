"""Client for Sandbox (sandbox.co.in, Quicko GSP) e-way bill APIs.

Two logins:
1. Sandbox platform: API key + secret -> access token (24 h). Sent in the `authorization`
   header WITHOUT "Bearer", plus `x-api-key` on every call.
2. E-way bill session: taxpayer's e-way bill API username/password + GSTIN -> an e-way bill
   access token, used in `authorization` for the e-way bill calls.

Responses are wrapped as {code, data, transaction_id, timestamp}. NIC's own result sits in
`data` with status "1" for success or "0" plus error codes.
"""
from __future__ import annotations

import logging
import time
import uuid
from typing import Any

import httpx

from .config import settings

log = logging.getLogger("munim.sandbox")


class SandboxError(RuntimeError):
    def __init__(self, message: str, body: Any = None):
        super().__init__(message)
        self.body = body


def _find_token(body: Any) -> str | None:
    """Sandbox has used both top-level and data-level access_token over versions."""
    if isinstance(body, dict):
        for k in ("access_token", "accessToken", "authToken", "token"):
            if isinstance(body.get(k), str):
                return body[k]
        if isinstance(body.get("data"), dict):
            return _find_token(body["data"])
    return None


class SandboxClient:
    def __init__(self, http: httpx.Client | None = None):
        if settings.sandbox_api_key.startswith("key_live_"):
            log.warning("SANDBOX_API_KEY is a LIVE key: e-way bills will be real. Use key_test_ for demos.")
        self.http = http or httpx.Client(base_url=settings.sandbox_host, timeout=30)
        self._platform_token: str | None = None
        self._platform_at = 0.0
        self._ewb_token: str | None = None
        self._ewb_at = 0.0

    # ---------- auth ----------
    def _base_headers(self) -> dict:
        return {"x-api-key": settings.sandbox_api_key, "x-api-version": settings.sandbox_api_version,
                "accept": "application/json", "content-type": "application/json"}

    def platform_token(self) -> str:
        if self._platform_token and time.time() - self._platform_at < 23 * 3600:
            return self._platform_token
        r = self.http.post(settings.sandbox_auth_path,
                           headers={**self._base_headers(), "x-api-secret": settings.sandbox_api_secret})
        body = self._json(r)
        tok = _find_token(body)
        if not tok:
            raise SandboxError("Sandbox authenticate returned no token", body)
        self._platform_token, self._platform_at = tok, time.time()
        return tok

    def ewb_token(self) -> str:
        # NIC sandbox sessions are short; refresh every 50 minutes to be safe.
        if self._ewb_token and time.time() - self._ewb_at < 50 * 60:
            return self._ewb_token
        r = self.http.post(settings.ewb_auth_path,
                           headers={**self._base_headers(), "authorization": self.platform_token()},
                           json={"username": settings.ewb_username, "password": settings.ewb_password,
                                 "gstin": settings.ewb_gstin})
        body = self._json(r)
        tok = _find_token(body)
        if not tok:
            raise SandboxError("E-way bill authenticate returned no token", body)
        self._ewb_token, self._ewb_at = tok, time.time()
        return tok

    # ---------- e-way bill ----------
    def generate(self, payload: dict) -> dict:
        """Returns NIC data: ewayBillNo, ewayBillDate, validUpto, alert."""
        if settings.ewb_dry_run:
            return {"ewayBillNo": int("1" + str(uuid.uuid4().int)[:11]), "ewayBillDate": "dry-run",
                    "validUpto": None, "alert": "DRY RUN: not sent to Sandbox"}
        r = self.http.post(settings.ewb_generate_path, json=payload, headers=self._ewb_headers())
        return self._nic_result(r, "generate e-way bill")

    def update_vehicle(self, ewb_no: str, payload: dict) -> dict:
        """Returns NIC data: vehUpdDate, validUpto."""
        if settings.ewb_dry_run:
            return {"vehUpdDate": "dry-run", "validUpto": "dry-run", "alert": "DRY RUN"}
        path = settings.ewb_vehicle_path.format(ewb_no=ewb_no)
        r = self.http.put(path, json=payload, headers=self._ewb_headers())
        return self._nic_result(r, "update Part B")

    # ---------- helpers ----------
    def _ewb_headers(self) -> dict:
        return {**self._base_headers(), "authorization": self.ewb_token()}

    @staticmethod
    def _json(r: httpx.Response) -> Any:
        try:
            body = r.json()
        except ValueError:
            raise SandboxError(f"HTTP {r.status_code}: not JSON", r.text[:500])
        if r.status_code >= 400:
            raise SandboxError(f"HTTP {r.status_code}", body)
        return body

    def _nic_result(self, r: httpx.Response, what: str) -> dict:
        body = self._json(r)
        data = body.get("data", body) if isinstance(body, dict) else body
        # NIC style: status "1" ok; "0" with error.errorCodes. Some wrappers return the result directly.
        if isinstance(data, dict) and str(data.get("status", "1")) == "0":
            codes = (data.get("error") or {}).get("errorCodes") or data.get("error")
            raise SandboxError(f"{what} rejected by NIC: error codes {codes}", body)
        if isinstance(data, dict) and isinstance(data.get("data"), dict):
            data = data["data"]
        return data
