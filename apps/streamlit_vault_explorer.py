"""
Vault explorer with a real dropdown (Streamlit).

Run from project root (required):
    streamlit run apps/streamlit_vault_explorer.py

Do not run: python apps/streamlit_vault_explorer.py

Requires vault_info_export/vaults.csv (run vault_info_export/vault_details_retriever.py).

Optional: Snowflake in .env (SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER, …) to load
holder distribution via DATA_STUDIO_STG.UTILS.EXECUTE_QUERY.
"""
import logging
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# Avoid noisy "missing ScriptRunContext" WARNING when checking outside `streamlit run`
for _name in (
    "streamlit.runtime.scriptrunner_utils.script_run_context",
    "streamlit.runtime.scriptrunner",
):
    logging.getLogger(_name).setLevel(logging.ERROR)

# Fail fast if someone runs `python apps/streamlit_vault_explorer.py` (no Streamlit server)
try:
    from streamlit.runtime.scriptrunner import get_script_run_ctx
except ImportError:
    try:
        from streamlit.runtime.scriptrunner.script_run_context import get_script_run_ctx
    except ImportError:
        get_script_run_ctx = lambda: object()  # pragma: no cover

if get_script_run_ctx() is None:
    sys.stderr.write(
        "\n  Use Streamlit to start this app:\n"
        "    streamlit run apps/streamlit_vault_explorer.py\n\n"
        "  (Running with `python ...` does not work.)\n\n"
    )
    sys.exit(1)

import os

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

st.set_page_config(page_title="Vault Explorer", layout="wide")

# Load project .env so SNOWFLAKE_* / VAULTS_* are visible to os.getenv (Streamlit does not do this by default)
load_dotenv(_ROOT / ".env")
load_dotenv()

# Snowflake holder queries must NOT use @st.cache_data: Streamlit may run cached code on a
# worker thread, which breaks externalbrowser SSO (hangs on "Loading…").


def _chain_slug(network_name) -> str:
    """Snowflake `chain` arg: lowercase slug from vaults.csv `network_name`."""
    if pd.isna(network_name) or not str(network_name).strip():
        return ""
    return str(network_name).strip().lower()


CSV_PATH = _ROOT / "vault_info_export" / "vaults.csv"

st.title("Vault explorer")
st.caption("Pick a vault by name")

if not CSV_PATH.exists():
    st.error(
        f"Missing **{CSV_PATH}**. Run `python vault_info_export/vault_details_retriever.py` first."
    )
    st.stop()

df = pd.read_csv(CSV_PATH)
names = sorted(df["vault_name"].dropna().astype(str).unique())

filter_q = st.text_input("Select vault by names (optional)", placeholder="e.g. lido, aave…")
if filter_q.strip():
    q = filter_q.strip().lower()
    options = [n for n in names if q in n.lower()]
    if not options:
        st.warning("No names match that filter.")
        st.stop()
else:
    options = names

choice = st.selectbox(
    f"Vault name ({len(options)} shown)",
    options=options,
    index=0,
)


def _network_title(net) -> str:
    """Initial cap per segment (e.g. ethereum → Ethereum, mega-eth → Mega-eth)."""
    if pd.isna(net) or not str(net).strip():
        return ""
    return "-".join(p.capitalize() for p in str(net).strip().split("-"))


def _sentence(row) -> str:
    name = row["vault_name"]
    addr = row["vault_address"]
    net = _network_title(row["network_name"])
    desc = row.get("description")
    asset_name = row.get("asset_name")
    if pd.isna(asset_name) or not str(asset_name).strip():
        asset_name = row.get("asset_symbol", "") or ""
    if pd.isna(asset_name):
        asset_name = ""

    lead = f"{name} ({addr}) on {net}"
    if pd.notna(desc) and str(desc).strip():
        lead += f": {str(desc).strip()}"
    else:
        lead += "."
    return f"{lead} The vault uses {asset_name}."


if choice:
    rows = df[df["vault_name"] == choice]
    st.header(choice)
    if len(rows) > 1:
        st.caption(f"{len(rows)} vaults share this name (different networks / addresses).")
    for _, row in rows.iterrows():
        st.markdown(_sentence(row))

    snowflake_ready = bool(
        os.getenv("SNOWFLAKE_ACCOUNT", "").strip() and os.getenv("SNOWFLAKE_USER", "").strip()
    )
    st.divider()
    st.subheader("Vault holder distribution")

    if not snowflake_ready:
        st.info(
            "Add **SNOWFLAKE_ACCOUNT** and **SNOWFLAKE_USER** to `.env` (and other Snowflake settings) "
            "to load holder data. First load may open your browser for SSO."
        )
    else:
        from vault_tools.snowflake_client import vault_holder_distribution_sql

        if "snowflake_holder_cache" not in st.session_state:
            st.session_state.snowflake_holder_cache = {}

        holder_cache: dict = st.session_state.snowflake_holder_cache

        for i, (_, row) in enumerate(rows.iterrows(), start=1):
            chain = _chain_slug(row["network_name"])
            vaddr = row["vault_address"]
            if not chain or pd.isna(vaddr) or not str(vaddr).strip():
                st.warning(f"Row {i}: missing network_name or vault_address — skipped.")
                continue
            vaddr_s = str(vaddr).strip()
            cache_key = f"{chain}|{vaddr_s.lower()}"
            label = f"`{chain}` · `{vaddr_s}`"
            with st.expander(f"Holder data {i}: {label}", expanded=len(rows) == 1):
                _sql_preview = vault_holder_distribution_sql(chain, vaddr_s)
                with st.expander("SQL sent to Snowflake", expanded=False):
                    st.code(_sql_preview, language="sql")

                if cache_key in holder_cache:
                    holder_df = holder_cache[cache_key]
                    if holder_df.empty:
                        st.write("No rows returned.")
                    else:
                        from vault_tools.holder_unpack import holders_pie_data, unpack_holders_from_snowflake_df

                        unpacked = unpack_holders_from_snowflake_df(holder_df)
                        if unpacked is not None and not unpacked.empty:
                            st.markdown("**Holders** (address, total holdings, share)")
                            _holders_view = unpacked.assign(
                                share_pct=lambda d: d["share"] * 100
                            )
                            st.dataframe(
                                _holders_view[
                                    ["holder_address", "total_holdings", "share_pct"]
                                ],
                                use_container_width=True,
                                hide_index=True,
                                column_config={
                                    "holder_address": st.column_config.TextColumn("Holder address"),
                                    "total_holdings": st.column_config.NumberColumn(
                                        "Total holdings",
                                        format="%.6g",
                                    ),
                                    "share_pct": st.column_config.NumberColumn(
                                        "Share (%)",
                                        format="%.4f",
                                        help="Percent of total holdings",
                                    ),
                                },
                            )
                            pie_df = holders_pie_data(unpacked, top_n=10)
                            pie_cols = [c for c in pie_df.columns if c != "label"]
                            if (
                                not pie_df.empty
                                and pie_cols
                                and pd.to_numeric(pie_df[pie_cols[0]], errors="coerce")
                                .fillna(0)
                                .sum()
                                > 0
                            ):
                                import plotly.express as px

                                vcol = pie_cols[0]
                                fig = px.pie(
                                    pie_df,
                                    names="label",
                                    values=vcol,
                                    title=f"Top 10 holders by {vcol} (rest → Other)",
                                    hole=0.35,
                                )
                                fig.update_traces(textposition="inside", textinfo="percent+label")
                                st.plotly_chart(
                                    fig,
                                    use_container_width=True,
                                    config={"displayModeBar": True, "displaylogo": False},
                                )
                        else:
                            st.caption(
                                "Could not find a **holders_dictionary** (or compatible JSON) column "
                                "to unpack — showing raw Snowflake result."
                            )
                            st.dataframe(holder_df, use_container_width=True, hide_index=True)
                    if st.button("Refresh from Snowflake", key=f"sf_refresh_{i}"):
                        del holder_cache[cache_key]
                        st.rerun()
                else:
                    st.info(
                        "Snowflake uses **browser SSO**. Click **Load** and finish login in the "
                        "window that opens (stay on this tab until it finishes)."
                    )
                    if st.button("Load holder distribution from Snowflake", key=f"sf_load_{i}"):
                        from vault_tools.snowflake_client import fetch_vault_holder_distribution

                        try:
                            with st.spinner(
                                "Connecting to Snowflake… Complete SSO in your **browser** if it opens."
                            ):
                                holder_df = fetch_vault_holder_distribution(
                                    chain, vaddr_s, accept_empty=True
                                )
                            holder_cache[cache_key] = holder_df
                        except Exception as e:
                            st.error(f"Snowflake error: {e}")
                            with st.expander("Details"):
                                st.exception(e)
                        else:
                            st.rerun()
