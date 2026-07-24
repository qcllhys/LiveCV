"""前端管理 API 启动入口。"""

from __future__ import annotations

import os

import uvicorn


def main() -> None:
    """启动前端管理 API。"""

    if any(arg in {"--help", "-h"} for arg in os.sys.argv[1:]):
        print("用法: uv run livecv-api")
        print("环境变量: LIVECV_API_HOST=127.0.0.1 LIVECV_API_PORT=9821")
        return
    uvicorn.run(
        "livecv.api.server:app",
        host=os.getenv("LIVECV_API_HOST", "127.0.0.1"),
        port=int(os.getenv("LIVECV_API_PORT", "9821")),
        reload=False,
    )
