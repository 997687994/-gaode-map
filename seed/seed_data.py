# -*- coding: utf-8 -*-
r"""
智能地图 · 种子数据（郑州精标版 v1.1）
依据：memory/01_数据字典.md（表/字段/枚举）、memory/03_数据源与合规.md（17 条真实来源 + 录入规范）

用法：
    py -3 seed\seed_data.py            # 幂等 upsert：可反复执行，已回填的坐标不会被覆盖
    py -3 seed\seed_data.py --reset    # 先清空 11 张表再写入（会丢掉已回填的坐标）

铁律落实：
  · 每条 school / residence / catchment / link_clue 都挂 source_id，无 NULL；
  · 坐标一律 NULL + geocode_status='missing'，坐标由 scripts\geocode_backfill.py 回填，本文件禁止估算；
  · 划片原文逐字保留（含"只含/不含某某"这类限定语），限定语同时落到 units_json 与 exception 线索；
  · 住宅只是点位，不含价格/在售字段（表结构里就没有）。
"""
import json
import sys

import pymysql

DSN = dict(host="127.0.0.1", port=3306, user="root", password="123456",
           database="smap_v1", charset="utf8mb4", autocommit=False)

CITY_ID = 1

# ================================================================
# 0. 出处（id 1~18 与 memory/03_数据源与合规.md 第1节逐条对应，无自造来源）
# (id, title, publisher, url, year, kind, credibility, note)
# ================================================================
SOURCES = [
    (1, "郑州市市区2025年义务教育阶段学校招生入学工作实施意见", "郑州市教育局",
     "https://zzedu.net.cn/zzzc/05/30654052.shtml", 2025, "official", 5,
     "免试就近、划片相对稳定、公民同招"),
    (2, "郑州：市区小升初报名时间确定（公办初中以家庭实际住址为准、区中招办分配）", "河南省人民政府门户网站",
     "https://m.henan.gov.cn/2025/06-03/3164813.html", 2025, "official", 5,
     "小学毕业生在毕业小学报名，以家庭实际住址为准"),
    (3, "11.57万人参加郑州小升初就近分配（含分配生待遇说明）", "郑州市教育局通稿（腾讯新闻转载）",
     "https://view.inews.qq.com/a/20250822A05QSQ00", 2025, "official", 4,
     "未按划片入学或择校不享受分配生待遇"),
    (4, "2025年郑州市金水区外国语小学招生范围及入学报名须知", "郑州市金水区外国语小学",
     "https://m.zz.bendibao.com/edu/144708.shtm", 2025, "official", 5,
     "招生辖区示意图：生产路1号院、丰乐路24/25/26/27/30号、南丰街5~10号…"),
    (5, "2025年郑州市金水区沙口路小学招生范围新生入学报名须知", "郑州市金水区沙口路小学",
     "https://m.zz.bendibao.com/edu/144763.shtm", 2025, "official", 5,
     "道路围合：北站路以东，南阳路以西，黄河路以南，金水路以北"),
    (6, "金水区各小学入学服务区域所辖社区(楼院)明细", "金水区各校公告汇编",
     "https://shturl.cc/ea55ee1817daddf8fbaa36f6a029ef7a", 2025, "official", 4,
     "纬五路二小、文化路三小、黄河路一小等楼院表格；S1 未取到原文，仅确认校名"),
    (7, "2025年郑州市金水区第二实验小学秋季招生公告（入学服务区域示意图）", "郑州市金水区第二实验小学",
     "https://m.zz.bendibao.com/edu/144367.shtm", 2025, "official", 5,
     "以示意图标注楼院，无文字规则"),
    (8, "2025年郑州市各区部分小学划片范围（含郑东新区、高新区、惠济区多校）", "教育宝（龙门教育）",
     "https://www.jiaoyubao.cn/news/n206774.html", 2025, "media", 3,
     "媒体汇总转载学校公告，划片原文可逐校比对"),
    (9, "366所！郑州：小学入学划片，汇总参考", "大河报·豫视频（河南教育广播整理）",
     "https://news.dahebao.cn/dahe/appcommunity/2202361", 2025, "media", 3,
     "明确声明根据2024年信息整理，仅供参考；正文为图片，S1 未取到逐校名单"),
    (10, "2024年河南郑州重点中小学排名（小学榜）", "无忧考网",
     "https://m.51test.net/show/11116668.html", 2024, "ranking", 2,
     "自媒体整理榜单，非官方；S1 已抓取原文核对 10 条"),
    (11, "2024年河南郑州重点中小学排名（中学榜，实为高中）", "无忧考网",
     "https://m.51test.net/show/11116668.html", 2024, "ranking", 2,
     "同一页面的中学榜：郑州外国语、一中、省实验、四中、十一中、七中…均为高中/完全中学"),
    (12, "郑州TOP10热门公办小学", "今日头条自媒体",
     "https://m.toutiao.com/group/7647726848973029924/", 2026, "ranking", 1,
     "另一口径描述型榜单，与无忧考网名次冲突；S1 未取到原文，暂不入库"),
    (13, "郑州市辖区小学排名", "华律网",
     "https://m.66law.cn/laws/870266.aspx", 2025, "ranking", 1,
     "第三口径，与前两份名次冲突；S1 未取到原文，暂不入库"),
    (14, "高德开放平台 服务升级与免费配额说明", "高德开放平台",
     "https://lbs.amap.com/upgrade", 2026, "official", 5,
     "免费额度限非商业个人研究，商用需另购许可"),
    (15, "高德 JS API 2.0 安全密钥（securityJsCode）强制要求", "高德开放平台",
     "https://lbs.amap.com/api/javascript-api-v2/guide/abc/jscode", 2025, "official", 5,
     "2021-12 后申请的 JS Key 必须配安全密钥"),
    (16, "高德 POI 分类码对照（小学 141203 / 中学 141202 / 住宅区 120300）", "高德开放平台（poi86 对照）",
     "https://poi86.com/poi/amap/type.html", 2026, "official", 4,
     "初中名单的检索口径来源（本机无 Web 服务 Key，POI 未实际检索）"),
    (17, "高德 Web 服务 API v5 关键字搜索参数说明", "高德开放平台",
     "https://lbs.amap.com/api/webservice/guide/api-advanced/newpoisearch", 2026, "official", 5,
     "page_size ≤ 25、city_limit、region；配额 5000 次/月"),
    (18, "2025年郑州市市区普通初中招生计划（公办初中名单与计划班数）", "郑州市教育局",
     "http://www.shturl.cc/36cba00f116f8fc1773b6067a8673123", 2025, "official", 4,
     "PDF 镜像，权威性略低于教育局官网原文；官方招生计划名单，按计划班数排列，不是排名。"
     "S1 实测该短链当前已失效，名单与班数未能取到，仅按 S0 指定口径入库，待补原文"),
]

# ================================================================
# 1. 学校
# (id, name, short_name, level, nature, district, address, source_id, data_year, remark)
# ================================================================
SCHOOLS = [
    # —— 小学：民间榜单口径的十强（来源 10，S1 已抓原文核对）——
    (1, "河南省实验小学", "省实验", "primary", "public", "金水区", None, 10, 2024, "榜单口径校名；省教育厅直属"),
    (2, "郑州市文化路第一小学", "文化路一小", "primary", "public", "金水区", None, 10, 2024, "榜单口径校名"),
    (3, "郑州市纬五路第一小学", "纬五路一小", "primary", "public", "金水区", None, 10, 2024, "榜单口径校名"),
    (4, "郑州市伊河路小学", "伊河路小学", "primary", "public", "中原区", None, 10, 2024, "榜单口径校名"),
    (5, "郑州市互助路小学", "互助路小学", "primary", "public", "中原区", None, 10, 2024, "多校区"),
    (6, "郑州市伏牛路小学", "伏牛路小学", "primary", "public", "中原区", None, 10, 2024, "含北校区"),
    (7, "郑州市建设路第二小学", "建设路二小", "primary", "public", "中原区", None, 10, 2024, "榜单口径校名"),
    (9, "郑州市优胜路小学", "优胜路小学", "primary", "public", "金水区", None, 10, 2024, "榜单口径校名"),
    (10, "郑州市农科路小学", "农科路小学", "primary", "public", "金水区", None, 10, 2024, "榜单口径校名"),
    # —— 小学：有官方/媒体划片原文的 ——
    (8, "郑州市郑东新区聚源路小学", "聚源路小学", "primary", "public", "郑东新区", None, 8, 2025,
     "教育集团聚源校区，道路围合型划片"),
    (11, "郑州市金水区沙口路小学", "沙口路小学", "primary", "public", "金水区", None, 5, 2025, "道路围合型划片"),
    (12, "郑州市金水区外国语小学", "金水外国语小学", "primary", "public", "金水区", None, 4, 2025,
     "楼院门牌型划片；示意图标注“金水区外国语小学（在建）”"),
    (13, "郑州市金水区第二实验小学", "金水二实小", "primary", "public", "金水区", None, 7, 2025, "仅公布入学服务区域示意图"),
    (14, "郑州市金水区纬五路第二小学", "纬五路二小", "primary", "public", "金水区", None, 6, 2025,
     "来源明细表未取到原文，划片暂不入库，待核"),
    (15, "郑州惠济区实验小学", "惠济区实验小学", "primary", "public", "惠济区", None, 8, 2025, "社区+楼院型划片"),
    (16, "郑州惠济区南阳小学", "惠济区南阳小学", "primary", "public", "惠济区", None, 8, 2025, "社区+楼院型划片"),
    (17, "郑州市二七区艺术小学", "二七区艺术小学", "primary", "public", "二七区", None, 8, 2025, "道路围合型划片"),
    (18, "郑州市郑东新区康平小学", "康平小学", "primary", "public", "郑东新区", None, 8, 2025, "道路围合型划片"),
    (19, "郑州市郑东新区蒲公英小学", "蒲公英小学", "primary", "public", "郑东新区", None, 8, 2025,
     "道路围合 + 指定楼号（绿地新里花园二期6号楼）"),
    (20, "郑州市郑东新区众意路小学", "众意路小学", "primary", "public", "郑东新区", None, 8, 2025, "道路围合 + 小区名单"),
    (21, "郑州中学附属小学（桂花街校区）", "郑中附小桂花街", "primary", "public", "高新区", None, 8, 2025, "按校区单列"),
    (22, "郑州中学附属小学（玉兰街校区）", "郑中附小玉兰街", "primary", "public", "高新区", None, 8, 2025, "按校区单列"),
    # —— 初中：10 所（来源 18 官方招生计划名单；初中无公开对口小区清单）——
    (31, "河南省实验中学", "省实验中学", "junior", "public", "金水区", None, 18, 2025,
     "完全中学，含高中部；初中划片无公开口径；待以教育局官网原文核对"),
    (32, "河南省第二实验中学", "省第二实验中学", "junior", "public", "金水区", None, 18, 2025,
     "完全中学；待以教育局官网原文核对"),
    (33, "郑州市第八中学", "郑州八中", "junior", "public", "金水区", None, 18, 2025, "公办初中；待以教育局官网原文核对"),
    (34, "郑州市第七中学", "郑州七中", "junior", "public", "金水区", None, 18, 2025, "完全中学；待以教育局官网原文核对"),
    (35, "郑州市第四十七中学", "郑州47中", "junior", "public", "金水区", None, 18, 2025, "完全中学；待以教育局官网原文核对"),
    (36, "郑州回民中学", "回民中学", "junior", "public", "金水区", None, 18, 2025, "完全中学；待以教育局官网原文核对"),
    (37, "郑州外国语中学", "郑外初中部", "junior", "public", "中原区", None, 18, 2025,
     "外语特色学校，另有推荐生制度；待以教育局官网原文核对"),
    (38, "郑州市第二初级中学", "郑州二中初中部", "junior", "public", "二七区", None, 18, 2025, "公办初中；待以教育局官网原文核对"),
    (39, "郑州市第四初级中学", "郑州四中初中部", "junior", "public", "二七区", None, 18, 2025, "公办初中；待以教育局官网原文核对"),
    (40, "郑州市第五十七中学", "郑州五十七中", "junior", "public", "二七区", None, 18, 2025,
     "公办初中，另有东/南校区；待以教育局官网原文核对"),
]

# ================================================================
# 2. 住宅点位（只做距离测算，不含价格/在售）
# (id, name, district, address, source_id, remark)
# ================================================================
RES = [
    # —— 金水区外国语小学 2025 招生辖区示意图内的楼院（来源 4，逐条对应图中文字框）——
    (1, "生产路1号院", "金水区", "生产路", 4, None),
    (2, "生产路4号院（文坛家属院/寺坡4号院）", "金水区", "生产路", 4, None),
    (3, "生产路16号院（盐业局家属院）", "金水区", "生产路", 4, None),
    (4, "丰乐路24号院（法院家属院）", "金水区", "丰乐路", 4, None),
    (5, "南丰街5、6、9、10号", "金水区", "南丰街", 4, "原文并列多个门牌，合并为一个点位"),
    (6, "南丰街1、2、3、4号", "金水区", "南丰街", 4, "原文并列多个门牌，合并为一个点位"),
    (7, "南阳路38号（太极公馆）", "金水区", "南阳路", 4, None),
    (8, "南阳路41号（豫馨苑）", "金水区", "南阳路", 4, None),
    (9, "南阳路42号（郑州百文）", "金水区", "南阳路", 4, None),
    (10, "南阳路46号（雅美佳）", "金水区", "南阳路", 4, None),
    (11, "丰乐路25号", "金水区", "丰乐路", 4, None),
    (12, "丰乐路26号", "金水区", "丰乐路", 4, None),
    (13, "丰乐路27号院", "金水区", "丰乐路", 4, None),
    (14, "丰乐路30号", "金水区", "丰乐路", 4, None),
    (15, "东二街1-21号（郑纺机家属院）", "金水区", "东二街", 4, None),
    (16, "黄河路230号（蔬菜公司）", "金水区", "黄河路", 4, None),
    (17, "南阳路15号院（郑纺机家属院）", "金水区", "南阳路", 4, None),
    (18, "南阳路17、18、19号楼（东一街郑纺机家属院）", "金水区", "南阳路", 4, None),
    (19, "岗杜北街6号", "金水区", "岗杜北街", 4, None),
    (20, "岗杜北街8号", "金水区", "岗杜北街", 4, None),
    (21, "海滩街127号院（日化厂家属院）", "金水区", "海滩街", 4, None),
    (22, "海滩街平房1—140号", "金水区", "海滩街", 4, None),
    # —— 郑东新区众意路小学 2025 划片范围内小区（来源 8）——
    (23, "绿城百合", "郑东新区", None, 8, None),
    (24, "和谐小区", "郑东新区", None, 8, None),
    (25, "祥和花园", "郑东新区", None, 8, None),
    (26, "北大花园", "郑东新区", None, 8, None),
    (27, "紫金苑", "郑东新区", None, 8, None),
    (28, "古德佳苑", "郑东新区", None, 8, None),
    (29, "联盟新城", "郑东新区", None, 8, None),
    (30, "温哥华山庄", "郑东新区", None, 8, None),
    (31, "双河湾", "郑东新区", None, 8, None),
    (32, "中油运河上郡", "郑东新区", None, 8, None),
    (33, "中凯铂宫", "郑东新区", None, 8, None),
    # —— 高新区 郑州中学附属小学 桂花街校区 划片内小区（来源 8）——
    (34, "金色嘉园", "高新区", None, 8, None),
    (35, "快乐一家", "高新区", None, 8, None),
    (36, "阳光馥园", "高新区", None, 8, None),
    (37, "帝苑别墅", "高新区", None, 8, None),
    (38, "五洲华夏村", "高新区", None, 8, None),
    (39, "宏莲花园", "高新区", None, 8, None),
    (40, "文雅青年公寓", "高新区", None, 8, None),
    (41, "玉兰雅庭", "高新区", None, 8, None),
    (42, "菁翠苑", "高新区", None, 8, None),
    (43, "幸福家园", "高新区", None, 8, None),
    # —— 高新区 玉兰街校区 划片内小区（来源 8）——
    (44, "金科城1号院", "高新区", None, 8, None),
    (45, "金科城2号院", "高新区", None, 8, None),
    (46, "瓦屋李新居", "高新区", None, 8, None),
    (47, "美景菩提", "高新区", None, 8, None),
    (48, "谦祥云栖", "高新区", None, 8, None),
    # —— 楼号例外的示范点位（来源 8：蒲公英小学仅含6号楼）——
    (49, "绿地新里花园二期", "郑东新区", None, 8, "该小区仅6号楼在蒲公英小学划片内"),
]

# ================================================================
# 3. 划片规则（原文逐字保留；限定语同时进 units_json）
# (school_id, year, rule_type, rule_text, units, source_id, confidence, note)
# ================================================================
CATC = [
    (11, 2025, "road_box", "北站路以东，南阳路以西，黄河路以南，金水路以北", None, 5, "official",
     "原文为四条道路围合，未给出楼院明细"),
    (12, 2025, "community_units", "详见《金水区外国语小学招生辖区图》，按楼院门牌划定（生产路、丰乐路、南丰街、南阳路、东二街、黄河路、岗杜北街、海滩街沿线）",
     [{"community": "生产路1号院", "buildings": "全部", "exclude": None, "note": None},
      {"community": "生产路4号院", "buildings": "全部", "exclude": None, "note": "文坛家属院/寺坡4号院"},
      {"community": "生产路16号院", "buildings": "全部", "exclude": None, "note": "盐业局家属院"},
      {"community": "丰乐路24号院", "buildings": "全部", "exclude": None, "note": "法院家属院"},
      {"community": "南丰街10、9、6、5号", "buildings": "全部", "exclude": None, "note": None},
      {"community": "南丰街1、2、3、4号", "buildings": "全部", "exclude": None, "note": None},
      {"community": "南阳路38号", "buildings": "全部", "exclude": None, "note": "太极公馆"},
      {"community": "南阳路41号", "buildings": "全部", "exclude": None, "note": "豫馨苑"},
      {"community": "南阳路42号", "buildings": "全部", "exclude": None, "note": "郑州百文"},
      {"community": "南阳路46号", "buildings": "全部", "exclude": None, "note": "雅美佳"},
      {"community": "丰乐路25号", "buildings": "全部", "exclude": None, "note": None},
      {"community": "丰乐路26号", "buildings": "全部", "exclude": None, "note": None},
      {"community": "丰乐路27号院", "buildings": "全部", "exclude": None, "note": None},
      {"community": "丰乐路30号", "buildings": "全部", "exclude": None, "note": None},
      {"community": "东二街1-21号", "buildings": "全部", "exclude": None, "note": "郑纺机家属院"},
      {"community": "黄河路230号", "buildings": "全部", "exclude": None, "note": "蔬菜公司"},
      {"community": "南阳路15号院", "buildings": "全部", "exclude": None, "note": "郑纺机家属院"},
      {"community": "南阳路17、18、19号楼", "buildings": "全部", "exclude": None, "note": "东一街郑纺机家属院"},
      {"community": "岗杜北街6号", "buildings": "全部", "exclude": None, "note": None},
      {"community": "岗杜北街8号", "buildings": "全部", "exclude": None, "note": None},
      {"community": "海滩街127号院", "buildings": "全部", "exclude": None, "note": "日化厂家属院"},
      {"community": "海滩街平房1—140号", "buildings": "全部", "exclude": None, "note": None}],
     4, "official", "示意图另见来源页图片；校区标注“在建”"),
    (13, 2025, "community_units", "见《金水区第二实验小学入学服务区域示意图》：鸿园片区（创科路、鸿苑路、慧科路、鸿宝路）",
     [{"community": "创科路66号", "buildings": "全部", "exclude": None, "note": "鸿园银杏苑"},
      {"community": "鸿苑路66号", "buildings": "全部", "exclude": None, "note": "鸿园梧桐苑"},
      {"community": "鸿苑路69号", "buildings": "全部", "exclude": None, "note": "鸿园玉兰苑一至四期"},
      {"community": "鸿苑路61号", "buildings": "全部", "exclude": None, "note": "清水苑西园/东园"},
      {"community": "慧科路79号", "buildings": "全部", "exclude": None, "note": "鸿园玫瑰园"},
      {"community": "鸿宝路66号", "buildings": "全部", "exclude": None, "note": "鸿宝总部园"},
      {"community": "鸿苑路45号", "buildings": "全部", "exclude": None, "note": "秀水苑"}],
     8, "media", "学校公告为示意图，文本据教育宝转载整理"),
    (8, 2025, "road_box", "中州大道以东、金水东路以南、民生路客文一街以西、商鼎路以北；和聚源路以东、商鼎路以南、七里河以西、商都路以北区域（不含永威翡翠城）",
     None, 8, "media", "原文含排除项“不含永威翡翠城”"),
    (18, 2025, "road_box", "农业南路以东、东风南路以西、康宁街以南、商都路以北的范围区域", None, 8, "media", None),
    (19, 2025, "road_box", "农业南路以东，东风南路以西，商都路以南，陇海路以北；绿地新里花园二期6号楼",
     [{"community": "绿地新里花园二期", "buildings": "仅6号楼", "exclude": "6号楼以外的楼栋", "note": "指定楼号"}],
     8, "media", "道路围合 + 单栋指定"),
    (20, 2025, "road_box", "东至九如路以西，西至中州大道以东，南到龙湖外环南路以北，北到东风路以南（绿城百合、和谐小区、祥和花园、北大花园、紫金苑、古德佳苑、联盟新城、温哥华山庄、双河湾、中油运河上郡、中凯铂宫）",
     None, 8, "media", "道路围合 + 小区名单并列"),
    (15, 2025, "community_units", "毛庄村户籍生；金河社区常住户口居民子女（民安北郡一期、二期、鸣翠苑、房管局家属院）",
     [{"community": "民安北郡一期", "buildings": "全部", "exclude": None, "note": None},
      {"community": "民安北郡二期", "buildings": "全部", "exclude": None, "note": None},
      {"community": "鸣翠苑", "buildings": "全部", "exclude": None, "note": None},
      {"community": "房管局家属院", "buildings": "全部", "exclude": None, "note": None}],
     8, "media", "另含毛庄村户籍生条款（户籍口径，非楼院口径）"),
    (16, 2025, "community_units", "南阳寨村户籍生；西湖花园（1-58号楼）；彩虹社区（绿洲花园一号院、五号院）；星光社区（绿洲花园二号院、三号院、铁道金桥家园、金富源小区、良库工舍）",
     [{"community": "西湖花园", "buildings": "1-58号楼", "exclude": None, "note": "限定楼号区间"},
      {"community": "绿洲花园一号院", "buildings": "全部", "exclude": None, "note": None},
      {"community": "绿洲花园五号院", "buildings": "全部", "exclude": None, "note": None},
      {"community": "绿洲花园二号院", "buildings": "全部", "exclude": None, "note": None},
      {"community": "绿洲花园三号院", "buildings": "全部", "exclude": None, "note": None},
      {"community": "铁道金桥家园", "buildings": "全部", "exclude": None, "note": None},
      {"community": "金富源小区", "buildings": "全部", "exclude": None, "note": None},
      {"community": "良库工舍", "buildings": "全部", "exclude": None, "note": None}],
     8, "media", "含“南阳寨村户籍生”条款"),
    (17, 2025, "road_box", "大学路以西、淮南街以东、长江路以北、航海路以南", None, 8, "media", None),
    (21, 2025, "community_units", "金色嘉园、快乐一家、阳光馥园、帝苑别墅、五洲华夏村、郑州中学家属院、宏莲花园、文雅青年公寓、玉兰雅庭、菁翠苑、幸福家园范围内符合房户住一致条件的居民子女",
     [{"community": n, "buildings": "全部", "exclude": None, "note": None}
      for n in ["金色嘉园", "快乐一家", "阳光馥园", "帝苑别墅", "五洲华夏村", "郑州中学家属院",
                "宏莲花园", "文雅青年公寓", "玉兰雅庭", "菁翠苑", "幸福家园"]],
     8, "media", "原文限定“符合房户住一致条件”"),
    (22, 2025, "community_units", "金科城（1号院、2号院）、瓦屋李新居、美景菩提、谦祥云栖范围内符合房户住一致条件的居民子女",
     [{"community": n, "buildings": "全部", "exclude": None, "note": None}
      for n in ["金科城1号院", "金科城2号院", "瓦屋李新居", "美景菩提", "谦祥云栖"]],
     8, "media", "原文限定“符合房户住一致条件”"),
]

# ================================================================
# 4. 线索（"有线索"开关的唯一依据；confidence=low 前端必须显示"待核"）
# (residence_id, school_id, clue_type, year, evidence, source_id, confidence, is_exception, exception_desc)
# ================================================================
CLUES = []

# 金水区外国语小学：辖区内 22 个楼院，官方划片（高）
for _rid in range(1, 23):
    CLUES.append((_rid, 12, "official", 2025,
                  "该楼院位于《金水区外国语小学招生辖区图》标注范围内（2025年学校公示）",
                  4, "high", 0, None))

# 众意路小学：11 个小区在道路围合 + 小区名单内（媒体转述学校公告，中）
for _rid in range(23, 34):
    CLUES.append((_rid, 20, "official", 2025,
                  "该小区列入众意路小学2025年招生范围小区名单",
                  8, "medium", 0, None))

# 郑州中学附属小学 桂花街校区 / 玉兰街校区
for _rid in range(34, 44):
    CLUES.append((_rid, 21, "official", 2025,
                  "该小区列入郑州中学附属小学桂花街校区招生范围（房户住一致）",
                  8, "medium", 0, None))
for _rid in range(44, 49):
    CLUES.append((_rid, 22, "official", 2025,
                  "该小区列入郑州中学附属小学玉兰街校区招生范围（房户住一致）",
                  8, "medium", 0, None))

# 楼号例外：蒲公英小学只含绿地新里花园二期6号楼
CLUES.append((49, 19, "exception", 2025,
              "蒲公英小学招生范围：农业南路以东，东风南路以西，商都路以南，陇海路以北；绿地新里花园二期6号楼",
              8, "high", 1, "该小区仅6号楼在划片内，其余楼栋不在"))

# ================================================================
# 5. 榜单（两份各 10 条；原文逐条抓取核对；非官方排名）
# (list_key, list_title, level, rank_no, school_name, school_id, year, source_id, caliber)
# ================================================================
RANK_PRIMARY = [
    "河南省实验小学", "文化路一小", "纬五路一小", "伊河路小学", "互助路小学",
    "伏牛路小学", "建设路第二小学", "聚源路小学", "优胜路小学", "农科路小学",
]
RANK_SENIOR = [
    "郑州外国语学校", "郑州市第一中学", "河南省实验中学", "郑州市第四中学", "郑州市第十一中学",
    "郑州市第七中学", "郑州龙湖一中", "郑州市第四十七中学", "郑州回民中学", "郑州市第二中学",
]
# 榜单原文校名 → school.id（未匹配留 None，按字典允许）
_RANK_MAP = {
    "河南省实验小学": 1, "文化路一小": 2, "纬五路一小": 3, "伊河路小学": 4, "互助路小学": 5,
    "伏牛路小学": 6, "建设路第二小学": 7, "聚源路小学": 8, "优胜路小学": 9, "农科路小学": 10,
}
# 高中榜一律不回填 school_id：高中靠中考录取、与小区位置无关，不参与学区计算（03 第2节第2条）

# 初中官方招生计划名单：rank_no 只是列表序号，不代表任何名次含义（03 第1节第18条）
RANK_JUNIOR = [
    (1, 31, "河南省实验中学"),
    (2, 32, "河南省第二实验中学"),
    (3, 33, "郑州市第八中学"),
    (4, 34, "郑州市第七中学"),
    (5, 35, "郑州市第四十七中学"),
    (6, 36, "郑州回民中学"),
    (7, 37, "郑州外国语中学"),
    (8, 38, "郑州市第二初级中学"),
    (9, 39, "郑州市第四初级中学"),
    (10, 40, "郑州市第五十七中学"),
]

RANKINGS = []
for _i, _name in enumerate(RANK_PRIMARY, start=1):
    RANKINGS.append(("zz_primary_2024", "2024年河南郑州重点小学排名", "primary", _i, _name,
                     _RANK_MAP.get(_name), 2024, 10, "自媒体整理榜单，非官方排名"))
for _i, _name in enumerate(RANK_SENIOR, start=1):
    RANKINGS.append(("zz_senior_2024_media", "2024年河南郑州重点中学排名（原文口径，实为高中）", "senior",
                     _i, _name, None, 2024, 11,
                     "民间榜单；高中靠中考录取，与小区位置无关，不参与学区计算，不回填 school_id"))
for _no, _sid, _name in RANK_JUNIOR:
    RANKINGS.append(("zz_junior_2025_official", "2025年郑州市区普通初中招生计划（公办名单）", "junior",
                     _no, _name, _sid, 2025, 18, "官方招生计划名单，按计划班数排列，非排名"))

# ================================================================
# 6. 政策说明（只做展示，不参与命中计算）
# (level, year, title, content, source_id)
# ================================================================
POLICY = [
    ("primary", 2025, "小学入学原则",
     "坚持适龄儿童少年随父母生活，以家庭实际住址为准，户籍与父母生活家庭实际住址一致；坚持免试就近入学。", 1),
    ("primary", 2025, "划片相对稳定与调整机制",
     "片区划定后应保持相对稳定；出现学校布局调整、学龄人口变化较大等情况时可适当调整，并提前向社会公布。"
     "小学划片一般每年8月由各校自行公示，次年可能调整。", 1),
    ("junior", 2025, "公办初中分配规则",
     "公办初中坚持免试就近入学；市区小学毕业生在毕业小学集中报名，各区中招办统一分配，以家庭实际住址为准。", 2),
    ("junior", 2025, "分配生资格提醒",
     "凡未按照就近划片范围入学，或就近分配入学后自行选择到其他学校就读的学生，"
     "初中毕业参加普通高中招生时不享受分配生待遇。", 3),
    ("all", 2025, "民办学校招生与公民同招",
     "民办义务教育学校招生纳入审批地统一管理，不得跨学校所在区招生；报名人数超过招生计划的实行电脑随机录取。", 1),
]

# ================================================================


def main():
    do_reset = "--reset" in sys.argv
    conn = pymysql.connect(**DSN)
    cur = conn.cursor()
    try:
        if do_reset:
            for t in ["geocode_log", "provider_cache", "search_session", "link_clue",
                      "policy_note", "ranking", "catchment", "residence", "school", "source", "city"]:
                cur.execute("DELETE FROM `%s`" % t)
                cur.execute("ALTER TABLE `%s` AUTO_INCREMENT = 1" % t)
            print("[reset] 已清空 11 张表（含已回填坐标）")

        cur.execute("""INSERT INTO city
              (id,name,adcode,citycode,center_lng,center_lat,default_zoom,full_mode,is_default)
              VALUES (1,'郑州','410100','0371',113.625368,34.746604,12,1,1)
              ON DUPLICATE KEY UPDATE name=VALUES(name), adcode=VALUES(adcode),
                citycode=VALUES(citycode), center_lng=VALUES(center_lng),
                center_lat=VALUES(center_lat), default_zoom=VALUES(default_zoom),
                full_mode=VALUES(full_mode), is_default=VALUES(is_default)""")

        for s in SOURCES:
            cur.execute("""INSERT INTO source (id,title,publisher,url,publish_year,kind,credibility,note)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                ON DUPLICATE KEY UPDATE title=VALUES(title), publisher=VALUES(publisher),
                  url=VALUES(url), publish_year=VALUES(publish_year), kind=VALUES(kind),
                  credibility=VALUES(credibility), note=VALUES(note)""", s)

        # 学校：坐标/poi_id 不在更新列表里，保证已回填成果不被覆盖
        for s in SCHOOLS:
            sid, name, short, level, nature, dist, addr, src, yr, remark = s
            cur.execute("""INSERT INTO school
                (id,city_id,name,short_name,level,nature,district,address,lng,lat,geocode_status,source_id,data_year,remark)
                VALUES (%s,1,%s,%s,%s,%s,%s,%s,NULL,NULL,'missing',%s,%s,%s)
                ON DUPLICATE KEY UPDATE name=VALUES(name), short_name=VALUES(short_name),
                  level=VALUES(level), nature=VALUES(nature), district=VALUES(district),
                  address=VALUES(address), source_id=VALUES(source_id),
                  data_year=VALUES(data_year), remark=VALUES(remark)""",
                        (sid, name, short, level, nature, dist, addr, src, yr, remark))

        for r in RES:
            rid, name, dist, addr, src, remark = r
            cur.execute("""INSERT INTO residence
                (id,city_id,name,district,address,lng,lat,geocode_status,source_id,remark)
                VALUES (%s,1,%s,%s,%s,NULL,NULL,'missing',%s,%s)
                ON DUPLICATE KEY UPDATE name=VALUES(name), district=VALUES(district),
                  address=VALUES(address), source_id=VALUES(source_id), remark=VALUES(remark)""",
                        (rid, name, dist, addr, src, remark))

        for c in CATC:
            school_id, year, rtype, rtext, units, src, conf, note = c
            cur.execute("""INSERT INTO catchment
                (school_id,year,rule_type,rule_text,units_json,boundary_json,source_id,confidence,note)
                VALUES (%s,%s,%s,%s,%s,NULL,%s,%s,%s)
                ON DUPLICATE KEY UPDATE rule_type=VALUES(rule_type), rule_text=VALUES(rule_text),
                  units_json=VALUES(units_json), source_id=VALUES(source_id),
                  confidence=VALUES(confidence), note=VALUES(note)""",
                        (school_id, year, rtype, rtext,
                         None if units is None else json.dumps(units, ensure_ascii=False),
                         src, conf, note))

        for cl in CLUES:
            cur.execute("""INSERT INTO link_clue
                (residence_id,school_id,clue_type,year,evidence,source_id,confidence,is_exception,exception_desc)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON DUPLICATE KEY UPDATE evidence=VALUES(evidence), source_id=VALUES(source_id),
                  confidence=VALUES(confidence), is_exception=VALUES(is_exception),
                  exception_desc=VALUES(exception_desc)""", cl)

        for rk in RANKINGS:
            cur.execute("""INSERT INTO ranking
                (list_key,list_title,level,rank_no,school_name,school_id,year,source_id,caliber)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON DUPLICATE KEY UPDATE list_title=VALUES(list_title), level=VALUES(level),
                  school_name=VALUES(school_name), school_id=VALUES(school_id),
                  year=VALUES(year), source_id=VALUES(source_id), caliber=VALUES(caliber)""", rk)

        for p in POLICY:
            cur.execute("""INSERT INTO policy_note (city_id,level,year,title,content,source_id)
                VALUES (1,%s,%s,%s,%s,%s)
                ON DUPLICATE KEY UPDATE content=VALUES(content), source_id=VALUES(source_id)""", p)

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        pass

    print("== 写入结果 ==")
    for label, sql in [
        ("city", "SELECT COUNT(*) FROM city"),
        ("source", "SELECT COUNT(*) FROM source"),
        ("school", "SELECT COUNT(*) FROM school"),
        ("school.primary", "SELECT COUNT(*) FROM school WHERE level='primary'"),
        ("school.junior", "SELECT COUNT(*) FROM school WHERE level='junior'"),
        ("residence", "SELECT COUNT(*) FROM residence"),
        ("catchment", "SELECT COUNT(*) FROM catchment"),
        ("link_clue", "SELECT COUNT(*) FROM link_clue"),
        ("ranking", "SELECT COUNT(*) FROM ranking"),
        ("ranking.lists", "SELECT COUNT(DISTINCT list_key) FROM ranking"),
        ("policy_note", "SELECT COUNT(*) FROM policy_note"),
    ]:
        cur.execute(sql)
        print("  %-14s = %s" % (label, cur.fetchone()[0]))

    for t in ["school", "residence", "catchment", "link_clue", "ranking", "policy_note"]:
        cur.execute("SELECT COUNT(*) FROM `%s` WHERE source_id IS NULL" % t)
        n = cur.fetchone()[0]
        if n:
            print("  [警告] %s 有 %d 行 source_id 为空（违反 03 第3节）" % (t, n))

    cur.execute("SELECT COUNT(*) FROM school WHERE lng IS NULL")
    s_null = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM residence WHERE lng IS NULL")
    r_null = cur.fetchone()[0]
    print("  待补坐标：school=%d  residence=%d（无高德 Key 时全量待核，符合铁律2）" % (s_null, r_null))
    conn.close()
    print("种子数据写入完成。坐标请跑：py -3 scripts\\geocode_backfill.py")


if __name__ == "__main__":
    main()
