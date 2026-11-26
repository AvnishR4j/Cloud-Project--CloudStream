# CloudStream on Azure

Why this exists: the AWS account could not be activated (card and phone verification), so the whole backend was
ported behind a provider layer. The AWS build still works; the 80-test suite runs the same flows on both.

## Before you deploy

1. **Get Azure credit.** Students: https://azure.microsoft.com/free/students (sign in with the Thapar email;
   $100 credit, no card). Otherwise the normal free account (needs a card).
2. `brew install azure-cli` then `az login`.
3. Node 20+ and Python 3.11+ on the machine.

## Deploy

```bash
scripts/deploy_azure.sh --teacher-email you@thapar.edu
```

It registers providers, creates the resource group, deploys `infra/azure/main.bicep`, publishes the Functions app,
publishes the website, then signs in as the teacher (creating the account) and runs a real end-to-end submission.
It prints the website address at the end. Teardown: `az group delete --name cloudstream-rg --yes`.

| Problem | Fix |
|---|---|
| "free tier" error from Cosmos DB | `--no-cosmos-free` |
| quota or region error (often Functions "Dynamic VMs") | `--location southindia` (or `eastasia`, `uksouth`, `westeurope`) |
| the subscription limits regions | use one of the regions the portal allows for it |
| AI wanted | `--ai gemini --gemini-key KEY` (Bedrock is AWS-only) |

## What maps to what

| Need | AWS | Azure | Notes |
|---|---|---|---|
| Server-side timestamp | S3 event time | Event Grid `eventTime` | both come from the storage service, not the client |
| Write-once archive | Object Lock | container immutability policy | 1 day, unlocked: lock it for real use |
| Size/type limits on upload | presigned POST conditions | client check + pipeline `check_pdf` | a SAS URL cannot cap size; oversize files are rejected and recorded |
| Ledger "no two entries share a position" | DynamoDB conditional put | Cosmos `create_item` (409 if the id exists) | Strong consistency on the account |
| Counters | DynamoDB `ADD` | etag-checked read-modify-write | tested under interleaving |
| Pipeline | Step Functions | `pipeline_runner.run` on a queue | same steps, retries, rejects; AI/receipt/similarity never block |
| Duplicate events | execution name already exists | run-lock blob created if absent | one run per file |

## Honest limits

* The deployment is live and a smoke test (`scripts/smoke_azure.py`) drives it end to end. Email goes through
  Communication Services' managed domain, so messages can land in spam.
* Sign-in is our own (scrypt + HS256 token, 8 hours, stored in the browser). New accounts confirm their email with a
  6-digit code (`EMAIL_VERIFICATION=on`). There is no password reset; a good next step is Microsoft Entra External ID.
* Sign-in has no rate limiting.
* Functions run on the Consumption plan: the first request after idle can take several seconds.
* The archive's immutability period is 1 day and unlocked (a demo setting).
