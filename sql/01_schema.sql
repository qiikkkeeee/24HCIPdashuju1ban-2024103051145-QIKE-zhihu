-- =============================================================
-- 项目三：类似“知乎”的问答网站 —— 命令侧权威写模型（MySQL 8.0）
-- 执行方式：mysql -u root -p < sql/01_schema.sql
-- =============================================================

CREATE DATABASE IF NOT EXISTS zhihu
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_unicode_ci;

USE zhihu;

-- 1. 用户表：昵称唯一
CREATE TABLE IF NOT EXISTS users (
  id         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  nickname   VARCHAR(32)     NOT NULL,
  created_at DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_users_nickname (nickname)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 2. 问题表：标题唯一 + 创建时间索引
CREATE TABLE IF NOT EXISTS questions (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  title        VARCHAR(80)     NOT NULL,
  content      TEXT            NOT NULL,
  author_id    BIGINT UNSIGNED NOT NULL,
  tags         VARCHAR(200)        NULL,
  answer_count INT             NOT NULL DEFAULT 0,
  upvotes      INT             NOT NULL DEFAULT 0,
  downvotes    INT             NOT NULL DEFAULT 0,
  status       TINYINT         NOT NULL DEFAULT 1 COMMENT '1=正常 0=已删除',
  created_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_questions_title (title),
  KEY idx_questions_created (created_at),
  CONSTRAINT fk_questions_author FOREIGN KEY (author_id) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 3. 回答表：问题 + 赞数复合索引
CREATE TABLE IF NOT EXISTS answers (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  question_id BIGINT UNSIGNED NOT NULL,
  content     TEXT            NOT NULL,
  author_id   BIGINT UNSIGNED NOT NULL,
  upvotes     INT             NOT NULL DEFAULT 0,
  downvotes   INT             NOT NULL DEFAULT 0,
  created_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_answers_q_up (question_id, upvotes DESC, id),
  CONSTRAINT fk_answers_question FOREIGN KEY (question_id) REFERENCES questions (id) ON DELETE CASCADE,
  CONSTRAINT fk_answers_author FOREIGN KEY (author_id) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 4. 投票表：联合唯一约束实现“一人一票”（核心）
CREATE TABLE IF NOT EXISTS votes (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  target_type ENUM('question','answer') NOT NULL,
  target_id   BIGINT UNSIGNED NOT NULL,
  user_id     BIGINT UNSIGNED NOT NULL,
  direction   TINYINT         NOT NULL COMMENT '1=赞 -1=踩',
  created_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_votes_target_user (target_type, target_id, user_id),
  KEY idx_votes_user (user_id),
  CONSTRAINT fk_votes_user FOREIGN KEY (user_id) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 5. 事件表（Outbox）：与业务表同事务写入，供投影器消费
CREATE TABLE IF NOT EXISTS events (
  id           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  aggregate_id BIGINT UNSIGNED NOT NULL COMMENT '问题 id，作为聚合根',
  event_type   VARCHAR(32)     NOT NULL,
  payload      JSON            NOT NULL,
  status       TINYINT         NOT NULL DEFAULT 0 COMMENT '0=待处理 1=已完成 2=失败',
  retry_count  INT             NOT NULL DEFAULT 0,
  created_at   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  processed_at DATETIME            NULL,
  PRIMARY KEY (id),
  KEY idx_events_status_id (status, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
