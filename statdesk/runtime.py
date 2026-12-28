"""Optional portable CPU model, loaded only on demand."""
import os
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path

import httpx

from . import DeskError
from .models import Target

MODEL = "qwen2.5-0.5b-instruct"


class LocalRuntime:
    def __init__(self, folder: Path):
        self.executable = folder / "llama" / "llama-server.exe"
        self.weights = folder / "qwen2.5-0.5b-instruct-q4_k_m.gguf"
        self.process = None
        self.target = None
        self.lock = threading.Lock()

    @property
    def available(self):
        return self.executable.is_file() and self.weights.is_file()

    def start(self):
        with self.lock:
            if self.process and self.process.poll() is None:
                return self.target
            if not self.available:
                raise DeskError("未找到随附的 Qwen 模型或 llama.cpp，请在模型设置中选择其他服务。")
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            key = secrets.token_urlsafe(32)
            self.target = Target("openai", f"http://127.0.0.1:{port}/v1", key)
            env = {name: value for name, value in os.environ.items()
                   if name.upper() in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "PATH"}}
            env["LLAMA_API_KEY"] = key
            command = [str(self.executable), "-m", str(self.weights), "-a", MODEL, "--host", "127.0.0.1",
                       "--port", str(port), "--offline", "--no-ui", "-c", "8192", "-ngl", "0", "-np", "1", "-t", "4"]
            try:
                self.process = subprocess.Popen(command, cwd=self.executable.parent, env=env,
                                                stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except OSError:
                raise DeskError("无法启动本机推理进程，请检查 CPU 包和文件执行权限。") from None
            with httpx.Client(timeout=1, trust_env=False, headers={"Authorization": f"Bearer {key}"}) as client:
                deadline = time.monotonic()+40
                while time.monotonic() < deadline:
                    if self.process.poll() is not None:
                        raise DeskError(f"本机推理进程退出（{self.process.returncode}），请核对模型文件和运行库。")
                    try:
                        if client.get(self.target.base + "/models").status_code == 200:
                            return self.target
                    except (httpx.ConnectError, httpx.TimeoutException):
                        # The child opens its socket only after initializing the CPU backend.
                        pass
                    time.sleep(.2)
            self.stop()
            raise DeskError("本机模型加载超时。请检查内存或选择其他模型。", 504)

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=10)
