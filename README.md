# CloudStream

**Assignment submissions you can prove.** A serverless portal where students submit PDFs (on the web or from Telegram), every submission gets a tamper-proof receipt, and teachers get AI-drafted marks, copy detection and class insights. Built for **UCS531 Cloud Computing** (Thapar Institute) by **Team Upstream**, deployed on **Microsoft Azure**.

| | |
|---|---|
| **Live app** | https://cloudstreamrqypgl.z12.web.core.windows.net |
| **Telegram bot** | https://t.me/claudstream_bot |
| **Demo mode (no login)** | add `?mock=1` to the live address |
| **Team** | Avnish Raj (1024170125), [Member 2], [Member 3] |

## The problem

Assignments arrive on WhatsApp, email and drives. "I submitted on time" cannot be proved, so deadlines are argued about, and teachers open and mark dozens of PDFs one by one.

## What it does

**Teachers:** create classes (students join with a code); post assignments with a deadline, grace period, late-penalty percentage and rubric; watch submissions arrive live; review each one beside an AI-drafted grade; release marks; export a CSV or a ZIP of all PDFs.

**Students:** join a class; upload a PDF on the website **or send it to the Telegram bot**; get an instant **receipt** (ID, cloud timestamp, SHA-256 fingerprint, QR code); re-submit before the deadline (every version is kept); get deadline reminders by Telegram and email and a calendar feed.

**Trust features**

* **Cloud-issued time.** The receipt time comes from the Azure Event Grid event, never from the student's device.
* **Write-once archive + hash-chained ledger.** Files are stored under an immutability policy; each ledger entry contains the previous entry's hash, so changing any record breaks the chain.
* **Public verify page.** Anyone can check a file against a receipt; the SHA-256 is computed in the browser, so the PDF never leaves the device.
* **AI that assists, never decides.** Gemini drafts marks per rubric criterion; embedding-based similarity flags copied (even reworded) answers (0.93 likely copied, 0.88 worth a look); a prompt-injection guard catches hidden instructions in a PDF. The teacher's released grade is the only one students see.
* **Late policy and email verification.** The server marks each file on time, in grace or late and applies the teacher's penalty at grading; new accounts confirm a 6-digit email code.

## Architecture (all serverless)

```
Browser ──HTTPS──► Azure Functions (HTTP API, JWT) ──► Cosmos DB (7 containers)
   │                      │ short-lived write-only SAS link
   └── PDF upload ───────►│──► Blob Storage "incoming"
Telegram ─► webhook ──────┘          │ BlobCreated
                                     ▼
                     Event Grid ─► Storage Queue ─► Function: pipeline
   validate ► SHA-256 + write-once archive ► ledger ► receipt ► AI review ► similarity
```

| Need | Azure service |
|---|---|
| Website | Blob Storage static website |
| API, pipeline, reminders | Azure Functions (Python, Consumption plan) |
| Files and write-once archive | Blob Storage (immutability policy) |
| Upload event and retries | Event Grid → Storage Queue (+ poison queue) |
| Data | Cosmos DB (NoSQL) |
| Email | Communication Services |
| Logs | Application Insights |

The optional steps (receipt, AI, similarity) never block a submission. Duplicate events are handled by a run lock, and two simultaneous submissions cannot take the same ledger position. The backend sits behind a small **provider layer**, so the same handlers also run on **AWS** (S3, Lambda, Step Functions, DynamoDB); the same tests run on both, but only Azure is deployed.

## Repository layout

```
backend/functions/   one folder per API area (auth, assignments, submissions, grading,
                     pipeline, insights, reminders, telegram, public verify)
backend/layer/       shared code: provider layer (cloud/), ledger, AI, similarity, auth
backend/azure/       Azure Functions entry points and the queue-driven pipeline runner
frontend/            React + TypeScript + Vite + Tailwind web app (incl. demo mode)
infra/azure/         main.bicep (infrastructure as code)
scripts/             deploy_azure.sh, update_azure.sh, smoke_azure.py, seed_demo.py, ...
tests/               80 automated tests (flows run against AWS and Azure stand-ins)
docs/                azure.md, demo-script.md, viva.md, demo PDFs
```

## Run and deploy

**Try the UI locally (demo mode, no cloud needed)**
```bash
cd frontend && npm ci && npm run dev      # open http://localhost:5173/?mock=1
```

**Run the tests**
```bash
pip install -r requirements-dev.txt
pytest -q
```

**Deploy to Azure** (needs the Azure CLI, Node 20+ and Python 3.11+; see `docs/azure.md`)
```bash
az login
scripts/deploy_azure.sh --teacher-email you@example.com      # creates everything, publishes, smoke-tests
scripts/update_azure.sh                                      # later: republish code only
python scripts/smoke_azure.py                                # end-to-end check of the live system
```
Teardown: `az group delete --name cloudstream-rg --yes`.

**Settings** (Function app settings; never commit values)

| Setting | Purpose |
|---|---|
| `AI_PROVIDER=gemini`, `GEMINI_API_KEY` | AI drafts and embeddings (off if unset) |
| `EMAIL_VERIFICATION=on` | require a 6-digit email code at sign-up |
| `TELEGRAM_BOT_USERNAME` and the bot token / webhook secret | enable the Telegram bot (`scripts/setup_telegram.py`) |

## Security notes

Passwords are scrypt-hashed and sign-in returns an 8-hour signed token; every route checks the token and role. Upload links last 5 minutes, are write-only and limited to one file name. The Telegram webhook requires a secret header, and account linking uses a one-time 15-minute code. Verification codes are stored only as keyed hashes. **No secrets are stored in this repository.**

## Limitations and next steps

Text-based PDFs only (OCR for scans is future work); own sign-in with no rate limiting (move to Microsoft Entra External ID); archive retention is a short, unlocked demo setting; Azure Functions' first request after idle can be slow. Next: OCR, more file types, an LMS integration and a real-time dashboard.

## Documentation

[`docs/azure.md`](docs/azure.md) (Azure deployment and limits) · [`docs/demo-script.md`](docs/demo-script.md) (demo script) · [`docs/viva.md`](docs/viva.md) (viva Q&A)

*UCS531 Cloud Computing · Thapar Institute of Engineering and Technology · Team Upstream*
