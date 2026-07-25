# PO-to-Order Autonomous Intake Agent — Phase 1 Prototype

Parses unstructured PO PDFs into draft ERP orders: extracts header + line
items (Gemini vision), matches lines against a catalog with deterministic
confidence scoring, escalates rather than guesses on ambiguous lines, blocks
orders that fail header validation, and keeps a full per-line audit trail.
Built against [PRD_PO_to_Order_Intake_Agent.md](../PRD_PO_to_Order_Intake_Agent.md).

## Architecture

- **Extraction** (`app/extraction.py`): PDF pages are rasterized with
  PyMuPDF and sent to Gemini (vision, structured JSON output via
  `response_schema`). This is the only LLM call in the system.
- **Matching** (`app/matching.py`): SKU resolution and confidence scoring
  are **deterministic Python**, not a second LLM call. The PRD's matching
  acceptance criteria are exact numeric contracts (confidence thresholds,
  a cap when top candidates are within 0.1, zero false-confident-matches
  on the labelled set) — a deterministic, reproducible scorer is what
  actually makes those verifiable. Tradeoff: matching quality is bounded
  by the catalog's structured attributes and the fuzzy-matching heuristics
  here, and won't generalize to messy real-world catalog text the way an
  embedding/LLM approach might. Acceptable for a synthetic 300-SKU catalog;
  revisit if the catalog gets messier.
- **Header validation** (`app/header_validation.py`): account resolution
  (alias-aware), duplicate-PO check, total-variance check, lead-time
  feasibility — in that order, with `blocked > needs_review > ready_to_commit`
  precedence.
- **API + UI** (`app/main.py`, `app/static/`): FastAPI backend, a small
  vanilla-JS reviewer UI (upload, escalation resolution, commit, audit
  trail) served from the same app.
- **Audit** (`app/audit.py`): append-only per-order event log.

## Setup

```bash
python -m venv .venv
.venv/Scripts/activate   # or source .venv/bin/activate on macOS/Linux
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` and set `GEMINI_API_KEY` — extraction requires a real
Gemini API key (get one at [aistudio.google.com](https://aistudio.google.com));
there is no offline/mock extraction path. Matching, header validation, and
the eval harness's matching/header checks do **not** require a key (see
below). Note: a Gemini API key is billed/quota-limited separately from any
Google One/Gemini app subscription, the same way a Claude API key is
separate from a Claude Pro subscription — check quota at
[aistudio.google.com](https://aistudio.google.com) if extraction fails.

## Running the app

```bash
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000`. On first run this creates `fixtures/app.db`
(SQLite) and seeds it from `fixtures/catalog.json` / `fixtures/accounts.json`.
Upload any of the 8 fixture PDFs in `fixtures/` (or your own PO PDF) through
the UI.

## Reviewer UI walkthrough

The UI (`app/static/index.html` + `app.js`) is a single page, no build step:

1. **Upload** — pick a PDF and click Upload. The page shows "Extracting and
   validating…" while `/pos/upload` runs extraction → matching → header
   validation synchronously, then selects the resulting order.
2. **Order list** (left) — every order ever uploaded, newest first, each
   with a status badge (`ready_to_commit` / `needs_review` / `blocked`).
   Click any row to reload its detail view via `GET /pos/{id}`.
3. **Header panel** — buyer name as printed alongside the resolved account
   and its match confidence, ship-to, dates, stated vs. computed total and
   the variance percentage.
4. **Lines table** — one row per line: raw printed text, matched SKU,
   status badge, confidence, quantity (shows `requested → adjusted` when
   MOQ rounding applied), unit/extended price, and a reasoning string. An
   `escalated` line instead renders its competing candidate SKUs as
   clickable buttons — clicking one calls `POST
   /pos/{id}/lines/{line_id}/resolve` and re-renders the whole order with
   updated totals/status.
5. **Commit button** — disabled via the HTML `disabled` attribute unless
   `status === "ready_to_commit"`; its `title` tooltip and the adjacent
   inline text always show the *specific* blocking/review reason (e.g.
   "Needs review: one or more lines require reviewer resolution"), never a
   bare disabled control. Clicking it when enabled calls `POST
   /pos/{id}/commit`.
6. **View Audit Trail** — fetches `GET /pos/{id}/audit` and renders every
   event as a collapsible `<details>` block (sequence number, type,
   timestamp, full JSON payload) in the order they were recorded.

## API reference

All responses are JSON. The order object returned by every endpoint below
has the same shape (see `serialize_order` / `serialize_line` in
`app/main.py`):

```jsonc
{
  "id": 1, "po_number": "PO-1001", "account_id": "acct_001",
  "source_filename": "po_1001_baseline.pdf",
  "buyer_name_printed": "...", "ship_to_printed": "...",
  "requested_delivery_date": "2026-09-22", "payment_terms": "Net 30",
  "stated_total": 1886.56, "currency": "USD",
  "account_match_confidence": 1.0,
  "status": "ready_to_commit",           // ready_to_commit | needs_review | blocked
  "block_reason": null,                  // "account_unresolved" | "duplicate_po" | null
  "block_detail": null,                  // e.g. {"existing_order_id": 3}
  "review_reasons": [],                  // subset of total_variance | escalated_lines | infeasible_delivery_dates
  "computed_lines_total": 1886.56, "total_variance_amount": 0.0, "total_variance_pct": 0.0,
  "duplicate_of_order_id": null, "committed": false,
  "lines": [{
    "id": 1, "line_no": 1, "page_number": 1, "raw_text": "...",
    "requested_sku_text": "CAP-CS-150-NPT-CL150-023", "matched_sku": "CAP-CS-150-NPT-CL150-023",
    "confidence": 1.0, "reasoning": "Verbatim SKU '...' printed on the PO and found in catalog.",
    "status": "matched",                 // matched | escalated | resolved
    "escalation_reason": null, "escalation_candidates": null,
    "requested_qty": 40, "adjusted_qty": 40, "unit_price": 12.5, "extended_price": 500.0,
    "requested_delivery_feasible": true, "earliest_feasible_date": null,
    "reviewer_overridden": false
  }]
}
```

| Endpoint | Notes |
|---|---|
| `POST /pos/upload` | multipart form, field `file` (a PDF). Runs the full extraction → account resolution → duplicate-PO check → line matching → total-variance/lead-time checks pipeline synchronously and returns the resulting order. Returns `503` if `GEMINI_API_KEY` isn't set. |
| `GET /pos` | List all orders, newest first. |
| `GET /pos/{order_id}` | Fetch one order. `404` if it doesn't exist. |
| `POST /pos/{order_id}/lines/{line_id}/resolve` | Body `{"selected_sku": "SKU-CODE"}`. Only valid on a line with `status: "escalated"` (`409` otherwise, or if the SKU is unknown → `400`). Recomputes that line's price and the order's total/status. |
| `POST /pos/{order_id}/commit` | No body. `409` with `{"detail": {"error": "not_ready_to_commit", "status": ..., "reason": "<specific reason>"}}` unless `status == "ready_to_commit"`. Re-committing an already-committed order is a no-op that returns the same order (idempotent). |
| `GET /pos/{order_id}/audit` | Returns `{"order": <order>, "events": [...]}` — the full ordered event log (`extraction_completed`, `account_resolution`, `blocked`, `line_processed`, `header_validation_completed`, `line_resolved`, `committed`), each with a `seq`, `event_type`, `payload`, and `created_at`. |

## Regenerating the synthetic catalog, accounts, and PO fixtures

```bash
python -m data_gen.catalog_gen    # 300 SKUs, fixtures/catalog.json
python -m data_gen.accounts_gen   # 12 accounts, fixtures/accounts.json
python -m data_gen.po_gen         # 8 PO PDFs + fixtures/ground_truth/*.json
```

All three are seeded/deterministic (fixed random seed) except the PO dates,
which are generated relative to the current date at generation time — if
evals are run long after generation, regenerate `po_gen` so delivery dates
stay meaningfully in the future.

The 8 generated PO documents, one format/scenario focus each:

| Doc | Focus |
|---|---|
| PO-1001 | Baseline: verbatim SKUs, portrait, text-layer |
| PO-1002 | Description-only lines (no SKU), fully specified attributes, includes a below-MOQ line |
| PO-1003 | Ambiguous descriptions — each line omits exactly one attribute that distinguishes two real catalog SKUs, so all three escalate |
| PO-1004 | 45 line items; the rendered table genuinely spans a page break |
| PO-1005 | Entire page content rotated ~5° (text-layer, not just the PDF `/Rotate` flag) |
| PO-1006 | Landscape orientation |
| PO-1007 | Fully rasterized (image-only, no text layer) — simulates a scan |
| PO-1008 | Header defects: buyer name printed as an account alias, stated total inflated 5% (total-variance), and a delivery date too soon for one line's lead time (infeasible-date) |

Duplicate-PO detection is tested by re-submitting the same PO number/account
twice (see `eval/eval_header.py` and `tests/test_api_integration.py`), not
by a dedicated fixture document.

## Tests

```bash
pytest
```

33 tests, all runnable **without** an API key — they cover matching
(thresholds, the 0.65 cap, unit normalization, MOQ rounding), header
validation (account resolution, duplicate PO, total variance, lead time,
status precedence), pricing, the extraction SKU-guard, and a full API
integration suite (`tests/test_api_integration.py`) that drives the real
upload → validate → resolve → commit → audit flow with `extract_po`
mocked to return canned ground-truth extractions.

## Eval harness

```bash
python -m eval.run_evals
```

Runs without an API key (it exercises matching/header-validation logic
directly against the labelled `fixtures/ground_truth/*.json`, not live
extraction). Writes `eval_report.json`. Two gates, both must pass:

- **False-confident-match rate at threshold 0.7 must be 0** (PRD's primary
  quality gate). The full 0.5/0.6/0.7/0.8 sweep is reported — at 0.5/0.6 the
  three deliberately-ambiguous PO-1003 lines score confidently enough to
  false-match, which is why 0.7 is the default.
- **Header-defect recall must be 100%** across the 3 seeded defects
  (total mismatch, infeasible date, duplicate PO) plus the alias-resolution
  case.

## Known limitations (Phase 1, matches PRD's stated scope)

- No live ERP write-back; commit marks the order committed locally.
- No persistent audit storage across restarts, no override history beyond
  what's in the current DB, no idempotency guarantee across a full restart
  (though this implementation happens to persist orders in SQLite across
  restarts anyway, which exceeds — but wasn't required by — the Phase 1 bar).
- Catalog and POs are synthetic; real B2B catalogs are dirtier and larger.
  Matching accuracy here should be treated as an upper bound.
- No reviewer-correction feedback loop into matching.
- Vision extraction can fail silently (drop a line, misread a quantity)
  without signalling low confidence; the stated-total reconciliation is a
  compensating control but won't catch a compensating pair of errors.
- No authentication/multi-tenancy, no email ingestion (PDFs are uploaded
  directly), no multi-currency/tax computation, no substitution logic for
  discontinued items — all explicitly out of scope for Phase 1 per the PRD.
