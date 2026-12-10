# 163 上更新 LowCode

| 环境 | 部署目录 | 已有对接入口 |
| --- | --- | --- |
| 开发 | `/cubesec/develop/lowcode/` | 38201 |
| 发布 | `/cubesec/release/lowcode/` | 38202 |

两套都从各自部署目录运行 `docker-compose`。日常业务更新不重打镜像：

- 前端：在前端仓库运行 `npm run build`，把生成的 `dist/` 内容同步到部署目录的 `frontend/dist/`。容器从该目录读取静态文件；不要先清空在线目录。
- 后端：更新部署目录的 `web_backend/` 业务文件，按实际的运行格式交付（源码或对应架构的 `.so`）。如果依赖和数据库结构没变，在部署目录执行 `docker-compose up -d --no-deps --force-recreate lowcode_api`。依赖或库结构变更要单独验证，不按普通文件更新处理。

先在开发环境验证页面和受影响的读写功能，再将同一批产物更新到发布环境。保留 `data/`（业务库）、`env/`（现场配置及密钥）、`.env` 和现有网关；不要用交付包覆盖运行目录。

需要客户单容器离线包时，按[构建说明](../../docs/build-so.md)另行打包。[交付 README](../allinone/README.md)说明 All-in-One 单容器的导入、单机启动和按需对接。
