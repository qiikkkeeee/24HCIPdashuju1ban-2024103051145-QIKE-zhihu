# 架构与数据架构说明

## 1. 架构类型与分工

**CQRS（命令查询职责分离）+ 物化视图（Materialized View）**

同一个“问题”实体在两侧有两种形态：

- **写形态（规范化）**：`questions` / `answers` / `votes` 分开存，靠外键、唯一索引、事务保证“一人一票、计数不漂”；
- **读形态（反规范化）**：`questions_doc` 把问题、作者、标签、计数、前 5 条高票回答打包成一个宽文档，首页与详情零关联、一次查询。

### 分层职责

| 层 / 组件 | 职责 | 禁止事项 |
|---|---|---|
| Flask 路由 | 参数校验、会话昵称、错误映射 | 不写 SQL、不直接操作集合 |
| 命令接口（`command_service`） | 提问、回答、投票、取消；事务编排 | 不读读模型、不做聚合查询 |
| 权威写模型（MySQL） | 用户、问题、回答、投票流水、事件 | 不承担首页与检索 |
| 查询接口（`query_service`） | 首页、详情、检索、分页 | 不写任何库 |
| 读模型（MongoDB） | 问题宽文档、标签统计、投影断点 | 不作为权威源，允许整库重建 |
| 投影器（`projector` / `worker`） | 消费事件、重算宽文档、覆盖写入 | 不反向写权威库 |
| 重建脚本（`rebuild`） | 从权威库全量重算读模型 | 不修改权威数据 |

### 架构图

```
┌────────────┐
│  浏览器     │
└─────┬──────┘
      │ HTTP
┌─────▼──────────────────────────────────────────────┐
│ Flask (src/app.py)                                  │
│  ├─ 命令接口 ──► command_service ──┐                │
│  └─ 查询接口 ──► query_service  ──┐│                │
└───────────────────────────────────┼┼────────────────┘
                                    ││
              ┌─────────────────────▼┴───────────────┐
              │ MySQL 8.0（权威写模型）               │
              │ users / questions / answers / votes   │
              │ events（Outbox，自增事件号）           │
              └──────────────────┬───────────────────┘
                                 │ 轮询 status=0，按 id 升序
              ┌──────────────────▼───────────────────┐
              │ projector.py / worker.py             │
              │ 整文档重建 → replace_one(upsert)      │
              │ 更新标签统计 → 事件置完成 → 写断点     │
              └──────────────────┬───────────────────┘
                                 │
              ┌──────────────────▼───────────────────┐
              │ MongoDB（查询侧读模型）               │
              │ questions_doc / tag_stats             │
              │ projection_checkpoint                 │
              └──────────────────┬───────────────────┘
                                 │
                    查询接口：首页 / 详情 / 检索 / 分页
```

## 2. 七条数据流向

### 路径 1：提问
1. 前端提交 `title / content / tags`；
2. `create_question` 校验：标题非空且 ≤80 字、内容非空、标签最多 5 个；
3. 事务内 `INSERT INTO questions`，标题唯一索引冲突（1062）→ 409「标题已存在」；
4. 同一事务写 `QUESTION_CREATED` 事件（聚合 id = 问题 id）；
5. 提交后返回 `question_id`；读模型由投影器异步生成，约 1 秒内可见。

### 路径 2：回答
1. 校验问题存在且 `status=1`（`SELECT ... FOR UPDATE`）；
2. `INSERT INTO answers`；
3. 同一事务 `UPDATE questions SET answer_count = answer_count + 1`；
4. 同一事务写 `ANSWER_CREATED` 事件；
5. 计数与回答要么都成功，要么都回滚。

### 路径 3：投票与取消投票
1. 校验 `target_type` 与 `direction`；
2. 事务内锁定目标行（问题或回答）；
3. `INSERT INTO votes`：
   - 成功 → 对应 `upvotes/downvotes + 1`；
   - 唯一键冲突（1062）→ 409「你已经投过票」；
4. 同一事务写 `VOTE_CHANGED` 事件；
5. 取消：`SELECT direction FOR UPDATE` → `DELETE votes` → 对应计数 `GREATEST(x-1,0)` → 写事件。

### 路径 4：投影
1. Worker 每 0.5s 取一批 `status=0` 的事件（按 `id` 升序）；
2. 对每个事件按 `aggregate_id`（问题 id）从 MySQL 重算宽文档：
   - 问题主档 + 作者昵称；
   - 计数（以权威库为准）；
   - 前 5 条高票回答（`ORDER BY upvotes DESC, id ASC LIMIT 5`）；
   - 热度分 `(upvotes - downvotes + 2×answer_count) / (发布小时数 + 2)^1.5`；
3. `replace_one({_id: qid}, doc, upsert=True)` 整文档覆盖（天然幂等）；
4. 重算该问题标签的 `tag_stats`；
5. 事件置 `status=1`，更新 `projection_checkpoint.last_event_id`；
6. 失败：`retry_count+1`，达到 5 次置 `status=2` 并打印告警。

### 路径 5：首页与检索
1. 无关键词：`questions_doc.find().sort(hot_score:-1, _id:-1).skip().limit()`；
2. 有关键词：`$text` 匹配 + `textScore` 排序，再按热度兜底；
3. `count_documents` 取总数，与当前页一次返回；
4. 只查一次读模型，不关联任何集合。

### 路径 6：展开全部回答
1. 读模型里只有前 5 条摘要，点击「展开全部回答」后回源 MySQL；
2. `answers JOIN users`，`ORDER BY upvotes DESC, id ASC LIMIT/OFFSET`；
3. 每页 20 条，返回总数与页码。

### 路径 7：重建与故障
- 重建：清空 `questions_doc` / `tag_stats` → 按 `questions.id` 全量重算 → 批量写入 → 标签榜重算 → 断点置为当前最大事件号 → 输出对账；
- 投影失败：保留事件、重试；超过上限置失败，可人工排查后重置；
- 视图漂移：`reconcile.py` 输出问题数、回答数、赞踩数差异，重建后必须为 0。

## 3. 表与集合清单

### MySQL
| 表 | 字段 | 约束 / 索引 |
|---|---|---|
| `users` | id, nickname, created_at | PK(id), UNIQUE(nickname) |
| `questions` | id, title, content, author_id, tags, answer_count, upvotes, downvotes, status, created_at, updated_at | PK, UNIQUE(title), INDEX(created_at), FK(author) |
| `answers` | id, question_id, content, author_id, upvotes, downvotes, created_at | PK, INDEX(question_id, upvotes DESC, id), FK(question), FK(author) |
| `votes` | id, target_type, target_id, user_id, direction, created_at | PK, **UNIQUE(target_type,target_id,user_id)**, INDEX(user_id) |
| `events` | id, aggregate_id, event_type, payload, status, retry_count, created_at, processed_at | PK, INDEX(status, id) |

### MongoDB
| 集合 | 关键字段 | 索引 |
|---|---|---|
| `questions_doc` | _id(问题 id)、title、summary、content、author、tags、answer_count、upvotes、downvotes、hot_score、top_answers(≤5)、created_at、updated_at | text(title,summary)、hot_score:-1、tags:1 |
| `tag_stats` | _id(标签)、question_count、hot_score | _id |
| `projection_checkpoint` | _id="default"、last_event_id、updated_at | _id |

## 4. 去重与计数一致性策略

### 4.1 一人一票
- 判定与记录合并为一次 `INSERT`；
- `UNIQUE(target_type, target_id, user_id)` 冲突即“已投过票”；
- 不使用「先 SELECT 再 INSERT」——那样在并发下会双写成功。

### 4.2 计数不漂移
- 计数的权威源是 MySQL：`questions.answer_count / upvotes / downvotes`、`answers.upvotes / downvotes`；
- 计数变化与插入/删除流水在同一事务；
- 读模型里的计数只是派生值，重建时从权威库重算，因此可修复。

### 4.3 投票后的可见性窗口
- 命令返回的是权威库最新计数，前端先按返回值更新；
- 读模型由 Worker 轮询（0.5s 间隔）更新，最大延迟约为「轮询间隔 + 单批处理时间」，实测 P95 < 1s；
- 「我是否投过票」实时读 MySQL `votes`，不依赖读模型。

### 4.4 为什么不在读模型上直接改数据
- 读模型允许整库重建，任何直接写入都会在重建时丢失或被覆盖；
- 直接改读模型会绕过唯一约束与事务，导致计数漂移；
- 保持「读模型只由投影器写」才能保证可重建、可对账。

### 4.5 为什么计数以权威库为准
- MongoDB 的多文档更新不具备与 MySQL 同等的事务与约束能力；
- 投票流水在 MySQL，计数必须与流水同源同事务，才能“票数与事实一致”；
- 读模型的计数仅用于展示与排序，可随时重算。

## 5. 重建流程

```
1. 停止 Worker（可选，避免并发写入）
2. python src/rebuild.py
   ├─ drop questions_doc / tag_stats
   ├─ 重建索引
   ├─ 按 questions.id 全量重算宽文档（每 500 条批量写入）
   ├─ 重算 tag_stats
   ├─ projection_checkpoint 置为当前最大事件号
   └─ 输出对账表（问题数/回答数/赞数/踩数）
3. 重新启动 Worker
4. python scripts/reconcile.py  # 差异必须为 0
```
