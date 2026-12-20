"""在 PyCharm 里直接 Run 这个文件即可启动本项目的服务（8010）。

通过项目根 main.py 启动研究服务。离线示例由 demo_evidence.py 单独启动。
main.py 已配置 logs/app.log 文件日志并 load_dotenv()，所以卡住时直接看 logs/app.log。
等价于 run_server.bat；不使用 PyCharm 时也可 `python run_server.py`。
"""
from __future__ import annotations

import os
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parent
    os.chdir(root)
    (root / "logs").mkdir(exist_ok=True)

    # 复用项目根 main.py：它配置了 logs/app.log 并 load_dotenv()
    import main as app_main
    import uvicorn

    port = int(os.environ.get("PORT", "8010"))
    print("")
    print(f"主界面：    http://127.0.0.1:{port}")
    print("研究完成后，在报告顶部点击「查看本次研究证据」。")
    print("后台日志：  logs\\app.log （PyCharm Run 窗口同步输出）")
    print("保持窗口不关；Ctrl+C 停止。")
    uvicorn.run(app_main.app, host="127.0.0.1", port=port, log_config=None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
