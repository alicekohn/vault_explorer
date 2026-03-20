"""
Unpack Snowflake vault_holder_distribution rows that contain a holders_dictionary (JSON / VARIANT).
"""
from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Any, Optional

import pandas as pd


def _canonical_key(k: Any) -> str:
    """Lowercase snake_case; handles camelCase (e.g. totalHoldings → total_holdings)."""
    s = str(k).strip()
    s = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", s)
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s)
    return s.lower().replace(" ", "_").replace("-", "_")


# Canonical names after _canonical_key(...)
_HOLDING_KEYS = frozenset(
    {
        "total_holdings",
        "holdings",
        "balance",
        "amount",
        "total",
        "lp_token_balance",
        "lptokenbalance",
        "quantity",
        "qty",
        "token_balance",
        "position",
        "native_balance",
        "value",
        "shares",
        "share_balance",
        "deposited",
        "principal",
        "size",
    }
)
_SHARE_KEYS = frozenset(
    {
        "share",
        "pct",
        "percentage",
        "weight",
        "percent",
        "ratio",
        "portion",
        "allocation",
        "weight_pct",
        "share_pct",
        "sharepct",
        "holdings_pct",
        "ownership",
    }
)
_ADDRESS_KEYS = frozenset(
    {
        "holder_address",
        "address",
        "wallet",
        "holder",
        "account",
        "wallet_address",
        "user",
        "owner",
    }
)


def _parse_json_like(raw: Any) -> Any:
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return None
    if isinstance(raw, (dict, list)):
        return raw
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return None
        try:
            return json.loads(s)
        except json.JSONDecodeError:
            return None
    return None


def _to_float(x: Any) -> float:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return float("nan")
    if isinstance(x, Decimal):
        try:
            return float(x)
        except (TypeError, ValueError, OverflowError):
            return float("nan")
    if isinstance(x, str):
        s = x.strip().replace(",", "")
        if not s:
            return float("nan")
        try:
            return float(s)
        except ValueError:
            return float("nan")
    try:
        return float(x)
    except (TypeError, ValueError):
        return float("nan")


def _holder_row_from_value(address: str, value: Any) -> tuple[str, float, float]:
    """Return (address, total_holdings, share). Share may be nan → recompute later."""
    addr = str(address).strip()
    hold = float("nan")
    share = float("nan")

    if isinstance(value, dict):
        for hk, hv in value.items():
            ck = _canonical_key(hk)
            if ck in _HOLDING_KEYS:
                t = _to_float(hv)
                if not pd.isna(t):
                    hold = t
            elif ck in _SHARE_KEYS:
                t = _to_float(hv)
                if not pd.isna(t):
                    share = t
        if pd.isna(hold):
            # single numeric dict value
            if len(value) == 1:
                hold = _to_float(next(iter(value.values())))
            else:
                # Fallback: numbers > 1 (or not in (0,1]) as holdings; (0,1] as share
                nums: list[float] = []
                for hv in value.values():
                    t = _to_float(hv)
                    if not pd.isna(t):
                        nums.append(t)
                big = [t for t in nums if not (0 < t <= 1)]
                frac = [t for t in nums if 0 < t <= 1]
                if pd.isna(hold) and big:
                    hold = max(big, key=abs)
                if pd.isna(share) and frac:
                    share = frac[0]
                if pd.isna(hold) and nums:
                    hold = nums[0]
    elif isinstance(value, (list, tuple)) and len(value) >= 1:
        hold = _to_float(value[0])
        if len(value) >= 2:
            share = _to_float(value[1])
    else:
        hold = _to_float(value)

    return addr, hold, share


def _dict_to_holders_df(d: dict) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for k, v in d.items():
        addr, hold, share = _holder_row_from_value(k, v)
        if not addr:
            continue
        rows.append(
            {
                "holder_address": addr.lower() if addr.startswith("0x") else addr,
                "total_holdings": hold,
                "share": share,
            }
        )
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["total_holdings"] = pd.to_numeric(df["total_holdings"], errors="coerce")
    df["share"] = pd.to_numeric(df["share"], errors="coerce")
    # If share missing, derive from holdings
    total = df["total_holdings"].sum()
    if total and total > 0:
        mask = df["share"].isna()
        if mask.any():
            df.loc[mask, "share"] = df.loc[mask, "total_holdings"] / total
    # If share looks like 0–100 percentages, normalize to 0–1
    if df["share"].notna().any() and df["share"].max() > 1.5:
        df["share"] = df["share"] / 100.0
    return df.sort_values("total_holdings", ascending=False, na_position="last").reset_index(
        drop=True
    )


def _list_to_holders_df(items: list) -> pd.DataFrame:
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        canon_to_orig = {_canonical_key(k): k for k in item.keys()}
        addr = None
        for cand in _ADDRESS_KEYS:
            if cand in canon_to_orig:
                addr = item[canon_to_orig[cand]]
                break
        if addr is None:
            continue
        hold = float("nan")
        share = float("nan")
        for cand in _HOLDING_KEYS:
            if cand in canon_to_orig:
                t = _to_float(item[canon_to_orig[cand]])
                if not pd.isna(t):
                    hold = t
                    break
        for cand in _SHARE_KEYS:
            if cand in canon_to_orig:
                t = _to_float(item[canon_to_orig[cand]])
                if not pd.isna(t):
                    share = t
                    break
        rows.append(
            {
                "holder_address": str(addr).strip().lower()
                if str(addr).strip().startswith("0x")
                else str(addr).strip(),
                "total_holdings": hold,
                "share": share,
            }
        )
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["total_holdings"] = pd.to_numeric(df["total_holdings"], errors="coerce")
    df["share"] = pd.to_numeric(df["share"], errors="coerce")
    total = df["total_holdings"].sum()
    if total and total > 0:
        mask = df["share"].isna()
        if mask.any():
            df.loc[mask, "share"] = df.loc[mask, "total_holdings"] / total
    if df["share"].notna().any() and df["share"].max() > 1.5:
        df["share"] = df["share"] / 100.0
    return df.sort_values("total_holdings", ascending=False, na_position="last").reset_index(
        drop=True
    )


def _find_dictionary_column(df: pd.DataFrame) -> Optional[str]:
    for c in df.columns:
        cl = str(c).lower().replace(" ", "_")
        if cl in (
            "holders_dictionary",
            "holdersdictionary",
            "holder_dictionary",
            "holders_dict",
            "holder_distribution",
        ):
            return c
        if "holder" in cl and "dict" in cl:
            return c
    return None


def unpack_holders_from_snowflake_df(holder_df: pd.DataFrame) -> Optional[pd.DataFrame]:
    """
    From a Snowflake result DataFrame, return holder_address / total_holdings / share.

    Returns None if no unpackable holders_dictionary (caller can show raw table).
    """
    if holder_df is None or holder_df.empty:
        return pd.DataFrame(columns=["holder_address", "total_holdings", "share"])

    dict_col = _find_dictionary_column(holder_df)
    if dict_col is None:
        return None

    # Use first non-null cell in that column (often single-row result)
    series = holder_df[dict_col].dropna()
    if series.empty:
        return pd.DataFrame(columns=["holder_address", "total_holdings", "share"])

    raw = series.iloc[0]
    parsed = _parse_json_like(raw)
    if parsed is None:
        return None

    if isinstance(parsed, dict):
        for inner in (
            "holders",
            "holders_dictionary",
            "data",
            "distribution",
            "items",
            "values",
        ):
            if inner in parsed:
                inner_v = parsed[inner]
                if isinstance(inner_v, dict):
                    return _dict_to_holders_df(inner_v)
                if isinstance(inner_v, list):
                    return _list_to_holders_df(inner_v)
        return _dict_to_holders_df(parsed)

    if isinstance(parsed, list):
        return _list_to_holders_df(parsed)

    return None


def holders_pie_data(
    holders: pd.DataFrame,
    top_n: int = 10,
    value_col: str = "total_holdings",
) -> pd.DataFrame:
    """
    Top N holders by value column; aggregate the rest as 'Other'.
    Uses ``share`` if ``total_holdings`` is all zero / unusable.
    """
    if holders.empty:
        return pd.DataFrame()

    h = holders.copy()
    vcol = value_col
    if vcol not in h.columns:
        vcol = "share" if "share" in h.columns else ""
    if not vcol:
        return pd.DataFrame()

    mag = pd.to_numeric(h[vcol], errors="coerce").fillna(0).abs().sum()
    if mag == 0 and "share" in h.columns and vcol != "share":
        vcol = "share"

    h = h.sort_values(vcol, ascending=False, na_position="last").reset_index(drop=True)
    h["label"] = h["holder_address"].astype(str).map(_short_label)

    if len(h) <= top_n:
        return h[["label", vcol]].copy()

    top = h.head(top_n)[["label", vcol]].copy()
    rest = h.iloc[top_n:]
    other_val = rest[vcol].sum()
    other = pd.DataFrame([{"label": "Other", vcol: other_val}])
    return pd.concat([top, other], ignore_index=True)


def _short_label(addr: str) -> str:
    s = str(addr)
    if len(s) > 14 and s.startswith("0x"):
        return f"{s[:6]}…{s[-4:]}"
    return s
