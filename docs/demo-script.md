# CloudStream demo script (7 minutes)

One story: a teacher posts Lab 7, a student submits from the web and from Telegram, the pipeline proves
the timing, AI helps the teacher grade, and anyone can verify a receipt.

## Setup (morning of the evaluation)

| Device | Signed in as | Open tabs |
| --- | --- | --- |
| Laptop 1 (projector) | Teacher | 1. Assignments dashboard 2. Step Functions console (state machine) 3. CloudWatch dashboard 4. Verify page |
| Laptop 2 | Student (the unsubmitted account from `seed_demo.py`) | Lab 7 assignment page |
| Phone | Telegram, linked to a second student | Chat with the bot |

- Run `python scripts/seed_demo.py ...` the evening before, so the class looks real (24 students, ~16 submissions).
- Have `docs/demo-pdfs/` on Laptop 2's desktop.
- Backup: a screen recording of this exact flow on two laptops and a pen drive. Demo mode (`?mock=1`)
  works offline as a last resort.
- Phone hotspot ready in case campus Wi-Fi blocks Telegram.

## Script

| Time | Speaker | Do | Say (short) |
| --- | --- | --- | --- |
| 0:00 | 1 | Title slide | "Assignments arrive over WhatsApp and email, deadlines get argued, and teachers grade 60 PDFs one by one. CloudStream fixes all three." |
| 0:30 | 1 | Architecture slide | One sentence per layer: CloudFront, Cognito, API Gateway + Lambda, S3 → SQS → Step Functions, DynamoDB, Bedrock. |
| 1:15 | 2 | Laptop 1: **New assignment**, fill 3 steps, add a 2-row rubric, Publish | "Three steps. The rubric is what the AI will mark against." |
| 2:15 | 2 | Laptop 2: open Lab 7, drag `01_good_answer.pdf` | "The file goes straight from the browser to S3. Watch the steps: checked, recorded in the ledger, done." Open the receipt: "Time from AWS, not the laptop. SHA-256 fingerprint. QR to verify." |
| 3:00 | 2 | Laptop 2: drag `05_not_really_a_pdf.pdf` | "A renamed JPEG. Rejected with a reason, and it doesn't count." |
| 3:15 | 3 | Phone: send `03_copy_a.pdf` to the bot | "Same pipeline from Telegram." Point at Laptop 1: the row slides in, receipt arrives in the chat. |
| 3:45 | 3 | Laptop 1: Step Functions tab, open the latest execution | "Each upload is one workflow run. Validate, hash and archive, ledger, then receipt, AI review and similarity in parallel." |
| 4:15 | 1 | Laptop 1: **Review next**. Show AI draft, click **Use AI draft**, edit one comment, **Approve and release** | "AI drafts against the rubric. The teacher decides. Students never see the draft." |
| 4:50 | 1 | **Class insights** → Generate | "What the whole class got wrong, so the next lecture fixes it." |
| 5:15 | 2 | **Integrity** tab | "This pair is flagged as likely copied even though it's reworded; note the class baseline beside it. And this PDF hides white text telling the AI to give full marks. We caught it and the AI ignored it." Open the flagged one to show the evidence. |
| 5:45 | 3 | Verify page: receipt ID + original PDF → green. Same ID + `04_copy_b.pdf` → red | "Anyone can check a receipt. One changed byte and it fails. The file never leaves the browser." |
| 6:30 | 1 | CloudWatch dashboard + load-test slide + cost slide | "100 uploads in a minute: SQS absorbed the surge, Lambda scaled out. Cost per submission: [measured figure]." Close. |

## If something breaks

| Problem | Do |
| --- | --- |
| Wi-Fi down | Switch to the recording: "Here's the same flow recorded this morning." |
| Telegram blocked | Use the phone hotspot, or skip to Step Functions and mention it. |
| AI slow or off | Submissions still work. Say "AI never blocks a submission" and show the seeded drafts. |
| Upload stuck on "Checking" | Open the Step Functions tab and show the run; it's usually a few seconds. |
