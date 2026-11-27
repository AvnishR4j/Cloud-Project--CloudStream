<div align="center">

# ☁️ CloudStream

### Assignment submissions you can prove.

A serverless portal where students submit PDFs on the web or from Telegram, every submission gets a **tamper-proof receipt**, and teachers get **AI-drafted marks**, copy detection and class insights.

![Azure](https://img.shields.io/badge/Microsoft_Azure-serverless-0F6CBD?logo=microsoftazure&logoColor=white)
![Python](https://img.shields.io/badge/Backend-Python_3.11-3776AB?logo=python&logoColor=white)
![React](https://img.shields.io/badge/Frontend-React_+_TypeScript-61DAFB?logo=react&logoColor=black)
![Tests](https://img.shields.io/badge/tests-80_passing-0F7B50)

**[Live app](https://cloudstreamrqypgl.z12.web.core.windows.net)** · **[Demo mode (no login)](https://cloudstreamrqypgl.z12.web.core.windows.net/?mock=1)** · **[Telegram bot](https://t.me/claudstream_bot)**

*UCS531 Cloud Computing · Thapar Institute of Engineering and Technology · Team Upstream*
*Laishram Amarjit (1024170129) · Avnish Raj (1024170125) · Deepanjan Baral (1024170053)*
*Submitted to Ishani Rana*

</div>

---

## Why

Assignments arrive on WhatsApp, email and drives. "I submitted on time" can't be proved, so deadlines get argued about, and teachers open and mark dozens of PDFs one by one. CloudStream gives one place to submit, **proof of when and what was submitted**, and tools that make marking faster.

| Teachers | Students |
|---|---|
| Create classes (join by code) | Join a class with a code |
| Post assignments: deadline, grace period, **late penalty**, rubric | Upload a PDF on the web **or send it to the Telegram bot** |
| Watch submissions arrive live | Get an instant **receipt** (ID, cloud time, SHA-256, QR code) |
| Review beside an **AI-drafted grade**; release marks | Re-submit before the deadline; every version is kept |
| Export CSV or a ZIP of all PDFs; class insights | Deadline reminders by Telegram and email, calendar feed |

<table>
<tr>
<td width="33%"><img src="docs/images/receipt.jpg" alt="Receipt"><br><sub><b>Receipt</b> with cloud time, SHA-256 and QR code</sub></td>
<td width="33%"><img src="docs/images/ai-review.jpg" alt="AI review"><br><sub><b>AI draft</b> against the rubric; the teacher decides</sub></td>
<td width="33%"><img src="docs/images/integrity.jpg" alt="Integrity"><br><sub><b>Integrity</b>: copied answers and hidden instructions flagged</sub></td>
</tr>
</table>

## What makes it trustworthy

* **Cloud-issued time**: the receipt time comes from the Azure Event Grid event, never from the student's device.
* **Write-once archive + hash-chained ledger**: each ledger entry contains the previous entry's hash, so changing any record breaks the chain.
* **Public verify page**: anyone can check a file against a receipt; the hash is computed in the browser, so the PDF never leaves the device.
* **AI assists, never decides**: Gemini drafts marks per rubric criterion; embedding similarity flags reworded copies (0.93 likely copied, 0.88 worth a look); a guard catches hidden prompt-injection text. Only the teacher's released grade is shown to students.
* **Telegram bot**: link once from the profile, then send a PDF. It goes through the **same pipeline** and returns the same receipt. `/pending` lists open work; reminders arrive in the chat.

## Architecture: fully serverless on Azure

<img src="docs/images/architecture.jpg" alt="CloudStream architecture on Azure">

| Need | Azure service |
|---|---|
| Website | Blob Storage static website |
| API, pipeline, reminders | Azure Functions (Python, Consumption plan) |
| Files, write-once archive | Blob Storage with an immutability policy |
| Upload event, retries | Event Grid → Storage Queue (+ poison queue) |
| Data | Cosmos DB (NoSQL) |
| Email, logs | Communication Services, Application Insights |

**Upload flow:** the browser gets a 5-minute, write-only SAS link and uploads straight to Blob Storage → Event Grid → queue → pipeline: *validate → SHA-256 + archive → ledger → receipt → AI review → similarity*. The last three never block a submission. Retries, a poison queue and a run lock handle failures and duplicate events. The backend sits behind a **provider layer**, so the same code also runs on AWS; the same tests run on both, and Azure is the live deployment.

## Run it

```bash
# UI locally in demo mode (no cloud needed)
cd frontend && npm ci && npm run dev          # http://localhost:5173/?mock=1

# tests
pip install -r requirements-dev.txt && pytest -q

# deploy to Azure (Azure CLI, Node 20+, Python 3.11+; details in docs/azure.md)
az login
scripts/deploy_azure.sh --teacher-email you@example.com
scripts/update_azure.sh                       # later: republish code only
python scripts/smoke_azure.py                 # end-to-end check of the live system
```

Optional app settings (never commit values): `AI_PROVIDER=gemini` + `GEMINI_API_KEY` (AI), `EMAIL_VERIFICATION=on` (6-digit email code at sign-up), `TELEGRAM_BOT_USERNAME` + bot token/webhook secret (`scripts/setup_telegram.py`).

## Repository layout

```
backend/functions/   API areas: auth, assignments, submissions, grading, pipeline,
                     insights, reminders, telegram, public verify
backend/layer/       shared code: provider layer (cloud/), ledger, AI, similarity, auth
backend/azure/       Azure Functions entry points and the queue-driven pipeline runner
frontend/            React + TypeScript + Vite + Tailwind app (includes demo mode)
infra/azure/         main.bicep (infrastructure as code)
scripts/             deploy, update, smoke test, Telegram setup, demo data
tests/  docs/        80 automated tests · Azure notes, demo script, viva Q&A
```

## Security and limits

Passwords are scrypt-hashed; sign-in returns an 8-hour signed token and every route checks role. Upload links are write-only and limited to one file name. The Telegram webhook requires a secret header and linking uses a one-time 15-minute code. **No secrets are stored in this repository.**
Limits: text-based PDFs only (OCR is future work); own sign-in without rate limiting (Microsoft Entra External ID is the next step); the archive retention is a short, unlocked demo setting.

📚 More: [`docs/azure.md`](docs/azure.md) · [`docs/demo-script.md`](docs/demo-script.md) · [`docs/viva.md`](docs/viva.md)
