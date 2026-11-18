"""构建机从 docker save 归档生成跨 Docker 版本的明确镜像身份清单。"""

import hashlib
import json
import re
import sys
import tarfile


def main() -> None:
    # 参数为归档路径，随后是镜像标签和构建机 inspect ID 的成对值。
    archive_path, *identities = sys.argv[1:]
    if not identities or len(identities) % 2:
        raise ValueError("镜像标签和构建机 ID 必须成对提供")
    records: list[str] = []
    with tarfile.open(archive_path, "r:*") as archive:
        manifest_file = archive.extractfile("manifest.json")
        if manifest_file is None:
            raise ValueError("归档缺少 Docker manifest.json")
        manifest = json.load(manifest_file)
        if not isinstance(manifest, list):
            raise ValueError("Docker manifest.json 结构无效")
        for name, engine_id in zip(identities[::2], identities[1::2]):
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", engine_id):
                raise ValueError("构建机镜像 ID 格式无效")
            entries = [entry for entry in manifest if name in entry.get("RepoTags", [])]
            if len(entries) != 1:
                raise ValueError(f"归档中的镜像标签不是唯一项：{name}")
            config_name = entries[0].get("Config")
            if not isinstance(config_name, str):
                raise ValueError(f"归档缺少镜像 config：{name}")
            config_file = archive.extractfile(config_name)
            if config_file is None:
                raise ValueError(f"归档中的 config 不可读取：{name}")
            config_bytes = config_file.read()
            config = json.loads(config_bytes)
            if not isinstance(config, dict) or not isinstance(config.get("rootfs"), dict):
                raise ValueError(f"归档中的镜像 config 结构无效：{name}")
            config_id = "sha256:" + hashlib.sha256(config_bytes).hexdigest()
            records.append(f"{name} {engine_id} {config_id}")
    # 先完成所有镜像校验，避免失败时生成半份有效清单。
    print("# image engine-id config-id")
    print("\n".join(records))


if __name__ == "__main__":
    main()
