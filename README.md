# AI Investigation Chat & CoWork System (Offline Local)

A 100% offline desktop application designed for police Investigating Officers (IO) and Administrators. Runs entirely on the investigator's own computer using a local **PostgreSQL 16** database and a local **Ollama (`qwen3:4b`)** AI model — zero cloud APIs, zero external data transmission.

## Quick Start
1. Ensure local Ollama is running with `qwen3:4b`.
2. Run **`start_app.bat`** (or `python desktop/launch.py`).
   - Automatically starts the user-space local PostgreSQL 16 cluster (`127.0.0.1:5432`).
   - Launches the FastAPI backend (`127.0.0.1:8765`).
   - Opens the desktop window via PyWebView.
3. Default logins:
   - Investigating Officer: `io_officer` / `Officer@123`
   - Administrator: `admin` / `Admin@123`

## Generate Synthetic Sample Data & Run Tests
```powershell
python scripts/generate_sample_data.py
pytest tests/test_acceptance.py -v
python scripts/evaluate_model.py
```

## Documentation
- [Model Card & Hardware Spec](docs/MODEL_CARD.md)
- [Architecture & Security](docs/ARCHITECTURE.md)
- [Requirements Matrix (FR-1.1 – FR-16)](docs/REQUIREMENTS_MATRIX.md)
