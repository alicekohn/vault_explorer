"""
Snowflake connection for downloading data (SSO via browser).

Env (e.g. in .env):
  SNOWFLAKE_ACCOUNT   e.g. GQFAQJJ-YIB37256 (subdomain before .snowflakecomputing.com)
  SNOWFLAKE_USER      e.g. ALICE@CHAOSLABS.XYZ
  SNOWFLAKE_WAREHOUSE defaults to DWH

Optional:
  SNOWFLAKE_ROLE      overrides default SYSADMIN if your user cannot use that role
  SNOWFLAKE_LOGIN_TIMEOUT  seconds for SSO (default 240)

Run from repo root to test SSO:
  python -m vault_tools.snowflake_client
"""
import logging
import os
import warnings
from pathlib import Path

# macOS Python + LibreSSL: noisy but safe for Snowflake
warnings.filterwarnings("ignore", message=".*urllib3 v2 only supports OpenSSL.*", category=UserWarning)

import pandas as pd
import snowflake.connector
from dotenv import load_dotenv
from snowflake.connector.errors import NotSupportedError

from vault_tools.common import LOGGING_LEVEL

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_PROJECT_ROOT / ".env")
load_dotenv()

logging.basicConfig(level=LOGGING_LEVEL)
logger = logging.getLogger(__name__)

_connection = None

DEFAULT_ROLE = os.getenv("SNOWFLAKE_ROLE", "SYSADMIN")


def get_snowflake_connection():
    """Returns a singleton Snowflake connection (SSO in browser)."""
    global _connection

    if _connection is not None:
        return _connection

    account = os.getenv("SNOWFLAKE_ACCOUNT", "").strip()
    user = os.getenv("SNOWFLAKE_USER", "").strip()
    if not account or not user:
        raise RuntimeError(
            "Set SNOWFLAKE_ACCOUNT and SNOWFLAKE_USER in your environment or .env file."
        )

    warehouse = os.getenv("SNOWFLAKE_WAREHOUSE", "DWH").strip()
    login_timeout = int(os.getenv("SNOWFLAKE_LOGIN_TIMEOUT", "240"))

    logger.info("Opening Snowflake SSO in your browser…")
    _connection = snowflake.connector.connect(
        account=account,
        user=user,
        authenticator="externalbrowser",
        role=DEFAULT_ROLE,
        warehouse=warehouse,
        login_timeout=login_timeout,
    )
    return _connection


def _sql_string_literal(value: str) -> str:
    """Single-quoted SQL string with escaping."""
    return "'" + str(value).replace("\\", "\\\\").replace("'", "''") + "'"


def vault_holder_distribution_sql(chain: str, vault_address: str) -> str:
    """
    Exact CALL statement sent to Snowflake (for display / debugging).

    chain / vault_address should match what your Snowflake routine expects
    (e.g. chain from vaults.csv network_name, lowercased).
    """
    chain_clean = str(chain).strip().lower()
    addr_clean = str(vault_address).strip()
    return f"""CALL DATA_STUDIO_STG.UTILS.EXECUTE_QUERY(
    'vault_holder_distribution',
    OBJECT_CONSTRUCT(
        'chain', {_sql_string_literal(chain_clean)},
        'vault_address', {_sql_string_literal(addr_clean)}
    )
)"""


def fetch_vault_holder_distribution(chain: str, vault_address: str, accept_empty: bool = True):
    """Run vault_holder_distribution_sql via snowflake_query."""
    chain_clean = str(chain).strip().lower()
    sql = vault_holder_distribution_sql(chain, vault_address)
    return snowflake_query(
        sql,
        message=f"vault_holder_distribution chain={chain_clean}",
        accept_empty=accept_empty,
    )


def _fetch_result_as_dataframe(cur):
    """
    CALL / some procedures return result sets that cannot use fetch_pandas_all()
    (raises NotSupportedError). Fall back to DB-API fetchall + DataFrame.
    """
    try:
        return cur.fetch_pandas_all()
    except NotSupportedError:
        rows = cur.fetchall()
        columns = [d[0] for d in cur.description] if cur.description else None
        return pd.DataFrame(rows, columns=columns)


def snowflake_query(query, message=None, error_message=None, accept_empty=False):
    conn = get_snowflake_connection()
    if message:
        logger.info(f"Download from Snowflake: {message}")

    with conn.cursor() as cur:
        cur.execute(query)
        df = _fetch_result_as_dataframe(cur)

    if df.empty:
        if not error_message:
            if message:
                error_message = f"No data found for query: {message}"
            else:
                error_message = f"No data found for query: {query}"
        else:
            error_message = "No data found: " + error_message

        if not accept_empty:
            logger.error(error_message)
            raise ValueError(error_message)
        logger.info(error_message)
        return df

    df.columns = pd.Index([str(c).lower() for c in df.columns])
    return df


def close_snowflake_connection():
    """Close the singleton connection (e.g. before exit)."""
    global _connection
    if _connection is not None:
        _connection.close()
        _connection = None


if __name__ == "__main__":
    print("Testing Snowflake SSO (browser will open)…")
    df = snowflake_query(
        "SELECT CURRENT_USER() AS u, CURRENT_ROLE() AS r, CURRENT_WAREHOUSE() AS w",
        message="CLI smoke test",
    )
    print(df.to_string(index=False))
    close_snowflake_connection()
    print("OK — connection works.")
