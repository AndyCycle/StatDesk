"""Model transports. Hosts for local engines are selected by the operator, not the LLM."""
import json
import os
import re
from dataclasses import dataclass, field
from ipaddress import ip_address, ip_network
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

from . import DeskError


class Engine(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    provider: Literal["offline", "ollama", "openai", "intranet", "bundled", "managed"] = "offline"
    port: int = Field(11434, ge=1, le=65535)
    model: str = Field("", max_length=160)
    structured: bool = True


@dataclass(frozen=True)
class Target:
    api: str
    base: str
    key: str = field(default="", repr=False)


DEEPSEEK = "https://api.deepseek.com"
NETWORKS = [ip_network(s) for s in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]


def team_engine():
    """Pin one server-side loopback model for shared use. No endpoint is supplied by the client."""
    provider=os.getenv("STATDESK_TEAM_PROVIDER","")
    model=os.getenv("STATDESK_TEAM_MODEL","").strip()
    if not provider and not model:
        return None
    if provider not in ("ollama","openai") or not model or cloud_name(model) or any(ord(c)<32 for c in model):
        raise DeskError("请在服务器指定 ollama 或 openai 及有效的本地模型 ID。")
    try:
        return Engine(provider=provider,model=model,port=os.getenv("STATDESK_TEAM_PORT",
                      "11434" if provider=="ollama" else "1234"))
    except ValueError:
        raise DeskError("团队模型端口或 ID 格式不正确。") from None


def local_target(engine: Engine, runtime=None) -> Target:
    if engine.provider=="managed":
        raise DeskError("共享模型须由服务器配置。",403)
    if engine.provider == "bundled":
        if not runtime:
            raise DeskError("未配置随附的本机模型。")
        return runtime.start()
    if engine.provider == "offline":
        raise DeskError("当前使用离线工具，请先连接本地模型。")
    if engine.provider == "intranet":
        # Only an administrator with access to the server environment can set this URL.
        endpoint = os.getenv("STATDESK_LAN_URL", "").rstrip("/")
        parts = urlsplit(endpoint)
        try:
            ip = ip_address(parts.hostname or "")
        except ValueError:
            raise DeskError("请将 STATDESK_LAN_URL 配置为内网 IPv4 地址，路径为 /v1。") from None
        if not (parts.scheme in {"http", "https"} and parts.path == "/v1"
                and not (parts.username or parts.password or parts.query or parts.fragment)
                and any(ip in network for network in NETWORKS)):
            raise DeskError("内网模型只接受私有网段 IP 和 /v1 路径。")
        return Target("openai", endpoint, os.getenv("STATDESK_LAN_KEY", ""))
    base = f"http://127.0.0.1:{engine.port}"
    if engine.provider == "ollama":
        return Target("ollama", base + "/api")
    return Target("openai", base + "/v1", os.getenv("STATDESK_LOCAL_KEY", "")
                  if str(engine.port) == os.getenv("STATDESK_LOCAL_KEY_PORT") else "")


def _json(target: Target, path: str, body=None) -> dict:
    headers = {"Accept": "application/json"}
    if target.key:
        headers["Authorization"] = "Bearer " + target.key
    try:
        with httpx.Client(timeout=httpx.Timeout(100, connect=5), trust_env=False,
                          follow_redirects=False, headers=headers) as client:
            with client.stream("POST" if body else "GET", target.base + path, json=body) as response:
                status = response.status_code
                if status != 200:
                    hint = {401: "请检查访问密钥", 402: "账户余额不足", 403: "访问被拒绝",
                            404: "请检查接口和模型名", 429: "请求受限，请稍后再试"}.get(status, "请检查模型服务")
                    raise DeskError(f"模型服务返回 HTTP {status}，{hint}。", 502)
                raw = bytearray()
                for chunk in response.iter_bytes():
                    raw.extend(chunk)
                    if len(raw) > 2_000_000:
                        raise DeskError("模型响应超过 2 MB。", 502)
                data = json.loads(raw)
                if not isinstance(data, dict):
                    raise DeskError("模型响应结构有误。", 502)
                return data
    except httpx.TimeoutException:
        raise DeskError("模型响应超时，请检查模型加载和上下文长度。", 504) from None
    except httpx.HTTPError:
        raise DeskError("无法连接模型服务，请确认服务已启动、端口与协议正确。", 502) from None
    except (ValueError, UnicodeError):
        raise DeskError("模型服务返回了无效的 JSON，请检查接口。", 502) from None


def model_names(target: Target) -> list[str]:
    ollama = target.api == "ollama"
    payload = _json(target, "/tags" if ollama else "/models")
    items = payload.get("models" if ollama else "data")
    if not isinstance(items, list):
        raise DeskError("接口没有返回模型列表。", 502)
    names = [item.get("name" if ollama else "id") for item in items if isinstance(item, dict)
             and not item.get("remote_host") and not item.get("remote_model")]
    return [name for name in names if isinstance(name, str) and name and not cloud_name(name)][:200]


def cloud_name(model: str) -> bool:
    return bool(re.search(r"(?i)(?:^|[-:/])cloud(?:$|[-:/])", model))


def complete(target: Target, model: str, messages: list, limit: int = 900, schema=None) -> dict:
    if not model or cloud_name(model) or any(ord(c) < 32 for c in model):
        raise DeskError("请选择可用的本地模型，不能使用云端标签。")
    request = {"model": model, "messages": messages, "stream": False}
    if target.api == "ollama":
        request.update(format=schema or "json", options={"temperature": 0, "num_predict": limit}, think=False)
        data = _json(target, "/chat", request)
        content = (data.get("message") or {}).get("content") if isinstance(data.get("message"), dict) else None
        reason = data.get("done_reason")
        usage = {"prompt_tokens": data.get("prompt_eval_count"), "completion_tokens": data.get("eval_count")}
    else:
        request.update(temperature=0, max_tokens=limit)
        if target.api == "deepseek":
            request.update(response_format={"type": "json_object"}, thinking={"type": "disabled"})
        elif schema:
            request["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "analysis", "strict": True, "schema": schema,
            }}
        data = _json(target, "/chat/completions", request)
        try:
            choice = data["choices"][0]
            content, reason = choice["message"]["content"], choice.get("finish_reason")
        except (KeyError, IndexError, TypeError):
            raise DeskError("模型缺少标准的对话响应。", 502) from None
        usage = data.get("usage", {})
    if reason == "length":
        raise DeskError("模型输出被截断，请缩小问题范围。", 502)
    if not isinstance(content, str) or not content.strip():
        raise DeskError("模型未返回可用文本，请检查模型及其推理设置。", 502)
    content = re.sub(r"^<think>.*?</think>\s*", "", content.strip(), flags=re.S)
    content = re.sub(r"^" + chr(96)*3 + r"(?:json)?\s*|\s*" + chr(96)*3 + "$", "", content, flags=re.I)
    try:
        result = json.loads(content)
    except ValueError:
        raise DeskError("模型未按约定返回 JSON，未执行任何操作。请换用支持指令的模型或使用离线工具。", 502) from None
    if not isinstance(result, dict):
        raise DeskError("模型返回的计划格式不正确，未执行任何操作。", 502)
    return {"payload": result, "model": data.get("model", model),
            "usage": {k: usage.get(k) for k in ("prompt_tokens", "completion_tokens")} if isinstance(usage, dict) else {}}
