-- 分支连载平台 SQLite schema
-- 章节按“章”组织，每章可有多个“版本”；每个版本标明它揭晓的情节。
-- 已读记录精确到“读者 + 实际打开的章节版本”。

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS works (
    id          INTEGER PRIMARY KEY,
    slug        TEXT NOT NULL UNIQUE,
    title       TEXT NOT NULL,
    tagline     TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 情节（可被章节版本揭晓、可作为小传段落的前情）
CREATE TABLE IF NOT EXISTS plot_points (
    id          INTEGER PRIMARY KEY,
    work_id     INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    key         TEXT NOT NULL,
    label       TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    UNIQUE (work_id, key)
);

CREATE TABLE IF NOT EXISTS chapters (
    id                  INTEGER PRIMARY KEY,
    work_id             INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    slug                TEXT NOT NULL,
    title               TEXT NOT NULL,
    ord                 INTEGER NOT NULL DEFAULT 0,
    current_version_id  INTEGER,
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (work_id, slug)
);

-- 章节版本：作者换版后旧版本行保留，旧分享页仍可访问、仍可登记已读。
-- retracted_at 非空表示编辑已撤下该误发版本：行与历史已读记录保留，
-- 原版本页/分享页改为撤下提示，正文不再下发，也不再接受新的已读登记。
CREATE TABLE IF NOT EXISTS chapter_versions (
    id            INTEGER PRIMARY KEY,
    chapter_id    INTEGER NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    version_no    INTEGER NOT NULL,
    label         TEXT NOT NULL DEFAULT '',
    title         TEXT NOT NULL,
    body          TEXT NOT NULL DEFAULT '',
    change_note   TEXT NOT NULL DEFAULT '',
    retracted_at  TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (chapter_id, version_no)
);

-- 编辑标明：某一章节版本揭晓了哪些情节（多对多）
CREATE TABLE IF NOT EXISTS chapter_version_plots (
    chapter_version_id INTEGER NOT NULL REFERENCES chapter_versions(id) ON DELETE CASCADE,
    plot_id            INTEGER NOT NULL REFERENCES plot_points(id) ON DELETE CASCADE,
    PRIMARY KEY (chapter_version_id, plot_id)
);

-- 读者以浏览器持久 cookie 标识（不做账号体系；分享链接按打开者本人进度判断）
CREATE TABLE IF NOT EXISTS readers (
    id         INTEGER PRIMARY KEY,
    cookie_id  TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 已读记录：一行 = 某读者把某个“具体章节版本”点成已读
CREATE TABLE IF NOT EXISTS read_records (
    id                 INTEGER PRIMARY KEY,
    reader_id          INTEGER NOT NULL REFERENCES readers(id) ON DELETE CASCADE,
    chapter_version_id INTEGER NOT NULL REFERENCES chapter_versions(id) ON DELETE CASCADE,
    created_at         TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (reader_id, chapter_version_id)
);

CREATE TABLE IF NOT EXISTS characters (
    id                    INTEGER PRIMARY KEY,
    work_id               INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    slug                  TEXT NOT NULL,
    name                  TEXT NOT NULL,
    role                  TEXT NOT NULL DEFAULT '',
    summary               TEXT NOT NULL DEFAULT '',
    ord                   INTEGER NOT NULL DEFAULT 0,
    current_revision_id   INTEGER,
    created_at            TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (work_id, slug)
);

-- 小传修订：每次编辑保存生成一个新版本快照（正文 + 披露条件一起切换）
CREATE TABLE IF NOT EXISTS bio_revisions (
    id           INTEGER PRIMARY KEY,
    character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    revision_no  INTEGER NOT NULL,
    note         TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (character_id, revision_no)
);

CREATE TABLE IF NOT EXISTS bio_paragraphs (
    id          INTEGER PRIMARY KEY,
    revision_id INTEGER NOT NULL REFERENCES bio_revisions(id) ON DELETE CASCADE,
    ord         INTEGER NOT NULL,
    body        TEXT NOT NULL,
    UNIQUE (revision_id, ord)
);

-- 逐段设定的所需前情：该段全部情节都已读才满足
CREATE TABLE IF NOT EXISTS bio_paragraph_requirements (
    paragraph_id INTEGER NOT NULL REFERENCES bio_paragraphs(id) ON DELETE CASCADE,
    plot_id      INTEGER NOT NULL REFERENCES plot_points(id) ON DELETE CASCADE,
    PRIMARY KEY (paragraph_id, plot_id)
);

CREATE INDEX IF NOT EXISTS idx_plot_work          ON plot_points(work_id);
CREATE INDEX IF NOT EXISTS idx_chapter_work      ON chapters(work_id);
CREATE INDEX IF NOT EXISTS idx_cv_chapter        ON chapter_versions(chapter_id);
CREATE INDEX IF NOT EXISTS idx_cv_readable       ON chapter_versions(chapter_id, retracted_at, version_no DESC);
CREATE INDEX IF NOT EXISTS idx_cvp_plot           ON chapter_version_plots(plot_id);
CREATE INDEX IF NOT EXISTS idx_rr_reader          ON read_records(reader_id);
CREATE INDEX IF NOT EXISTS idx_rr_version         ON read_records(chapter_version_id);
CREATE INDEX IF NOT EXISTS idx_character_work     ON characters(work_id);
CREATE INDEX IF NOT EXISTS idx_br_character       ON bio_revisions(character_id);
CREATE INDEX IF NOT EXISTS idx_bp_revision        ON bio_paragraphs(revision_id);
CREATE INDEX IF NOT EXISTS idx_bpr_plot           ON bio_paragraph_requirements(plot_id);
