-- 答辩现场数据核对脚本（只读查询）
-- 用法：mysql -h127.0.0.1 -uroot -p zhihu < sql/03_check_data.sql

-- 1. 五张表各有多少行
SELECT 'users' AS 表名, COUNT(*) AS 行数 FROM users
UNION ALL SELECT 'questions', COUNT(*) FROM questions
UNION ALL SELECT 'answers',   COUNT(*) FROM answers
UNION ALL SELECT 'votes',     COUNT(*) FROM votes
UNION ALL SELECT 'events',    COUNT(*) FROM events;

-- 2. 问题样例（最近 5 条）
SELECT id, LEFT(title, 28) AS 标题, author_id AS 作者,
       answer_count AS 回答数, upvotes AS 赞, downvotes AS 踩, created_at AS 创建时间
FROM questions ORDER BY id DESC LIMIT 5;

-- 3. 回答样例（某问题下按赞数排序）
SELECT id, question_id AS 问题id, author_id AS 作者,
       upvotes AS 赞, downvotes AS 踩, LEFT(content, 24) AS 内容摘要
FROM answers ORDER BY upvotes DESC LIMIT 5;

-- 4. 回答计数一致性检查：应返回 0 行
SELECT q.id, q.answer_count AS 表内回答数, COUNT(a.id) AS 实际行数
FROM questions q LEFT JOIN answers a ON a.question_id = q.id
GROUP BY q.id, q.answer_count
HAVING q.answer_count <> COUNT(a.id)
LIMIT 20;

-- 5. 真实投票流水分布
-- 说明：初始化脚本直接写入聚合计数（模拟历史存量数据），votes 表只记录系统运行后
--       真实用户产生的投票流水；两库聚合一致性请看 scripts/reconcile.py 的对账结果。
SELECT target_type AS 投票对象, direction AS 方向, COUNT(*) AS 条数
FROM votes GROUP BY target_type, direction;

-- 6. 一人一票重复检查：应返回 0 行
SELECT target_type, target_id, user_id, COUNT(*) AS 次数
FROM votes
GROUP BY target_type, target_id, user_id
HAVING COUNT(*) > 1
LIMIT 10;

-- 7. 重复标题检查：应返回 0 行
SELECT title, COUNT(*) AS 次数
FROM questions
GROUP BY title
HAVING COUNT(*) > 1
LIMIT 10;

-- 8. 事件表投影状态（0=待处理 1=已完成 2=失败）
SELECT status AS 状态, COUNT(*) AS 条数 FROM events GROUP BY status;

-- 9. 热度前 5（按赞数）
SELECT id, LEFT(title, 24) AS 标题, upvotes AS 赞, downvotes AS 踩, answer_count AS 回答数
FROM questions ORDER BY upvotes DESC LIMIT 5;
