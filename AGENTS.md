# Repository guidance

- Run `uv run --locked pytest -q` from the repository root.
- Keep application interfaces in `backend/service.py`, shared Pydantic models in `backend/schemas` and graph wiring in `backend/graph`.
- Use synthetic fixtures and HTTP mocks in automated tests. Live smoke tests require explicit opt-in and configured free-plan credentials.
- Preserve user and thread isolation and validate interrupt answers before resuming. Keep provider credentials out of source, fixtures, logs and checkpoints.
- Preserve source and completeness in nutrition calculations. Keep commerce catalog reads and simulated approval flows usable without internet access.
