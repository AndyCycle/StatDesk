"""Windows entry point. Double click the application or run with --no-browser for tests."""
import argparse
import os
from pathlib import Path
import socket
import sys
import webbrowser

import httpx
import uvicorn

from statdesk.api import create_app
from statdesk.runtime import LocalRuntime


def main():
    base = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
    parser = argparse.ArgumentParser(description="StatDesk 研衡")
    parser.add_argument("--port", type=int, default=18765)
    parser.add_argument("--data", type=Path, default=Path(os.getenv("STATDESK_HOME", base/"data")))
    parser.add_argument("--runtime", type=Path, default=base/"local-model")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    url = f"http://127.0.0.1:{args.port}"
    with socket.socket() as probe:
        probe.settimeout(.6)
        if probe.connect_ex(("127.0.0.1",args.port)) == 0:
            with httpx.Client(timeout=3, trust_env=False) as client:
                res = client.get(url+"/api/health")
                if res.status_code==200 and res.json().get("application")=="StatDesk":
                    if not args.no_browser:
                        webbrowser.open(url)
                    return
            raise RuntimeError("本机端口已被占用，请通过 --port 另选端口。")

    class DeskServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets)
            if self.started and not args.no_browser:
                webbrowser.open(url)

    runtime = LocalRuntime(args.runtime.resolve())
    app = create_app(args.data.resolve()/"workspace.sqlite3", runtime)
    server = DeskServer(uvicorn.Config(app, host="127.0.0.1", port=args.port, access_log=False,
                                      log_level="warning", log_config=None, proxy_headers=False))
    app.state.shutdown = lambda: setattr(server, "should_exit", True)
    print(f"StatDesk 研衡  {url}\n关闭服务请使用工作台内的“退出程序”或按 Ctrl+C。",flush=True)
    try:
        server.run()
    except KeyboardInterrupt:
        return
    finally:
        runtime.stop()


if __name__ == "__main__":
    main()
