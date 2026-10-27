# 独立低代码后端接口

接口前缀 `/api/v1`，路径不带末尾斜杠。JSON 字符编码 UTF-8；写入接口使用 `Content-Type: application/json`。

## 认证

宿主后端使用 `Authorization: Basic base64(clientId:clientSecret)` 请求：

```http
POST /api/v1/auth/token
Content-Type: application/json

{
  "externalUserId": "user-123",
  "scopes": ["screens:read", "screens:write", "screens:publish"]
}
```

`externalUserId` 是宿主验证后的真实用户标识，1 到 128 个字符，不允许控制字符。默认 scopes 只有 `screens:read`。不同接入项目内相同用户标识属于不同身份。

成功示例：

```json
{
  "status": true,
  "data": {
    "accessToken": "不透明签名令牌",
    "tokenType": "Bearer",
    "expiresIn": 900,
    "scopes": ["screens:read", "screens:write", "screens:publish"]
  },
  "requestId": "32位追踪号"
}
```

浏览器后续请求使用 `Authorization: Bearer <accessToken>`。项目 Basic 密钥不能代替大屏接口的用户令牌。

| 范围与角色 | 允许操作 |
| --- | --- |
| `screens:read` + 所有者或任一成员 | 列表、详情、版本、发布记录、私有运行时、导出 |
| `screens:write` | 新建、导入；创建者成为所有者 |
| `screens:write` + 所有者/editor/publisher | 保存、改名、创建快照、恢复历史 |
| `screens:write` + 所有者 | 删除大屏、替换成员列表 |
| `screens:publish` + 所有者/publisher | 发布、下线 |
| `screens:admin` | 仅允许管理员范围的接入项目可签发；在本接入项目内拥有全部对象操作权限 |

成员权限和令牌范围必须同时满足。成员有 publisher 角色，但令牌没有 `screens:publish` 时仍不能发布。项目管理员令牌不会跨接入项目访问数据。

## 响应与错误

成功统一为 `{ "status": true, "data": ..., "requestId": "..." }`。导出接口返回原生文件 JSON；OpenAPI 接口返回原生 OpenAPI 文档；运行时条件请求可返回空体 304。

错误保留真实 HTTP 状态，例如保存冲突：

```json
{
  "status": false,
  "error": {
    "code": "REVISION_CONFLICT",
    "message": "大屏已被修改，请重新加载后再保存",
    "details": { "currentRevision": 3 }
  },
  "requestId": "32位追踪号"
}
```

| HTTP 状态 | 业务含义 |
| --- | --- |
| 400 | 参数、JSON、协议或页面结构错误；查看 `error.code` 和 `details` |
| 401 | 缺少凭证、令牌无效、过期、轮换撤销或项目停用 |
| 403 | 令牌范围或对象角色不足，公开发布开关未开启 |
| 404 | 对象不存在、已删除、不可见，或发布已下线 |
| 409 | `REVISION_CONFLICT`，需重新读取、合并编辑或另存为 |
| 413 | JSON 请求或页面超过大小上限 |
| 429 | 换令牌频率超限 |
| 503 | 数据库不可用，或本地 SQLite 并发写锁繁忙 |

暂时性 503 可稍后重试。409 不能用旧修订号自动覆盖重试。未授权的异项目对象及不可见对象返回 404，避免泄露其存在性。

## 接口清单

| 方法 | 路径（前缀 `/api/v1`） | 请求与说明 |
| --- | --- | --- |
| GET | `/screens` | `page=1&pageSize=20&search=名称&ordering=-updatedAt` |
| POST | `/screens` | `{name, description?, schemaVersion?, tree}` |
| GET | `/screens/{id}` | 读取详情与完整草稿树 |
| PATCH | `/screens/{id}` | `{name?, description?, expectedRevision}`，至少修改一项 |
| DELETE | `/screens/{id}?expectedRevision=1` | 所有者或项目管理员软删除，并下线全部发布 |
| PUT | `/screens/{id}/draft` | `{tree, schemaVersion?, expectedRevision}` |
| GET | `/screens/{id}/members` | 所有者或项目管理员读取成员和当前 revision |
| PUT | `/screens/{id}/members` | `{expectedRevision, members:[{externalUserId,role}]}`，全量替换 |
| GET | `/screens/{id}/versions` | 分页版本摘要，不返回树 |
| POST | `/screens/{id}/versions` | `{expectedRevision,note?}`，冻结当前草稿 |
| GET | `/screens/{id}/versions/{versionId}` | 读取指定不可变版本与完整树 |
| POST | `/screens/{id}/versions/{versionId}/restore` | `{expectedRevision}`，恢复为新草稿 |
| GET | `/screens/{id}/releases` | 分页发布记录 |
| POST | `/screens/{id}/releases` | `{versionId,rendererVersion,access?}` |
| POST | `/screens/{id}/releases/{releaseId}/disable` | 无请求体，重复调用仍成功 |
| GET | `/runtime/releases/{releaseId}` | 读取发布快照；private 需要授权，public 显式开启后允许匿名 |
| POST | `/screens/import` | `{archive:完整本地存档}`，始终新建，不覆盖原大屏 |
| GET | `/screens/{id}/export` | 下载前端兼容的存档 JSON |
| GET | `/openapi.json` | 原生 OpenAPI 3.0.3 文档，无需认证 |

`GET /health` 不带 `/api/v1` 前缀，检查数据库连接。

列表、版本与发布分页结果为 `{items,total,page,pageSize}`。`page` 为 1 到 1000000，`pageSize` 为 1 到 100，默认 20。大屏支持排序：`updatedAt`、`-updatedAt`、`createdAt`、`-createdAt`、`name`、`-name`。名称搜索最多 120 字符。

## 新建与保存示例

```json
{
  "name": "安全运营大屏",
  "schemaVersion": "1.0.0",
  "tree": {
    "id": "page-1",
    "componentName": "Page",
    "designWidth": 1920,
    "designHeight": 1080,
    "state": {"title": "安全运营"},
    "children": [{
      "id": "title-1",
      "componentName": "Text",
      "props": {"content": {"type": "JSExpression", "value": "this.state.title"}}
    }]
  }
}
```

新建返回 HTTP 201，`data` 包含 `id/name/description/ownerId/schemaVersion/revision/createdAt/updatedAt/tree`，初始 `revision=1`。所有时间字段为带时区的 ISO 8601 字符串。

保存使用 `PUT /screens/{id}/draft`，传入新的完整 `tree` 和读取时的 `expectedRevision`。成功后 revision 加一。改名、更新说明、替换成员、恢复历史和删除也需要修订号且会使其加一；创建快照和发布不改变草稿修订号。

树节点 id 可省略，存在时必须是非空字符串，在对应树内唯一。主页面与每份业务组件定义有独立节点 ID 作用域。原样保留 `state/methods/dataSources/businessComponents/css` 等配置，只清理工作台临时上下文；不保存 `componentsMap`，它仍由物料代码提供。前端运行时产生的查询结果不会自动回写到草稿。

## 版本和发布

先创建版本快照，取得 `versionId`，再发布：

```json
{
  "versionId": "版本UUID",
  "rendererVersion": "0.1.0",
  "access": "private"
}
```

`rendererVersion` 必填，是部署方分配的构建标识，最多 120 字符。当前配套前端发布并接受 `0.1.0`；如果自定义构建标识，需要同步修改前端发布和运行校验，后端不会自动切换静态资源。该字段不是允许服务端下载或执行的 URL。发布记录返回 `runtimePath`，该接口返回：

```json
{
  "status": true,
  "data": {
    "release": {"id": "发布UUID", "rendererVersion": "0.1.0", "access": "private"},
    "archive": {"kind": "lcd-project", "version": "1.0.0", "name": "安全运营大屏", "savedAt": 1790000000000, "tree": {"componentName": "Page"}}
  },
  "requestId": "追踪号"
}
```

运行时读取的是发布版本，不是当前草稿。返回 ETag，可携带 `If-None-Match`；服务端每次仍先检查认证、权限、项目和发布状态。私有响应使用 `private, no-cache`，并按 Authorization 区分缓存。

恢复旧版本只替换当前草稿中的名称、协议与页面树，并增加草稿修订号，不修改旧版本或已有发布。要把线上切回旧内容，可直接重新发布旧 `versionId`，让消费端使用新发布 ID，再下线旧发布。

## 导入导出

导出返回如下原生内容，不包裹 `status/data`：

```json
{
  "kind": "lcd-project",
  "version": "1.0.0",
  "name": "安全运营大屏",
  "savedAt": 1790000000000,
  "tree": {"componentName": "Page"}
}
```

`savedAt` 为 Unix 毫秒时间戳，与当前前端 `StoredProject` 一致。导入时名称、协议和树必须有效；保存时间使用服务端当前时间。导入总是生成新大屏 ID。

## 浏览器接入约束

- 将设计器来源加入 `LOWCODE_CORS_ORIGINS`，例如 `http://localhost:5173`。
- CORS 允许 Authorization、Content-Type、X-Request-ID 请求头，不采用跨域 Cookie 认证。
- 换令牌应在宿主后端完成。当前无浏览器登录接口、密码接口或宿主 Session 绑定。
- 当前服务保存数据源配置，不执行上游查询。未来数据源执行模块应再定义连接白名单、凭据管理和查询参数协议。

## 本机开发会话与宿主桥接

`POST /api/v1/dev/session` 仅用于 Mock 联调：DEBUG 开启、进程中 `LOWCODE_DEV_MOCK=1`、来源为环回地址，且存在启用的 `local-mock` 项目时才签发演示用户令牌；不符合开发条件返回 404。使用 `start-mock.ps1` 准备隔离数据库和接入项目，正式环境不开放此能力。该开发辅助路由不属于公开 OpenAPI 契约。

生产前端默认的 `POST /api/lowcode/session` 是接入方宿主接口，不在本后端 URL 中。它应验证宿主真实用户后再调用本服务 `/auth/token`，返回 `{status:true,data:{accessToken,expiresIn}}`。完整可改造示例见 [其他项目接入](接入其他项目.md)。
