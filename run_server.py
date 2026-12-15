"""在 PyCharm 里直接 Run 这个文件即可启动项目一的服务（8010）。

会先写入一条带来源的演示报告（data/reports.json），再启动 FastAPI。
等价于 run_server.bat；不使用 PyCharm 时也可 `python run_server.py`。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parent
    os.chdir(root)
    subprocess.run([sys.executable, "demo_evidence.py"], check=True)
    import uvicorn

    print("")
    print("主界面：    http://127.0.0.1:8010")
    print("证据检查页：http://127.0.0.1:8010/evidence/demo_evidence")
    print("保持窗口不关；Ctrl+C 停止。")
    uvicorn.run("backend.server.app:app", host="127.0.0.1", port=8010)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
