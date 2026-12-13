# Munim AI: voice-first invoicing, e-way bills and collections for MSMEs

Built for **Build with Google Gemini** (Voice-Driven Agentic Workflow Automation).

The owner speaks in Kannada, Hindi, Tamil or English (mixed). Munim AI:

1. **Bill banao:** turns speech into a GST invoice, reads it back in the owner's language, and saves it only after "haan".
2. **Gate:** files the **e-way bill (Part A) in the GSP sandbox** (Sandbox by Quicko), then reads the **truck's number plate from a photo** with Gemini vision, reads it back, and updates **Part B**.
3. **Vasooli:** tracks dues, works out **MSMED Act interest** (3× RBI Bank Rate, compounded monthly), and drafts reminders or a demand letter in the buyer's language.
4. **Ask:** "Sabse zyada kiska baaki hai?" is answered from the ledger only.

## Run locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # fill in TEST keys; never commit .env
gcloud auth application-default login
uvicorn app.main:app --reload
# open http://localhost:8000  (the mic needs localhost or https)
```

### Before the first real e-way bill
- In the Sandbox dashboard, switch to **test** keys (`key_test_...`).
- Open the **E-Way Bill Authenticate** request in the Postman collection and copy its exact URL path into `EWB_AUTH_PATH`, and the environment's `sandbox_host` into `SANDBOX_HOST`.
- Copy the **test GSTIN and e-way bill credentials** from Sandbox's test cases into `.env`, and put the test GSTINs into `data/store.json` (seller and customers). The sandbox rejects other GSTINs.
- Set `RBI_BANK_RATE_PCT` to the current RBI Bank Rate.

## Deploy to Cloud Run

```bash
gcloud services enable run.googleapis.com aiplatform.googleapis.com secretmanager.googleapis.com
printf '%s' "$SANDBOX_API_SECRET" | gcloud secrets create sandbox-secret --data-file=-
printf '%s' "$EWB_PASSWORD"       | gcloud secrets create ewb-password --data-file=-
gcloud run deploy munim-ai --source . --region asia-south1 --allow-unauthenticated \
  --set-env-vars GOOGLE_CLOUD_PROJECT=$PROJECT,GOOGLE_CLOUD_LOCATION=us-central1,GEMINI_MODEL=$GEMINI_MODEL,SANDBOX_HOST=$SANDBOX_HOST,SANDBOX_API_KEY=$SANDBOX_API_KEY,EWB_USERNAME=$EWB_USERNAME,EWB_GSTIN=$EWB_GSTIN,EWB_AUTH_PATH=$EWB_AUTH_PATH,RBI_BANK_RATE_PCT=$RBI_BANK_RATE_PCT \
  --set-secrets SANDBOX_API_SECRET=sandbox-secret:latest,EWB_PASSWORD=ewb-password:latest
```
Give the Cloud Run service account the **Vertex AI User** and **Secret Manager Secret Accessor** roles. The demo ledger lives in `/tmp` on Cloud Run and resets on restart, which is fine for a demo.

## Benchmark (per language, real noise)
Record clips on the factory floor with machines running, list them in `bench/manifest.csv`, then:
```bash
python -m bench.benchmark
```
Writes `bench/results.md` (accuracy per field and per language) for the README and the demo.

## Tests
```bash
pip install pytest && pytest -q
```

## Safety
- Every amount, customer and vehicle number is read back; nothing is filed without a "yes".
- Demand letters are drafts for the owner, not legal advice.
- Keys stay in `.env` / Secret Manager. Rotate any key that was ever pasted into chat or a repo.
