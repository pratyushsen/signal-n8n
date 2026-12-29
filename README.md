# Signal · n8n

[![Test the complete workflow](https://github.com/pratyushsen/signal-n8n/actions/workflows/smoke.yml/badge.svg)](https://github.com/pratyushsen/signal-n8n/actions/workflows/smoke.yml)
[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/pratyushsen/signal-n8n)

A small prospect research and outreach tool. Enter a buyer and company. Inspect the source, compare opportunities and review three emails, or see why outreach stopped. No API key, mail account or external database required.

## Start

In Codespaces, wait for the containers to finish starting and open **Ports → 8780**. Keep port visibility private. Alternatively, with Docker Compose v2 installed, run the following commands.

```sh
git clone https://github.com/pratyushsen/signal-n8n.git
cd signal-n8n
docker compose up --build --wait
```

Open [the dashboard](http://127.0.0.1:8780). The [n8n editor](http://127.0.0.1:5678) is optional. Set up its local owner account to inspect the canvas. Stop with `docker compose down`. Named volumes retain n8n settings and reviews.

## Try it in two minutes

1. Run **Indian Oil** with the default settings. Inspect the role, the [annual report](https://www.bseindia.com/xml-data/corpfiling/AttachHis/1f26d8d3-83d0-402f-87d1-8c9aad405031.pdf#page=169) and the [closed partnership notice](https://www.iocl.com/uploads/EOI_DOCUMENT16062026.pdf). The demo uses a small, abridged snapshot from December 2026.
2. Compare the three drafts. Choose transaction reconciliation, select Shorter, and regenerate. Approval requires a human check and only saves the draft. Nothing can send email.
3. Try **Microsoft** for weak fit, **Airbnb** for a deliberately conflicting domain, or **Duolingo** for an unsupported buyer. The last two contacts are fictional.
4. Use [the CSV header](app/examples.csv) for your own list. Select one row per run. Enable live refresh to fetch the latest discoverable report. News is optional and unverified headlines never enter an email.

## How it works

```mermaid
flowchart LR
  A[Webhook] --> B[Research]
  B --> C{Role matched?}
  C -->|Yes| D[Rank goals]
  C -->|No| H[Hold with reason]
  D --> E{Qualified?}
  E -->|No| H
  E -->|Yes| F[Write three drafts]
  F --> G[Return for human review]
```

The [importable n8n workflow](workflows/signal.json) owns orchestration and both branches. Three HTTP Request nodes call an internal Python service for document processing, rule scoring and copy templates. The dashboard calls the published webhook, shows progress, and stores human revisions and approvals. Only the webhook and dashboard are mapped to loopback. The Python worker on port 8771 stays internal.

**Why 0.91?** The example filing plus a matching notice scores 1.00 for evidence. Partner invoice checks score 0.85 under the [seller rules](app/fit.json). The weighted score is 0.40 × 1.00 + 0.60 × 0.85. Evidence must reach 0.70, fit 0.65 and total 0.70. Scores explain a judgment, not purchase probability. Seller statements are demo assumptions. Verify them and the current role before approval.

## Boundaries

- This version uses transparent rules and templates. No LLM runs. Hooks are hypotheses grounded in matched text. Missing roles, unsupported goals and inaccessible filings can result in a hold.
- English text PDFs and HTML work best. No OCR. An index may lag the latest release. The demo is fixed to the snapshot date. Live mode checks available indexes, and other companies can reuse cached filings for 90 days. Additional primary notices are curated in [sources.json](app/sources.json).
- This is a private demo deployment. Everyone with dashboard access can see its history. Keep services private, use only trusted inputs and add authentication before any shared hosting. GitHub hosts the files. Each reviewer starts their own runtime.
- Compose imports and publishes the workflow once in an empty project. A standalone import also needs the companion service reachable at http://app:8771 from n8n. Do not import into an unrelated production instance. To update an existing copy, use the editor to replace the workflow and publish the changes.
- Run `python3 tests/smoke.py` against a disposable deployment. It creates example reviews and checks both hold branches, drafts, revisions and local-only approval.
