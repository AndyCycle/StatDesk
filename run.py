"""Windows entry point. Double click the application or run with --no-browser for tests."""
import argparse
from contextlib import ExitStack,closing,contextmanager
from datetime import datetime
from getpass import getpass
from ipaddress import ip_address
import os
from pathlib import Path
import socket
import sqlite3
import sys
import webbrowser
from urllib.parse import urlsplit

import httpx
import uvicorn

from statdesk import DeskError, VERSION
from statdesk.api import create_app,bootstrap,Login,validate_origin
from statdesk.database import Postgres,shared_workspace
from statdesk.models import NETWORKS
from statdesk.runtime import LocalRuntime
from statdesk.training import practice


def required(name):
    value=os.environ.get(name)
    if not value:
        raise DeskError(f"未配置 {name}。")
    return value


def team_storage():
    return Postgres(required("STATDESK_DATABASE_URL"))


@contextmanager
def single_workspace(folder):
    """Keep another local queue from recovering this process's running jobs."""
    folder.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(folder/"workspace.lock",timeout=0)) as owner:
        try:
            owner.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode!=sqlite3.SQLITE_BUSY:
                raise
            raise DeskError("已有程序正在使用该工作区。请从原端口访问，或指定其他数据目录。") from None
        yield folder/"workspace.sqlite3"


def team_origin(address,port,origin):
    validate_origin(origin)
    try:
        bind=ip_address(address)
    except ValueError:
        raise DeskError("请指定有效的 IPv4 地址。") from None
    if bind.version!=4 or not (bind.is_loopback or any(bind in net for net in NETWORKS)):
        raise DeskError("请指定服务器回环地址或机构内网 IPv4 地址。")
    # Browser Origin and Host headers omit the default HTTPS port.
    expected=urlsplit(origin).hostname+(f":{port}" if port!=443 else "")
    if not 1<=port<=65535 or origin!="https://"+expected:
        raise DeskError("请核对 STATDESK_ORIGIN 小写主机名及监听端口，HTTPS 443 时省略端口。")
    return origin


def main():
    base = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
    parser = argparse.ArgumentParser(description="StatDesk 研衡")
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--team",action="store_true",help="PostgreSQL 共享服务，需配置 HTTPS")
    mode.add_argument("--init-admin",metavar="USERNAME",help="在服务器初始化共享管理员后退出")
    mode.add_argument("--training",action="store_true",help="独立临时演练，退出即清空")
    mode.add_argument("--pilot",nargs=2,type=Path,metavar=("PAIRS.csv","REPORT.zip"),
                      help="用本地 SAS 评估试用记录后退出，不访问项目库")
    mode.add_argument("--validate-intake",nargs=2,type=Path,metavar=("CASES.csv","REPORT.zip"),
                      help="在独立环境用本机模型和 SAS 核对标注工单的分流及重复性")
    parser.add_argument("--bind",default="127.0.0.1",help="仅团队模式可指定服务器内网地址")
    parser.add_argument("--port",type=int)
    parser.add_argument("--data", type=Path, default=Path(os.getenv("STATDESK_HOME", base/"data")))
    parser.add_argument("--runtime", type=Path, default=base/"local-model")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if args.pilot:
        from statdesk.pilot import assess
        assess(*args.pilot)
        return
    if args.validate_intake:
        from statdesk.qualification import assess
        assess(*args.validate_intake,args.runtime.resolve())
        return
    if args.init_admin:
        password=os.environ.pop("STATDESK_BOOTSTRAP_PASSWORD",None)
        if not password:
            if sys.stdin is None:
                raise DeskError("独立程序初始化管理员时须注入 STATDESK_BOOTSTRAP_PASSWORD。")
            password=getpass("管理员口令 > ")
        bootstrap(team_storage(),Login(name=args.init_admin,password=password))
        return
    if not args.team and Path(sys.executable).stem.lower()=="statdesk-training":
        args.training=True
    tls={}
    if args.team:
        args.port=19443 if args.port is None else args.port
        origin=team_origin(args.bind,args.port,required("STATDESK_ORIGIN"))
        tls=dict(ssl_certfile=required("STATDESK_TLS_CERT"),ssl_keyfile=required("STATDESK_TLS_KEY"))
        args.no_browser=True
    else:
        if args.bind!="127.0.0.1":
            raise DeskError("本机与演练模式仅监听 127.0.0.1。")
        args.port=args.port or (18767 if args.training else 18766)
    url=origin if args.team else f"http://127.0.0.1:{args.port}"
    with socket.socket() as probe:
        probe.settimeout(.6)
        if probe.connect_ex((args.bind,args.port))==0:
            if args.team:
                raise DeskError("共享服务端口已被占用。")
            with httpx.Client(timeout=3, trust_env=False) as client:
                res = client.get(url+"/api/health")
                active=res.json() if res.status_code==200 else {}
                if active.get("application")=="StatDesk" and active.get("training")==args.training:
                    if active.get("version")!=VERSION:
                        raise DeskError("端口上运行的是其他版本的 StatDesk，请从原工作台退出后再启动当前版本。")
                    if not args.no_browser:
                        webbrowser.open(url)
                    return
            raise DeskError("本机端口已被占用，请通过 --port 另选端口。")

    class DeskServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets)
            if self.started and not args.no_browser:
                webbrowser.open(url)

    runtime = LocalRuntime(args.runtime.resolve())
    with ExitStack() as stack:
        stack.callback(runtime.stop)
        if args.training:
            app=stack.enter_context(practice(runtime=runtime))
        elif args.team:
            path=stack.enter_context(shared_workspace(team_storage()))
            app=create_app(path,runtime,origin=origin)
        else:
            path=stack.enter_context(single_workspace(args.data.resolve()))
            app=create_app(path,runtime)
        server=DeskServer(uvicorn.Config(app,host=args.bind,port=args.port,access_log=False,
                                         log_level="warning",log_config=None,proxy_headers=False,**tls))
        if not args.team:
            app.state.shutdown=lambda:setattr(server,"should_exit",True)
        print(f"StatDesk 研衡  {url}",flush=True)
        try:
            server.run()
        except KeyboardInterrupt:
            return


def entrypoint():
    try:
        main()
    except Exception as error:
        if not getattr(sys,"frozen",False):
            if isinstance(error,DeskError):
                raise SystemExit(str(error)) from None
            raise
        # GUI builds have no console. Never persist connection strings or validation inputs.
        message=str(error) if isinstance(error,DeskError) else type(error).__name__
        folder=Path(os.environ.get("LOCALAPPDATA",Path.home()))/"StatDesk"
        folder.mkdir(exist_ok=True)
        stamp=datetime.now().astimezone().isoformat(timespec="seconds")
        (folder/"startup.log").write_text(f"{stamp}  {message}\n",encoding="utf-8")
        raise SystemExit(1) from None


if __name__ == "__main__":
    entrypoint()
