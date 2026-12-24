# SciDigest — Curadoria Científica Semanal Fundamentada

Ferramenta completa, confiável e de baixo custo operacional para curadoria científica semanal com:

- **Descoberta acadêmica multi-fonte + anti-alucinação**: combina APIs acadêmicas estruturadas (**OpenAlex**, **Semantic Scholar**, **Europe PMC**, **PubMed/NCBI**, **SciELO** e **arXiv**) com validação cruzada e enriquecimento de DOI/metadados via **Crossref**.
- **Saída Estruturada (Structured Outputs)** com ancoragem de metadados: o Gemini recebe apenas candidatos verificados identificados por `candidate_id` e retorna JSON estrito (`DigestSynthesisSchema`). DOI, autores, periódico, data e URL canônica são sempre ancorados no registro verificado, eliminando referências inventadas.
- **Idempotência e Deduplicação Semanal**: chave única `(subscription_id, article_hash)` em `sent_articles` (prioridade DOI → arXiv ID → PMID → URL normalizada) e `(subscription_id, week_key)` em `weekly_digests`.
- **Agendamento em 2 Fases por Fuso Horário do Usuário**:
  1. **Preparação** (~30 min antes do horário local `preferred_time` no fuso IANA da assinatura): busca, valida, sintetiza e publica na página web.
  2. **Disparo** (no horário local escolhido): envia e-mail limpo com referências da semana e CTA para a página dedicada de resumos.
- **Entrega via Gmail SMTP (Senha de App)**: suporte pronto a `smtp.gmail.com` (STARTTLS porta 587 ou SSL porta 465).

---

## Estrutura do Projeto

```text
scidigest/
├── docker-compose.yml        # PostgreSQL 16 + FastAPI Backend + Next.js Frontend
├── .env.example              # Variáveis de ambiente (Gemini, Gmail App Password, Postgres)
├── apache-scidigest.conf     # Exemplo de VirtualHost Apache com proxy reverso HTTPS
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py           # FastAPI + lifespan (init DB + APScheduler)
│   │   ├── config.py         # Pydantic Settings
│   │   ├── database.py       # SQLAlchemy 2.0
│   │   ├── models.py         # Subscription, WeeklyDigest, ArticleSummary, SentArticle
│   │   ├── schemas.py        # Schemas API + Schemas JSON estritos do Gemini
│   │   ├── utils/
│   │   │   └── normalization.py   # Canonicalização DOI/arXiv/URL e hash SHA-256
│   │   ├── connectors/
│   │   │   ├── openalex.py         # OpenAlex Works API
│   │   │   ├── semantic_scholar.py # Semantic Scholar Academic Graph API (bulk search)
│   │   │   ├── europepmc.py        # Europe PMC REST API (PubMed + PMC + bioRxiv/medRxiv)
│   │   │   ├── pubmed.py           # NCBI E-utilities (esearch + efetch XML)
│   │   │   ├── scielo.py           # SciELO (via membros oficiais SciELO na Crossref API)
│   │   │   ├── arxiv.py            # arXiv Atom API
│   │   │   ├── crossref.py         # Verificação e enriquecimento de DOI via Crossref
│   │   │   └── aggregator.py       # Fan-out paralelo, merge e deduplicação
│   │   ├── services/
│   │   │   ├── gemini_curator.py     # Tradução de termos e Structured Outputs (JSON estrito)
│   │   │   ├── curation_pipeline.py  # Pipeline idempotente completo
│   │   │   ├── email_service.py      # Envio Gmail SMTP (Senha de App) + template HTML
│   │   │   └── scheduler.py          # Agendador semanal por fuso horário
│   │   └── routers/
│   │       ├── health.py
│   │       ├── subscriptions.py
│   │       └── digests.py
│   └── tests/                # Suíte pytest (normalização, conectores, pipeline, scheduler, API)
└── frontend/
    ├── Dockerfile
    └── src/
        ├── app/
        │   ├── page.tsx                  # Cadastro de assinaturas
        │   ├── digest/[token]/page.tsx   # Página dedicada de resumos e histórico semanal
        │   ├── manage/[token]/page.tsx   # Gerenciamento, disparo manual e teste SMTP
        │   └── api/[...path]/route.ts    # Proxy dinâmico para o backend FastAPI
        └── components/
```

---

## Como Subir com Docker Compose

1. **Crie o `.env` a partir do modelo:**
   ```bash
   cd /home/doctor/scidigest
   cp .env.example .env
   ```

2. **Preencha no `.env`:**
   - `GEMINI_API_KEY`: sua chave da [Google AI Studio](https://aistudio.google.com/apikey)
   - `GEMINI_MODEL`: modelo suportado na sua conta (padrão `gemini-2.5-flash`)
   - `SMTP_USERNAME` e `SMTP_PASSWORD`: seu e-mail Gmail e uma **Senha de App** (16 caracteres gerada em [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords) com 2FA ativo)
   - `APP_BASE_URL`: URL pública do seu serviço (ex.: `https://scidigest.seudominio.com` ou `http://localhost:8530`)
   - `POSTGRES_PASSWORD`: senha segura para o banco

3. **Construa e inicie os containers:**
   ```bash
   docker compose up -d --build
   ```

4. **Acesse localmente (ou via proxy Apache HTTPS):**
   - Frontend Next.js: `http://127.0.0.1:8530`
   - Backend FastAPI / OpenAPI Docs: `http://127.0.0.1:8531/docs`

> **Segurança:** por padrão, `docker-compose.yml` expõe as portas apenas em `127.0.0.1` (`8530` e `8531`) e mantém o PostgreSQL isolado na rede interna do Docker. Use o modelo [`apache-scidigest.conf`](./apache-scidigest.conf) para publicar com HTTPS.

---

## Executando os Testes do Backend

```bash
cd /home/doctor/scidigest/backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pytest -v
```
