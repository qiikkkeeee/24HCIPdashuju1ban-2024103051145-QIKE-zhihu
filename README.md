# 知问 —— 类似“知乎”的问答网站（CQRS + 物化视图）
班级：24 HCIP卓越大数据工程师本科1班 1 班　学号：2024103051145　姓名：祁可
基于 **MySQL 8.0（命令侧权威写模型）+ MongoDB（查询侧读模型）** 的问答网站，
采用 **CQRS 读写分离 + 物化视图 + Outbox 事件投影**，实现一人一票、计数不漂移、首页秒开、读模型可一键重建。

> 课程：《酒店卡口基于 NoSQL 数据库检索技术项目实践》项目三

## 1. 项目简介

用户可以提问、回答，对问题和回答点赞 / 点踩（一人一票、可取消），
首页按热度降序分页，支持标题与摘要的关键词检索，进入问题可查看描述与高票回答、展开全部回答。

- 写侧（提问、回答、投票、取消）全部走 MySQL，用规范化表 + 唯一约束保证“不重、不漂”；
- 读侧（首页、详情、检索）只读 MongoDB 宽文档，一次查询出结果；
- 两侧通过 MySQL `events` 事件表 + 投影 Worker 连接，读模型可随时从权威库重建。

## 2. 架构类型

**CQRS（命令查询职责分离）+ 物化视图（Materialized View）**

```
                    ┌──────────────────────────────┐
  浏览器 ──► Flask ──┤ 命令接口：校验 + 事务编排      │
                    └──────────────┬───────────────┘
                                   │ 同一 MySQL 事务
                    ┌──────────────▼───────────────┐
                    │ 权威写模型 MySQL              │
                    │ users / questions / answers   │
                    │ votes / events(Outbox)        │
                    └──────────────┬───────────────┘
                                   │ 事件表（状态 + 自增事件号）
                    ┌──────────────▼───────────────┐
                    │ 投影 Worker                   │
                    │ 整文档重建 + 覆盖写 + 断点     │
                    └──────────────┬───────────────┘
                                   │
                    ┌──────────────▼───────────────┐
                    │ 读模型 MongoDB                │
                    │ questions_doc / tag_stats     │
                    │ projection_checkpoint         │
                    └──────────────┬───────────────┘
                                   │ 一次查询
                    ┌──────────────▼───────────────┐
                    │ 查询接口：首页/详情/检索/分页  │
                    └──────────────────────────────┘
```

关键约束的落实：

| 约束 | 落实方式 |
|---|---|
| A1 写侧不得直接改读模型 | 读模型只由 `projector.py` 写入，命令侧只写 MySQL |
| A2 一人一票由数据库保证 | `votes` 表 `UNIQUE(target_type, target_id, user_id)`，靠插入冲突判定 |
| A3 计数与流水同事务 | `answers` 插入与 `questions.answer_count+1` 在同一事务 |
| A4 读模型字段可重算 | 所有宽文档字段均来自权威表，`rebuild.py` 可全量重算 |
| A5 可一键重建 | `python src/rebuild.py`，重建后对账差异为 0 |
| A6 不在读模型上改数据 | 查询接口只读，任何写操作都转命令侧 |

## 3. 数据架构

### 3.1 MySQL（命令侧，5 张表）

| 表 | 作用 | 关键约束 |
|---|---|---|
| `users` | 用户 | `UNIQUE(nickname)` |
| `questions` | 问题 + 计数 | `UNIQUE(title)`、`INDEX(created_at)` |
| `answers` | 回答 + 计数 | `INDEX(question_id, upvotes DESC)`、问题外键 |
| `votes` | 投票流水 | `UNIQUE(target_type, target_id, user_id)` ← 一人一票 |
| `events` | Outbox 事件 | `INDEX(status, id)` |

### 3.2 MongoDB（查询侧，3 个集合）

| 集合 | 内容 | 索引 |
|---|---|---|
| `questions_doc` | `_id`=问题 id、标题、摘要、正文、作者、标签、回答数、赞踩数、热度分、前 5 条高票回答、时间 | 文本索引(title+summary)、`hot_score:-1`、`tags:1` |
| `tag_stats` | 标签、问题数、热度合计 | `_id`=标签 |
| `projection_checkpoint` | 最后处理的事件号 | `_id`="default" |

### 3.3 七条数据流向

1. **提问**：校验标题(≤80 字)/内容必填 → `INSERT questions`（标题唯一，冲突返回 409）→ 同事务写 `QUESTION_CREATED` 事件 → 提交。
2. **回答**：校验问题存在 → `INSERT answers` → 同事务 `questions.answer_count+1` → 写 `ANSWER_CREATED` 事件。
3. **投票 / 取消**：`INSERT votes` 命中联合唯一键则拒绝（已投票）；计数与事件同事务；取消时先 `SELECT ... FOR UPDATE` 取方向，再 `DELETE` 并把对应计数 `-1`（`GREATEST(...,0)`）。
4. **投影**：Worker 轮询 `status=0` 的事件，按事件号升序 → 从 MySQL 重算整篇宽文档 → `replace_one(upsert=True)` 覆盖写 → 更新标签统计 → 事件置 1，最后更新断点。
5. **首页与检索**：只读 `questions_doc`；热度排序走 `hot_score` 索引；关键词用 `$text` 并按 `textScore` 排序；`count_documents` 取总数，一次查询返回当前页。
6. **展开全部回答**：读模型只内嵌 5 条摘要，翻页时回源 MySQL `answers`，按赞数降序 + id 游标分页。
7. **重建与故障**：`rebuild.py` 清空读模型 → 全量重算 → 重置断点为当前最大事件号 → 输出两库对账；投影失败重试，超过 5 次置为失败并留痕。

详见 [docs/architecture.md](docs/architecture.md)。

## 4. 运行步骤

### 4.1 准备环境

```bash
# 1) 建虚拟环境
python -m venv .venv
.venv\Scripts\activate

# 2) 安装依赖
pip install -r requirements.txt

# 3) 配置数据库
copy .env.example .env
#   编辑 .env，填写 MySQL 密码；MongoDB 默认 mongodb://127.0.0.1:27017
```

### 4.2 初始化数据库

```bash
# 若 MongoDB 未注册为服务，先手动启动（数据目录按需修改）
"C:\Program Files\MongoDB\Server\9.0\bin\mongod.exe" ^
  --dbpath D:\data\mongo --logpath D:\data\mongo\mongod.log --bind_ip 127.0.0.1

# MySQL 建库建表
mysql -u root -p < sql/01_schema.sql

# MongoDB 集合与索引
python sql/02_mongo_indexes.py
```

### 4.3 生成测试数据并重建读模型（可选，用于验证性能）

```bash
python scripts/init_test_data.py --questions 1000 --answers 3 --users 50 --rebuild
```

### 4.4 启动

```bash
# 终端 1：启动投影 Worker（必须，否则读模型不会更新）
python src/worker.py

# 终端 2：启动 Web 服务
python src/app.py
```

访问 http://127.0.0.1:5000 。

### 4.5 验证与测试

```bash
python scripts/test_concurrent_vote.py   # 并发投票：10 线程只成功 1 次
python scripts/reconcile.py              # 两库对账：差异应为 0
python scripts/bench.py                  # 首页 P95 与投影延迟
python src/rebuild.py                    # 全量重建 + 对账
python src/rebuild.py --check            # 只对账
```

## 5. 验收对照表

| 编号 | 需求 | 实现位置 | 验收方法 |
|---|---|---|---|
| F1 | 提问：标题≤80、内容必填、标题不重复 | `command_service.create_question` | 重复标题返回 409 |
| F2 | 回答：绑定问题，回答数同步增加 | `create_answer`（同事务 +1） | 回答前后详情计数一致 |
| F3 | 列表按热度降序分页、显示总数 | `query_service.list_questions` | 翻页不重不漏，总数准确 |
| F4 | 详情：描述 + 前 5 条高票回答 | `projector.build_question_doc` | 按赞数排序 |
| F5 | 展开全部回答：每页 20 条 | `list_answers`（回源 MySQL） | 连续翻页不重不漏 |
| F6 | 点赞/点踩/取消，一人一票 | `vote` / `unvote` + 唯一约束 | 并发 10 次只成功 1 次 |
| F7 | 关键词检索（标题+摘要，相关度排序） | `list_questions` 的 `$text` | 命中且排序合理 |
| F8 | 读模型一键重建 | `src/rebuild.py` | 重建后计数差异 0 |
| N1 | 并发投票正确性 | 唯一约束 | `test_concurrent_vote.py` |
| N2 | 首页 P95 ≤ 100ms，只查一次读模型 | `hot_score` 索引 | `bench.py` |
| N3 | 投影延迟 P95 ≤ 1s | Worker 轮询 0.5s | `bench.py` 投影采样 |
| N4 | 重建一致性差异 0 | `rebuild.print_reconcile` | `reconcile.py` |

## 6. 目录结构

```
.
├── README.md
├── requirements.txt
├── .env.example
├── .gitignore
├── sql/
│   ├── 01_schema.sql            # MySQL 建库建表
│   └── 02_mongo_indexes.py      # MongoDB 集合与索引
├── src/
│   ├── app.py                   # Flask 路由
│   ├── config.py                # .env 配置
│   ├── db.py                    # MySQL / Mongo 连接与事务
│   ├── command_service.py       # 写侧：提问/回答/投票/取消
│   ├── query_service.py         # 读侧：首页/详情/检索/分页
│   ├── projector.py             # 投影：事件 → 宽文档
│   ├── worker.py                # 投影常驻进程
│   ├── rebuild.py               # 全量重建 + 对账
│   ├── templates/index.html
│   └── static/{css,js}
├── scripts/
│   ├── init_test_data.py
│   ├── test_concurrent_vote.py
│   ├── reconcile.py
│   └── bench.py
└── docs/
    └── architecture.md
```

## 7. Trae 使用说明

- 全部代码在 Trae 编辑器中编写，使用 AI 对话辅助生成骨架后逐行阅读、调试；
- 在 Trae 内置终端创建虚拟环境、执行 SQL、启动 Worker 与 Flask、运行测试脚本；
- 用源代码管理面板完成 `feat: / fix: / docs: / refactor:` 提交与推送。

## 8. 已知边界

- 读模型有秒级延迟（Worker 轮询 0.5s），投票后页面上的计数以命令侧返回值为准，约 1 秒后自动刷新；
- “我是否投过票”始终读 MySQL `votes`，不放进读模型；
- 热度分在投影时算好写入，随事件更新，不在查询时现算。
