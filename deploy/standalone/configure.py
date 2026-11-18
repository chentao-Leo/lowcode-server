"""用发行包内 Python 生成内部配置；客户只需编辑同目录 auth.json。"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import secrets
import sys
from pathlib import Path, PurePosixPath


def fail(message: str):
    raise ValueError(message)


def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            fail("auth.json 出现重复字段：" + key)
        result[key] = value
    return result


def env_values(path: Path) -> dict[str, str]:
    """按数据读取 .env，不执行 shell，也不展开变量或命令。"""
    values = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key) or key in values:
            fail(path.name + " 格式不正确，或含有重复配置项")
        if any(char in value for char in "\r\n\x00$`'\""):
            fail(path.name + " 只支持直接填写 KEY=value，不支持变量和脚本")
        values[key] = value
    return values


def image_values(defaults: dict[str, str], current: dict[str, str]) -> tuple[str, str, str]:
    """选择客户离线镜像、内部仓库镜像或 163 已加载的本地镜像。"""
    source = current.get("LOWCODE_IMAGE_SOURCE", defaults.get("LOWCODE_IMAGE_SOURCE", "offline"))
    if source not in ("offline", "registry", "local"):
        fail("LOWCODE_IMAGE_SOURCE 只能是 offline、registry 或 local")
    if source in ("registry", "local"):
        api_image = current.get("LOWCODE_API_IMAGE", "")
        web_image = current.get("LOWCODE_WEB_IMAGE", "")
        if not api_image or not web_image:
            fail("内部镜像模式必须填写 LOWCODE_API_IMAGE 和 LOWCODE_WEB_IMAGE")
        pull_policy = current.get("LOWCODE_PULL_POLICY", "always" if source == "registry" else "never")
        allowed = ("missing", "always") if source == "registry" else ("never", "missing")
        if pull_policy not in allowed:
            choices = "missing 或 always" if source == "registry" else "never 或 missing"
            fail("内部镜像模式的 LOWCODE_PULL_POLICY 只能是 " + choices)
        return source, api_image, web_image
    return "offline", defaults["LOWCODE_API_IMAGE"], defaults["LOWCODE_WEB_IMAGE"]


def write_private(path: Path, content: str):
    """先写专用临时文件再原子替换；重启不重建密钥。"""
    temporary = path.with_name(path.name + ".new-" + secrets.token_hex(6))
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
        os.replace(temporary, path)
        path.chmod(0o600)
    finally:
        temporary.unlink(missing_ok=True)


def validate_deploy(value) -> dict[str, str]:
    if not isinstance(value, dict):
        fail("deploy 必须为对象；不改部署参数时可直接删除 deploy")
    unknown = set(value) - {"network", "bind", "port", "data_dir", "project_name", "_comment"}
    if unknown:
        fail("deploy 存在不认识的字段：" + ", ".join(sorted(unknown)))
    result = {}
    if "project_name" in value:
        name = value["project_name"]
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", name):
            fail("deploy.project_name 使用小写字母、数字、下划线或连字符，并以字母数字开头")
        result["LOWCODE_PROJECT_NAME"] = name
    if "network" in value:
        name = value["network"]
        if not isinstance(name, str) or name and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", name):
            fail("deploy.network 填写已有 Docker 网络名称；不需要时填空字符串")
        result["LOWCODE_HOST_NETWORK"] = name
    if "bind" in value:
        try:
            if not isinstance(value["bind"], str):
                raise ValueError
            ipaddress.IPv4Address(value["bind"])
        except ValueError:
            fail("deploy.bind 填写本机监听 IPv4 地址，例如 127.0.0.1 或服务器内网 IP")
        result["LOWCODE_WEB_BIND"] = value["bind"]
    if "port" in value:
        if type(value["port"]) is not int or not 1024 <= value["port"] <= 65535:
            fail("deploy.port 必须是 1024 到 65535 的整数")
        result["LOWCODE_WEB_PORT"] = str(value["port"])
    if "data_dir" in value:
        directory = value["data_dir"]
        if (not isinstance(directory, str) or not re.fullmatch(r"/[A-Za-z0-9_./-]+", directory)
                or str(PurePosixPath(directory)) != directory or "." in directory.split("/")
                or ".." in directory.split("/") or directory in ("/", "/srv", "/var", "/home", "/tmp")):
            fail("deploy.data_dir 填写低代码专用的 Linux 绝对目录，例如 /srv/lowcode/data")
        result["LOWCODE_SQLITE_DIR"] = directory
    return result


def configure(directory: Path, profile: str, prepare_only: bool = False):
    if profile not in ("default", "dev", "test", "release"):
        fail("环境只能为 default、dev、test 或 release")
    suffix = "" if profile == "default" else "." + profile
    auth_file = directory / ("auth" + suffix + ".json")
    env_file = directory / (".env" + suffix)
    # 163 的 release 沿用原测试环境数据；必须先迁移既有配置，防止隐式创建新库。
    if profile == "release" and not env_file.is_file():
        fail("请先准备原测试环境迁移后的 .env.release，不能自动生成 release 配置")
    if not auth_file.is_file():
        # 丢失会话配置时不猜测、不悄悄重新生成到已有数据库。
        if env_file.exists():
            fail(auth_file.name + " 已丢失；请恢复原配置，未重新生成或启动服务")
        template = directory / ("auth.example.json" if profile == "default" else "presets/csm-" + profile + ".json")
        auth_file.write_text(template.read_text(encoding="utf-8-sig"), encoding="utf-8", newline="\n")
        auth_file.chmod(0o644)
    try:
        raw = json.loads(auth_file.read_text(encoding="utf-8-sig"), object_pairs_hook=pairs)
    except (OSError, json.JSONDecodeError) as error:
        fail(auth_file.name + " 不是有效 JSON，请检查逗号、双引号和括号：" + str(error))
    if not isinstance(raw, dict):
        fail(auth_file.name + " 顶层必须是对象")
    overrides = validate_deploy(raw.get("deploy", {}))
    template_file = directory / ".env.example"
    defaults = env_values(template_file)
    current = env_values(env_file)
    if profile in ("dev", "test"):
        defaults.update({
            "LOWCODE_PROJECT_NAME": "lowcode-" + profile,
            "LOWCODE_SQLITE_DIR": "/srv/lowcode-" + profile + "/data",
            "LOWCODE_INTEGRATION_SLUG": "csm-" + profile,
            "LOWCODE_INTEGRATION_NAME": "CSM开发" if profile == "dev" else "CSM测试",
            "LOWCODE_WEB_PORT": "18083" if profile == "dev" else "18082",
            "LOWCODE_WEB_BIND": "172.30.1.163",
            "LOWCODE_HOST_NETWORK": "scanmaster-dev" if profile == "dev" else "scanmaster",
        })
    # 升级时沿用已有实例标识、数据库和密钥。客户离线包同步发行版本；
    # 内部仓库模式保留 .env 中的镜像标签，由更新脚本按服务替换。
    values = defaults | current
    source, api_image, web_image = image_values(defaults, current)
    values["LOWCODE_IMAGE_SOURCE"] = source
    values["LOWCODE_API_IMAGE"] = api_image
    values["LOWCODE_WEB_IMAGE"] = web_image
    values["LOWCODE_PULL_POLICY"] = "never" if source == "offline" else current.get("LOWCODE_PULL_POLICY", "always")
    if not current:
        values["LOWCODE_SECRET_KEY"] = secrets.token_hex(48)
        if "LOWCODE_PROJECT_NAME" in overrides and "LOWCODE_SQLITE_DIR" not in overrides:
            values["LOWCODE_SQLITE_DIR"] = "/srv/" + overrides["LOWCODE_PROJECT_NAME"] + "/data"
        integration = raw.get("integration", {})
        if isinstance(integration, dict):
            for config_key, env_key in (("slug", "LOWCODE_INTEGRATION_SLUG"), ("name", "LOWCODE_INTEGRATION_NAME")):
                if config_key in integration:
                    if not isinstance(integration[config_key], str) or any(c in integration[config_key] for c in "\r\n\x00$`'\""):
                        fail("integration." + config_key + " 格式不正确")
                    values[env_key] = integration[config_key]
    elif isinstance(raw.get("integration"), dict) and "slug" in raw["integration"]:
        if raw["integration"]["slug"] != current.get("LOWCODE_INTEGRATION_SLUG"):
            fail("integration.slug 与已有数据库项目标识不一致；请保留原值，未切换数据 namespace")
    for key, value in overrides.items():
        if current and key in ("LOWCODE_PROJECT_NAME", "LOWCODE_SQLITE_DIR") and current.get(key) != value:
            fail("deploy 的项目名或数据目录与已有实例不一致；请保留原值，迁移数据库需单独处理")
        values[key] = value
    if len(values.get("LOWCODE_SECRET_KEY", "")) < 32 or values["LOWCODE_SECRET_KEY"] == "REPLACE_WITH_RANDOM_SECRET":
        fail("内部 .env 的服务密钥无效，请恢复原文件；未自动替换已有密钥")
    values["LOWCODE_AUTH_CONFIG"] = "./" + auth_file.name
    if not prepare_only:
        # 复用 API 的严格校验；任何字段错误都发生在停旧服务、创建数据库之前。
        os.environ.update(values)
        os.environ["LOWCODE_CONFIG_FILE"] = str(auth_file)
        from lowcode_api.settings import load_settings
        load_settings()
        origins = raw.get("site_origin", raw.get("trusted_origins", []))
        origins = [origins] if isinstance(origins, str) else origins
        if any("project.example" in item or "192.0.2." in item for item in origins):
            fail("请先编辑 " + auth_file.name + " 的 site_origin，改成浏览器实际访问现有系统的地址")
    lines = ["# 启动脚本自动维护；接入差异请编辑同目录 " + auth_file.name + "。"]
    lines.extend(key + "=" + value for key, value in values.items())
    content = "\n".join(lines) + "\n"
    if not env_file.exists() or env_file.read_text(encoding="utf-8-sig") != content:
        write_private(env_file, content)
    browser_file = directory / "lowcode-config.js"
    if not browser_file.exists():
        browser_file.write_text((directory / "lowcode-config.example.js").read_text(encoding="utf-8-sig"), encoding="utf-8", newline="\n")
        browser_file.chmod(0o644)
    print("内部配置已就绪；接入参数：" + auth_file.name + "，已有密钥和数据库位置已保留。")


if __name__ == "__main__":
    try:
        configure(Path(sys.argv[1]), sys.argv[2], "--prepare-only" in sys.argv[3:])
    except (ValueError, OSError, KeyError) as error:
        print("低代码配置未通过：" + str(error), file=sys.stderr)
        sys.exit(1)
