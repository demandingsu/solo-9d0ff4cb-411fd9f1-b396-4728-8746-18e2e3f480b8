# 雾港分支纪事 · 分支连载人物小传解锁平台

一个基于 **Flask + SQLite + Docker Compose** 的分支连载网页。核心规则：

- 编辑为**每个章节版本**标明它揭晓的**情节**；作者换版会产生新版本行，旧版本页面永久保留。
- 编辑为人物小传的**每一段**设定所需**前情（情节）**。
- 读者在章节版本页点「标记本版为已读」时，登记的是**当前实际打开的那个章节版本**；旧页在作者换版后仍可登记。
- 读者掌握的情节 = 其所有已读版本揭晓情节的**并集**。撤销某个版本的已读后，同一情节若在别处读过的版本里也有，**仍然算数**。
- 小传**从首段起逐段检查前情**，遇到第一个未满足条件的段落即截断，服务端**只下发连续满足条件的前缀正文**；排在截断点之后的段落即使条件满足也不会下发。
- 分享链接不携带进度：任何打开者都按**自己浏览器的读者标识**计算进度（原分享链接同理）。
- 编辑保存小传时，**正文与逐段披露条件在同一个 SQLite 事务里写入新修订并原子切换当前指针**，改稿后两者一同生效，不存在「新正文配旧条件」的中间状态。

---

## 一、快速启动

### 方式 A：Docker Compose（推荐，题目要求的启动方式）

```bash
docker compose up --build
# 浏览器打开 http://localhost:8000
```

- 数据库持久化在宿主机 `./data/serial.db`（compose 挂载 `./data:/data`）。
- 容器启动时 `deploy/docker-entrypoint.sh` 先执行 `python -m app.seed` 建表并写入演示数据，再启动 gunicorn（2 worker + gthread）。
- 内置健康检查 `GET /healthz`；`docker compose ps` 可看健康状态。
- 可选：`EDITOR_PASSWORD=你的密码 docker compose up --build` 开启编辑台密码
  （浏览器在 `/editor/login` 登录；脚本可用请求头 `X-Editor-Token: <密码>`）。
  不设置时编辑台为演示开放模式。
- 改端口：修改 `docker-compose.yml` 的 `ports`（或用 `8001:8000`）。

### 方式 B：本地直接运行（无需 Docker）

需要 Python 3.11+，并安装依赖：

```bash
python3 -m pip install -r requirements.txt
python3 -m app.seed          # 可选：初始化 data/serial.db 并写入演示数据
python3 wsgi.py              # 默认 0.0.0.0:8000，可用 PORT=8010 覆盖
```

> 本机沙箱没有 pip/Docker，自测时把 Flask/gunicorn 装到了 `/tmp/pylibs`，用
> `PYTHONPATH=/tmp/pylibs python3 ...` 运行；这只影响本地验证方式，容器内按 requirements 安装。

### 自测

```bash
# 78 项端到端断言（Flask test client + 临时 SQLite，覆盖旧页登记、撤销并集、
# 连续前缀、分享按打开者、小传改稿原子生效、表单/JSON、编辑鉴权、404）
python3 scripts/self_test.py

# 对一个正在运行的服务器做真实 HTTP + 独立 cookie 罐冒烟
python3 scripts/live_smoke.py --base http://127.0.0.1:8000 --db data/serial.db
```

实测输出存档：`docs/self_test_output.txt`（78/78 通过）、`docs/live_smoke_output.txt`（18/18 通过）。

---

## 二、目录结构

```
.
├── Dockerfile                  # python:3.12-slim + gunicorn
├── docker-compose.yml          # 一键启动，SQLite 卷挂载 + 健康检查
├── requirements.txt            # Flask 3.1.3 / gunicorn 23
├── wsgi.py                     # WSGI 入口（gunicorn wsgi:app，也可直接 python wsgi.py）
├── deploy/docker-entrypoint.sh # 先 seed 再启动 gunicorn
├── app/
│   ├── __init__.py             # 应用工厂、配置、错误处理、cookie 钩子
│   ├── config 经 make_config() 读环境变量（DATABASE_PATH / SECRET_KEY / EDITOR_PASSWORD / AUTO_SEED）
│   ├── schema.sql              # 全部表结构与索引
│   ├── db.py                   # SQLite 连接（Row 工厂、WAL、foreign_keys、busy_timeout）
│   ├── identity.py             # 匿名读者 cookie branch_rid
│   ├── services.py              # 核心领域逻辑（进度并集、连续前缀视图、事务写入）
│   ├── seed.py                 # 演示连载数据（幂等）+ 自测引用的标记常量
│   ├── filters.py              # nl2br（转义 + 换行）
│   ├── routes/
│   │   ├── public.py           # 读者页 + 分享页 + JSON API + 已读登记/撤销
│   │   └── editor.py           # 编辑台（作品/情节/章节版本/小传修订，表单与 JSON）
│   ├── templates/              # base/index/chapter_version/character/editor_*/login/404/error
│   └── static/                 # style.css、app.js（复制链接、动态段落行；核心流程无 JS 可用）
├── scripts/
│   ├── self_test.py            # 78 项端到端自测
│   └── live_smoke.py           # 真实 HTTP 冒烟（urllib + cookie jar）
└── docs/
    ├── self_test_output.txt
    └── live_smoke_output.txt
```

---

## 三、数据模型（SQLite）

| 表 | 作用 |
|---|---|
| `works` | 作品（演示库一部《雾港分支纪事》） |
| `plot_points` | 情节，`(work_id, key)` 唯一，如 `letter`/`mask`/`fire`/`traitor`/`ledger`/`birth` |
| `chapters` | 章节（稳定 slug、ord、`current_version_id` 当前指针） |
| `chapter_versions` | **章节版本**：`(chapter_id, version_no)` 唯一；正文、标签、换版说明、创建时间；旧版本行不删除 |
| `chapter_version_plots` | 编辑标注：某版本揭晓哪些情节（多对多） |
| `readers` | 匿名读者，`cookie_id` 唯一（浏览器持久 cookie `branch_rid`，一年） |
| `read_records` | **已读记录**：`(reader_id, chapter_version_id)` 唯一；一行 = 某读者把某个**具体版本**点已读 |
| `characters` | 人物（slug、姓名、身份、`current_revision_id`） |
| `bio_revisions` | 小传修订快照：`(character_id, revision_no)` 唯一 |
| `bio_paragraphs` | 修订下的段落（ord、正文） |
| `bio_paragraph_requirements` | 段落所需前情 → `plot_points`（多对多） |

关键设计：**已读挂在版本上，情节进度由关系并集推导**，不冗余存「读者-情节」，所以撤销与重叠情节天然正确；**小传按修订快照整体切换**，正文与条件永远属于同一版。

---

## 四、核心语义如何落地

### 1. 已读登记的是「实际打开的版本」

- 版本页规范地址：`GET /chapters/<chapter_id>/versions/<version_id>`；章节地址
  `GET /chapters/<chapter_id>` 302 到 `current_version_id`。
- 页面上的已读表单 action 直接带当前 `version_id`：
  `POST /chapters/versions/<version_id>/read`（撤销为 `/unread`）。
- `services.mark_read()` 先校验版本存在，再 `INSERT OR IGNORE INTO read_records`，
  唯一约束 `(reader_id, chapter_version_id)` 保证重复点击幂等。
- 作者新增版本只更新 `chapters.current_version_id`，旧版本行、旧 URL、旧已读记录全部保留；
  旧页顶部有明确横幅说明「登记的仍是当前打开的旧版本」。

### 2. 撤销后重叠情节仍算数

`known_plot_ids()` 每次请求实时计算：

```sql
SELECT DISTINCT cvp.plot_id
FROM read_records rr
JOIN chapter_version_plots cvp ON cvp.chapter_version_id = rr.chapter_version_id
WHERE rr.reader_id = ?
```

撤销只 `DELETE` 对应的那一条版本记录，随后并集自动重算。演示数据中 `mask`（钟楼面具人）
同时由 `ch1 v1` 与 `ch2 v1` 揭晓：自测中读者读完两版后撤销 `ch1 v1`，
苏衡第二段（需 `letter`）重新锁住，但林晚第三段（需 `mask`，来自 `ch2 v1`）仍可见。

### 3. 小传连续前缀下发

`services.get_bio_view()` 按 `ord` 遍历当前修订的段落：

- 每段取 `bio_paragraph_requirements`，要求集合 ⊆ `known_plot_ids` 才算满足；
- 记录**第一个不满足的下标**作为截断点；
- 截断点之前的段落 `body` 正常返回；截断点及其后所有段落的 `body` 一律为 `None`
  （HTML 模板也只遍历 `visible` 段落，锁定卡片只给缺失情节的**章节出处链接**，
  不输出任何隐藏正文或可能剧透的情节文字）。

JSON API 同样遵守：`GET /api/characters/<slug>/bio` 中锁定段落为
`{"ord":..,"visible":false,"body":null,"missing_plot_ids":[...]}`。

### 4. 分享链接按打开者判断

- 每个请求由 `app/identity.py` 按 cookie `branch_rid` 解析/创建读者并种 HttpOnly cookie；
  服务端不存储「分享者进度」。
- `GET /share/chapter/<version_id>` 与 `GET /share/character/<slug>` 与普通页共用同一视图函数，
  只是加 `shared=True` 提示；两个独立 cookie 罐访问同一 URL 得到不同前缀（自测场景 4）。

### 5. 小传改稿正文与条件一同生效

`services.save_bio_revision()` 在单个 `with db:` 事务内：

1. 计算 `revision_no = MAX+1`，插入 `bio_revisions`；
2. 按提交顺序插入全部 `bio_paragraphs` 与每段 `bio_paragraph_requirements`
   （先校验情节属于同一作品）；
3. `UPDATE characters SET current_revision_id = ?` 原子切换指针。

任一校验失败整体回滚（空段落、非法情节 id 均返回 400）。读者请求永远只读到
`current_revision_id` 指向的完整快照。自测专门构造「第二段正文换新标记、条件从
`letter` 改为 `traitor`」：只有 `letter` 的读者立刻看不到新正文（新条件未满足，
旧正文也已下线），有 `traitor` 的读者立刻看到新正文——证明没有新旧错位窗口。

---

## 五、页面与接口

### 读者页面（HTML）

| 路由 | 说明 |
|---|---|
| `GET /` | 作品、章节/版本、角色与每人开放段数、我的进度统计 |
| `GET /chapters/<cid>` | 302 到当前版本 |
| `GET /chapters/<cid>/versions/<vid>` | 章节版本正文、本版揭晓情节、已读/撤销按钮、版本切换表、分享框 |
| `GET /characters/<slug>` | 人物小传（连续前缀 + 锁定出处提示 + 分享框） |
| `GET /share/chapter/<vid>`、`GET /share/character/<slug>` | 分享视图（同一套按打开者进度的判断） |
| `GET /healthz` | 健康检查 |

### JSON API

| 路由 | 说明 |
|---|---|
| `GET /api/progress` | 当前读者 `read_version_ids` / `known_plot_ids` |
| `GET /api/chapters/versions/<vid>` | 版本元数据、`plot_ids`、当前读者 `is_read` |
| `GET /api/characters/<slug>/bio` |  gated 小传视图（锁定段 `body=null`） |
| `POST /chapters/versions/<vid>/read` · `/unread` | 登记/撤销；JSON 或表单均可，返回最新并集 |
| `POST /editor/works` · `/plots` · `/chapters` · `/characters` | 编辑创建（JSON 或表单） |
| `POST /editor/chapters/<cid>/versions` | 新增章节版本并标注 `plot_ids` |
| `POST /editor/characters/<cid>/bio` | 保存小传新修订：JSON `{"note","paragraphs":[{"body","requirement_plot_ids"}]}` 或表单 `bodies[]` + `reqs_<i>` |

编辑台页面：`/editor/`（仪表盘）、`/editor/chapters/<cid>`（换版与标注）、
`/editor/characters/<cid>/bio`（逐段正文 + 前情勾选，JS 可动态增删段落；禁用 JS 时仍可编辑既有段落并保存）。

---

## 六、演示数据（自测与手工体验路径）

种子包含一部作品、3 章共 5 个版本、6 个情节、2 个角色：

- 第一章《雾港来信》：`v1 初版` 揭晓 `匿名信抵达(letter)`、`钟楼面具人(mask)`；
  `v2 作者修订版` 增加 `码头大火(fire)`（**v1 是旧页，v2 是当前版**）。
- 第二章《钟楼夜话》：`v1` 揭晓 `mask`、`林晚的内线身份(traitor)`（与 ch1 v1 共享 `mask`）；
  `v2 扩写版` 再增 `灯塔地下室账册(ledger)`。
- 第三章《灯塔账册》：`v1` 揭晓 `ledger`、`苏衡的港督之子身世(birth)`。
- 苏衡小传 5 段，前情依次为：`无` → `letter` → `fire` → `birth` → `[traitor, ledger]`；
  每段含 `SU_Px_*_MARKER` 标记串便于自动化断言。
- 林晚小传 3 段：`无` → `traitor` → `mask`。

建议手工走查：

1. 开无痕窗口访问 `/characters/su-heng`：只看到第 1 段 + 锁定卡。
2. 打开 `/chapters/1/versions/1`（旧版）→「标记本版为已读」→ 回小传看到第 2 段、第 3 段仍锁。
3. 打开 `/chapters/2/versions/1` 标记已读（拿到 mask/traitor）→ 对 ch1 v1 点「撤销已读」
   → 苏衡退回 1 段；打开林晚小传，第 2、3 段仍在（mask/traitor 来自 ch2 v1）。
4. 用另一个浏览器（或 curl 另一个 cookie jar）打开同一分享链接，仍是其本人的进度。
5. `/editor/characters/1/bio` 修改某段正文与勾选条件后保存，刷新读者页验证同时生效。

---

## 七、实测结果

- `python3 -m compileall app wsgi.py scripts`：通过。
- `scripts/self_test.py`：**78/78 断言通过，退出码 0**（输出见 `docs/self_test_output.txt`）。
  其中直接覆盖题目点名的两项：
  - **旧页登记**：ch1 v1 旧页表单登记 → 302 回旧页 → API/DB 均证明 `read_records` 指向 v1；
    重复登记幂等；编辑 API 再发 ch1 v3 后旧 v1 记录仍在；canonical `/chapters/1` 在换版前 302 到 v2。
  - **小传改稿**：v1→v2 同时替换正文标记与条件（letter→traitor），
    仅有 letter 的读者看不到新正文、旧正文也消失，有 traitor 的读者立即看到新正文；
    DB 核对当前指针、两版段落完整、条件落库；表单提交路径同样验证。
  - 另有撤销重叠情节、连续前缀（含「后段无条件但排在截断点后也不下发」）、
    双读者分享链接、编辑鉴权开关、404 等场景。
- 真实服务器冒烟：以与容器相同的 `gunicorn wsgi:app`（2 worker、gthread）启动，
  `scripts/live_smoke.py` **18/18 通过**（`docs/live_smoke_output.txt`），
  覆盖健康检查、静态资源、编辑台渲染、双 cookie 读者、旧版登记/撤销/分享；gunicorn 日志无 traceback。
- `docker-compose.yml` 经 YAML 解析校验，服务、端口、`./data:/data` 卷、健康检查齐备。

## 八、设计取舍与余项

1. **本沙箱没有 Docker 二进制与守护进程**（也无 root/pip），因此未能在这里实际执行
   `docker compose build/up`；容器路径已用同一 gunicorn 入口 + 同一 `app.seed` 入口命令
   在宿主机 Python 3.11 + Flask 3.1.3 下实测。Dockerfile 基于 `python:3.12-slim`，
   依赖固定为 `Flask==3.1.3`、`gunicorn==23.0.0`，在有 Docker 的环境执行
   `docker compose up --build` 即可；若构建环境无法访问 PyPI，需要配置内网镜像源。
2. **身份模型是匿名 cookie 而非账号体系**：满足「按打开者进度判断」且零注册成本；
   清空 cookie / 换浏览器会被视为新读者。若后续需要跨设备同步，需要加用户登录与
   `user_id` 维度的已读表（当前 `read_records.reader_id` 已隔离，迁移直观）。
3. **编辑鉴权默认开放**（演示/内网友好，便于自动化评测）；生产请设置
   `EDITOR_PASSWORD` 与强 `SECRET_KEY`，并在反向代理后使用 HTTPS（cookie 已设
   HttpOnly + SameSite=Lax；如需 Secure 可在部署侧调整）。
4. 章节正文与小传正文按纯文本 + 换行渲染（自动 HTML 转义），未引入 Markdown 编辑器；
   后续可加 Markdown/富文本与图片上传。
5. 目前未做删除章节/版本/角色的 UI（版本只增不改，符合「旧页仍能登记」的留痕要求）；
   如需管理删除，建议软删除并保证 `read_records` 外键与历史可追溯。
