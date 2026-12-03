"""Compatibility for callers managing only the Codex chat server."""
from mcp_registration import configs, manage

NAME = "agent-team-chat"


def config(dest):
    return configs(dest, [NAME])[NAME]


def register(dest):
    if manage("codex", "install", dest=dest, names=[NAME])[NAME] == "foreign":
        raise ValueError("同名 MCP 由其他配置管理")


def status():
    return manage("codex", names=[NAME])[NAME]


def remove():
    return manage("codex", "remove", names=[NAME])[NAME]
