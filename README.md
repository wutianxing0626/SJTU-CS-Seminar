# 上海交大讲座通知器

定时抓取上海交通大学计算机学院、人工智能学院和约翰·霍普克罗夫特计算机科学中心的学术活动，经跨来源去重后，通过飞书群机器人发送新增或变更讲座信息。通过此项目，研究生同学能够便捷地发现新讲座，~~完成培养计划的任务~~

- 计算机学院：[学术活动](https://cs.sjtu.edu.cn/xshd.html)
- 人工智能学院：[学术活动](https://soai.sjtu.edu.cn/cn/academic/xshd)
- 约翰·霍普克罗夫特计算机科学中心：[Seminar](https://jhc.sjtu.edu.cn/seminar/)
- 默认每天上海时间 10:00、22:00 扫描
- 每个信源首次成功抓取只建立静默基线，不发送历史讲座
- 新增讲座正常合并为一条飞书消息，并 @所有人；报告时间、地点或主讲人变化时发送讲座更新
- 已建立基线后，定时扫描和手动扫描在零新增时会发送一条不 @ 的状态通知
- 信源首次完整抓取失败时立即发送个人告警，恢复后发送一次恢复提醒
- 支持在服务器上按需查询最近讲座、未来日程、今日讲座和信源状态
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
FEISHU_ALERT_MENTION_OPEN_ID=ou_你的-open-id
PUID=1000
PGID=1000
```

`PUID` 和 `PGID` 用于让容器进程以宿主机用户身份写 `./data`。可以运行 `id -u` 和 `id -g` 查看当前用户的值。`.env` 已被 `.gitignore` 排除，不要提交 Webhook。

`FEISHU_ALERT_MENTION_OPEN_ID` 用于在抓取失败告警中 @ 指定个人。配置了
`FEISHU_WEBHOOK_URL` 时该项为必填。不要把 open_id 或 Webhook 写入 README、日志
或 Git。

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

分类测试新增讲座、个人告警和普通查询三类消息的格式与 @ 行为：

```bash
docker compose exec seminar-notify \
  python -m seminar_notify test-message --kind summary
docker compose exec seminar-notify \
  python -m seminar_notify test-message --kind alert
docker compose exec seminar-notify \
  python -m seminar_notify test-message --kind query
```

`summary` 会 @所有人，`alert` 会 @配置的个人，`query` 不 @ 任何人。

手动扫描：

```bash
curl -X POST http://127.0.0.1:8000/run-once
```

第一次调用 `/run-once` 时若还没有基线，会静默建立基线；新增信源在已有全局基线后首次成功抓取时也会单独静默建立信源基线。之后调用发送尚未通知且未过期的新增或变更讲座。定时扫描、手动扫描和命令行扫描共用同一把锁，并发请求会返回 HTTP 409。

基线建立后，定时扫描与手动 `run-once` 在没有可通知的新讲座时会发送
“讲座扫描完成 / 本轮没有需要通知的新讲座”，不 @ 任何人。容器启动补扫和静默
基线不会发送零新增通知；只要有信源抓取失败，也不会声称本轮零新增，以免掩盖
抓取不完整。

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

### 指令速查

| 用途 | 指令 |
| --- | --- |
| 检查容器状态 | `docker compose ps` |
| 查看实时日志 | `docker compose logs -f --tail=100 seminar-notify` |
| 只抓取并检查解析，不写库、不发送 | `docker compose exec seminar-notify python -m seminar_notify dry-run` |
| 立即扫描并通知新增或零新增 | `docker compose exec seminar-notify python -m seminar_notify run-once` |
| 最近 5 场，按讲座日期倒序 | `docker compose exec seminar-notify python -m seminar_notify latest` |
| 最近 N 场 | `docker compose exec seminar-notify python -m seminar_notify latest --limit N` |
| 未来 7 天内开始的讲座 | `docker compose exec seminar-notify python -m seminar_notify upcoming` |
| 未来 N 天内开始的讲座 | `docker compose exec seminar-notify python -m seminar_notify upcoming --days N` |
| 今天尚未结束的讲座 | `docker compose exec seminar-notify python -m seminar_notify today` |
| 查看信源健康状态 | `docker compose exec seminar-notify python -m seminar_notify sources-status` |
| 只预览查询，不发送飞书 | `docker compose exec seminar-notify python -m seminar_notify latest --preview` |
| 通用 Webhook 测试 | `docker compose exec seminar-notify python -m seminar_notify test-webhook` |
| 新增讲座测试，@所有人 | `docker compose exec seminar-notify python -m seminar_notify test-message --kind summary` |
| 个人告警测试，@配置的个人 | `docker compose exec seminar-notify python -m seminar_notify test-message --kind alert` |
| 查询消息测试，不 @ 任何人 | `docker compose exec seminar-notify python -m seminar_notify test-message --kind query` |
| 显式建立静默基线 | `docker compose exec seminar-notify python -m seminar_notify bootstrap` |

如果当前 shell 没有加载 `docker` 组，需要在项目目录中使用 `sg docker -c` 包裹
命令。例如：

```zsh
sg docker -c 'cd /home/wutianxing/SJTU-CS-Seminar && docker compose exec seminar-notify python -m seminar_notify latest'
```

完整命令示例：

```bash
# 只抓取和解析，不写数据库、不发送通知
docker compose exec seminar-notify python -m seminar_notify dry-run

# 扫描一次；首次自动建立静默基线
docker compose exec seminar-notify python -m seminar_notify run-once

# 发送飞书测试消息
docker compose exec seminar-notify python -m seminar_notify test-webhook

# 分别测试新增讲座、个人告警和查询消息
docker compose exec seminar-notify python -m seminar_notify test-message --kind summary
docker compose exec seminar-notify python -m seminar_notify test-message --kind alert
docker compose exec seminar-notify python -m seminar_notify test-message --kind query

# 显式建立基线；已有基线时不会清空或重建
docker compose exec seminar-notify python -m seminar_notify bootstrap

# 最新 5 条，按讲座日期倒序；日期缺失的排在最后
docker compose exec seminar-notify python -m seminar_notify latest
docker compose exec seminar-notify python -m seminar_notify latest --limit 10

# 从当前时刻起 7 天内开始的讲座
docker compose exec seminar-notify python -m seminar_notify upcoming
docker compose exec seminar-notify python -m seminar_notify upcoming --days 14

# 今天尚未结束的讲座，包含跨天活动
docker compose exec seminar-notify python -m seminar_notify today

# 各信源最近一次成功时间、连续失败次数和最近错误
docker compose exec seminar-notify python -m seminar_notify sources-status
```

`dry-run` 的 JSON 输出包含每个信源的页数、抓取页数、解析条目数和错误，适合在网站改版后检查适配器。

四个查询命令默认把结果发送到飞书并在终端打印同一内容。加 `--preview` 可只检查
输出而不发送，例如：

```bash
docker compose exec seminar-notify python -m seminar_notify latest --preview
```

查询结果每条包含标题、活动日期时间、地点和详情链接。查询消息不 @ 任何人，
也不会改变讲座的通知状态。“最新”按活动日期而不是官网发布日期或首次发现时间排序。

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

约翰中心信源读取最近 2 页列表，并访问每条讲座的详情页补齐开始/结束时间、报告人、
主持人和摘要；摘要仅入库，新增讲座和查询消息不展示摘要。其他信源仍直接使用列表
页字段。单个信源首次完整抓取失败时会发送
个人异常提醒，全部信源失败时同样告警；同一故障期间不重复告警，恢复后发送一次
恢复提醒。讲座条目暂时从页面消失时不会被自动判定为取消。

## 数据与升级

SQLite 数据库位于 `./data/seminars.db`，运行日志位于 `./data/seminar-notify.log`。重建镜像或删除容器不会删除这两个文件。服务启动时会自动为旧数据库补充摘要和讲座变更字段。升级时先备份 `data/`：

```bash
docker compose down
cp -a data data.backup
git pull
docker compose up -d --build
```

不要在服务正在运行时复制 WAL 模式数据库，否则可能拿到不一致的快照；应先 `docker compose stop`。

## TODO：扩展信源

微信公众号没有可供普通服务器直接列取任意公众号历史文章的公开接口。自动发现
公众号内容需要第三方聚合服务、经授权的内容 API，或人工提供文章链接；这些方案
还需要分别确认稳定性、费用、限流、账号覆盖和使用条款。因此当前版本不自动抓取
公众号，也不尝试绕过微信的访问限制。

后续按以下方向调研，确认公开且稳定的列表入口后再增加适配器：

- 计算机学院、人工智能学院现有官网之外的讲座栏目
- 电子信息与电气工程学院官网
- 人工智能研究院、John 中心等计算机学院下属机构官网
- 各学院和机构公众号是否有 RSS、公开 API、授权接口或适合人工转发的固定栏目

每个候选信源应记录入口 URL、更新频率、发布时间和活动字段是否完整、是否需要
登录或验证码、使用条款以及至少一页离线快照。只有入口稳定且可以合法获取时才接入。

## 开发与测试

离线快照位于 `tests/fixtures`，覆盖计算机学院 4 页和人工智能学院 2 页。安装开发依赖后运行：

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

测试不需要访问真实网站或飞书。实施设计和本地交接资料保存在被 Git 忽略的 `local-notes/`，不会进入公开仓库。

## 来源说明

本项目源自 [xzcxzcyy/SJTU-CS-Seminar](https://github.com/xzcxzcyy/SJTU-CS-Seminar) 的上海交大讲座通知项目。上游仓库未声明额外许可证，本仓库保留其来源说明，不另行声明许可证。
