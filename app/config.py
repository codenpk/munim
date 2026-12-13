"""Settings read from environment variables (.env locally, Secret Manager on Cloud Run).

Never commit real keys. Copy .env.example to .env and fill it in.
"""
import os
from dataclasses import dataclass

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # dotenv is optional in production
    pass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class Settings:
    # --- Sandbox (Quicko GSP) ---
    # Use the TEST key/secret (prefix key_test_) for the demo. Live keys create real e-way bills.
    sandbox_host: str = _env("SANDBOX_HOST", "https://test-api.sandbox.co.in")
    sandbox_api_key: str = _env("SANDBOX_API_KEY")
    sandbox_api_secret: str = _env("SANDBOX_API_SECRET")
    sandbox_api_version: str = _env("SANDBOX_API_VERSION", "1.0")
    # Paths: copy the exact ones from your Postman collection if they differ.
    sandbox_auth_path: str = _env("SANDBOX_AUTH_PATH", "/authenticate")
    ewb_auth_path: str = _env("EWB_AUTH_PATH", "/gst/compliance/e-way-bill/tax-payer/authenticate")
    ewb_generate_path: str = _env("EWB_GENERATE_PATH", "/gst/compliance/e-way-bill/consignor/bill")
    ewb_vehicle_path: str = _env("EWB_VEHICLE_PATH", "/gst/compliance/e-way-bill/consignor/bill/{ewb_no}/vehicle")
    # E-way bill portal API user (test credentials from Sandbox's test cases in test mode).
    ewb_username: str = _env("EWB_USERNAME")
    ewb_password: str = _env("EWB_PASSWORD")
    ewb_gstin: str = _env("EWB_GSTIN")

    # --- Gemini on Vertex AI (uses your Google Cloud credits) ---
    gcp_project: str = _env("GOOGLE_CLOUD_PROJECT")
    gcp_location: str = _env("GOOGLE_CLOUD_LOCATION", "us-central1")
    # Set this to the latest Flash model listed in Vertex AI Model Garden for your project.
    gemini_model: str = _env("GEMINI_MODEL", "gemini-2.5-flash")

    # --- MSMED Act interest ---
    # Interest = 3x the RBI Bank Rate, compounded monthly (MSMED Act s.16).
    # VERIFY the current RBI Bank Rate before the demo and set it here.
    rbi_bank_rate_pct: float = float(_env("RBI_BANK_RATE_PCT", "5.50"))

    # Local data file (demo ledger). Swap for Firestore/Cloud SQL later.
    data_file: str = _env("DATA_FILE", "data/store.json")
    # When true, e-way bill calls are simulated (for offline UI work only).
    ewb_dry_run: bool = _env("EWB_DRY_RUN", "false").lower() == "true"


settings = Settings()
