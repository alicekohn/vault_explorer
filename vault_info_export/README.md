# Vault export

This folder contains the **Vaults.fyi → CSV** export script.

- **`vault_details_retriever.py`** — fetches vaults and writes **`vaults.csv`** here (optional if you already have a compatible `vaults.csv` in this folder).
- **`.env`** with `VAULTS_FYI_API_KEY` lives in the **repository root** (parent of this folder); only needed when running the retriever.

```bash
# from repo root
python vault_info_export/vault_details_retriever.py
```

See the main **[README.md](../README.md)** for full setup, Snowflake, and the Streamlit app.
