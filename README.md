# lowcode-server

独立低代码平台使用 FastAPI、SQLAlchemy 和 SQLite。登录复用接入系统的 Cookie。

## 内网 163 更新

前端和后端分别构建及更新。见[内网 163 更新步骤](deploy/internal/README.md)。

## 客户安装与接入

客户使用离线部署包和[部署操作文档](deploy/standalone/README.md)。在解压目录编辑 `auth.json`，配置浏览器访问地址及不同于默认值的登录状态查询地址，再执行：

```sh
sh start.sh
```

启动脚本自动生成内部配置和随机密钥、导入包内镜像、初始化或验收 SQLite，并启动所有低代码服务。客户无需安装 Python、Node 或数据库服务端。现有系统的 Nginx 需配置一次低代码入口。

默认会话查询地址为 `http://csm:9000/system/lowcode/auth-check/`，使用 GET 自动转发浏览器 Cookie。默认读取 `login_status`、`status`、`data.id`、`data.username`、`data.role`。其他项目通过同一份 `auth.json` 覆盖地址、字段或角色差异；完整旧配置继续兼容。具体配置见[部署操作文档](deploy/standalone/README.md)。

## 运行与数据

运行入口是 `uvicorn lowcode_api.app:app`，每个实例只运行一个 API 进程。SQLite 在独立数据目录持久保存，不放入镜像。重启和升级保留原配置、密钥、命名空间、对象 ID、所有者、版本与发布快照。

开发与测试使用各自的配置、Compose 项目和 SQLite 文件，不能共用数据目录。接入系统的数据库与低代码数据库相互独立。

已有数据库初始化前先生成一致性备份，在备份上检查结构，再核验原数据归属。不会根据错误的项目标识隐式建立空项目。

```sh
python -m lowcode_api.cli init
python -m lowcode_api.cli check
python -m lowcode_api.cli backup --output /backup/lowcode.sqlite3
```

## 权限与接口

每次业务请求重新查询现有系统的会话与访问权限。低代码继续校验只读、编辑、发布权限及大屏所有者、成员和项目归属；未知角色拒绝访问。默认关闭管理权限和公开发布。

同源写请求使用自动生成的 CSRF 校验值与绑定 Cookie。它们用于防止伪造写请求，身份仍由现有系统 Cookie 验证。相关设计见[身份接入规范](docs/身份接入规范.md)，接口见 [docs/api.md](docs/api.md)。

部署入口统一为 `deploy/standalone/`。

## 开发与打包

本节用于修改低代码后端源码或制作新包。CSM 同事只使用已经接入的低代码时，按原 CSM 流程运行并连接内网即可；页面和 API 默认使用服务器上的同环境服务，无需启动本机 FastAPI 或手工配置低代码入口。其他项目的 `auth.json` 接入流程保持不变。

使用 Python 3.12 及 `requirements.lock` 的依赖，显式设置以下进程环境变量：

```powershell
$env:LOWCODE_CONFIG_FILE = '本机私有auth.json的绝对路径'
$env:LOWCODE_DB_NAME = '本机低代码SQLite文件的绝对路径'
$env:LOWCODE_SECRET_KEY = '本机保留的至少32个字符随机密钥'
.\.venv\Scripts\python.exe -m lowcode_api.cli init
.\.venv\Scripts\python.exe -m uvicorn lowcode_api.app:app --host 127.0.0.1 --port 8000
```

通过现有系统的同源入口访问前端。Cookie 的 Path 应覆盖低代码路径，Secure Cookie 沿用系统原有 HTTPS 入口。

```sh
sh deploy/standalone/build-release.sh session-20261117-r2 /output/lowcode-session-20261117-r2 ../lowcode
```

离线包不包含真实配置、Cookie、数据库或客户凭据。
