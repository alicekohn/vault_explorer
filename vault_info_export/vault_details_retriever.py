import json
import os
from pathlib import Path
from typing import Any, List, Optional

import pandas as pd
import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# .env lives in project root (parent of this folder)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_PROJECT_ROOT / ".env")
load_dotenv()

# CSV is written next to this script
_EXPORT_DIR = Path(__file__).resolve().parent

BASE_URL = "https://api.vaults.fyi/v2/detailed-vaults"

# Docs list these as supported network names for the endpoint.
# Passing them explicitly avoids the endpoint default of only:
# ["base", "mainnet", "arbitrum", "optimism"].
ALL_NETWORKS = [
    "mainnet",
    "optimism",
    "arbitrum",
    "polygon",
    "gnosis",
    "base",
    "unichain",
    "swellchain",
    "celo",
    "worldchain",
    "berachain",
    "ink",
    "bsc",
    "hyperliquid",
    "plasma",
    "avalanche",
    "katana",
    "linea",
    "mega-eth",
    "monad",
]


def require_api_key(env_var: str = "VAULTS_FYI_API_KEY") -> str:
    """Read and validate the API key from the environment."""
    api_key = os.getenv(env_var, "").strip()
    if not api_key:
        raise RuntimeError(
            f"Missing {env_var}. Put it in your environment or .env file."
        )
    return api_key


def make_session(
    api_key: str,
    total_retries: int = 5,
    backoff_factor: float = 0.5,
) -> requests.Session:
    """Create a requests session with retry behavior for transient failures."""
    session = requests.Session()
    session.headers.update(
        {
            "x-api-key": api_key,
            "Accept": "application/json",
            "User-Agent": "vaults-fyi-export/1.0",
        }
    )

    retry = Retry(
        total=total_retries,
        connect=total_retries,
        read=total_retries,
        status=total_retries,
        backoff_factor=backoff_factor,
        status_forcelist=(408, 429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def normalize_network_name(network_name: Optional[str]) -> Optional[str]:
    """Map API network names to preferred output names."""
    if network_name == "mainnet":
        return "ethereum"
    return network_name


def normalize_address(address: Any) -> Any:
    """Lowercase hex addresses when present."""
    return address.lower() if isinstance(address, str) else address


def get_nested(dct: dict[str, Any], *keys: str, default: Any = None) -> Any:
    """Safe nested dict lookup."""
    current: Any = dct
    for key in keys:
        if not isinstance(current, dict):
            return default
        current = current.get(key)
        if current is None:
            return default
    return current


def fetch_page(
    session: requests.Session,
    base_url: str,
    *,
    page: int,
    per_page: int = 5000,
    min_tvl: int = 0,
    allowed_networks: Optional[List[str]] = None,
    allow_corrupted: bool = False,
    allow_vaults_with_warnings: bool = True,
    timeout: int = 30,
) -> dict[str, Any]:
    """
    Fetch one page of detailed vaults.

    Uses explicit query params so endpoint defaults do not silently filter results.
    """
    params: list[tuple[str, Any]] = [
        ("page", page),
        ("perPage", per_page),
        ("minTvl", min_tvl),
        ("allowCorrupted", str(allow_corrupted).lower()),
        ("allowVaultsWithWarnings", str(allow_vaults_with_warnings).lower()),
    ]

    if allowed_networks:
        # Endpoint expects allowedNetworks as a repeated array parameter.
        for network in allowed_networks:
            params.append(("allowedNetworks", network))

    response = session.get(base_url, params=params, timeout=timeout)
    response.raise_for_status()

    body = response.json()
    if not isinstance(body, dict):
        raise ValueError(f"Unexpected API response type: {type(body)!r}")
    return body


def dedupe_vaults(data: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate vaults by (network_caip or network_name, vault_address)."""
    seen: set[tuple[Any, Any]] = set()
    deduped: list[dict[str, Any]] = []

    for vault in data:
        network_key = get_nested(vault, "network", "networkCaip") or get_nested(
            vault, "network", "name"
        )
        address_key = normalize_address(vault.get("address"))
        key = (network_key, address_key)

        if key in seen:
            continue
        seen.add(key)
        deduped.append(vault)

    return deduped


def fetch_all_vaults(
    base_url: str = BASE_URL,
    *,
    per_page: int = 5000,
    min_tvl: int = 0,
    allowed_networks: Optional[List[str]] = None,
    allow_corrupted: bool = False,
    allow_vaults_with_warnings: bool = True,
    deduplicate: bool = True,
) -> list[dict[str, Any]]:
    """
    Fetch all vaults, following nextPage until exhausted.

    Defaults are chosen to avoid the endpoint's built-in filtering:
    - page starts at 0
    - perPage is raised from default 50 to 5000
    - minTvl is lowered from default 100000 to 0
    - allowedNetworks can be passed explicitly to avoid default network filtering
    """
    api_key = require_api_key()
    session = make_session(api_key)

    if allowed_networks is None:
        allowed_networks = ALL_NETWORKS.copy()

    all_data: list[dict[str, Any]] = []
    page = 0

    while True:
        body = fetch_page(
            session,
            base_url,
            page=page,
            per_page=per_page,
            min_tvl=min_tvl,
            allowed_networks=allowed_networks,
            allow_corrupted=allow_corrupted,
            allow_vaults_with_warnings=allow_vaults_with_warnings,
        )

        batch = body.get("data", [])
        if not isinstance(batch, list):
            raise ValueError("API response field 'data' is not a list.")

        all_data.extend(batch)

        next_page = body.get("nextPage")
        if next_page is None:
            break
        if not isinstance(next_page, int) or next_page <= page:
            break

        page = next_page

    return dedupe_vaults(all_data) if deduplicate else all_data


def vault_row(v: dict[str, Any]) -> dict[str, Any]:
    """Flatten one vault into a CSV-friendly row."""
    network_name = normalize_network_name(get_nested(v, "network", "name"))

    row = {
        "vault_address": normalize_address(v.get("address")),
        "network_name": network_name,
        "vault_name": v.get("name"),
        "description": v.get("description"),
        "protocol_name": get_nested(v, "protocol", "name"),
        "asset_address": normalize_address(get_nested(v, "asset", "address")),
        "asset_symbol": get_nested(v, "asset", "symbol"),
        "asset_name": get_nested(v, "asset", "name"),
        "asset_decimals": get_nested(v, "asset", "decimals"),
        "last_update_timestamp": v.get("lastUpdateTimestamp"),
    }
    return row


def vaults_to_dataframe(data: list[dict[str, Any]]) -> pd.DataFrame:
    """Build a vault-level dataframe."""
    df = pd.DataFrame(vault_row(v) for v in data)

    preferred_order = [
        "vault_address",
        "network_name",
        "vault_name",
        "description",
        "protocol_name",
        "asset_symbol",
        "asset_name",
        "asset_address",
        "asset_decimals",
        "last_update_timestamp",
    ]
    front = [c for c in preferred_order if c in df.columns]
    rest = [c for c in df.columns if c not in front]
    return df[front + rest]


def vault_holders_to_dataframe(data: list[dict[str, Any]]) -> pd.DataFrame:
    """Build one row per vault-holder pair from holdersData.topHolders."""
    rows: list[dict[str, Any]] = []

    for v in data:
        base = {
            "vault_address": normalize_address(v.get("address")),
            "network_name": normalize_network_name(get_nested(v, "network", "name")),
            "vault_name": v.get("name"),
            "protocol_name": get_nested(v, "protocol", "name"),
            "asset_symbol": get_nested(v, "asset", "symbol"),
        }

        holders = get_nested(v, "holdersData", "topHolders", default=[]) or []
        for holder in holders:
            rows.append(
                {
                    **base,
                    "holder_address": normalize_address(holder.get("address")),
                    "lp_token_balance": holder.get("lpTokenBalance"),
                }
            )

    return pd.DataFrame(rows)


def print_summary(data: list[dict[str, Any]]) -> None:
    """Print a small fetch summary for sanity checking."""
    networks = sorted(
        {
            normalize_network_name(get_nested(v, "network", "name"))
            for v in data
            if get_nested(v, "network", "name") is not None
        }
    )
    print(f"Fetched {len(data)} vaults")
    print(f"Networks returned ({len(networks)}): {networks}")


if __name__ == "__main__":
    print("Fetching vaults...")
    data = fetch_all_vaults(
        per_page=5000,
        min_tvl=0,
        allowed_networks=ALL_NETWORKS,
        allow_corrupted=False,
        allow_vaults_with_warnings=True,
        deduplicate=True,
    )
    print_summary(data)

    df_vaults = vaults_to_dataframe(data)
    print("\n--- Vaults DataFrame (columns) ---")
    print(df_vaults.columns.tolist())
    print("\n--- First row (sample) ---")
    print(df_vaults.head(1).to_string(index=False))

    out_csv = _EXPORT_DIR / "vaults.csv"
    df_vaults.to_csv(out_csv, index=False)
    print(f"\nSaved: {out_csv}")
