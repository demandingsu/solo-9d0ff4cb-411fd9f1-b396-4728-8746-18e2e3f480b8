"""初始化 schema 并写入演示连载数据（幂等：已有作品则跳过）。

运行：python -m app.seed
"""
from __future__ import annotations

import os
from pathlib import Path

from .db import connect, init_db
from . import services

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB = str(BASE_DIR / "data" / "serial.db")

# 自测脚本会引用这些标记串来断言“正文是否被下发”
MARKERS = {
    "su_p1": "SU_P1_OPEN_MARKER",
    "su_p2": "SU_P2_LETTER_MARKER",
    "su_p3": "SU_P3_FIRE_MARKER",
    "su_p4": "SU_P4_BIRTH_MARKER",
    "su_p5": "SU_P5_FINAL_MARKER",
    "lw_p1": "LW_P1_OPEN_MARKER",
    "lw_p2": "LW_P2_TRAITOR_MARKER",
    "lw_p3": "LW_P3_MASK_MARKER",
}

DEMO_WORK = {
    "slug": "wugang",
    "title": "雾港分支纪事",
    "tagline": "雾港多线分支连载 · 人物小传按读者实际读到的情节逐段解锁",
    "description": "一座终年大雾的港口城市，一封匿名信，一本账册，和两个各怀秘密的人。",
}

PLOTS = [
    ("letter", "匿名信抵达", "苏衡在报馆收到盖着钟楼火漆的匿名信。"),
    ("mask", "钟楼面具人", "钟楼顶上出现戴乌鸦面具的人，留下半枚铜钥匙。"),
    ("fire", "码头大火", "雾港三号仓库起火，账册被人抢先转移。"),
    ("traitor", "林晚的内线身份", "林晚实为警备司安插在《潮声报》的内线。"),
    ("ledger", "灯塔地下室账册", "灯塔地下室藏着记录走私与分红的黑皮账册。"),
    ("birth", "苏衡的港督之子身世", "苏衡是已故港督苏振邦从未承认的儿子。"),
]

CHAPTERS = [
    {
        "slug": "ch1",
        "title": "第一章 雾港来信",
        "versions": [
            {
                "version_no": 1,
                "label": "初版",
                "change_note": "首发版本。",
                "plots": ["letter", "mask"],
                "body": (
                    "雾港的雾总是从海上来。苏衡到《潮声报》时，信箱里躺着一封没有署名的信，"
                    "火漆印是一座钟楼。\n"
                    "信里只有一行字：「钟响十三下时，别相信戴面具的人。」\n"
                    "当夜钟楼真的响了十三下。他抬头，看见乌鸦面具在钟架后一闪而过，"
                    "半枚铜钥匙从栏杆间无声落下。"
                ),
            },
            {
                "version_no": 2,
                "label": "作者修订版",
                "change_note": "作者换版：补写码头大火段落，新增揭晓情节「码头大火」。",
                "plots": ["letter", "mask", "fire"],
                "body": (
                    "雾港的雾总是从海上来。苏衡到《潮声报》时，信箱里躺着一封没有署名的信，"
                    "火漆印是一座钟楼。\n"
                    "信里只有一行字：「钟响十三下时，别相信戴面具的人。」\n"
                    "当夜钟楼真的响了十三下。他抬头，看见乌鸦面具在钟架后一闪而过，"
                    "半枚铜钥匙从栏杆间无声落下。\n"
                    "钟响之后，码头方向红光冲天。三号仓库在一刻钟内烧得只剩框架，"
                    "消防船赶到时，账房先生却支支吾吾，说库里根本没有存货。\n"
                    "苏衡在灰烬边捡到一枚未烧尽的铜纽扣，背面刻着警备司的徽记。"
                ),
            },
        ],
    },
    {
        "slug": "ch2",
        "title": "第二章 钟楼夜话",
        "versions": [
            {
                "version_no": 1,
                "label": "初版",
                "change_note": "首发版本。",
                "plots": ["mask", "traitor"],
                "body": (
                    "苏衡带着半枚铜钥匙再上钟楼，钟楼下的密室里，乌鸦面具已经在等他。\n"
                    "面具人摘下头套，露出的却是警备司行动队长赵铎的脸。\n"
                    "林晚把苏衡拉到一旁的阴影里，低声承认：她是警备司安插在报馆的内线，"
                    "三年来每篇稿样都先经过她的手。她卷起袖口，手腕上是警备司的刺青。"
                ),
            },
            {
                "version_no": 2,
                "label": "扩写版",
                "change_note": "换版扩写：赵铎醉后失言，新增揭晓「灯塔地下室账册」。",
                "plots": ["mask", "traitor", "ledger"],
                "body": (
                    "苏衡带着半枚铜钥匙再上钟楼，钟楼下的密室里，乌鸦面具已经在等他。\n"
                    "面具人摘下头套，露出的却是警备司行动队长赵铎的脸。\n"
                    "林晚把苏衡拉到一旁的阴影里，低声承认：她是警备司安插在报馆的内线，"
                    "三年来每篇稿样都先经过她的手。她卷起袖口，手腕上是警备司的刺青。\n"
                    "赵铎喝醉了，拍着桌子笑：「你们抢那半枚钥匙有什么用？真正的名单"
                    "不在警备司，在灯塔地下室的账册里——可惜你们找不到门。」"
                ),
            },
        ],
    },
    {
        "slug": "ch3",
        "title": "第三章 灯塔账册",
        "versions": [
            {
                "version_no": 1,
                "label": "初版",
                "change_note": "首发版本。",
                "plots": ["ledger", "birth"],
                "body": (
                    "苏衡与林晚把各自的半枚月牙钥匙拼在一起，灯塔底层的暗门缓缓打开。\n"
                    "地下室里，煤油灯照着一本黑皮账册：走私名单、警备司分红、"
                    "还有二十年前港督苏振邦的亲笔签字。\n"
                    "账册夹层掉出一张泛黄的出生证明——苏衡的母亲曾是港督府的女佣，"
                    "而他自己，是苏振邦从未承认的儿子。"
                ),
            },
        ],
    },
]

CHARACTERS = [
    {
        "slug": "su-heng",
        "name": "苏衡",
        "role": "《潮声报》实习记者 · 主角",
        "summary": "因一封匿名信被卷入雾港旧案的年轻记者。",
        "paragraphs": [
            {
                "req": [],
                "body": (
                    f"苏衡，二十六岁，雾港《潮声报》实习记者。父亲早逝，母亲在码头洗衣为生，"
                    f"他靠夜校读完新闻系，第一篇见报稿是《雾港的雾从哪里来》。{MARKERS['su_p1']}"
                ),
            },
            {
                "req": ["letter"],
                "body": (
                    f"那封钟楼火漆的匿名信把他从跑社会新闻的日常里拽了出来。他这才意识到，"
                    f"雾港近年的失踪案与二十年前港督府的旧案彼此勾连。{MARKERS['su_p2']}"
                ),
            },
            {
                "req": ["fire"],
                "body": (
                    f"码头大火那晚，他冒险冲进三号仓库，抢出半本烧残的出货单；"
                    f"灰烬里那枚警备司铜纽扣让他确信，火不是意外，是有人在销毁账册。"
                    f"{MARKERS['su_p3']}"
                ),
            },
            {
                "req": ["birth"],
                "body": (
                    f"出生证明上的名字让他整夜未眠：他是前任港督苏振邦的私生子。"
                    f"他追查真相，一半是记者的本分，一半是想知道自己究竟是谁。{MARKERS['su_p4']}"
                ),
            },
            {
                "req": ["traitor", "ledger"],
                "body": (
                    f"当林晚的内线身份与灯塔账册同时摆在眼前，苏衡终于明白：父亲当年的"
                    f"「意外」身亡，是因为账册记录了警备司与走私集团的交易。他把账册公之于众，"
                    f"雾港的雾，终于散了。{MARKERS['su_p5']}"
                ),
            },
        ],
    },
    {
        "slug": "lin-wan",
        "name": "林晚",
        "role": "《潮声报》资深编辑 · 警备司内线",
        "summary": "苏衡的带教编辑，温柔、严格，也藏着另一重身份。",
        "paragraphs": [
            {
                "req": [],
                "body": (
                    f"林晚，二十九岁，《潮声报》资深编辑，苏衡入职后的带教老师。"
                    f"她审稿极严，却总在苏衡被退稿时，悄悄把稿子改成能发表的样子。"
                    f"{MARKERS['lw_p1']}"
                ),
            },
            {
                "req": ["traitor"],
                "body": (
                    f"她的真实身份是警备司行动队安插在报馆的内线，三年来负责盯梢记者、"
                    f"审查稿样。向苏衡承认这一点时，她把带刺青的手腕摊在灯下，没有辩解。"
                    f"{MARKERS['lw_p2']}"
                ),
            },
            {
                "req": ["mask"],
                "body": (
                    f"钟楼密室里，她认出乌鸦面具下的赵铎——那是她名义上的上线。"
                    f"她选择把另一半月牙钥匙交给苏衡，等于背叛了自己服务三年的组织。"
                    f"{MARKERS['lw_p3']}"
                ),
            },
        ],
    },
]


def seed_demo(db) -> dict:
    """写入演示数据。数据库已有任何作品时直接返回现状摘要。"""
    existing = db.execute("SELECT COUNT(*) AS n FROM works").fetchone()["n"]
    if existing:
        return {"seeded": False, "works": existing}

    work_id = services.create_work(db, **DEMO_WORK)

    plot_id_by_key: dict[str, int] = {}
    for key, label, desc in PLOTS:
        plot_id_by_key[key] = services.create_plot(db, work_id, key, label, desc)

    version_id_by_key: dict[str, int] = {}
    for chapter_data in CHAPTERS:
        chapter_id = services.create_chapter(
            db, work_id, title=chapter_data["title"], slug=chapter_data["slug"]
        )
        for version_data in chapter_data["versions"]:
            version_id = services.add_chapter_version(
                db,
                chapter_id,
                body=version_data["body"],
                label=version_data["label"],
                change_note=version_data["change_note"],
                plot_ids=[plot_id_by_key[k] for k in version_data["plots"]],
                title=chapter_data["title"],
            )
            version_id_by_key[f"{chapter_data['slug']}::v{version_data['version_no']}"] = version_id

    character_id_by_slug: dict[str, int] = {}
    for char_data in CHARACTERS:
        character_id = services.create_character(
            db,
            work_id,
            name=char_data["name"],
            slug=char_data["slug"],
            role=char_data["role"],
            summary=char_data["summary"],
        )
        services.save_bio_revision(
            db,
            character_id,
            paragraphs=[
                {
                    "body": p["body"],
                    "requirement_plot_ids": [plot_id_by_key[k] for k in p["req"]],
                }
                for p in char_data["paragraphs"]
            ],
            note="初始小传版本",
        )
        character_id_by_slug[char_data["slug"]] = character_id

    return {
        "seeded": True,
        "work_id": work_id,
        "plot_ids": plot_id_by_key,
        "version_ids": version_id_by_key,
        "character_ids": character_id_by_slug,
    }


def bootstrap(db_path: str | None = None) -> dict:
    """建表 + 种子，供容器入口与命令行使用。"""
    path = db_path or os.environ.get("DATABASE_PATH") or DEFAULT_DB
    init_db(path)
    db = connect(path)
    try:
        return seed_demo(db)
    finally:
        db.close()


if __name__ == "__main__":
    result = bootstrap()
    print(f"[seed] done: {result}")
