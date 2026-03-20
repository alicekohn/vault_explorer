# vault_mvps

Small toolkit to **export DeFi vault metadata** from [Vaults.fyi](https://vaults.fyi), optionally **query holder distributions in Snowflake** (browser SSO), and **browse vaults + holders** in a Streamlit app.

## Repository layout

| Path | Purpose |
|------|---------|
| **`vault_tools/`** | Importable library: Snowflake client, holder JSON unpacking, shared logging level. |
| **`apps/streamlit_vault_explorer.py`** | Streamlit UI (vault picker, holder table + pie chart). |
| **`vault_info_export/`** | Script that calls the Vaults.fyi API and writes `vaults.csv` next to the script. |
| **`requirements.txt`** | Runtime dependencies. |
| **`.env`** | Secrets (not committed). Copy from `.env.example`. |

Generated / local data:

- **`vault_info_export/vaults.csv`** — vault list for the Streamlit app. You **do not need to run the export** if you already have this file (e.g. copy an existing `vaults.csv` into `vault_info_export/`). Fetching from the API is optional when you’re fine using the current CSV.

## Setup

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Create `.env` in the **project root** (same folder as this README). See **Environment variables** below.

## Environment variables

| Variable | Required for | Description |
|----------|----------------|-------------|
| `VAULTS_FYI_API_KEY` | Vault export only | API key from Vaults.fyi. **Not needed** if you only use an existing `vaults.csv` and never run the retriever. |
| `SNOWFLAKE_ACCOUNT` | Snowflake / Streamlit holders | Account identifier (subdomain before `.snowflakecomputing.com`). |
| `SNOWFLAKE_USER` | Snowflake / Streamlit holders | Username (often email). |
| `SNOWFLAKE_WAREHOUSE` | Snowflake | Defaults to `DWH`. |
| `SNOWFLAKE_ROLE` | Snowflake | Defaults to `SYSADMIN`. |
| `SNOWFLAKE_LOGIN_TIMEOUT` | Snowflake | SSO wait time in seconds (default `240`). |

See `.env.example` for a template.

## Vault list (`vaults.csv`)

The Streamlit app reads **`vault_info_export/vaults.csv`**. For now you can **skip fetching** and work with whatever CSV is already there (or drop in a compatible file with the expected columns such as `vault_name`, `vault_address`, `network_name`).

### Optional: refresh from Vaults.fyi

When you want a new export, run from the **repository root** (requires `VAULTS_FYI_API_KEY` in `.env`):

```bash
python vault_info_export/vault_details_retriever.py
```

This overwrites **`vault_info_export/vaults.csv`** (columns include vault name, address, network, asset metadata, etc.).

## Snowflake (optional)

Connection uses **`externalbrowser`** SSO. First connection opens a browser window.

Smoke test from repo root (with `.env` configured):

```bash
python -m vault_tools.snowflake_client
```

The Streamlit app calls `DATA_STUDIO_STG.UTILS.EXECUTE_QUERY` with query id `vault_holder_distribution` and `chain` / `vault_address` from the selected vault row. Adjust `vault_tools/snowflake_client.py` if your warehouse uses different names.

**Note:** Holder queries are **not** wrapped in `@st.cache_data` so SSO always runs on the main thread; the UI uses a **Load** button and **session state** caching instead.

## Streamlit vault explorer

From the **repository root**:

```bash
streamlit run apps/streamlit_vault_explorer.py
```

Pick a vault, optionally load holder distribution from Snowflake, and inspect the unpacked table and top-10 pie chart. Only **`vault_info_export/vaults.csv`** needs to exist; no API fetch required for day-to-day use if that file is already present.

## Using `vault_tools` in your own scripts

Ensure the repo root is on `PYTHONPATH` (or run from the repo root), then:

```python
from vault_tools.snowflake_client import fetch_vault_holder_distribution
from vault_tools.holder_unpack import unpack_holders_from_snowflake_df
```

## Requirements

Python 3.9+ is supported (type hints use `from __future__ import annotations` where needed in library code).

Pinned installs: `requirements-freeze.txt` (if present).
