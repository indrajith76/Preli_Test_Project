# NIGHT WATCH

**BYTE CITY AI Hackathon -- Mission 01 \| RUET CSE Fest 2K27**

Night Watch is a Flask API that processes simulated banking events and
applies the fraud rules provided by the competition. It keeps each
banking session separate and tracks transaction decisions and account
balances.

## Live API

-   **Base URL:** https://night-watch-api-ufe1.onrender.com
-   **Health check:** https://night-watch-api-ufe1.onrender.com/health
-   **Decision endpoint:** `POST /decide`

Expected health-check response:

``` json
{
  "status": "ok"
}
```

## API Endpoints

  -----------------------------------------------------------------------
  Method                  Endpoint                Purpose
  ----------------------- ----------------------- -----------------------
  `GET`                   `/health`               Checks whether the
                                                  service is available.

  `POST`                  `/decide`               Receives a banking
                                                  event and returns its
                                                  decision.
  -----------------------------------------------------------------------

The `/decide` endpoint handles all 15 event types:

-   **Session and rules:** `SESSION_START`, `SESSION_END`,
    `RULES_UPDATE`
-   **Customer activity:** `LOGIN`, `SIM_SWAP`, `DEVICE_CHANGE`,
    `PASSWORD_RESET`, `BENEFICIARY_ADD`
-   **Money out:** `TRANSFER`, `MFS_CASHOUT`, `CARD_TXN`, `BILL_PAY`
-   **Money in:** `SALARY_CREDIT`, `REMITTANCE_IN`
-   **Analyst review:** `ANALYST_VERDICT`

Requests and responses follow the field names, status codes and JSON
formats in the official problem statement. Error responses use this
format:

``` json
{
  "error": "ERROR_CODE"
}
```

The specified error codes include `MALFORMED_JSON`, `MISSING_FIELD`,
`INVALID_FIELD`, `UNKNOWN_TYPE`, `UNKNOWN_SESSION`, `UNKNOWN_ACCOUNT`,
`PAYLOAD_MISMATCH`, `STALE_SEQ` and `COMPILATION_FAILED`.

## Main Features

-   Keeps the data for each `session_id` separate.
-   Compiles fraud rules written in English and applies them to events.
-   Uses the facts and historical features defined in the official Rule
    Language document.
-   Handles events that arrive out of order and repeated requests.
-   Tracks account balances, transaction holds, freezes and analyst
    verdicts.
-   Returns decisions directly through the API.

## Technology

-   **Language:** Python 3.12+
-   **API framework:** Flask
-   **Database:** SQLite
-   **Production server:** Gunicorn
-   **Configuration:** python-dotenv
-   **Testing:** pytest and requests

## Project Structure

``` text
Preli_Test_Project/
├── .env.example
├── .gitignore
├── app.py
├── Dockerfile
├── Procfile
├── README.md
├── Night_Watch_Postman_compact.json  # Postman collection for API testing
├── render.yaml
├── requirements.txt
├── runtime.txt
├── wsgi.py
├── instance/                         # Local SQLite runtime files (gitignored)
│   ├── nightwatch.db
│   ├── nightwatch.db-shm
│   └── nightwatch.db-wal
├── nightwatch/
│   ├── __init__.py
│   ├── api.py                        # Flask endpoints and error handlers
│   ├── bank_engine.py                # Banking decision pipeline
│   ├── errors.py                     # API error classes
│   ├── ledger.py                     # Balances, holds, freezes and fraud payees
│   ├── session_manager.py            # Session handling, event order and duplicates
│   ├── session_store.py              # SQLite storage and recovery
│   ├── validation.py                 # Request and field validation
│   ├── features/
│   │   ├── __init__.py
│   │   ├── builtins.py               # Built-in facts
│   │   ├── fact_resolver.py           # Event facts and response facts
│   │   └── historical_features.py    # Historical features
│   └── rule_engine/
│       ├── __init__.py
│       ├── compiler.py               # English rule compiler
│       ├── evaluator.py              # Rule evaluation
│       ├── keyword_registry.py       # Rule Language keywords
│       ├── operators.py              # Rule operators
│       ├── parser.py                 # Rule text parser
│       └── tokenizer.py              # Rule text tokenizer
└── tests/
    ├── test_api_validation.py
    ├── test_banking.py
    ├── test_features.py
    ├── test_live_http.py
    ├── test_night_0.py
    ├── test_persistence_and_all_keywords.py
    ├── test_rule_engine.py
    └── test_sequencer_concurrency.py
```

The SQLite files inside `instance/` are created at runtime and should
remain excluded from Git.

## Run Locally

### 1. Get the project

``` bash
git clone https://github.com/indrajith76/Preli_Test_Project.git
cd Preli_Test_Project
```

### 2. Create a virtual environment

**Windows (PowerShell):**

``` powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

**Linux or macOS:**

``` bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies

``` bash
pip install -r requirements.txt
```

### 4. Start the API

``` bash
python app.py
```

If the application is configured to use port `8000`, the local API will
be available at `http://127.0.0.1:8000`.

Check the health endpoint:

``` bash
curl http://127.0.0.1:8000/health
```

## Run Automated Tests

Run the project's automated tests with:

``` bash
pytest -v
```

The tests cover API validation, banking decisions, rule evaluation,
historical features, event sequencing, concurrency and the supplied
Night 0 practice data.

## Deployment

The API is hosted at:

**https://night-watch-api-ufe1.onrender.com**

The production start command is:

``` bash
gunicorn --workers 1 --threads 32 --timeout 30 --bind 0.0.0.0:$PORT wsgi:app
```

The service must use persistent storage for the SQLite database so
session data is not lost when the application restarts.

Before submission, check that:

-   `GET /health` returns HTTP 200.
-   `POST /decide` accepts JSON requests.
-   The public HTTPS service stays available during the evaluation
    period.


## Credits

This project uses the following tools and libraries:

-   [Flask](https://flask.palletsprojects.com/) -- API framework
-   [Werkzeug](https://werkzeug.palletsprojects.com/) -- WSGI utilities
-   [Gunicorn](https://gunicorn.org/) -- Production server
-   [python-dotenv](https://github.com/theskumar/python-dotenv) --
    Environment configuration
-   [SQLite](https://www.sqlite.org/) -- Database
-   [pytest](https://docs.pytest.org/) -- Testing
-   [requests](https://requests.readthedocs.io/) -- HTTP testing

The implementation follows the official BYTE CITY documents and practice
data provided by the Department of CSE, RUET:

-   Night Watch Problem Statement
-   Night Watch Rule Language
-   Night Watch Night 0 practice data
-   BYTE CITY Official Rulebook

## Competition Submission

-   **Public API base URL:** https://night-watch-api-ufe1.onrender.com
-   **Health check:** https://night-watch-api-ufe1.onrender.com/health
-   **GitHub repository:**
    https://github.com/indrajith76/Preli_Test_Project
-   **Deployed commit hash:** Add the exact commit hash used for the
    submitted deployment.
-   **Explanation video:** Add the video link.

## API Testing with Postman

The project includes a Postman collection named
[`Night_Watch_Postman_compact.json`](./Night_Watch_Postman_compact.json).
It contains **49 requests** with request bodies and response checks.

### 1. Import the collection

1.  Open Postman.

2.  Select **Import**.

3.  Choose `Night_Watch_Postman_compact.json`.

4.  Open the collection's **Variables** tab.

5.  Set `baseUrl` to:

    `https://night-watch-api-ufe1.onrender.com`

6.  Save the collection.

7.  Run the full collection in order using the Collection Runner.

The collection uses a `run` variable to create fresh session IDs.
Running the collection from the beginning helps avoid reusing session
IDs from an earlier run.

### 2. Tests included

  --------------------------------------------------------------------------------------------
  Collection folder                                        Requests What it checks
  ------------------------------------ ---------------------------- --------------------------
  `0. Health`                                                     1 Checks `GET /health`.

  `1. Night 0 (official sample)`                                  7 Tests the supplied Night 0
                                                                    sample events and the
                                                                    expected HOLD decision.

  `2. Banking pipeline`                                          12 Tests approvals, holds,
                                                                    hold capacity, internal
                                                                    transfers, insufficient
                                                                    funds, freezes and
                                                                    incoming money.

  `3. Rules, features, RULES_UPDATE`                             11 Tests failed-login
                                                                    history, rule updates,
                                                                    card testing, SIM swaps
                                                                    and new or known payees.

  `4. Analyst verdict`                                            4 Tests a FRAUD verdict,
                                                                    release of a held amount
                                                                    and confirmed-fraud
                                                                    tracking.

  `5. Errors & sequencing`                                       14 Tests malformed JSON,
                                                                    missing and invalid
                                                                    fields, unknown
                                                                    types/sessions/accounts,
                                                                    duplicates, payload
                                                                    mismatch, gap timeout and
                                                                    stale sequence numbers.

  **Total**                                                  **49** 
  --------------------------------------------------------------------------------------------

### 3. Manual API checks

**Health check**

``` bash
curl -i https://night-watch-api-ufe1.onrender.com/health
```

Expected status: `200 OK`

Expected JSON:

``` json
{
  "status": "ok"
}
```

**Start a test session**

Send this request to
`POST https://night-watch-api-ufe1.onrender.com/decide` with
`Content-Type: application/json`:

``` json
{
  "session_id": "POSTMAN-MANUAL-01",
  "seq": 1,
  "type": "SESSION_START",
  "ts": "2026-12-10T22:30:00+06:00",
  "received_at": "2026-12-10T22:30:00+06:00",
  "config": {
    "night_start": "2026-12-10T22:30:00+06:00",
    "night_end": "2026-12-11T04:00:00+06:00",
    "hold_capacity_per_hour": 5,
    "gap_timeout_ms": 1500,
    "accounts": [
      {
        "account_id": "A-113",
        "customer_id": "C-113",
        "balance": 80000
      }
    ],
    "rules": {
      "version": "R-1",
      "default": {
        "decision": "APPROVE",
        "reason": "NONE"
      },
      "rules": []
    }
  }
}
```

Expected response: HTTP `200` with an `ACK` decision.

**Example money-out request**

After starting the session above, send a valid `TRANSFER` event to the
same `/decide` endpoint. Use the same `session_id` and the next sequence
number:

``` json
{
  "session_id": "POSTMAN-MANUAL-01",
  "seq": 2,
  "type": "TRANSFER",
  "ts": "2026-12-10T22:31:00+06:00",
  "received_at": "2026-12-10T22:31:02+06:00",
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
  "amount": 1000,
  "rail": "NPSB",
  "device_id": "D-1",
  "geo": "Dhaka",
  "counterparty": {
    "account_id": "X-100",
    "bank": "Eastern Bank",
    "name": "Example Payee",
    "first_seen": null
  }
}
```

With the empty ruleset and sufficient balance above, the expected
decision is `APPROVE`, and `balance_after` should be `79000`.

### 4. Important testing notes

-   Use the same `session_id` for events belonging to one test night.
-   Use a new session ID when starting a separate test run.
-   Send dependent events in the order shown in the collection.
-   The collection contains the full JSON request bodies and Postman
    response checks for all 49 requests.
-   The Night 0 data is practice material, not the hidden competition
    test set.
-   A successful Postman run is a useful check, but it does not
    guarantee that every hidden test will pass.