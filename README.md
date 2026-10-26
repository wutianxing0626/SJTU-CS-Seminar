# 上海交大讲座通知器

定时抓取上海交通大学计算机学院和人工智能学院的学术活动，经跨来源去重后，通过飞书群机器人发送新增讲座摘要。通过此项目，研究生同学能够便捷地发现新讲座，~~完成培养计划的任务~~

- 计算机学院：[学术活动](https://cs.sjtu.edu.cn/xshd.html)
- 人工智能学院：[学术活动](https://soai.sjtu.edu.cn/cn/academic/xshd)
- 默认每天上海时间 10:00、22:00 扫描
- 首次运行只建立静默基线，不发送历史讲座
- 新增讲座正常合并为一条飞书消息
- 电院当前没有稳定的讲座列表入口，因此第一版暂不接入

## 部署

需要 Docker 和 Docker Compose v2。先准备配置文件和持久化目录：

```bash
cp .env.example .env
mkdir -p data
```

在飞书群中添加“自定义机器人”，复制 Webhook 地址，然后编辑 `.env`：

```dotenv
FEISHU_WEBHOOK_URL=https://open.feishu.cn/open-apis/bot/v2/hook/你的地址
PUID=1000
PGID=1000
```

`PUID` 和 `PGID` 用于让容器进程以宿主机用户身份写 `./data`。可以运行 `id -u` 和 `id -g` 查看当前用户的值。`.env` 已被 `.gitignore` 排除，不要提交 Webhook。

启动服务：

```bash
docker compose up -d --build
docker compose ps
curl http://127.0.0.1:8000/healthz
```

容器只把 Flask 管理接口绑定到宿主机 `127.0.0.1:8000`。容器启动后会在后台完成首次基线；不需要再调用旧版 `/start_timer`。基线完成后再重启，服务会立即补扫一次。

## 验证飞书

发送一条测试消息：

```bash
curl -X POST http://127.0.0.1:8000/send-test
```

手动扫描：

```bash
curl -X POST http://127.0.0.1:8000/run-once
```

第一次调用 `/run-once` 时若还没有基线，会静默建立基线；之后调用只发送尚未发送且未过期的新讲座。定时扫描、手动扫描和命令行扫描共用同一把锁，并发请求会返回 HTTP 409。

查看日志：

```bash
docker compose logs -f --tail=100 seminar-notify
```

修改宿主机上的 `config.json` 后重启容器：

```bash
docker compose restart seminar-notify
```

修改 `.env` 后需要重建容器，因为环境变量在容器创建时注入；仅执行
`restart` 不会读取新的 Webhook：

```bash
docker compose up -d --force-recreate
```

## 命令行

以下命令都在容器内执行，并读取同一个 `/app/config.json` 和 `/app/data`：

```bash
# 只抓取和解析，不写数据库、不发送通知
docker compose exec seminar-notify python -m seminar_notify dry-run

# 扫描一次；首次自动建立静默基线
docker compose exec seminar-notify python -m seminar_notify run-once

# 发送飞书测试消息
docker compose exec seminar-notify python -m seminar_notify test-webhook

# 显式建立基线；已有基线时不会清空或重建
docker compose exec seminar-notify python -m seminar_notify bootstrap
```

`dry-run` 的 JSON 输出包含每个信源的页数、抓取页数、解析条目数和错误，适合在网站改版后检查适配器。

## HTTP API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/healthz` | 检查数据库、基线和调度器状态，不返回配置密钥 |
| POST | `/run-once` | 立即执行一次扫描 |
| POST | `/send-test` | 向飞书发送测试消息 |

旧的 `/get_config`、`/set_config`、`/start_timer`、`/stop_timer` 和 `/update_seminars` 已移除。

## 配置

`config.json` 以只读方式挂载到容器。主要字段如下：

- `timezone`：固定为 `Asia/Shanghai`
- `schedule_times`：默认 `["10:00", "22:00"]`
- `sources`：信源名称、列表 URL、适配器和单信源分页上限
- `max_pages`：所有信源的全局安全分页上限
- `exclude_keywords`：标题排除关键词，默认排除“全球午餐会”
- `title_similarity_threshold`：跨来源标题相似度阈值，默认 `0.9`
- `request`：超时、重试次数、分页请求间隔和 User-Agent
- `max_message_chars`：飞书消息长度上限；只有超限时才明确分片

抓取器从分页导航读取页数，不访问每条讲座的详情页。单个信源失败不会阻止其他信源更新；同一信源连续两轮失败或全部信源失败时会发送异常提醒，恢复后发送恢复提醒。

## 数据与升级

SQLite 数据库位于 `./data/seminars.db`，运行日志位于 `./data/seminar-notify.log`。重建镜像或删除容器不会删除这两个文件。升级时先备份 `data/`：

```bash
docker compose down
cp -a data data.backup
git pull
docker compose up -d --build
```

不要在服务正在运行时复制 WAL 模式数据库，否则可能拿到不一致的快照；应先 `docker compose stop`。

## 开发与测试

离线快照位于 `tests/fixtures`，覆盖计算机学院 4 页和人工智能学院 2 页。安装开发依赖后运行：

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

测试不需要访问真实网站或飞书。实施设计和本地交接资料保存在被 Git 忽略的 `local-notes/`，不会进入公开仓库。

## 来源说明

本项目源自 [xzcxzcyy/SJTU-CS-Seminar](https://github.com/xzcxzcyy/SJTU-CS-Seminar) 的上海交大讲座通知项目。上游仓库未声明额外许可证，本仓库保留其来源说明，不另行声明许可证。
