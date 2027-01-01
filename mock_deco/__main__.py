"""Run the mock Deco: `python -m mock_deco` (port from MOCK_DECO_PORT, default 8099)."""
import os

import uvicorn

from .server import create_app

if __name__ == "__main__":
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.environ.get("MOCK_DECO_PORT", "8099")))
