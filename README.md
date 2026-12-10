# NIGHT WATCH — BYTE CITY AI Hackathon (Mission 01)

Real-time banking fraud rule compiler, historical feature engine, and transaction decision REST API built with **Python + Flask** for **BYTE CITY AI Hackathon – Mission 01 (Online Preliminary)** at **RUET CSE Fest 2K27** (Organised by Department of CSE, RUET; Presented by Pubali Bank PLC).

---

## Quick Start: Local Installation & Run

### Prerequisites
- **Python 3.12+** (tested locally on Python 3.14.2)
- `git` (optional, for cloning)

### 1. Clone / Open Project Directory
```bash
git clone <YOUR_REPOSITORY_URL>
cd Prili_Test_Project
```

### 2. Create and Activate Virtual Environment

**Windows (PowerShell):**
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

**Windows (Command Prompt):**
```cmd
python -m venv .venv
.venv\Scripts\activate.bat
```

**Linux / macOS:**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install Dependencies
```bash
pip install -r requirements.txt
```

### 4. Configure Environment (Optional)
```bash
cp .env.example .env
```
Default environment variables:
- `PORT=8000`
- `NIGHTWATCH_DB_PATH=instance/nightwatch.db`
- `FLASK_ENV=production`

### 5. Run the API Server Locally
```bash
python app.py
```
Or via Flask CLI:
```bash
flask --app wsgi run --host=0.0.0.0 --port=8000
```

Verify the server is running:
```bash
curl http://127.0.0.1:8000/health
```
Expected response (`200 OK`):
```json
{"status":"ok"}
```

### 6. Run Automated Tests (Including Night 0)
```bash
pytest -v
```

---

## Problem Overview

Night Watch serves as Byte City Bank's synchronous real-time fraud decision engine. An automated grader simulates independent banking nights (`session_id`) and streams events over HTTP, including:

- **Spoken-English Fraud Rules:** Rulesets arrive on `SESSION_START` and live mid-night `RULES_UPDATE` events using natural-language phrasing (`Night_Watch_Rule_Language.pdf` §1.7) referencing the canonical Keyword Table (§2).
- **Messy Network Delivery:** Events may arrive out of order, concurrently in ~30-request bursts, duplicated, late, or dropped (`gap_timeout_ms = 1500 ms`, `8 s` HTTP per-request limit).
- **Real Money & Consequences:** Every decision updates account balances, reserved holds, freezes, `INTERNAL` transfers, and confirmed fraudster tracking.

### Scoring & Timing Requirements (`Night_Watch_Problem_Statement.pdf` §11–§12)

| Dimension | Marks |
|---|---|
| Facts & features | 18 |
| Rule engine | 14 |
| Concurrency | 12 |
| Out-of-order handling | 12 |
| Consequences (Taka saved) | 12 |
| Ledger | 10 |
| Idempotency | 9 |
| Validation | 7 |
| Isolation | 6 |
| **Total** | **100** |

- **Taka Saved Formula:** $\text{Saved} = \text{Taka of fraud held or declined} - 1.5 \times \text{Taka of legitimate payments held or declined}$
- **Readiness:** `GET /health` returns `200` within `90 s`.
- **Per-Request Timeout:** Every `POST /decide` request completes within `8 s`.
- **Evaluation Window:** Continuous uptime for 48 hours (`10 Dec 2026, 10:00 PM` – `12 Dec 2026, 10:00 PM` BST).

---

## Technology Stack

- **Language:** Python 3.12+
- **Web Framework:** Flask (`>=3.0.0`) & Werkzeug
- **Persistence:** SQLite in `WAL` mode (`instance/nightwatch.db`) via Python standard library `sqlite3`
- **Production WSGI Server:** Gunicorn (`--workers 1 --threads 32`)
- **Configuration:** `python-dotenv`
- **Testing:** `pytest`, `requests`

---

## Project Architecture & Features

```text
Prili_Test_Project/
├── app.py                      # Local development server entry point
├── wsgi.py                     # Production Gunicorn WSGI entry point
├── requirements.txt            # Python dependencies
├── Procfile                    # Gunicorn start command for cloud deployment
├── runtime.txt                 # Python runtime version
├── Dockerfile                  # Container build & launch definition
├── .env.example                # Environment variable template
├── .gitignore                  # Git exclusions (.venv, instance/, *.db, .env)
├── README.md                   # Documentation
├── nightwatch/
│   ├── __init__.py
│   ├── api.py                  # GET /health, POST /decide, strict JSON parsing & JSON error handlers
│   ├── errors.py               # Typed HTTP 400 / 409 / 422 exceptions
│   ├── validation.py           # Envelope, schema, enum, timestamp, and account validation
│   ├── session_store.py        # Thread-safe SQLite WAL persistence & startup recovery
│   ├── session_manager.py      # Session isolation, OOO sequencer, gap timeout, deduplication
│   ├── ledger.py               # Integer Taka balances, holds, freezes, confirmed fraud payees
│   ├── bank_engine.py          # 7-step banking decision pipeline & explanations
│   ├── rule_engine/
│   │   ├── tokenizer.py        # Double-quoted string masking (preserves Bangla, spaces, case)
│   │   ├── parser.py           # Sentence splitter & recursive-descent AST condition parser
│   │   ├── compiler.py         # Natural-language phrase-to-keyword compiler
│   │   ├── evaluator.py        # Rule evaluation & isolated multi-rule conflict resolution
│   │   ├── operators.py        # Strict JSON-typed operators (eq..is_missing)
│   │   └── keyword_registry.py # Canonical Keyword Table (events, fields, built-ins, features)
│   └── features/
│       ├── builtins.py         # All 8 built-in facts
│       ├── historical_features.py # All 47 historical f.* features
│       └── fact_resolver.py    # Event dotted lookup & response facts filtering
└── tests/
    ├── test_api_validation.py
    ├── test_rule_engine.py
    ├── test_features.py
    ├── test_banking.py
    ├── test_sequencer_concurrency.py
    ├── test_persistence_and_all_keywords.py
    ├── test_night_0.py
    └── test_live_http.py
```

---

## API Specification & Implemented Contract

Only two endpoints are exposed (no frontend, no authentication, no HTML error pages):

### 1. `GET /health`
Returns `200 OK`:
```json
{
  "status": "ok"
}
```

### 2. `POST /decide`
Accepts one JSON banking event and returns a synchronous JSON decision.

#### Supported Event Types (15)
- **Session & Rules:** `SESSION_START` (`seq = 1`), `SESSION_END`, `RULES_UPDATE`
- **Analyst:** `ANALYST_VERDICT` (`ref_seq`, `verdict`)
- **Non-Money Activity:** `LOGIN`, `DEVICE_CHANGE`, `SIM_SWAP`, `PASSWORD_RESET`, `BENEFICIARY_ADD`
- **Money In:** `SALARY_CREDIT`, `REMITTANCE_IN`
- **Money Out:** `TRANSFER` (`NPSB`, `BEFTN`, `RTGS`, `INTERNAL`), `MFS_CASHOUT`, `CARD_TXN` (`ONLINE`, `POS`), `BILL_PAY`

#### Strict Request Validation (`nightwatch/validation.py`)
- Rejects non-JSON / non-object bodies (and non-standard `NaN`/`Infinity`) with `400 MALFORMED_JSON`.
- Rejects absent or `null` required fields with `400 MISSING_FIELD` (while permitting optional `memo` to be absent/`null`, and requiring `counterparty.first_seen` key presence with `YYYY-MM-DD` or `null`).
- Enforces strict types (`bool` is rejected as an integer; `amount > 0` whole Taka), enums, Bangladesh `YYYY-MM-DDTHH:MM:SS+06:00` timestamps, and ignores extra undocumented fields.
- Validates `account_id` and `INTERNAL` transfer `counterparty.account_id` against `config.accounts` (`400 UNKNOWN_ACCOUNT`).
- All `400` errors mutate no state, are not stored, and do **not** consume `seq`.

#### Error Responses (`{"error": "<CODE>"}`)

| HTTP | Error Code | Condition |
|---|---|---|
| `400` | `MALFORMED_JSON` | Invalid JSON or non-object body |
| `400` | `MISSING_FIELD` | Required field absent or `null` |
| `400` | `INVALID_FIELD` | Wrong type, non-positive `amount`, invalid enum or timestamp |
| `400` | `UNKNOWN_TYPE` | Unrecognized `type` |
| `400` | `UNKNOWN_SESSION` | `session_id` has not had `SESSION_START` |
| `400` | `UNKNOWN_ACCOUNT` | `account_id` or `INTERNAL` counterparty not in `config.accounts` |
| `409` | `PAYLOAD_MISMATCH` | Same `seq` arrived with a different payload |
| `409` | `STALE_SEQ` | Event arrived after its `seq` slot timed out and was skipped |
| `422` | `COMPILATION_FAILED` | Valid `SESSION_START` or `RULES_UPDATE` ruleset syntax failed to compile |

#### Money-Out Example (`POST /decide`)
Request:
```json
{
  "session_id": "S-014",
  "seq": 6,
  "type": "TRANSFER",
  "ts": "2026-12-10T23:20:00+06:00",
  "received_at": "2026-12-10T23:20:03+06:00",
  "customer": {
    "id": "C-113",
    "segment": "SALARIED",
    "age_band": "26-35",
    "account_age_days": 1460,
    "last_active_days": 1,
    "avg_monthly_out": 30000,
    "home_geo": "Rajshahi"
  },
  "account_id": "A-113",
  "amount": 15000,
  "rail": "NPSB",
  "device_id": "D-ff02",
  "geo": "Dhaka",
  "counterparty": {
    "account_id": "X-771",
    "bank": "Eastern Bank",
    "name": "Rakib Traders",
    "first_seen": null
  },
  "memo": "invest bonus"
}
```
Response (`200 OK`):
```json
{
  "decision": "HOLD",
  "reason_codes": ["ACCOUNT_TAKEOVER"],
  "matched_rules": ["R-ATO-03"],
  "actions": [],
  "balance_after": 65000,
  "facts": {
    "f.mins_since_sim_swap": 15,
    "counterparty.is_new": true,
    "f.out_count_10m": 0,
    "f.failed_logins_45m": 2
  },
  "explanation": "HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts: f.mins_since_sim_swap=15, counterparty.is_new=true, f.out_count_10m=0, f.failed_logins_45m=2."
}
```

#### Non-Money Response (`200 OK`)
```json
{
  "decision": "ACK",
  "reason_codes": ["NONE"],
  "matched_rules": [],
  "actions": []
}
```

---

## Natural-Language Rule Engine & Facts

- **Deterministic Local Compiler (`nightwatch/rule_engine/`):**
  - Preserves quoted strings verbatim (Bangla text, spaces, exact case, empty string `""`).
  - Supports condition-first and outcome-first phrasings across 1 or 2 sentences, nested `all` / `any` / `not`, empty groups, and empty value lists.
  - Compiles all 10 operators (`eq`, `neq`, `gt`, `gte`, `lt`, `lte`, `in`, `not_in`, `contains_any`, `is_missing`) with strict JSON type checks (`bool` is never treated as `int`; missing/null returns `false` for every operator except `is_missing`, including `neq` and `not_in`; `contains_any` uses Unicode NFC + lowercase).
  - Treats valid syntax referencing metrics/windows outside the Keyword Table as missing facts (`unknown.*`) rather than falsely throwing `422`.
  - Evaluates enabled rules in ascending `(priority, id)` code-point order, halting on `stop: true`. Multi-rule conflict resolution (`resolve_matched_rules` in `evaluator.py`) applies strictest-decision precedence (`DECLINE > HOLD > APPROVE`) and preserves evaluation-ordered distinct reason codes.
  - On `422 COMPILATION_FAILED`, `seq` is consumed and cached for duplicate retries; a failed `SESSION_START` keeps the session with its `config`, `accounts`, and default rule, while a failed `RULES_UPDATE` keeps the previous ruleset active.
- **Facts & Historical Features (`nightwatch/features/`):**
  - **36 Event Fields (`event.*`):** Dotted-path lookup on the current event (not echoed in response `facts`).
  - **8 Built-in Facts:** `account.balance`, `txn.hour`, `txn.geo_is_home`, `txn.amount_pct_of_monthly_avg`, `counterparty.is_new`, `counterparty.first_seen_days`, `counterparty.confirmed_fraud`, `counterparty.mins_since_beneficiary_add`.
  - **47 Historical Features (`f.*`):** All features from `Night_Watch_Rule_Language.pdf` §2, including exact dynamic windows (`f.failed_logins_{20,30,45,60}m`, `f.out_count_{10,15,20,25,30}m`, `f.out_sum_{15,30,60,90}m`), using inclusive `[t - W, t]` `event.ts` windows (never `received_at`), rounded-down whole minutes, exact key matching, and current-event inclusion where specified.

---

## Banking Mechanics & Decision Pipeline

Every valid money event executes the 7-step pipeline in `nightwatch/bank_engine.py`:
1. **Money Coming In (`SALARY_CREDIT`, `REMITTANCE_IN`):** Credited immediately even if the account is frozen; returns `APPROVE` with `["NONE"]`.
2. **Frozen Account:** Frozen `account_id` → `DECLINE` (`["ACCOUNT_FROZEN"]`).
3. **Insufficient Funds:** Available balance `< amount` → `DECLINE` (`["INSUFFICIENT_FUNDS"]`).
4. **Rule Engine:** Evaluates compiled ruleset and builds `facts` for all enabled built-ins/features.
5. **Hold Capacity:** Tracks holds per Dhaka clock hour against `config.hold_capacity_per_hour`; exceeded capacity converts `HOLD` → `APPROVE` (`["HOLD_CAPACITY_EXCEEDED"]`) keeping `matched_rules` intact. Capacity is never restored on hold resolution.
6. **Freeze:** Final `DECLINE` with any matched `DECLINE` rule having `freeze: true` emits `[{"type":"FREEZE","account_id":...}]` and permanently freezes the account for the night.
7. **Apply & Store:** Debits on `APPROVE` (crediting `INTERNAL` receiver immediately), reserves funds on `HOLD`, leaves balance unchanged on `DECLINE`.
- **Analyst Verdicts (`ANALYST_VERDICT`):** On an open `HOLD`, `FRAUD` releases reserved funds to the sender and `LEGIT` captures them (and credits the `INTERNAL` receiver). Any `FRAUD` verdict on a `TRANSFER` permanently sets `counterparty.confirmed_fraud = true` for that payee in that session.

---

## Session Isolation, Sequencing & Concurrency

- **Per-Session Isolation:** Each `session_id` maintains independent balances, holds, freezes, confirmed fraud payees, rulesets, event history, and `threading.Condition` synchronization.
- **Out-of-Order & Gap Timeout:** Ahead-of-sequence events wait up to `config.gap_timeout_ms`. Timed-out sequence numbers are recorded in `skipped_seqs` (returning `409 STALE_SEQ` on late arrival), and contiguous buffered events drain in strict `seq` order.
- **Idempotency:** Completed (`200` and `422`) responses are cached under `(session_id, seq)` by canonical JSON payload. Exact retries return the cached response; differing payloads return `409 PAYLOAD_MISMATCH`.
- **Persistence:** SQLite in `WAL` mode (`nightwatch/session_store.py`) persists session configurations, responses, and skipped sequence slots for crash/restart recovery.

---

## Testing Summary

Run the full test suite (`17` automated tests across `8` test modules):
```bash
pytest -v
```
Covered test suites:
- `tests/test_night_0.py`: Reconstructs `Night_Watch_Night_0.json` waves concurrently (including `[4, 3]` out-of-order delivery) and verifies all expected responses including `seq 6` (`HOLD`, `ACCOUNT_TAKEOVER`, `R-ATO-03`, `balance_after: 65000`, exact `facts`).
- `tests/test_live_http.py`: Verifies `/health`, malformed JSON error handling, and full Night 0 over live threaded TCP HTTP requests.
- `tests/test_api_validation.py`: Validates all `400` error codes and verifies invalid requests do not consume `seq`.
- `tests/test_rule_engine.py`: Verifies all 10 operators, strict types, nested ASTs, sentence variations, priority/tie-breaking, disabled rules, unsupported facts, and `422` syntax errors.
- `tests/test_features.py`: Verifies all 8 built-in facts and all 47 historical features with inclusive window boundaries.
- `tests/test_banking.py`: Verifies holds, capacity limits, freezes, money-in on frozen accounts, `INTERNAL` transfers, and `ANALYST_VERDICT` effects.
- `tests/test_sequencer_concurrency.py`: Verifies gap timeouts, `STALE_SEQ`, `PAYLOAD_MISMATCH`, `422` handling, 30-request reverse-order bursts, and cross-session isolation.
- `tests/test_persistence_and_all_keywords.py`: Verifies SQLite WAL restart recovery and compilation of all Keyword Table feature phrasings.

---

## Production Deployment

Run with a **single Gunicorn worker and multiple threads** (required because per-session `threading.Condition` locks are process-local):
```bash
gunicorn --workers 1 --threads 32 --timeout 30 --bind 0.0.0.0:$PORT wsgi:app
```
- **Persistent Storage:** Mount a persistent volume at `instance/` (or configure `NIGHTWATCH_DB_PATH` to point to persistent storage) so `nightwatch.db` survives container restarts.
- **Public HTTPS Check:** After deploying (without expiring tunnels or localhost URLs), verify:
  ```bash
  curl -i https://<your-public-domain>/health
  ```
  Must return `HTTP/1.1 200 OK` with `{"status":"ok"}`.

---

## AI Tools and Models Used

- **AI Coding Assistants Used During Development:**
  - **Antigravity** (used during development for specification analysis, modular architecture design, implementation, and test suite generation).
- **AI Models or APIs Used by the Running Application:**
  - **None.** The deployed Night Watch HTTP service does **not** invoke any external AI API or runtime model; rule compilation, feature computation, and decision evaluation are 100% deterministic local Python.

---

## Open-Source Credits

- **Flask** (`https://flask.palletsprojects.com/`) – HTTP web framework
- **Werkzeug** (`https://werkzeug.palletsprojects.com/`) – WSGI utilities and dev/test HTTP server
- **Gunicorn** (`https://gunicorn.org/`) – Production WSGI server
- **python-dotenv** (`https://github.com/theskumar/python-dotenv`) – `.env` configuration loader
- **pytest** (`https://docs.pytest.org/`) – Test runner
- **requests** (`https://requests.readthedocs.io/`) – HTTP client for live integration tests
- **SQLite** (`https://www.sqlite.org/`) – Embedded WAL database engine (via Python `sqlite3`)
- **Specifications & Practice Data:** `Night_Watch_Problem_Statement.pdf`, `Night_Watch_Rule_Language.pdf`, `Night_Watch_Night_0.json`, and `Byte-City-Rulebook.pdf` (Department of CSE, RUET – BYTE CITY AI Hackathon).

---

## Competition Submission Information

- **Public HTTPS API Base URL:** `[UPDATE AFTER DEPLOYMENT]`
- **GitHub Repository:** `https://github.com/indrajith76/Preli_Test_Project`
- **Deployed Commit Hash:** `[UPDATE WITH EXACT COMMIT HASH]`
- **Explanation Video:** `[UPDATE WITH VIDEO LINK]`
