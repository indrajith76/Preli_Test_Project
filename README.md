# NIGHT WATCH

**BYTE CITY AI Hackathon -- Mission 01 \| RUET CSE Fest 2K27**

Night Watch is a Flask API that processes simulated banking events and
applies the fraud rules supplied by the event. It keeps track of each
session, transaction decisions and account balances.

## Live API

-   **Base URL:** https://night-watch-api-ufe1.onrender.com
-   **Health check:** https://night-watch-api-ufe1.onrender.com/health
-   **Decision endpoint:** `POST /decide`

The health endpoint currently returns:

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

The `/decide` endpoint handles all event types:

-   **Session and rules:** `SESSION_START`, `SESSION_END`,
    `RULES_UPDATE`
-   **Customer activity:** `LOGIN`, `SIM_SWAP`, `DEVICE_CHANGE`,
    `PASSWORD_RESET`, `BENEFICIARY_ADD`
-   **Money out:** `TRANSFER`, `MFS_CASHOUT`, `CARD_TXN`, `BILL_PAY`
-   **Money in:** `SALARY_CREDIT`, `REMITTANCE_IN`
-   **Analyst review:** `ANALYST_VERDICT`

Requests and responses follow the field names, status codes and JSON
formats in the official problem statement. Errors use a JSON response in
the form:

``` json
{
  "error": "ERROR_CODE"
}
```

The API supports the error codes defined in the problem statement,
including `MALFORMED_JSON`, `MISSING_FIELD`, `INVALID_FIELD`,
`UNKNOWN_TYPE`, `UNKNOWN_SESSION`, `UNKNOWN_ACCOUNT`,
`PAYLOAD_MISMATCH`, `STALE_SEQ` and `COMPILATION_FAILED`.

## Main Features

-   Processes each banking night separately using its `session_id`.
-   Compiles the fraud rules written in English and applies them to
    incoming events.
-   Uses the facts and historical features defined in the official Rule
    Language document.
-   Handles events that arrive out of order and repeated requests.
-   Tracks account balances, transaction holds, freezes and analyst
    verdicts.
-   Returns a JSON response directly from the API.

## Technology

-   **Language:** Python 3.12+
-   **API framework:** Flask
-   **Database:** SQLite
-   **Production server:** Gunicorn
-   **Configuration:** python-dotenv
-   **Testing:** pytest and requests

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

### 3. Install the dependencies

``` bash
pip install -r requirements.txt
```

### 4. Start the API

``` bash
python app.py
```

The local API will be available at `http://127.0.0.1:8000` if the
application is configured to use port `8000`.

Check the health endpoint:

``` bash
curl http://127.0.0.1:8000/health
```

## Run Tests

Run the available automated tests with:

``` bash
pytest -v
```

The project includes tests for API behavior and the supplied Night 0
practice data. The practice data is for testing; it is not the hidden
competition test set.

## Deployment

The API is hosted at:

`https://night-watch-api-ufe1.onrender.com`

For a production deployment using Gunicorn, the start command is:

``` bash
gunicorn --workers 1 --threads 32 --timeout 30 --bind 0.0.0.0:$PORT wsgi:app
```

If SQLite is used to store session data, the deployment must provide
persistent storage for the database file so that data is not lost when
the service restarts.

Before submitting, check that `GET /health` returns HTTP 200 and that
`POST /decide` accepts JSON requests.

## AI Tools

-   **ChatGPT:** Used for reviewing the requirements, preparing
    development instructions and improving documentation.
-   **Antigravity:** Used as an AI coding assistant during project
    development.

The running API does not call an external AI model or AI API. Rule
processing and decisions are handled by the application's Python code.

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
-   **Commit hash of deployed version:** Add the exact commit hash used
    for the submitted deployment.
-   **Explanation video:** Add the video link before submission.

## Important Competition Rules

-   The project repository must be created after the problem is
    released, and commits should be made during the competition.
-   Keep the repository private until the submission deadline. The
    organiser's announcement says to make it public by **10:05 PM
    Bangladesh Standard Time (UTC+06:00)**.
-   Submit the public HTTPS API URL, GitHub repository and deployed
    commit hash before the deadline. Include the explanation video as
    requested in the announcement.
-   After submissions close, do not change the code, make new commits or
    redeploy the service.
-   Keep the API online and unchanged until the finalists are announced.
    The problem statement specifies a 48-hour evaluation period; follow
    any later official announcement if the organisers update the
    schedule.
-   Every team member should understand and be able to explain the
    submitted code.

**Competition:** BYTE CITY AI Hackathon -- Mission 01\
**Organiser:** Department of CSE, Rajshahi University of Engineering &
Technology (RUET)\
**Presented by:** Pubali Bank PLC