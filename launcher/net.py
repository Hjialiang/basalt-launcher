"""Basalt 启动器：局域网开放（防火墙规则 + 本机地址）。"""
from __future__ import annotations

import re
import subprocess
import sys

RULE_PREFIX = "Basalt Launcher"


def _console_encoding() -> str:
    """netsh 输出走控制台代码页（中文 Windows 是 GBK），用 mbcs 解码。"""
    if sys.platform == "win32":
        return "mbcs"
    return "utf-8"


def _run(args: list[str], timeout: float = 15.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(args, capture_output=True, text=True,
                              encoding=_console_encoding(), errors="replace", timeout=timeout,
                              creationflags=0x08000000)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except Exception as exc:      # noqa: BLE001
        return 1, str(exc)


def rule_name(port: int) -> str:
    return f"{RULE_PREFIX} (TCP {port})"


def rule_exists(port: int) -> bool:
    code, out = _run(["netsh", "advfirewall", "firewall", "show", "rule",
                      f"name={rule_name(port)}"])
    return code == 0 and "No rules match" not in out and "没有与指定条件匹配的规则" not in out


def program_allowed(exe: str = "pythonw") -> bool:
    """是否已有针对 pythonw.exe 的入站 TCP 放行规则（Windows 在程序首次监听时自动建）。

    netsh 的输出随语言变化，这里按结构判断：同一个规则块里同时出现程序名、
    Enabled=Yes、Action=Allow、Protocol=TCP/Any。
    """
    code, out = _run(["netsh", "advfirewall", "firewall", "show", "rule",
                      "name=all", "dir=in", "verbose"])
    if code != 0 or not out:
        return False
    enabled_yes = r"((Enabled|启用)\s*[:：]\s*(Yes|是))"
    allow = r"((Action|操作)\s*[:：]\s*(Allow|允许))"
    tcp = r"((Protocol|协议)\s*[:：]\s*(TCP|Any|任何|任意))"
    normalized = out.replace("\r\n", "\n").replace("\r", "\n")
    for block in re.split(r"\n\s*\n", normalized):
        if exe.lower() not in block.lower():
            continue
        if re.search(enabled_yes, block) and re.search(allow, block) and re.search(tcp, block):
            return True
    return False


def port_allowed(port: int) -> tuple[bool, str]:
    """端口能不能被局域网访问：端口规则或程序规则任一成立即可。"""
    if rule_exists(port):
        return True, f"已为 {port} 端口建好放行规则"
    if program_allowed():
        return True, "pythonw.exe 已有 TCP 入站放行规则（系统自动创建）"
    return False, f"防火墙还没放行 {port}，其它电脑会连不上"


def allow_port(port: int) -> tuple[bool, str]:
    """放行入站 TCP 端口。需要管理员权限，失败时返回可直接照抄的命令。"""
    if rule_exists(port):
        return True, "防火墙已放行"
    args = ["netsh", "advfirewall", "firewall", "add", "rule",
            f"name={rule_name(port)}", "dir=in", "action=allow", "protocol=TCP",
            f"localport={port}", "profile=private,domain"]
    code, out = _run(args)
    if code == 0:
        return True, "已添加防火墙规则"
    manual = ("netsh advfirewall firewall add rule name=\"%s\" dir=in action=allow "
              "protocol=TCP localport=%d profile=private,domain" % (rule_name(port), port))
    return False, f"添加防火墙规则失败（需要管理员权限）。可用管理员身份执行：{manual}"


def block_port(port: int) -> None:
    _run(["netsh", "advfirewall", "firewall", "delete", "rule",
          f"name={rule_name(port)}"])


def lan_urls(port: int, token: str = "") -> list[str]:
    from .settings import local_ipv4

    suffix = f"/{token}/" if token else "/"
    return [f"http://{ip}:{port}{suffix}" for ip in local_ipv4()]
