-- =====================================================================
-- Graphic_analysis_data 数据库结构（MySQL 5.7.3 兼容）
-- 5.7.3 不支持 JSON 列，JSON 内容用 TEXT；索引列长度均 < 191 字符。
-- 公共约定：id 自增主键 + 业务 UNIQUE KEY（upsert 去重）+ created_at/updated_at
-- =====================================================================
CREATE DATABASE IF NOT EXISTS Graphic_analysis_data
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_general_ci;
USE Graphic_analysis_data;

-- ===================== A. 基础 / 字典（ST） =====================
CREATE TABLE IF NOT EXISTS t_sec_info (
  id         BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  code       VARCHAR(10)  NOT NULL COMMENT '6位代码',
  name       VARCHAR(64)  NULL,
  market     VARCHAR(8)   NULL COMMENT 'SH/SZ/BJ',
  board      VARCHAR(16)  NULL COMMENT '主板/创业板/科创板/北交所',
  list_date  DATE         NULL,
  is_st      TINYINT      NOT NULL DEFAULT 0,
  delisted   TINYINT      NOT NULL DEFAULT 0,
  source     VARCHAR(16)  NOT NULL DEFAULT 'ths',
  created_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_code (code),
  KEY idx_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_trade_calendar (
  id         BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date DATE        NOT NULL,
  is_open    TINYINT     NOT NULL DEFAULT 1,
  source     VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uk_date (trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_sector_catalog (
  id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  sector_code VARCHAR(16) NOT NULL COMMENT '如 886042.TI',
  name        VARCHAR(64) NULL,
  tag         VARCHAR(16) NULL COMMENT 'cn_concept/industry/region/tszs',
  source      VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_sector (sector_code, tag)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_sector_constituent (
  id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date  DATE        NOT NULL,
  sector_code VARCHAR(16) NOT NULL,
  code        VARCHAR(10) NOT NULL,
  source      VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uk_cons (trade_date, sector_code, code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_stock_sector_map (
  id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  code        VARCHAR(10) NOT NULL,
  sector_code VARCHAR(16) NOT NULL,
  type        VARCHAR(16) NULL,
  level       VARCHAR(8)  NULL COMMENT 'industry 层级 h1/h2/h3；concept/region 为空',
  source      VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uk_map (code, sector_code, type, level)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;
-- ===================== B. 行情（SC 定稿） =====================
CREATE TABLE IF NOT EXISTS t_daily_bar (
  id           BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date   DATE        NOT NULL,
  code         VARCHAR(10) NOT NULL,
  adjust       VARCHAR(8)  NOT NULL DEFAULT 'forward',
  open         DECIMAL(12,3) NULL,
  high         DECIMAL(12,3) NULL,
  low          DECIMAL(12,3) NULL,
  close        DECIMAL(12,3) NULL,
  volume       BIGINT      NULL,
  amount       DECIMAL(20,2) NULL,
  turnover_pct DECIMAL(10,4) NULL,
  source       VARCHAR(16) NOT NULL,
  data_version VARCHAR(32) NULL,
  created_at   DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at   DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_bar (trade_date, code, adjust),
  KEY idx_code (code, trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_index_daily (
  id           BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date   DATE        NOT NULL,
  index_code   VARCHAR(16) NOT NULL,
  adjust       VARCHAR(8)  NOT NULL DEFAULT 'none',
  open         DECIMAL(14,3) NULL,
  high         DECIMAL(14,3) NULL,
  low          DECIMAL(14,3) NULL,
  close        DECIMAL(14,3) NULL,
  volume       BIGINT      NULL,
  amount       DECIMAL(20,2) NULL,
  source       VARCHAR(16) NOT NULL,
  created_at   DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at   DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_idx (trade_date, index_code, adjust)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_daily_snapshot (
  id           BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date   DATE        NOT NULL,
  code         VARCHAR(10) NOT NULL,
  open         DECIMAL(12,3) NULL,
  high         DECIMAL(12,3) NULL,
  low          DECIMAL(12,3) NULL,
  close        DECIMAL(12,3) NULL,
  prev_close   DECIMAL(12,3) NULL,
  pct_chg      DECIMAL(10,4) NULL,
  volume       BIGINT      NULL,
  amount       DECIMAL(20,2) NULL,
  turnover_pct DECIMAL(10,4) NULL,
  float_mktcap DECIMAL(20,2) NULL,
  total_mktcap DECIMAL(20,2) NULL,
  source       VARCHAR(16) NOT NULL,
  data_version VARCHAR(32) NULL,
  created_at   DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at   DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_snap (trade_date, code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_valuation_snapshot (
  id         BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date DATE        NOT NULL,
  code       VARCHAR(10) NOT NULL,
  pe_ttm     DECIMAL(14,4) NULL,
  pe_mrq     DECIMAL(14,4) NULL,
  pb_mrq     DECIMAL(14,4) NULL,
  ps_ttm     DECIMAL(14,4) NULL,
  pcf_ttm    DECIMAL(14,4) NULL,
  source     VARCHAR(16) NOT NULL,
  created_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_val (trade_date, code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_auction_snapshot (
  id                   BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date           DATE        NOT NULL,
  code                 VARCHAR(10) NOT NULL,
  stage                VARCHAR(8)  NOT NULL DEFAULT 'final' COMMENT 'live/final',
  auction_price        DECIMAL(12,3) NULL,
  auction_pct          DECIMAL(10,4) NULL,
  auction_volume       BIGINT      NULL,
  auction_amount       DECIMAL(20,2) NULL,
  auction_unmatched    BIGINT      NULL,
  auction_turnover_pct DECIMAL(10,4) NULL,
  auction_volume_ratio DECIMAL(10,4) NULL,
  float_mktcap         DECIMAL(20,2) NULL,
  source               VARCHAR(16) NOT NULL,
  created_at           DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at           DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_auc (trade_date, code, stage)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;
-- ===================== C. 特色数据（SC/PR） =====================
CREATE TABLE IF NOT EXISTS t_limit_up_pool (
  id                BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date        DATE        NOT NULL,
  code              VARCHAR(10) NOT NULL,
  name              VARCHAR(32) NULL,
  limit_up_time     VARCHAR(8)  NULL COMMENT '首次封板时间 HH:MM:SS',
  limit_up_reason   VARCHAR(255) NULL,
  continue_day_cnt  INT         NULL COMMENT '连板数',
  seal_money        DECIMAL(20,2) NULL COMMENT '封单额',
  max_seal_money    DECIMAL(20,2) NULL,
  open_times        INT         NULL,
  is_st             TINYINT     NULL,
  is_new            TINYINT     NULL,
  turnover_pct      DECIMAL(10,4) NULL,
  source            VARCHAR(16) NOT NULL,
  data_version      VARCHAR(32) NULL,
  created_at        DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at        DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_lup (trade_date, code),
  KEY idx_date (trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_limit_down_pool (
  id             BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date     DATE        NOT NULL,
  code           VARCHAR(10) NOT NULL,
  name           VARCHAR(32) NULL,
  first_limit_time VARCHAR(8) NULL,
  last_limit_time  VARCHAR(8) NULL,
  turnover_pct   DECIMAL(10,4) NULL,
  source         VARCHAR(16) NOT NULL,
  created_at     DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at     DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_ldp (trade_date, code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_limit_break_pool (
  id             BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date     DATE        NOT NULL,
  code           VARCHAR(10) NOT NULL,
  name           VARCHAR(32) NULL,
  open_times     INT         NULL,
  first_seal_time VARCHAR(8) NULL,
  turnover_pct   DECIMAL(10,4) NULL,
  source         VARCHAR(16) NOT NULL,
  created_at     DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at     DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_lbp (trade_date, code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_limit_up_stat (
  id             BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date     DATE        NOT NULL,
  seal_rate      DECIMAL(8,4) NULL COMMENT '封板率',
  open_count     INT         NULL COMMENT '打开家数',
  max_board      INT         NULL COMMENT '最高连板',
  lianban_count  INT         NULL COMMENT '连板家数',
  zt_count       INT         NULL,
  dt_count       INT         NULL,
  zb_count       INT         NULL,
  detail_json    TEXT        NULL COMMENT '档位晋级率等原始明细(JSON字符串)',
  source         VARCHAR(16) NOT NULL,
  created_at     DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at     DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_stat (trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_lianban_ladder (
  id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date  DATE        NOT NULL,
  board_cnt   INT         NOT NULL COMMENT '连板数(6=6板及以上)',
  code        VARCHAR(10) NOT NULL,
  name        VARCHAR(32) NULL,
  reason      VARCHAR(255) NULL,
  source      VARCHAR(16) NOT NULL,
  created_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_ladder (trade_date, board_cnt, code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;
CREATE TABLE IF NOT EXISTS t_dragon_tiger (
  id            BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date    DATE        NOT NULL,
  code          VARCHAR(10) NOT NULL,
  name          VARCHAR(32) NULL,
  board_type    VARCHAR(16) NOT NULL DEFAULT 'all' COMMENT 'all/org/hot_money',
  change_pct    DECIMAL(10,4) NULL,
  net_buy_amount DECIMAL(20,2) NULL,
  buy_amount    DECIMAL(20,2) NULL,
  sell_amount   DECIMAL(20,2) NULL,
  reason        VARCHAR(128) NULL COMMENT '上榜原因(限128以适配5.7.3索引767字节)',
  source        VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_dt (trade_date, code, board_type, reason)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_dragon_tiger_seat (
  id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date  DATE        NOT NULL,
  code        VARCHAR(10) NOT NULL,
  seat_id     VARCHAR(32) NOT NULL COMMENT '席位/营业部业务标识或名称',
  seat_name   VARCHAR(128) NULL,
  seat_type   VARCHAR(16) NULL COMMENT 'buy/sell',
  buy_amount  DECIMAL(20,2) NULL,
  sell_amount DECIMAL(20,2) NULL,
  net_amount  DECIMAL(20,2) NULL,
  source      VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_seat (trade_date, code, seat_id, seat_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_hot_rank (
  id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date  DATE        NOT NULL,
  code        VARCHAR(10) NOT NULL,
  name        VARCHAR(32) NULL,
  rank_type   VARCHAR(16) NOT NULL DEFAULT 'hot' COMMENT 'hot/skyrocket/hot_history/rank_trend',
  rank_no     INT         NULL,
  heat        DECIMAL(14,2) NULL,
  source      VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_hot (trade_date, code, rank_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_anomaly (
  id               BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date       DATE        NOT NULL,
  code             VARCHAR(10) NOT NULL,
  name             VARCHAR(32) NULL,
  tag_name         VARCHAR(64) NULL,
  analysis_content TEXT        NULL,
  keyword_list     TEXT        NULL COMMENT 'JSON 字符串',
  source           VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at       DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at       DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_anom (trade_date, code, tag_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_abnormal_monitor (
  id             BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date     DATE        NOT NULL COMMENT '录入日',
  code           VARCHAR(10) NOT NULL,
  name           VARCHAR(32) NULL,
  monitor_type   INT         NULL COMMENT '1/2=严重异动，其余=重点监控',
  monitor_label  VARCHAR(64) NULL,
  start_date     DATE        NULL,
  end_date       DATE        NULL,
  source         VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at     DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at     DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_mon (trade_date, code, monitor_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;
-- ===================== D. 基本面（ST/SC） =====================
CREATE TABLE IF NOT EXISTS t_financial_statement (
  id                    BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  code                  VARCHAR(10) NOT NULL,
  report_date           DATE        NOT NULL COMMENT '报告期',
  statement_type        VARCHAR(16) NOT NULL COMMENT 'income/balance/cashflow',
  fiscal_year           INT         NULL,
  fiscal_period         VARCHAR(8)  NULL COMMENT 'FY/Q1..Q4',
  operating_income      DECIMAL(20,2) NULL,
  net_profit            DECIMAL(20,2) NULL,
  parent_holder_net_profit DECIMAL(20,2) NULL,
  total_assets          DECIMAL(20,2) NULL,
  total_liabilities     DECIMAL(20,2) NULL,
  raw_json              TEXT        NULL COMMENT '完整原始字段(JSON字符串)',
  source                VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at            DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at            DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_fin (code, report_date, statement_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_financial_indicator (
  id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  code        VARCHAR(10) NOT NULL,
  report      VARCHAR(16) NOT NULL COMMENT '如 2025-1',
  ability     VARCHAR(32) NULL COMMENT '成长/盈利/偿债/营运/现金流',
  indicator   VARCHAR(64) NOT NULL,
  value_str   VARCHAR(64) NULL COMMENT '保留原始字符串精度',
  value_num   DECIMAL(20,6) NULL,
  source      VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_ind (code, report, ability, indicator)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_corporate_action (
  id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  code        VARCHAR(10) NOT NULL,
  ex_date     DATE        NULL,
  action_type VARCHAR(32) NULL COMMENT '分红/送股/配股',
  detail_json TEXT        NULL,
  source      VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_ca (code, ex_date, action_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_free_float (
  id         BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  code       VARCHAR(10) NOT NULL,
  trade_date DATE        NOT NULL,
  free_share BIGINT      NULL COMMENT '自由流通股本(股)',
  source     VARCHAR(16) NOT NULL,
  created_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_ff (code, trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

-- 资金流每日快照（**自建历史**：同花顺资金流只有实时，历史靠每天收盘后落库）
CREATE TABLE IF NOT EXISTS t_fund_flow_daily (
  id         BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date DATE        NOT NULL,
  kind       VARCHAR(16) NOT NULL COMMENT 'industry/concept',
  period     INT         NOT NULL COMMENT '0=即时,3/5/10/20=日档',
  name       VARCHAR(64) NOT NULL,
  net        DECIMAL(20,4) NULL COMMENT '净额(亿，带符号)',
  source     VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_ffd (trade_date, kind, period, name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

-- 个股资金流每日快照（Top/Bottom × 5 档；同花顺个股资金流只有实时）
CREATE TABLE IF NOT EXISTS t_stock_fund_daily (
  id         BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date DATE        NOT NULL,
  period     INT         NOT NULL COMMENT '0=即时,3/5/10/20',
  side       VARCHAR(8)  NOT NULL COMMENT 'up=净流入榜 / down=净流出榜',
  code       VARCHAR(10) NOT NULL,
  name       VARCHAR(64) NULL,
  net        DECIMAL(20,4) NULL COMMENT '净额(亿)',
  source     VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_sfd (trade_date, period, code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

-- 板块涨幅排名每日快照（板块涨幅无历史接口 → 每日落库）
CREATE TABLE IF NOT EXISTS t_sector_rank_daily (
  id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date  DATE        NOT NULL,
  tag         VARCHAR(16) NOT NULL COMMENT 'industry/cn_concept/tszs',
  sector_code VARCHAR(16) NOT NULL,
  name        VARCHAR(64) NULL,
  pct         DECIMAL(10,4) NULL,
  rank_no     INT         NULL,
  source      VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_srd (trade_date, tag, sector_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

-- 限售解禁（按解禁日）
CREATE TABLE IF NOT EXISTS t_unlock (
  id           BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  code         VARCHAR(10) NOT NULL,
  release_date DATE        NULL,
  shares       DECIMAL(20,2) NULL COMMENT '解禁数量(股)',
  ratio        DECIMAL(10,4) NULL COMMENT '占总股本%',
  type         VARCHAR(32) NULL,
  source       VARCHAR(16) NOT NULL DEFAULT 'akshare',
  created_at   DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at   DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_ul (code, release_date, type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

-- 股东增减持（按公告日）
CREATE TABLE IF NOT EXISTS t_holder_change (
  id            BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  code          VARCHAR(10) NOT NULL,
  ann_date      DATE        NULL,
  holder        VARCHAR(128) NULL,
  change_shares DECIMAL(20,2) NULL,
  change_ratio  DECIMAL(10,4) NULL,
  change_type   VARCHAR(16) NULL COMMENT '增持/减持',
  source        VARCHAR(16) NOT NULL DEFAULT 'akshare',
  created_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_hc (code, ann_date, holder, change_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

-- ===================== E. 日历 / 新股（SC/ST） =====================
CREATE TABLE IF NOT EXISTS t_ipo_calendar (
  id                BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  code              VARCHAR(10) NOT NULL,
  name              VARCHAR(64) NULL,
  subscription_code VARCHAR(16) NULL,
  subscription_date DATE        NULL,
  listing_date      DATE        NULL,
  issue_price       DECIMAL(12,4) NULL COMMENT '未定为NULL,不补零',
  market            VARCHAR(8)  NULL COMMENT 'sh_sz/bj',
  status            VARCHAR(24) NULL COMMENT 'upcoming/subscribable/awaiting_listing',
  source            VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at        DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at        DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_ipo (code, subscription_date, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_hk_ipo (
  id               BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  code             VARCHAR(12) NOT NULL,
  name             VARCHAR(64) NULL,
  application_date DATE        NULL,
  listing_date     DATE        NULL,
  issue_price      DECIMAL(12,4) NULL,
  status           VARCHAR(24) NULL,
  detail_json      TEXT        NULL,
  source           VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at       DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at       DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_hkipo (code, application_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

-- ===================== F. 资讯（RT/PR） =====================
CREATE TABLE IF NOT EXISTS t_news_flash (
  id            BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  news_id       VARCHAR(64) NOT NULL,
  tag_id        INT         NULL,
  title         VARCHAR(512) NULL,
  summary       TEXT        NULL,
  create_time_ms BIGINT     NULL,
  create_time   DATETIME    NULL,
  encoded_url   VARCHAR(512) NULL,
  source        VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uk_news (news_id),
  KEY idx_time (create_time)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_news_article (
  id           BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  encoded_seq  VARCHAR(128) NOT NULL,
  title        VARCHAR(512) NULL,
  content      MEDIUMTEXT  NULL,
  publish_time DATETIME    NULL,
  source_type  VARCHAR(24) NULL COMMENT 'article/notice/topic/timeline',
  url          VARCHAR(512) NULL,
  source       VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at   DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at   DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_art (encoded_seq, source_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_cls_telegraph (
  id         BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  cls_id     VARCHAR(32) NOT NULL,
  level      VARCHAR(8)  NULL COMMENT 'A/B 红字等级',
  title      VARCHAR(512) NULL,
  content    TEXT        NULL,
  ts         DATETIME    NULL,
  url        VARCHAR(512) NULL,
  recommend  TINYINT     NULL,
  source     VARCHAR(16) NOT NULL DEFAULT 'cls',
  created_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uk_cls (cls_id),
  KEY idx_ts (ts)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;
-- ===================== G. 衍生品（RT/SC） =====================
CREATE TABLE IF NOT EXISTS t_futures_contract (
  id            BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  contract_code VARCHAR(32) NOT NULL,
  variety       VARCHAR(16) NULL,
  name          VARCHAR(64) NULL,
  exchange      VARCHAR(16) NULL,
  multiplier    DECIMAL(14,4) NULL COMMENT '合约乘数',
  trade_unit    VARCHAR(16) NULL,
  ctype         VARCHAR(16) NULL COMMENT 'main/secondary/continuous/variety',
  source        VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_fc (contract_code, ctype)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_futures_daily (
  id            BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date    DATE        NOT NULL,
  contract_code VARCHAR(32) NOT NULL,
  period        VARCHAR(8)  NOT NULL DEFAULT '1d',
  open          DECIMAL(14,4) NULL,
  high          DECIMAL(14,4) NULL,
  low           DECIMAL(14,4) NULL,
  close         DECIMAL(14,4) NULL,
  volume        BIGINT      NULL,
  open_interest BIGINT      NULL,
  source        VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_fd (trade_date, contract_code, period)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_futures_position (
  id            BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date    DATE        NOT NULL,
  contract_code VARCHAR(32) NOT NULL,
  company       VARCHAR(64) NOT NULL,
  long_pos      BIGINT      NULL,
  short_pos     BIGINT      NULL,
  long_avg      DECIMAL(14,4) NULL,
  short_avg     DECIMAL(14,4) NULL,
  source        VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_fp (trade_date, contract_code, company)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_futures_warehouse (
  id               BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date       DATE        NOT NULL,
  contract_code    VARCHAR(32) NOT NULL,
  warehouse_receipt BIGINT     NULL,
  source           VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at       DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at       DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_fw (trade_date, contract_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_futures_basis (
  id            BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date    DATE        NOT NULL,
  contract_code VARCHAR(32) NOT NULL,
  spot_price    DECIMAL(14,4) NULL,
  futures_price DECIMAL(14,4) NULL,
  basis         DECIMAL(14,4) NULL,
  source        VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_fb (trade_date, contract_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;
CREATE TABLE IF NOT EXISTS t_option_contract (
  id            BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  contract_code VARCHAR(32) NOT NULL,
  variety       VARCHAR(16) NULL,
  name          VARCHAR(64) NULL,
  opt_type      VARCHAR(8)  NULL COMMENT 'call/put',
  strike        DECIMAL(14,4) NULL,
  expiry        DATE        NULL,
  source        VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_oc (contract_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_option_daily (
  id            BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date    DATE        NOT NULL,
  contract_code VARCHAR(32) NOT NULL,
  open          DECIMAL(14,4) NULL,
  high          DECIMAL(14,4) NULL,
  low           DECIMAL(14,4) NULL,
  close         DECIMAL(14,4) NULL,
  volume        BIGINT      NULL,
  open_interest BIGINT      NULL,
  source        VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_od (trade_date, contract_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

-- ===================== H. 基金（SC/PR） =====================
CREATE TABLE IF NOT EXISTS t_fund_profile (
  id            BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  fund_code     VARCHAR(16) NOT NULL,
  name          VARCHAR(128) NULL,
  company_id    VARCHAR(32) NULL,
  company_name  VARCHAR(128) NULL,
  manager_id    VARCHAR(32) NULL,
  manager_name  VARCHAR(64) NULL,
  fund_type     VARCHAR(32) NULL,
  establish_date DATE       NULL,
  scale         DECIMAL(20,4) NULL,
  detail_json   TEXT        NULL,
  source        VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_fund (fund_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_fund_nav (
  id           BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  fund_code    VARCHAR(16) NOT NULL,
  nav_date     DATE        NOT NULL,
  nav          DECIMAL(14,6) NULL,
  acc_nav      DECIMAL(14,6) NULL,
  cum_nav      DECIMAL(14,6) NULL,
  daily_return DECIMAL(10,4) NULL,
  source       VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at   DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at   DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_nav (fund_code, nav_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_fund_holding (
  id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  fund_code   VARCHAR(16) NOT NULL,
  report_date DATE        NOT NULL,
  stock_code  VARCHAR(10) NOT NULL,
  stock_name  VARCHAR(64) NULL,
  hold_ratio  DECIMAL(10,4) NULL,
  hold_shares BIGINT      NULL,
  hold_value  DECIMAL(20,2) NULL,
  source      VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_fh (fund_code, report_date, stock_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_fund_flow (
  id         BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  fund_code  VARCHAR(16) NOT NULL,
  trade_date DATE        NOT NULL,
  flow_type  VARCHAR(24) NOT NULL COMMENT 'new_found/etf_share/qdii',
  value      DECIMAL(20,4) NULL,
  source     VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_fflow (fund_code, trade_date, flow_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;
-- ===================== I. 宏观（ST/SC） =====================
CREATE TABLE IF NOT EXISTS t_macro_indicator (
  id           BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  indicator    VARCHAR(48) NOT NULL COMMENT 'PMI/PPI/GDP/LPR/M1/M2/TSF...',
  period       VARCHAR(16) NOT NULL COMMENT '统计期 e.g. 2026-01',
  value        DECIMAL(20,6) NULL,
  unit         VARCHAR(16) NULL,
  release_date DATE        NULL,
  source       VARCHAR(16) NOT NULL DEFAULT 'akshare',
  created_at   DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at   DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_macro (indicator, period)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_rate_fx (
  id         BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  item       VARCHAR(32) NOT NULL COMMENT 'us10y/us2y/cny/fr007/shibor',
  trade_date DATE        NOT NULL,
  value      DECIMAL(20,6) NULL,
  unit       VARCHAR(16) NULL,
  source     VARCHAR(16) NOT NULL DEFAULT 'akshare',
  created_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_rate (item, trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_qvix (
  id         BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date DATE        NOT NULL,
  etf_type   VARCHAR(16) NOT NULL COMMENT '50etf/300etf/1000etf',
  close      DECIMAL(10,4) NULL,
  source     VARCHAR(16) NOT NULL DEFAULT 'akshare',
  created_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_qvix (trade_date, etf_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_margin (
  id         BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date DATE        NOT NULL,
  market     VARCHAR(8)  NOT NULL COMMENT 'sh/sz',
  balance    DECIMAL(20,2) NULL,
  buy        DECIMAL(20,2) NULL,
  repay      DECIMAL(20,2) NULL,
  source     VARCHAR(16) NOT NULL DEFAULT 'akshare',
  created_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_margin (trade_date, market)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

-- ===================== J. 取数状态机（核心） =====================
CREATE TABLE IF NOT EXISTS t_chain_member (
  id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  chain       VARCHAR(32) NOT NULL,
  layer       VARCHAR(64) NULL,
  seg         VARCHAR(64) NULL,
  code        VARCHAR(10) NOT NULL,
  name        VARCHAR(32) NULL,
  role        VARCHAR(64) NULL,
  source      VARCHAR(16) NOT NULL DEFAULT 'config',
  created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_chain_member (chain, code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS t_chain_daily (
  id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date  DATE NOT NULL,
  chain       VARCHAR(32) NOT NULL,
  code        VARCHAR(10) NOT NULL,
  name        VARCHAR(32) NULL,
  status      VARCHAR(8)  NULL COMMENT '涨停/炸板/跌停/—',
  pct         DECIMAL(8,3) NULL,
  boards      INT NULL,
  seal_money  DECIMAL(20,2) NULL,
  layer       VARCHAR(64) NULL,
  seg         VARCHAR(64) NULL,
  source      VARCHAR(16) NOT NULL DEFAULT 'ths',
  created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_chain_daily (trade_date, chain, code),
  KEY idx_chain_date (chain, trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS t_fetch_task (
  id            BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date    DATE        NOT NULL,
  data_item     VARCHAR(32) NOT NULL COMMENT 'limit_up_pool/dragon_tiger/news_flash...',
  status        VARCHAR(16) NOT NULL DEFAULT 'pending' COMMENT 'pending/probing/fetched/missing/unavailable',
  source        VARCHAR(16) NULL,
  error_code    INT         NULL COMMENT '3002未就绪/3001不存在/1003越界',
  retry_count   INT         NOT NULL DEFAULT 0,
  next_probe_at DATETIME    NULL,
  fetched_at    DATETIME    NULL,
  data_version  VARCHAR(32) NULL,
  created_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_task (trade_date, data_item),
  KEY idx_status (status, next_probe_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;

CREATE TABLE IF NOT EXISTS t_fetch_log (
  id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  trade_date  DATE        NOT NULL,
  data_item   VARCHAR(32) NOT NULL,
  status      VARCHAR(16) NOT NULL,
  source      VARCHAR(16) NULL,
  error_code  INT         NULL,
  message     VARCHAR(512) NULL,
  rows_count  INT         NULL,
  created_at  DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  KEY idx_item (trade_date, data_item)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 ROW_FORMAT=DYNAMIC;
-- [END-SCHEMA]

