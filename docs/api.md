# 独立低代码后端接口

接口前缀 `/api/v1`，路径不带末尾斜杠。JSON 字符编码 UTF-8；写入接口使用 `Content-Type: application/json`。

## 认证

浏览器通过宿主的同源入口访问低代码，使用宿主已有 Cookie。首次调用：

```http
GET /api/v1/auth/me
Cookie: sessionid=宿主已有会话
```

FastAPI 自动将浏览器 Cookie 携带到固定的登录状态查询接口，归一化用户和角色，再按角色映射计算 scopes。默认 GET `/system/lowcode/auth-check/`，读取 `login_status`、`status` 和 `data`；其他项目通过 `auth.json` 配置差异。旧完整配置继续按原 Cookie 白名单执行。服务不接受浏览器自报身份、角色、回源地址或旧 Bearer。不同接入项目内相同用户标识仍属于不同身份。

成功示例：

```json
{
  "status": true,
  "data": {
    "user": {"id": "user-123", "username": "张三", "roles": ["publisher"]},
    "integration": {"id": "项目UUID", "slug": "project", "name": "低代码接入项目"},
    "scopes": ["screens:read", "screens:write", "screens:publish"],
    "csrfToken": "仅用于校验写请求的值"
  },
  "requestId": "32位追踪号"
}
```

每次 API 请求继续携带现有系统 Cookie，由后端重新验证会话；不跨请求缓存认证。POST/PUT/PATCH/DELETE 同时携带 `X-Lowcode-CSRF: <csrfToken>`。它绑定用户、接入项目和自动生成的 HttpOnly 绑定 Cookie；旧完整配置保持绑定原会话 Cookie。该值不能替代登录 Cookie。允许来源由 `auth.json` 的 `site_origin` 指定，旧配置使用 `trusted_origins`。

CSRF 过期或失效时重新调用 `/auth/me` 获取校验值，再次保存需由用户触发，前端不自动重发写入。401 清除前端会话缓存但保留未保存编辑。自动模式仅回传原请求中已有 Cookie 的续期；旧完整配置继续使用续期白名单，均不在用户之间共享。

| 范围与角色 | 允许操作 |
| --- | --- |
| `screens:read` + 所有者或任一成员 | 列表、详情、版本、发布记录、私有运行时、导出 |
| `screens:write` | 新建、导入；创建者成为所有者 |
| `screens:write` + 所有者/editor/publisher | 保存、改名、创建快照、恢复历史 |
| `screens:write` + 所有者 | 删除大屏、替换成员列表 |
| `screens:publish` + 所有者/publisher | 发布、下线 |
| `screens:admin` | 必须同时启用接入项目 allow_admin 与明确角色映射；仅在本项目内管理对象 |

成员权限和会话 scopes 必须同时满足。成员有 publisher 角色但宿主角色未映射 `screens:publish` 时仍不能发布。管理员不会跨接入项目访问数据。CSM role `4` 强制只读，未知宿主角色拒绝访问。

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
| 401 | 缺少宿主 Cookie，或宿主会话已失效 |
| 403 | 会话权限或对象角色不足、CSRF 校验失败、来源不允许、公开发布开关未开启 |
| 404 | 对象不存在、已删除、不可见，或发布已下线 |
| 409 | `REVISION_CONFLICT`，需重新读取、合并编辑或另存为 |
| 413 | JSON 请求或页面超过大小上限 |
| 503 | 宿主身份接口不可用/响应不符合配置、项目未初始化、数据库不可用或 SQLite 写锁繁忙 |

读取请求的暂时性 503 可稍后重试；写入超时或 503 不自动重发，先确认保存结果。409 不能用旧修订号自动覆盖重试。未授权的异项目对象及不可见对象返回 404，避免泄露其存在性。

## 接口清单

| 方法 | 路径（前缀 `/api/v1`） | 请求与说明 |
| --- | --- | --- |
| GET | `/auth/me` | 当前宿主身份、低代码 scopes、写入 csrfToken；禁止缓存 |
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

运行时读取的是发布版本，不是当前草稿。返回 ETag，可携带 `If-None-Match`；服务端每次仍先检查认证、权限、项目和发布状态，再决定是否返回 304。私有响应使用 `private, no-cache`，并按 Cookie 区分缓存。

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

- 将现有系统实际访问来源填写到 `auth.json` 的 `site_origin`，例如 `http://localhost:3000`；旧完整配置继续使用 `trusted_origins`。
- 通过宿主同源路径代理低代码 web，使页面、API、预览和宿主 Cookie 使用同一来源；服务不启用跨域认证。
- 宿主已有登录继续负责登录和退出，低代码不新增密码页或换令牌接口。
- 当前服务保存数据源配置，不执行上游查询。未来数据源执行模块应再定义连接白名单、凭据管理和查询参数协议。

## 宿主会话适配

通过低代码包内一份 `auth.json` 配置现有系统的查询地址和访问来源；默认成功条件、字段与角色规则已经内置，有差异时才填写映射。现有系统提供登录状态与低代码访问权限查询，复用原登录逻辑。接入步骤见[部署操作文档](../deploy/standalone/README.md)。
