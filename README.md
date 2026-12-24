# SciDigest — Grounded Weekly Scientific Curation

A low-cost tool for weekly scientific curation: it searches academic databases, summarizes only verified articles and delivers them by e-mail and on a web page.

This is the **English version** (branch `english`). The Portuguese version is on branch `main`.

- **Multi-source academic discovery with anti-hallucination safeguards**: combines structured academic APIs (**OpenAlex**, **Semantic Scholar**, **Europe PMC**, **PubMed/NCBI**, **SciELO** and **arXiv**) with cross-validation and DOI/metadata enrichment through **Crossref**.
- **Structured outputs with metadata anchoring**: Gemini receives only verified candidates, identified by `candidate_id`, and returns strict JSON (`DigestSynthesisSchema`). DOI, authors, journal, date and canonical URL always come from the verified record.
- **Idempotency and weekly deduplication**: unique key `(subscription_id, article_hash)` in `sent_articles` (priority DOI → arXiv ID → PMID → normalized URL) and `(subscription_id, week_key)` in `weekly_digests`.
- **Two-phase scheduling in the user's time zone**:
  1. **Preparation** (about 30 minutes before the local `preferred_time`): searches, validates, summarizes and publishes the web page.
  2. **Delivery** (at the chosen local time): sends an e-mail with the week's references and a link to the digest page.
- **Delivery through Gmail SMTP (App Password)**: STARTTLS on port 587 or SSL on port 465.

Summaries are written in English by default; Portuguese and Spanish can be chosen when subscribing.

## Project structure

```text
scidigest/
├── docker-compose.yml        # PostgreSQL 16 + FastAPI backend + Next.js frontend
├── .env.example              # Environment variables (Gemini, Gmail App Password, Postgres)
├── apache-scidigest.conf     # Example Apache HTTPS reverse proxy
├── backend/
│   ├── app/
│   │   ├── connectors/       # Academic APIs, aggregation and DOI verification
│   │   ├── services/         # Gemini curator, curation pipeline, e-mail, scheduler
│   │   ├── routers/          # health, subscriptions, digests
│   │   └── utils/            # DOI/arXiv/URL normalization, rate limiting
│   └── tests/                # pytest suite
└── frontend/
    └── src/
        ├── app/              # Signup, digest and management pages; API proxy
        └── components/
```

## Running with Docker Compose

1. Create `.env` from the template:
   ```bash
   cp .env.example .env
   ```
2. Fill in:
   - `GEMINI_API_KEY`: your [Google AI Studio](https://aistudio.google.com/apikey) key
   - `SMTP_USERNAME` and `SMTP_PASSWORD`: your Gmail address and an [App Password](https://myaccount.google.com/apppasswords) (requires 2-step verification)
   - `APP_BASE_URL`: public URL of your service (e.g. `https://scidigest.example.org` or `http://localhost:8530`)
   - `POSTGRES_PASSWORD`: a strong database password
3. Build and start:
   ```bash
   docker compose up -d --build
   ```
4. Open the frontend at <http://127.0.0.1:8530/scidigest> (the path follows `NEXT_PUBLIC_BASE_PATH`).

Ports are bound to `127.0.0.1` only and PostgreSQL stays on the internal Docker network. Use [`apache-scidigest.conf`](./apache-scidigest.conf) to publish it over HTTPS.

The container names and ports are the same as in the Portuguese version. To run both on one host, change `container_name` and the ports in one of them.

## Backend tests

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pytest -v
```

## Citation and license

See [CITATION.cff](CITATION.cff). Released under the [MIT License](LICENSE).
