# 部署 · Dango Ledger

后端是一个进程 + 一个 SQLite 文件；前端是一份静态产物。三种样例按场景挑一种。

| 场景 | 用什么 | 入口文件 |
|---|---|---|
| 一台 VPS / 小团队 | Docker Compose（api + nginx） | `deploy/docker-compose.yml` |
| 不装 Docker | systemd 常驻服务 | `deploy/dango-ledger.service` |
| 要自动 HTTPS | Caddy（自动证书 + `/api` 反代） | `deploy/Caddyfile` |
| 已有 nginx | nginx + HTTPS 配置样例 | `deploy/nginx-tls.conf` |

前端产物固定是 HBuilderX「发行 → 网站-PC / 网站-手机」导出的
`dango-frontend/unpackage/dist/build/web`，三种方式都用这一份。

## 1. Docker Compose

```bash
cd deploy
export DANGO_JWT_SECRET=$(openssl rand -hex 32)
export DANGO_CORS_ORIGINS=https://你的域名
docker compose up -d --build
```

- `api` 只绑 `127.0.0.1:8000`，对外统一由 `web`（nginx）反代 `/api`。
- `web` 监听 8080，把 `../dango-frontend/unpackage/dist/build/web` 挂成静态根。
- 数据落在命名卷 `dango-data`：`/data/dango.db`、`/data/receipts/`、`/data/backups/`。
- 容器以非 root 用户 `dango`（uid/gid 10001）运行，`/data` 与 `/app` 已 chown 给该用户；
  用宿主机目录 bind mount 时记得 `chown -R 10001:10001 <目录>`，否则写库会 permission denied。
- 升级：`docker compose build && docker compose up -d`，卷不动，数据不丢。
- `DANGO_JWT_SECRET` 没设置时 compose 会直接报错退出（`${VAR:?}` 语法），这是有意为之。

## 2. systemd

```bash
git clone <repo> /opt/dango-ledger
python3 -m venv /opt/dango-ledger/.venv
/opt/dango-ledger/.venv/bin/pip install -r /opt/dango-ledger/dango-backend/requirements.txt

useradd --system --home /opt/dango-ledger dango
chown -R dango:dango /opt/dango-ledger/dango-backend/data

sudo tee /etc/dango-ledger.env >/dev/null <<'EOF'
DANGO_ENV=prod
DANGO_JWT_SECRET=替换成 openssl rand -hex 32 的结果
DANGO_CORS_ORIGINS=https://你的域名
DANGO_TRUST_PROXY=1
DANGO_DOCS=0
EOF
sudo chown root:root /etc/dango-ledger.env && sudo chmod 600 /etc/dango-ledger.env

sudo cp deploy/dango-ledger.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now dango-ledger
systemctl status dango-ledger --no-pager
```

`/etc/dango-ledger.env` 由 systemd 以 root 读取后注入，跑服务的 `dango` 用户不需要读权限。
unit 里的 `WorkingDirectory` / `ExecStart` / `ReadWritePaths` 是 `/opt/dango-ledger`，换目录要同步改。

## 3. Caddy + 公网 HTTPS

```bash
# 本机预览：把 Caddyfile 里的 :8080 指向 nginx 或静态目录都行
caddy run --config deploy/Caddyfile

# 线上：把首行 :8080 换成域名，Caddy 自动申请并续期证书
#   dango.example.com {
#       root * /srv/dango/web
#       encode gzip
#       @api path /api/*
#       handle @api { reverse_proxy 127.0.0.1:8000 }
#       try_files {path} /index.html
#       file_server
#   }
```

> 微信小程序**正式版**要求 https + 已备案域名，并在小程序后台配置 request 合法域名。
> 开发者工具里勾「不校验合法域名」只对调试有效；真机预览请用「测试号 + 域名」，或先把
> `dango-frontend/config.uts` 的 `LAN_HOST` 指向同一 WiFi 的电脑，用开发者工具本地调试。

### 用 nginx 而不是 Caddy

`dango-frontend/config.uts` 现在只有两个常量要关心：

- `API_PORT`：后端端口，默认 `8000`。
- `LAN_HOST`：只对小程序 / App 生效的局域网 IP。

H5 的规则是自动的：页面跑在 80/443（nginx / Caddy 反代）时直接用相对路径 `/api`；
跑在 5173 / 4173 这类端口时用 `http://当前主机名:8000`。调试时想临时切后端，
在 URL 后面加 `?api=http://10.0.0.5:8000` 即可。

## 环境变量（生产必看）

| 变量 | 默认 | 生产建议 |
|---|---|---|
| `DANGO_ENV` | `dev` | 设 `prod`：调试 token 默认关闭、`/docs` 默认关闭、默认密钥直接启动失败 |
| `DANGO_JWT_SECRET` | 开发默认值 | 必须改成 ≥32 字符随机串，否则 `prod` 下 `RuntimeError` 退出 |
| `DANGO_DATABASE` | `./data/dango.db` | 指向持久卷，例如 `/data/dango.db` |
| `DANGO_CORS_ORIGINS` | `*` | 写成实际站点域名，逗号分隔 |
| `DANGO_TRUST_PROXY` | `0` | 前面确有 nginx / Caddy 时设 `1`，否则限速按反代 IP 计 |
| `DANGO_DOCS` | 跟随 `DANGO_ENV` | `0` 关掉 `/docs`、`/openapi.json` |
| `DANGO_AUTH_RATE_LIMIT` | `20` | 登录/注册每 IP 每分钟上限 |
| `DANGO_HOST` / `DANGO_PORT` | `127.0.0.1` / `8000` | 反代部署保持 `127.0.0.1`；局域网调试改 `0.0.0.0` |
| `DANGO_TOKEN_EXPIRE_MINUTES` | `10080`（7 天） | 访问令牌有效期；旧变量 `DANGO_JWT_HOURS` 仍兼容 |
| `DANGO_REFRESH_GRACE_MINUTES` | `1440`（24 小时） | 令牌过期后的续期宽限期，设 `0` 表示过期必须重登 |
| `DANGO_LOG_LEVEL` | `info` | `debug` 会打出 SQL 级细节，仅排障时开 |
| `DANGO_REQUEST_LOG` | `1` | 访问日志一行一条（含 `X-Request-Id`），量大可关 |
| `DANGO_RECURRING_SCHEDULER` | `1` | 后台按小时补齐周期账单，关掉设 `0` |
| `DANGO_RECURRING_INTERVAL` | `21600` | 补齐间隔（秒），最小 60 |

## 运维

```bash
# 热备份（服务不用停，备份后自动 PRAGMA integrity_check）
python scripts/backup_db.py --keep 7          # → data/backups/dango-<UTC>.db

# 清理墓碑数据（默认只统计，加 --apply 才真删）
python scripts/purge_deleted.py --keep-days 30
python scripts/purge_deleted.py --keep-days 30 --apply
python scripts/purge_deleted.py --keep-days 30 --apply --include-users   # 连注销用户一起清
```

- 小票在 `data/receipts/<user_id>/`，与 `dango.db` 一起备份/迁移。
- **反向代理必须透传三个头**：`Authorization`（Bearer）、`X-Ledger-Id`（多账本，缺省用默认账本）、`X-Request-Id`（客户端没带就由后端生成）。nginx 默认会丢带下划线的自定义头，本项目用的都是短横线命名，无需 `underscores_in_headers`。
- 多账本上线后，同一账号的数据分属不同 `ledger_id`；备份/恢复是整个 `dango.db`，不要按表拆。
- 升级到多账本版本无需迁移数据：默认账本 id 复用 `user_id`，老数据的 `ledger_id` 在启动时由幂等迁移补齐。
- 迁移库结构由 `app/db.py` 的 `MIGRATIONS` + 幂等探测负责，启动自动执行；
  版本记在 `schema_migrations` 表，查当前版本：`SELECT MAX(version) FROM schema_migrations;`。
- 周期账单除了用户点「补齐」，后端还会按 `DANGO_RECURRING_INTERVAL` 自动补，
  所以即使没人打开页面，月初也会自动记账（幂等靠 `fingerprint` 唯一索引）。

## 排障

| 现象 | 查什么 |
|---|---|---|
| 启动即退出、日志有 `DANGO_JWT_SECRET` | `prod` 下密钥还是默认值，改 `/etc/dango-ledger.env` |
| 前端所有请求失败 | 后端是否在 `0.0.0.0`、H5 是否同源、`DANGO_CORS_ORIGINS` 是否含站点域名 |
| 请求 429 | 撞到 `DANGO_AUTH_RATE_LIMIT`，反代后面记得开 `DANGO_TRUST_PROXY=1` |
| 小程序请求超时 | 手机与电脑不在同一 WiFi，或 `LAN_HOST` 不是当前 IPv4（用 `ipconfig` 查） |
| 客户端报错 | 让用户提供响应头 `X-Request-Id`，日志里一行就能定位方法/路径/状态/耗时 |
