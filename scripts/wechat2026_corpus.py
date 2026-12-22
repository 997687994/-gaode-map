# -*- coding: utf-8 -*-
"""2026 微信公众号划片原文 → 结构化语料（解析 + 可选合并）。

只做文本解析与语料合并：不跑几何、不写数据库、不动 backend/frontend。

用法：
    py -3 scripts/wechat2026_corpus.py                 # 只写产物 A/B
    py -3 scripts/wechat2026_corpus.py --merge-corpus  # 合并进 data/corpus/*.json（幂等）

产物：
    data/reports/wechat_2026/parsed.json
    data/reports/wechat_2026/unmatched.md
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "backend"))

CORPUS = ROOT / "data" / "corpus"
COORDS = ROOT / "data" / "geo" / "school_coords.json"
REPORT_DIR = ROOT / "data" / "reports" / "wechat_2026"
INBOX = ROOT / "data" / "inbox" / "wechat"

# 区名 → 语料文件名
FILE_OF_DISTRICT = {
    "金水区": "jinshui",
    "郑东新区": "zhengdong",
    "中原区": "zhongyuan",
    "二七区": "erqi",
    "管城回族区": "guancheng",
    "惠济区": "huiji",
}
DISTRICT_OF_FILE = {v: k for k, v in FILE_OF_DISTRICT.items()}

# 六篇原文（顺序即 article_index）；priority 越大可信度越低，主档优先保留高优先级
ARTICLES = [
    {"file": "2026惠济41所招生范围汇总1.txt", "district": "惠济区", "priority": 2},
    {"file": "权威!2026郑州多区小学划片范围出炉!.txt", "district": None, "priority": 3},
    {"file": "管城区2026年小学划片范围.txt", "district": "管城回族区", "priority": 1},
    {"file": "最新!郑州市管城区公办小学划片范围汇总(依据26年招生政策整理,2027年幼升小参考).txt",
     "district": "管城回族区", "priority": 1},
    {"file": "郑州市中原区建设路小学2026年招生简章.txt", "district": "中原区", "priority": 0},
    {"file": "郑州市中原区新街坊小学2026年招生简章.txt", "district": "中原区", "priority": 0},
]

# --------------------------------------------------------------------------- #
# 校名 / 边界名归一
# --------------------------------------------------------------------------- #
PREFIX_RE = re.compile(r"^(郑州市|郑州|管城回族区|管城区|管城|金水区|中原区|二七区|惠济区|郑东新区)")
NAME_TAIL_RE = re.compile(r"(招生范围|招生简章|招生区域|招生片区|划片范围|招生计划|招生区域如下)$")
SCHOOL_KW = ("小学", "学校", "校区", "中学", "附中", "幼儿园")

NUM_CN_RE = re.compile(r"^\s*[一二三四五六七八九十百零]+[、.．)）]\s*")
NUM_AR_RE = re.compile(r"^\s*\d+\s*[.、)）]\s*")
COLON_RE = re.compile(r"^(?P<name>.{2,30}?)\s*[：:]\s*(?P<rest>.*)$")
# 阿拉伯数字编号行只有像校名时才按标题处理（避免正文 1./2. 条目被误判）
BODY_PROSE_RE = re.compile(r"报名点|户籍生|子女|随迁|社区|村|小区|家属院|辖区|适龄儿童|办事处|范围内")

# 公众号尾巴：严格尾巴命中即截断，后面的推广/互动内容不进 rule_text
TAIL_RE = re.compile(
    r"点赞转发|写留言|往期精选|声明\s*[|｜]|来源\s*[|｜]|^\s*END\s*$"
    r"|点分享|点收藏|点点赞|点在看|^\s*赞\s*$|分享|推荐"
    r"|郑州名校说|郑州中小学家长陪跑船|汇杰工作室|学考君助手|陪跑船长"
)
# 正文里的推广行（非尾巴）：跳过，不进 rule_text
PROMO_RE = re.compile(
    r"扫码备注|郑州学考论坛|汇杰教育|河南郑州学生|排版\s*[|｜]|图文\s*[|｜]"
    r"|审核\s*[|｜]|因为您的分享|点击蓝字|关注我们"
)

BARE_DISTRICTS = {"金水区", "郑东新区", "中原区", "二七区", "管城回族区", "管城区", "惠济区"}


def norm_name(s: str) -> str:
    s = re.sub(r"\s+", "", s or "")
    s = s.replace("（", "(").replace("）", ")")
    prev = None
    while prev != s:
        prev = s
        s = PREFIX_RE.sub("", s)
    return s


def core_name(s: str) -> str:
    s = norm_name(s)
    # “含南校区/含货站街校区”这类括号是说明，不参与并组
    s = re.sub(r"[（(]含[^)）]*[)）]", "", s)
    # 其余括号保留内层校区名（如“东风路小学（兴隆校区）”→“东风路小学兴隆校区”）
    s = re.sub(r"[（(](.*?)[)）]", r"\1", s)
    for t in ("小学部", "小学", "学校", "教育集团", "校区", "总校", "本部"):
        s = s.replace(t, "")
    return s


def group_key(name: str) -> str:
    """并组键：去前缀/校区/集团等通用词后比较，使“外国语果园路”≈“果园路”。"""
    s = norm_name(name)
    s = re.sub(r"[（(](.*?)[)）]", r"\1", s)
    for t in ("外国语", "创新街", "教育集团", "小学部", "小学", "学校",
              "校区", "总校", "本部", "分校"):
        s = s.replace(t, "")
    return s


def clean_name(raw: str) -> str:
    s = raw.strip().replace("　", "")
    s = NAME_TAIL_RE.sub("", s)
    return re.sub(r"\s+", "", s)


# --------------------------------------------------------------------------- #
# 人工别名（公众号简称/校区写法 → 名单校名里的可识别片段）
# 只放"确认是同一所学校"的，未确认的不放，宁可留在 unmatched 里人工看
# --------------------------------------------------------------------------- #
ALIAS_CORE = {
    ("管城回族区", "七里河小学"): "七里河小学",
    ("管城回族区", "创新街文兴路校区"): "文兴路小学",
    ("管城回族区", "管城回族区文兴路小学"): "文兴路小学",
    ("郑东新区", "杨桥娄庄小学"): "娄庄小学",
    ("郑东新区", "郑东新区杨桥娄庄小学"): "娄庄小学",
    ("金水区", "纬五路一小金湾校区"): "纬五路第一小学金湾校区",
    ("金水区", "金水区纬五路一小金湾校区"): "纬五路第一小学金湾校区",
}

# --------------------------------------------------------------------------- #
# 四至抽取
# "东至X" → east；"西至X" → west；"南至X" → south；"北至X" → north
ROLE_ZHI = {"东": "east", "西": "west", "南": "south", "北": "north"}
# 方位语义（与既有语料一致）：
#   X以东 → X 是西边界(west)；X以西 → X 是东边界(east)
#   Y以南 → Y 是北边界(north)；Y以北 → Y 是南边界(south)
ROLE_PART = {"以东": "west", "以西": "east", "以南": "north", "以北": "south"}

ZHI_RE = re.compile(
    r"(东至|西至|南至|北至|东到|西到|南到|北到|东：|西：|南：|北：|东:|西:|南:|北:)"
    r"(.+?)(?=[东南西北]至|[东南西北]到|[，,；;。（）()]|$)"
)
# 边界名内部允许顿号（如“小李庄路、金岱路”），切分点只用逗号/分号/句号
PART_RE = re.compile(r"([^，,；;。：:（）()]+?)(以东|以西|以南|以北)")
LABEL_RE = re.compile(
    r"(东边|西边|南边|北边)\s*[：:]\s*([^东边西东西南南北边，,；;。]*?)"
    r"(?:(以东|以西|以南|以北))?"
)

SIDE_TAIL_RE = re.compile(
    r"(合围区内?|区域内?|范围内|内|的商品住宅区|商品住宅区|住宅区|适龄儿童|社区|小区|范围"
    r"|的?管城居民|的?居民|商品住宅|住宅|及其向南延线|及其向西延伸线|及其向西延线|延伸线|延线)$"
)
PAREN_RE = re.compile(r"[（(].*?[)）]")
CIRCLE_RE = re.compile(r"[①②③④⑤⑥⑦⑧⑨⑩]")
PARTICLE_RE = re.compile(r"(以东|以西|以南|以北)$")
SIDE_NUM_RE = re.compile(r"^\s*\d+\s*[.、)）]\s*")
SIDE_PREFIX_RE = re.compile(
    r"^(郑州市|郑州|管城回族区|管城区|管城|金水区|中原区|二七区|惠济区|郑东新区)"
)
# 简章散文前缀（“具有市区常住户口适龄儿童”）之后才是路名
SIDE_PROSE_SPLIT_RE = re.compile(
    r"具有|常住户口|适龄儿童|随迁子女|进城务工|市区常住|居民子女|户籍生"
)
ROAD_SUF_RE = re.compile(
    r"(路|街|大道|大街|公路|铁路|线|河|渠|沟|运河|干渠|区界|围墙|村|社区|大道)$"
)

EXCL_RE = re.compile(r"(?:不含|不包括|除外)[^，,；;。]*")
EXTRA_RE = re.compile(
    r"(?:另含|包含|具体包括|对应小区|对应小区/社区|覆盖小区|覆盖小区/社区|覆盖)[^，,；;。]*"
)

# 清单条目清洗：保留可地理编码名词，去掉报名口径散文
PROSE_SUFFIX_RE = re.compile(
    r"(常住户口居民子女|常住户口子女|居民子女|村民子女|进城务工人员随迁子女"
    r"|符合条件的进城务工人员随迁子女|进城务工随迁子女|随迁子女|户籍生|适龄儿童|子女|常住户口)$"
)
GENERIC_RE = re.compile(
    r"以上社区|报名点|辖区|合围|边界|河道|对应|包括|产业园|商品房|安置社区|全域"
    r"|务工|拆迁|村委会|职工宿舍|周边|商贸城|内的|外来|含小|及外来|范围内"
)
# 裸号院/号楼（如“三号院”“1-58号楼”）或尾巴是散文字的条目丢弃
BARE_HOUSE_RE = re.compile(r"^\d+[～~\-]?\d*号(院|楼)$")
TAIL_PROSE_RE = re.compile(r"[的等含及内]$")
# 住宅/社区/村特征词：命中才视为可地理编码的楼院（后缀或专名特征均可）
KEEP_RE = re.compile(
    r"社区|小区|村|号院|家属院|家属楼|家园|花园|苑|邸|公寓|大厦|府|庭|园|居|轩|阁|湾"
    r"|里|屯|寨|庄|号楼|路\d+号|街\d+号|华庭|新城|新村|宿舍|郡|城|锦|谷|台|都|境|悦"
)
# 条款含以下简章散文词时，整条款不进 units / raw_text
HARD_PROSE_RE = re.compile(
    r"报名|证件|户口|年龄|流程|咨询|电话|简介|理念|宗旨|荣誉|特色|优秀|先进|文明|智慧"
    r"|书香|示范|基地|校园|家长|出生|办事处|居住证|劳动合同|营业执照|身份证|户口本|房产证"
    r"|复印件|原件|预约|审查|复审|学籍|提醒|宣传|公众号|扫描|关注|位于|占地|建筑|教学班"
    r"|教师|学生|投资|建成|投入|温馨|招生咨询|电话"
)
# 报名点里的其他学校名，不是本片区楼院
SCHOOL_TOKEN_RE = re.compile(r"(小学|学校|中学|附中|幼儿园)$")
ITEM_NUM_RE = re.compile(r"^\s*\d+\s*[.、)）]\s*")


def clean_side_name(name: str) -> str:
    name = PAREN_RE.sub("", name)
    name = CIRCLE_RE.sub("", name)
    name = re.sub(r"\s+", "", name)
    name = SIDE_NUM_RE.sub("", name)
    name = SIDE_PREFIX_RE.sub("", name)
    # 散文前缀（如“具有市区常住户口适龄儿童连云路”）按散文词切开，只留末尾路名段
    prose_parts = SIDE_PROSE_SPLIT_RE.split(name)
    if len(prose_parts) > 1:
        name = prose_parts[-1]
    prev = None
    while prev != name:
        prev = name
        name = PARTICLE_RE.sub("", name)
        name = SIDE_TAIL_RE.sub("", name)
    return name.strip("，,；;。、（）() ")


def extract_sides(raw: str) -> dict[str, str]:
    """返回 {role: name}；括号内方位不算四至。"""
    raw = CIRCLE_RE.sub("", raw)
    raw_side = PAREN_RE.sub("", raw)
    sides: dict[str, str] = {}

    def put(role: str, name: str) -> None:
        name = clean_side_name(name)
        # 串词残留（含“至/到/方位词”）视为无效边界，不入库
        if len(name) < 2 or re.search(r"至|到|以东|以西|以南|以北", name):
            return
        if role not in sides:
            sides[role] = name

    # 按顿号/逗号拆片段：含方位词的片段归边，无前缀方位词的片段挂到相邻组合名
    frags = re.split(r"[、，,；;。]", raw_side)
    pending: list[str] = []
    for frag in frags:
        frag = frag.strip()
        if not frag:
            continue
        m_label = LABEL_RE.fullmatch(frag)
        m_zhi = ZHI_RE.search(frag)
        m_part = PART_RE.search(frag)
        if m_label:
            label, name, part = m_label.group(1), m_label.group(2), m_label.group(3)
            role = ROLE_PART[part] if part else ROLE_ZHI[label[0]]
            pending = []
            put(role, name)
        elif m_zhi:
            pending = []
            put(ROLE_ZHI[m_zhi.group(1)[0]], m_zhi.group(2))
        elif m_part:
            name = m_part.group(1)
            full = "、".join([p for p in pending if p] + [name]) if pending else name
            pending = []
            put(ROLE_PART[m_part.group(2)], full)
        else:
            pending.append(frag)

    # 组合名里若前缀与其他边同名（冗余重复，如“中州大道、郑新路立交桥”），去掉前缀
    for role, name in list(sides.items()):
        if "、" not in name:
            continue
        parts = name.split("、")
        others = {n for r, n in sides.items() if r != role}
        while len(parts) > 1 and parts[0] in others:
            parts = parts[1:]
        sides[role] = "、".join(parts)
    return sides


def clean_units(tokens: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        tok = ITEM_NUM_RE.sub("", tok or "")
        # 去掉条款中段残留的编号（如“双桥村户籍生2.双桥村”）
        tok = re.sub(r"\d+\s*[.、]", "", tok)
        tok = tok.strip("，,；;。、（）() ")
        if len(tok) < 2:
            continue
        # 括号注释拆开：主名 + 括号内若像楼院也保留
        parts = [PAREN_RE.sub("", tok).strip("（）() ")]
        for inner in PAREN_RE.findall(tok):
            inner = inner.strip("（）() ")
            if inner:
                parts.append(inner)
        for part in parts:
            part = re.sub(r"\s+", "", part)
            # 冒号左侧为社区/村名，右侧为楼院清单，两侧都拆
            for seg in re.split(r"[：:]", part):
                for sub in re.split(r"[、，,；;]", seg):
                    sub = sub.strip("，,；;。、（）() ").strip("（(").strip("）)")
                    sub = PROSE_SUFFIX_RE.sub("", sub)
                    if len(sub) < 2 or GENERIC_RE.search(sub):
                        continue
                    if HARD_PROSE_RE.search(sub) or SCHOOL_TOKEN_RE.search(sub):
                        continue
                    if BARE_HOUSE_RE.search(sub) or TAIL_PROSE_RE.search(sub):
                        continue
                    if not KEEP_RE.search(sub):
                        continue
                    if sub not in seen:
                        seen.add(sub)
                        out.append(sub)
    return out


def split_clauses(body: list[str]) -> list[str]:
    text = "，".join(body)
    clauses = re.split(r"[，,；;。]", text)
    return [c.strip() for c in clauses if c.strip()]


def parse_item(body: list[str]) -> dict:
    clauses = split_clauses(body)
    sides: dict[str, str] = {}
    exclude: list[str] = []
    extra_parts: list[str] = []
    unit_clauses: list[str] = []
    kept_clauses: list[str] = []

    for clause in clauses:
        excl = EXCL_RE.findall(clause)
        if excl:
            for e in excl:
                e = re.sub(r"^(?:不含|不包括|除外)", "", e).strip("，,；;。 ")
                if e:
                    exclude.append(e)
            clause = EXCL_RE.sub("", clause).strip()
        ext = EXTRA_RE.findall(clause)
        if ext:
            for e in ext:
                e = re.sub(r"^(?:另含|包含|具体包括|对应小区/社区|对应小区|覆盖小区/社区|覆盖小区|覆盖)",
                           "", e).strip("，,；;。 ")
                if e:
                    extra_parts.append(e)
            clause = EXTRA_RE.sub("", clause).strip()
        if not clause:
            continue
        # 侧至条款括号内的楼院清单（如“（博瑞盛和苑、…）”）同样进 units
        paren_units = [p for p in PAREN_RE.findall(clause)]
        cl_sides = extract_sides(clause)
        if cl_sides:
            for role, name in cl_sides.items():
                sides.setdefault(role, name)
            kept_clauses.append(clause)
            if paren_units:
                unit_clauses.extend(paren_units)
        else:
            # 简章散文条款由 clean_units 按 token 过滤；只保留含可编码楼院名词的条款
            if clean_units([clause] + paren_units):
                unit_clauses.append(clause)
                kept_clauses.append(clause)

    units = clean_units(unit_clauses)
    roles = [r for r in ("east", "west", "south", "north") if sides.get(r)]
    # ≥2 条不同方位边界即归 four_side（缺边的进 partial_boundary 外推，不进完整围合）
    if len(roles) >= 2:
        itype = "four_side"
    elif units:
        itype = "units"
    else:
        itype = "other"

    raw_text = "；".join(kept_clauses)
    item = {
        "type": itype,
        "raw_text": raw_text,
        "east": None,
        "west": None,
        "south": None,
        "north": None,
        "exclude": exclude,
        "units": units,
        "extra": "；".join(extra_parts),
    }
    for role in ("east", "west", "south", "north"):
        if sides.get(role):
            item[role] = {"name": sides[role], "dir": role}
    return item


# --------------------------------------------------------------------------- #
# 文章解析
# --------------------------------------------------------------------------- #
def read_article(meta: dict) -> dict:
    path = INBOX / meta["file"]
    lines = path.read_text(encoding="utf-8").splitlines()
    title = lines[0].strip() if lines else meta["file"]
    publisher = re.sub(r"^\s*原创\s*", "", lines[1].strip()) if len(lines) > 1 else ""
    pub_date = ""
    if len(lines) > 2:
        m = re.search(r"2026年(\d{1,2})月(\d{1,2})日", lines[2])
        if m:
            pub_date = f"2026-{int(m.group(1)):02d}-{int(m.group(2)):02d}"

    body: list[str] = []
    for raw in lines[3:]:
        line = raw.strip()
        if TAIL_RE.search(line):
            break
        if PROMO_RE.search(line):
            continue
        body.append(line)

    schools: list[dict] = []
    current_district = meta["district"]
    cur: dict | None = None

    for line in body:
        if not line:
            continue
        if line in BARE_DISTRICTS:
            current_district = "管城回族区" if line == "管城区" else line
            cur = None
            continue

        head_name: str | None = None
        head_rest = ""
        if NUM_CN_RE.match(line):
            rest = NUM_CN_RE.sub("", line).strip()
            mc = COLON_RE.match(rest)
            if mc:
                head_name, head_rest = mc.group("name"), mc.group("rest")
            else:
                head_name = rest
        elif NUM_AR_RE.match(line):
            rest = NUM_AR_RE.sub("", line).strip()
            mc = COLON_RE.match(rest)
            cand = mc.group("name") if mc else rest
            # 阿拉伯编号行：以校名后缀（小学/学校/校区/中学/附中）判定为标题；
            # 正文条目（如“1.张砦村户籍生”）不带校名后缀，不会误判
            cand_clean = re.sub(r"[（(].*?[)）]", "", cand).strip()
            if any(cand_clean.endswith(k) for k in SCHOOL_KW):
                head_name, head_rest = cand, (mc.group("rest") if mc else "")
        else:
            mc = COLON_RE.match(line)
            if mc and any(k in mc.group("name") for k in SCHOOL_KW):
                head_name, head_rest = mc.group("name"), mc.group("rest")
            else:
                # 单独成行的校名（简章开头）：去括号后以校名后缀判定
                cand_clean = re.sub(r"[（(].*?[)）]", "", line).strip()
                if (any(cand_clean.endswith(k) for k in SCHOOL_KW)
                        and len(cand_clean) <= 30 and not BODY_PROSE_RE.search(cand_clean)):
                    head_name = line

        if head_name and any(k in head_name for k in SCHOOL_KW):
            cur = {"name": clean_name(head_name), "body": [], "district": current_district}
            if head_rest:
                cur["body"].append(head_rest)
            schools.append(cur)
        elif cur is not None:
            cur["body"].append(line)

    return {
        "file": meta["file"],
        "title": title,
        "publisher": publisher,
        "pub_date": pub_date,
        "local_path": str(path.resolve()),
        "priority": meta["priority"],
        "schools": schools,
    }


# --------------------------------------------------------------------------- #
# 校名匹配
# --------------------------------------------------------------------------- #
def load_corpus_index() -> list[dict]:
    index: list[dict] = []
    for fp in sorted(CORPUS.glob("*.json")):
        if fp.stem.startswith("_"):
            continue
        data = json.loads(fp.read_text(encoding="utf-8"))
        district = data.get("district") or DISTRICT_OF_FILE.get(fp.stem, fp.stem)
        for s in data.get("schools", []):
            # 排除本轮新增（wechat 源且无 2025 备份），避免污染匹配基准；
            # 已更新的旧档保留 items_2025，仍参与匹配，保证重复跑结果一致
            if s.get("source", {}).get("kind") == "wechat" and "items_2025" not in s:
                continue
            index.append({
                "district": district,
                "name": s["name"],
                "norm": norm_name(s["name"]),
                "core": core_name(s["name"]),
                "key": f"{district}|{s['name']}",
            })
    return index


def load_coords_index() -> dict[str, str]:
    if not COORDS.exists():
        return {}
    raw = json.loads(COORDS.read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for key in raw:
        if "|" in key:
            d, nm = key.split("|", 1)
            out[key] = nm
    return out


def match_school(district: str, name: str, index: list[dict],
                  coords: dict[str, str]) -> tuple[str | None, str]:
    n, c = norm_name(name), core_name(name)
    same = [e for e in index if e["district"] == district]

    # 人工补的别名（公众号简称 → 名单校名核心片段）：按区先查
    frag = ALIAS_CORE.get((district, c)) or ALIAS_CORE.get((district, n))
    if frag:
        for e in same:
            if frag in e["key"]:
                return e["key"], "alias"
        for key in coords:
            d, nm = key.split("|", 1)
            if d == district and frag in nm:
                return key, "alias-coords"

    for e in same:
        if e["norm"] == n:
            return e["key"], "exact"
    for e in same:
        if c and e["core"] and (c == e["core"] or c in e["core"] or e["core"] in c):
            return e["key"], "core"
    for key, nm in coords.items():
        d, _ = key.split("|", 1)
        if d == district and (norm_name(nm) == n or core_name(nm) == c):
            return key, "coords"
    return None, "unmatched"


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--merge-corpus", action="store_true",
                    help="把解析结果合并进 data/corpus/*.json（幂等）")
    args = ap.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    index = load_corpus_index()
    coords = load_coords_index()

    articles_meta: list[dict] = []
    parsed: list[dict] = []
    ambiguous: list[dict] = []

    for ai, meta in enumerate(ARTICLES):
        art = read_article(meta)
        articles_meta.append({
            "file": art["file"], "title": art["title"], "publisher": art["publisher"],
            "pub_date": art["pub_date"], "local_path": art["local_path"],
        })
        for sch in art["schools"]:
            item = parse_item(sch["body"])
            # 简章开头裸校名引出的空块（正文全是报名流程/证件散文，无四至无清单）丢弃
            if item["type"] == "other" and not item["raw_text"].strip():
                continue
            matched_key, match = match_school(sch["district"], sch["name"], index, coords)
            entry = {
                "district": sch["district"],
                "name": sch["name"],
                "short_name": norm_name(sch["name"]),
                "matched_key": matched_key,
                "match": match,
                "items": [item],
                "cross_check": [],
                "article_index": ai,
            }
            # 边界表述残缺、原文歧义的条目单列
            roles = [r for r in ("east", "west", "south", "north") if item.get(r)]
            if item["type"] == "four_side" and len(roles) < 4:
                ambiguous.append({
                    "district": sch["district"], "name": sch["name"],
                    "reason": f"四至仅 {len(roles)}/4 边（{','.join(roles)}），原文：{item['raw_text'][:120]}",
                    "article": art["file"],
                })
            if item["type"] == "other":
                ambiguous.append({
                    "district": sch["district"], "name": sch["name"],
                    "reason": "既无四至也无清单（原文空白或仅为报名口径散文）",
                    "article": art["file"],
                })
            parsed.append(entry)

    # 同一学校多篇覆盖：高优先级为主档，其余进 cross_check，不重复入 items
    # 并组：同区 + group_key 相等（通用词剥离后同名，如“外国语果园路”≈“果园路”）
    groups: list[dict] = []
    for entry in parsed:
        c = group_key(entry["name"])
        bucket = None
        for g in groups:
            if g["core"] == c:
                bucket = g
                break
        if bucket is None:
            groups.append({"core": c, "entries": [entry]})
        else:
            bucket["entries"].append(entry)

    final_schools: list[dict] = []
    for g in groups:
        entries = g["entries"]
        entries.sort(key=lambda e: e["article_index"])
        main_entry = entries[0]
        main_prio = ARTICLES[main_entry["article_index"]]["priority"]
        for other in entries[1:]:
            other_prio = ARTICLES[other["article_index"]]["priority"]
            if other_prio < main_prio:
                # 对方优先级更高：以对方为主档，旧主档进 cross_check
                main_entry["cross_check"].append({
                    "article": ARTICLES[main_entry["article_index"]]["file"],
                    "title": articles_meta[main_entry["article_index"]]["title"],
                    "raw_text": main_entry["items"][0]["raw_text"],
                })
                main_entry = other
                main_prio = other_prio
            else:
                # 同级或更低：主档不变，对方进 cross_check
                main_entry["cross_check"].append({
                    "article": ARTICLES[other["article_index"]]["file"],
                    "title": articles_meta[other["article_index"]]["title"],
                    "raw_text": other["items"][0]["raw_text"],
                })
        final_schools.append(main_entry)

    final_schools.sort(key=lambda e: (e["district"], e["name"]))

    # 产物 A：parsed.json
    parsed_doc = {
        "generated_by": "wechat2026_corpus.py",
        "year": 2026,
        "articles": articles_meta,
        "schools": final_schools,
    }
    out_json = REPORT_DIR / "parsed.json"
    out_json.write_text(
        json.dumps(parsed_doc, ensure_ascii=False, indent=1), encoding="utf-8")

    # 产物 B：unmatched.md
    unmatched = [e for e in final_schools if e["match"] == "unmatched"]
    md_lines = ["# 2026 公众号划片 · 未匹配语料库校名清单", ""]
    md_lines.append(f"共 {len(final_schools)} 所，其中未匹配 {len(unmatched)} 所；"
                    "供人工补别名后重跑本脚本。")
    md_lines.append("")
    for e in unmatched:
        raw = e["items"][0]["raw_text"][:120]
        md_lines.append(f"## {e['district']} · {e['name']}")
        md_lines.append(f"- 来源：{ARTICLES[e['article_index']]['file']}")
        md_lines.append(f"- 原文片段：{raw}")
        md_lines.append("")
    out_md = REPORT_DIR / "unmatched.md"
    out_md.write_text("\n".join(md_lines), encoding="utf-8")

    # 统计
    stat: dict[str, dict[str, int]] = {}
    four_side_matched = 0
    for e in final_schools:
        t = e["items"][0]["type"]
        stat.setdefault(e["district"], {})
        stat[e["district"]][t] = stat[e["district"]].get(t, 0) + 1
        if t == "four_side" and e["match"] != "unmatched":
            four_side_matched += 1

    print(f"产物：{out_json}")
    print(f"产物：{out_md}")
    print("\n按区 × 类型计数：")
    for d, row in stat.items():
        print(f"  {d}: " + ", ".join(f"{k}={v}" for k, v in sorted(row.items())))
    total_fs = sum(r.get("four_side", 0) for r in stat.values())
    print(f"\n四至型合计：{total_fs}；其中对上语料库 key：{four_side_matched}")
    print(f"未匹配：{len(unmatched)}；存疑/残缺条目：{len(ambiguous)}")

    if args.merge_corpus:
        merge_corpus(final_schools, articles_meta)

    # 存疑清单落盘（不进 corpus）
    (REPORT_DIR / "ambiguous.json").write_text(
        json.dumps(ambiguous, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def wechat_source(entry: dict, articles_meta: list[dict]) -> dict:
    meta = articles_meta[entry["article_index"]]
    pub = meta.get("publisher") or ""
    # 校方公众号（发布方就是该小学）视作一级口径；媒体/家长号整理视作媒体口径
    is_school = ("小学" in pub or "学校" in pub) and "陪跑" not in pub and "名校说" not in pub
    return {
        "title": meta["title"],
        "publisher": pub,
        "url": "",
        "published": meta["pub_date"],
        "kind": "official" if is_school else "media",
        "local_path": meta["local_path"],
    }


def merge_corpus(schools: list[dict], articles_meta: list[dict]) -> None:
    by_district: dict[str, list[dict]] = {}
    for e in schools:
        by_district.setdefault(e["district"], []).append(e)

    for district, entries in by_district.items():
        fname = FILE_OF_DISTRICT.get(district)
        if not fname:
            continue
        fp = CORPUS / f"{fname}.json"
        data = json.loads(fp.read_text(encoding="utf-8"))

        def _find_target(e: dict):
            n, c = norm_name(e["name"]), core_name(e["name"])
            for s in data["schools"]:
                if norm_name(s["name"]) == n:
                    return s
            for s in data["schools"]:
                sc = core_name(s["name"])
                if c and sc and (c == sc or c in sc or sc in c):
                    return s
            return None

        for e in entries:
            target = None
            if e["matched_key"]:
                key_name = e["matched_key"].split("|", 1)[1]
                target = next((s for s in data["schools"] if s["name"] == key_name), None)
            if target is None:
                target = _find_target(e)

            source = wechat_source(e, articles_meta)
            if target is not None:
                # 幂等：仅 2025 旧档备份一次；2026 源（含本轮新增）不重复备份
                already_2026 = target.get("year_2026") or \
                    target.get("source", {}).get("kind") == "wechat"
                if "items_2025" not in target and not already_2026 and target.get("items"):
                    target["items_2025"] = target["items"]
                target["items"] = e["items"]
                target["source"] = source
                target["year_2026"] = True
            else:
                # 只有对上名单（有校点）的学校才入语料；对不上的留 unmatched.md 人工补别名，
                # 免得把未核实的新校名塞进语料、进而写进 school 表
                if not e.get("matched_key"):
                    continue
                new_school = {
                    "name": e["name"],
                    "short_name": e["short_name"],
                    "campus": None,
                    "items": e["items"],
                    "source": source,
                    "year_2026": True,
                }
                data["schools"].append(new_school)

        fp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"合并：{fp.name}（schools={len(data['schools'])}）")


if __name__ == "__main__":
    sys.exit(main())
