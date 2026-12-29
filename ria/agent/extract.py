"""T4 中文规则抽取器（无 LLM 也能用的确定性抽取）。

覆盖：
- 中文数字 / 单位：万、千、元、块、平/㎡/平米、人、个月、年、家；
- 槽位关键词：城市、商圈、品类、品牌、店型（商场/社区/街边）、面积、预算、
  经验、在店程度、风险偏好、成本线索（加盟费/月租金/人均月薪）、候选点位、参考店；
- 纠正句：「不是 30 万，是 25 万」「预算改成 28 万」「店型不是商场店，是社区店」；
- 确认 / 拒绝 / 采用默认回复：「确认」「对」「没问题」「不对」「取消」「默认」；
- 规则推断（写入 ``inferred``，由 dialogue 落为 ``ai_inferred_unconfirmed``）：
  品牌→品类、品类→店型默认建议。

设计约束：
- 只做信息抽取与口径归一，不做任何收益/成本推算（唯一的算术是「年租→月租」
  「年营收→月营收」的单位换算，属于同一指标的口径归一）；
- 输出分成 explicit（用户明确提供）/ inferred（规则推断）/ corrections（用户纠正）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

from ria.agent.fields import (
    ENUM_FIELDS,
    MONEY_FIELDS,
    SLOT_ORDER,
    normalize_enum,
    parse_amount_text,
    parse_number,
    slot_label,
)

# ---------------------------------------------------------------------------
# 词表
# ---------------------------------------------------------------------------

#: 常见城市（按长度倒序匹配，避免短名先命中）
CITIES: tuple[str, ...] = tuple(
    sorted(
        {
            "北京", "上海", "广州", "深圳", "成都", "杭州", "重庆", "西安", "武汉", "南京",
            "苏州", "天津", "长沙", "郑州", "青岛", "合肥", "宁波", "厦门", "福州", "济南",
            "大连", "沈阳", "昆明", "哈尔滨", "长春", "石家庄", "太原", "南昌", "贵阳", "南宁",
            "兰州", "乌鲁木齐", "海口", "银川", "西宁", "呼和浩特", "拉萨", "温州", "无锡",
            "佛山", "东莞", "珠海", "中山", "惠州", "泉州", "常州", "徐州", "烟台", "潍坊",
            "唐山", "保定", "洛阳", "襄阳", "宜昌", "株洲", "岳阳", "赣州", "芜湖", "嘉兴",
            "绍兴", "金华", "台州", "三亚", "桂林", "遵义", "绵阳", "大理", "丽江", "香港",
            "澳门", "台北",
        },
        key=len,
        reverse=True,
    )
)

#: 常见商圈 / 步行街 / 商业区（按长度倒序匹配）
DISTRICTS: tuple[str, ...] = tuple(
    sorted(
        {
            "春熙路", "太古里", "宽窄巷子", "天府广场", "建设路", "万象城", "大悦城",
            "三里屯", "国贸", "中关村", "望京", "西单", "王府井", "五道口",
            "陆家嘴", "南京路", "淮海路", "静安寺", "徐家汇", "五角场", "新天地",
            "天河城", "体育西", "珠江新城", "北京路", "上下九", "岗顶", "江南西", "正佳广场",
            "观音桥", "解放碑", "南坪", "杨家坪",
            "江汉路", "光谷", "楚河汉街", "街道口",
            "武林广场", "湖滨", "钱江新城", "湖滨银泰",
            "五一广场", "黄兴路", "太平街",
            "新街口", "夫子庙", "观前街",
            "滨江道", "和平路", "东门", "华强北", "海岸城", "万象天地", "大学城",
            "正弘城", "二七广场", "泉城路", "台东", "观音桥步行街",
        },
        key=len,
        reverse=True,
    )
)

#: 品类别名 → 规范品类名
CATEGORY_SYNONYMS: dict[str, str] = {
    "奶茶": "奶茶", "茶饮": "奶茶", "新茶饮": "奶茶", "果茶": "奶茶", "奶茶店": "奶茶",
    "咖啡": "咖啡", "咖啡馆": "咖啡", "咖啡店": "咖啡",
    "火锅": "火锅", "涮锅": "火锅", "串串": "火锅", "火锅店": "火锅",
    "快餐": "快餐", "简餐": "快餐", "盖饭": "快餐", "盒饭": "快餐",
    "小吃": "小吃", "麻辣烫": "小吃", "米线": "小吃", "面馆": "小吃", "粉面": "小吃",
    "拉面": "小吃", "兰州拉面": "小吃", "卤味": "小吃", "炸串": "小吃", "沙县小吃": "小吃",
    "烧烤": "烧烤", "烤肉": "烧烤", "烧烤店": "烧烤",
    "烘焙": "烘焙", "面包": "烘焙", "蛋糕": "烘焙", "甜品": "烘焙", "甜品店": "烘焙",
    "早餐": "早餐", "早点": "早餐",
    "中餐": "中餐", "家常菜": "中餐", "川菜": "中餐", "湘菜": "中餐", "粤菜": "中餐",
    "西餐": "西餐", "牛排": "西餐", "意面": "西餐",
    "日料": "日料", "寿司": "日料", "日本料理": "日料",
    "汉堡": "快餐", "炸鸡": "快餐", "披萨": "快餐", "汉堡包": "快餐",
    "轻食": "轻食", "沙拉": "轻食",
    "酒馆": "酒馆", "小酒馆": "酒馆", "清吧": "酒馆",
}
_CATEGORY_ORDER: tuple[tuple[str, str], ...] = tuple(
    sorted(CATEGORY_SYNONYMS.items(), key=lambda kv: len(kv[0]), reverse=True)
)

#: 品类 → 默认店型（规则推断，需用户确认）
STORE_TYPE_BY_CATEGORY: dict[str, str] = {
    "火锅": "mall", "中餐": "mall", "西餐": "mall", "日料": "mall", "酒馆": "mall",
    "奶茶": "community", "咖啡": "community", "快餐": "community", "小吃": "community",
    "烧烤": "community", "烘焙": "community", "早餐": "community", "轻食": "community",
}

#: 品牌 → 品类（规则推断，需用户确认；按长度倒序匹配）
BRAND_CATEGORY: dict[str, str] = {
    "蜜雪冰城": "奶茶", "喜茶": "奶茶", "奈雪的茶": "奶茶", "奈雪": "奶茶", "古茗": "奶茶",
    "茶百道": "奶茶", "沪上阿姨": "奶茶", "一点点": "奶茶", "益禾堂": "奶茶",
    "书亦烧仙草": "奶茶", "霸王茶姬": "奶茶",
    "瑞幸咖啡": "咖啡", "瑞幸": "咖啡", "星巴克": "咖啡", "库迪咖啡": "咖啡", "库迪": "咖啡",
    "Manner": "咖啡", "Manner咖啡": "咖啡",
    "海底捞": "火锅", "呷哺呷哺": "火锅",
    "肯德基": "快餐", "麦当劳": "快餐", "华莱士": "快餐", "老乡鸡": "快餐", "正新鸡排": "快餐",
    "沙县小吃": "小吃", "绝味鸭脖": "小吃", "周黑鸭": "小吃", "杨国福": "小吃",
    "张亮麻辣烫": "小吃", "兰州拉面": "小吃", "喜家德": "小吃",
    "必胜客": "西餐", "萨莉亚": "西餐",
}
_BRAND_ORDER: tuple[str, ...] = tuple(sorted(BRAND_CATEGORY.keys(), key=len, reverse=True))

_STORE_TYPE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("mall", ("商场店", "商场", "购物中心", "综合体", "mall")),
    ("community", ("社区店", "社区", "小区", "住宅区", "家门口")),
    ("street", ("街边店", "街边", "临街店", "临街", "街铺", "路边店", "路边")),
)
_ALL_STORE_TYPE_WORDS: tuple[str, ...] = tuple(
    kw for _, kws in _STORE_TYPE_KEYWORDS for kw in kws
)

_EXPERIENCE_RULES: tuple[tuple[str, str], ...] = (
    ("first_time", r"(首次|第一次|没开过店|没开过|没做过|没有经验|没经验|无经验|零基础|新手|小白)"),
    ("first_time", r"(刚开始做|刚入行|准备开第一家)"),
    ("experienced", r"(开过.{0,4}(店|年|家)|开了.{0,4}(店|年|家)|做过.{0,4}(餐饮|店|年)|干了.{0,4}年|有.{0,2}经验|有经验|老手|加盟过)"),
)

_INVOLVEMENT_RULES: tuple[tuple[str, str], ...] = (
    ("managed", r"(托管经营|托管|委托管理|请人管理|雇人管理|请店长|请人看店|雇人看店|纯投资|不管店|不参与经营)"),
    ("part_time", (
        r"(兼职|副业|不辞职|周末看店|下班后看店|空余时间看店|不亲自看店"
        r"|家人.{0,4}(?:看店|守店|照看|帮忙|帮看|盯店|管店)"
        r"|(?:老婆|太太|爱人|媳妇|父母|爸妈|家里人|亲戚|朋友).{0,4}"
        r"(?:看店|守店|照看|帮忙|帮看|盯店|管店))"
    )),
    ("full_time", r"(全职|自己看店|自己守店|自己经营|自己管店|自己盯店|亲自看店|亲自经营|本人看店|辞职开店|自己当店长)"),
)

#: 风险偏好正向表达（按优先级：保守 → 进取 → 均衡）
_RISK_RULES: tuple[tuple[str, str], ...] = (
    ("conservative", (
        r"(保守|稳健|求稳|稳一点|稳妥|稳当|稳着来|先稳|低风险"
        r"|风险.{0,3}(?:小|低)|(?:怕|担心|害怕).{0,3}风险"
        r"|不愿冒|不想冒|不敢冒|别太冒险|不要太冒险)"
    )),
    ("aggressive", (
        r"(激进|进取|高收益|高风险|高回报|追求高回报|搏一把|拼一把|冲一把|想搏"
        r"|冒险一点|愿意冒|敢冒|(?:敢于|愿意|想|要)冒险"
        r"|(?:能|可以|能够|愿意)(?:接受|承受|承担).{0,4}风险|不怕.{0,3}风险|承受风险)"
    )),
    ("balanced", r"(均衡|适中|平衡|中等风险|一般风险|风险中性)"),
)

#: 风险偏好的否定式（「不想冒太大风险」「不想激进」「不想保守」）——先处理，避免误判正向词
_RISK_NEGATION_RE = re.compile(
    r"(?:不太想|不想太|不想|不要|别太?|不愿意?|不敢|没那么|不打算|不考虑)[^，。；,;]{0,4}"
    r"(保守|稳健|求稳|稳妥|低风险|激进|进取|高风险|高回报|冒险|风险)"
)
#: 否定目标属于「保守侧」→ 归均衡（如「不想保守」）；其余（拒绝风险/进取）→ 归保守
_NEGATED_CONSERVATIVE_TARGETS: tuple[str, ...] = ("保守", "稳健", "求稳", "稳妥", "低风险")

#: 字段别名（确认目标 / 纠正上下文 / 期望字段归一）
FIELD_ALIASES: dict[str, str] = {
    "总预算": "budget", "预算": "budget", "总投资": "budget", "启动资金": "budget",
    "城市": "city", "商圈": "business_district", "区域": "business_district", "步行街": "business_district",
    "品类": "category", "品牌": "brand", "店型": "store_type", "面积": "area_sqm",
    "经营经验": "experience", "经验": "experience",
    "在店程度": "involvement", "在店": "involvement", "参与经营": "involvement",
    "风险偏好": "risk_preference",
    "加盟费": "franchise_fee", "租金": "monthly_rent", "月租": "monthly_rent", "房租": "monthly_rent",
    "工资": "average_salary", "月薪": "average_salary", "人均月薪": "average_salary", "人均工资": "average_salary",
    "候选点位": "candidate_sites", "候选点": "candidate_sites", "备选点位": "candidate_sites",
    "参考店": "reference_store", "标杆店": "reference_store",
}
_ALIAS_ORDER: tuple[tuple[str, str], ...] = tuple(
    sorted(FIELD_ALIASES.items(), key=lambda kv: len(kv[0]), reverse=True)
)

#: 金额关键词 → 槽位（顺序即匹配优先级）
_MONEY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("franchise_fee", ("加盟费", "加盟金", "代理费", "品牌使用费")),
    ("monthly_rent", ("月租金", "租金", "房租", "月租", "店租")),
    ("average_salary", ("人均月薪", "人均工资", "人均薪资", "月薪", "工资", "员工薪水", "人均", "人工")),
    ("budget", ("总预算", "预算", "总投资", "启动资金", "本钱", "资金", "投入")),
)

_NUM_SRC = r"(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万]+)"
_NUM_TOKEN_RE = re.compile(_NUM_SRC)
_MONEY_RE = re.compile(
    rf"(?P<num>{_NUM_SRC})\s*(?P<unit>万元|万块|万|千元|千|元|块钱|块)?"
    r"(?!\s*(?:年|个月|月|人|位|个|家|平|平方|平米|㎡|m²|天|日|倍|%|％|号|路|楼|层|米|公里|km|岁|次|分|周|星期|小时|点|度))"
)
_AREA_RE = re.compile(rf"(?P<num>{_NUM_SRC})\s*(?:平方米|平方|平米|㎡|m²|平)")
_COUNT_RE = re.compile(rf"(?P<num>{_NUM_SRC})\s*(?:人|位)")

_SENTENCE_SPLIT = re.compile(r"[。！!？?\n]+")
_CLAUSE_SPLIT = re.compile(r"[，,;；、]+")
_REF_STORE_RE = re.compile(r"(参考店|标杆店|同品牌店|对标店)")
_OWN_RE = re.compile(r"(我的|我们家|我们|我自己|自己店)")
_ANNUAL_RE = re.compile(r"(年租金|年租|一年|每年|按年)")
_ANNUAL_REVENUE_RE = re.compile(r"(年营收|年营业额|年销售额|一年营收)")
#: 参考店分句里可能跟的指标（无「参考店」字样也归参考店）
_REF_CONTENT_RE = re.compile(
    r"(日客流|日均客流|每天客流|客流|客单价|月营收|月营业额|月销售额|营业额|月租金|租金|房租|指数)"
)
#: 出现这些词的分句属于用户自己的信息，不再归参考店
_NON_REF_RE = re.compile(
    r"(预算|总预算|加盟费|加盟金|面积|城市|商圈|区域|品类|品牌|店型|经验|在店|风险偏好|我的|我们|我自己)"
)
_BRAND_NEG_RE = re.compile(r"(还没想好|没想好|还没定|没定|还没确定|没确定|不确定|不知道)")
_BRAND_SELF_RE = re.compile(r"(不想加盟|不加盟|不做加盟|自己干|自己开店|自营|自己的品牌|自有品牌|自己做品牌)")
_BRAND_NOUN_STOP = ("品牌", "店", "奶茶", "咖啡", "餐饮", "火锅", "快餐", "小吃", "项目", "加盟", "一个", "某")

# 纠正句
_AMT_PAT = rf"{_NUM_SRC}\s*(?:万元|万块|万|千元|千|元|块钱|块)?"
_AREA_PAT = rf"{_NUM_SRC}\s*(?:平方米|平方|平米|㎡|m²|平)?"
_CORR_MONEY_RE = re.compile(
    rf"(?:不是|并非|不叫|没有|错了[，,]?)\s*(?P<old>{_AMT_PAT})\s*[，,、]?\s*"
    rf"(?:而是|是|改成了?|应该是|实际是|现在是)\s*(?P<new>{_AMT_PAT})"
)
_CORR_AREA_RE = re.compile(
    rf"(?:不是|并非)\s*(?P<old>{_AREA_PAT})\s*[，,、]?\s*"
    rf"(?:而是|是|改成了?|应该是|实际是)\s*(?P<new>{_AREA_PAT})"
)
_CORR_ENUM_RE = re.compile(
    r"(?:不是|不要)\s*(?P<old>[^\s，。,;；、]{1,10})\s*[，,、]?\s*"
    r"(?:而是|改成|改为|换成|要|是)\s*(?P<new>[^\s，。,;；、]{1,10})"
)
_UPDATE_RE = re.compile(
    r"(?P<kw>总预算|预算|加盟费|租金|房租|月租|工资|月薪|人均月薪|人均工资|面积|店型|品类|品牌|城市|商圈|区域|"
    r"经营经验|经验|在店程度|在店|风险偏好)"
    r"[^，。,;；]{0,6}?(?:改成|改为|调整为|调整到|换成|更正为|改到|更新为|换成)\s*(?P<val>[^，。,;；。]+)"
)

# 回复识别
_STRONG_CONFIRM = ("确认", "确定", "没问题", "没错", "同意", "都行", "就这样", "是对的")
_WEAK_CONFIRM = ("对的", "对", "可以", "好的", "好吧", "好", "行", "是的", "是", "嗯")
_STRONG_REJECT = ("不对", "不行", "取消", "算了", "拒绝", "不要", "不确认", "不同意", "重来", "重新填", "换一个", "先不要", "都不对")
_ALL_REPLY_WORDS = tuple(sorted(set(_STRONG_CONFIRM + _WEAK_CONFIRM + _STRONG_REJECT), key=len, reverse=True))
_FILLER_CHARS = "的了吗吧呢呀啊那就先都全部所有这些这个把给我你您它嗯个一应该行好是对没问题请帮我看看一下谢谢多谢麻烦可以能再想再确认下里"
_USE_DEFAULT_RE = re.compile(r"^(?:就)?(?:用|按|使用)?默认(?:吧|就行|即可|好了)?$")
_USE_DEFAULT_ALSO = ("都可以", "随便", "你定", "听你的", "你看着办", "按你说的")


@dataclass
class Extraction:
    """一次用户消息的抽取结果（落槽与状态判定由 dialogue 负责）。"""

    explicit: dict[str, Any] = field(default_factory=dict)
    inferred: dict[str, Any] = field(default_factory=dict)
    corrections: dict[str, Any] = field(default_factory=dict)
    confirm: bool = False
    reject: bool = False
    confirm_targets: list[str] = field(default_factory=list)
    use_default: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def has_values(self) -> bool:
        return bool(self.explicit or self.inferred or self.corrections)


@dataclass
class _Hit:
    start: int
    end: int
    value: float
    unit: str = ""
    text: str = ""


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------


def extract_message(
    text: str,
    *,
    expected_field: Optional[str] = None,
    existing_values: Optional[Mapping[str, Any]] = None,
) -> Extraction:
    """从一条中文消息中抽取槽位值与回复意图。

    Args:
        text: 用户原文。
        expected_field: 上一轮 Agent 追问的字段（短回答如「25 万」「春熙路」靠它归一）。
        existing_values: 当前槽位取值（纠正句按旧值反查字段用）。
    """
    ex = Extraction()
    raw = (text or "").strip()
    if not raw:
        return ex
    existing = dict(existing_values or {})

    # 1) 纠正句（先处理并从文本中抹掉，避免旧值被当成新值再抽一次）
    masked, corrections, corr_spans = _extract_corrections(raw, expected_field, existing)
    ex.corrections.update(corrections)

    # 2) 回复意图（确认 / 拒绝 / 采用默认）
    ex.confirm, ex.reject, ex.confirm_targets, ex.use_default = _detect_reply(masked)

    # 3) 候选点位（含顿号列表，需在分句前整体抽取）
    masked = _extract_candidate_sites(masked, ex)

    # 4) 参考店 / 普通槽位分句抽取（返回去掉参考店分句后的文本）
    plain_text = _extract_clauses(masked, ex)

    # 5) 文本级抽取（城市 / 商圈 / 品类 / 品牌 / 店型 / 经验 / 在店程度 / 风险偏好）
    #    参考店分句里的店名/金额不参与普通槽位抽取（避免「参考店叫太古里店」被当成商圈）。
    _extract_text_level(plain_text, ex)

    # 6) 规则推断：品牌→品类、品类→店型
    _apply_rule_inferences(plain_text, ex)

    # 7) 短回答按「上一轮追问字段」归一
    if expected_field:
        _coerce_expected(expected_field, masked, ex)

    return ex


# ---------------------------------------------------------------------------
# 文本归一与数字命中
# ---------------------------------------------------------------------------


def _normalize_text(text: str) -> str:
    """抽取前的轻量文本归一（只做写法规整，不改语义）。"""
    s = text
    # 「25到30万」→「25万到30万」（区间取先提到的下限，单位不丢）
    s = re.sub(
        r"(\d+(?:\.\d+)?)\s*(?:到|至|~|-|—)\s*(\d+(?:\.\d+)?)\s*(万|千)",
        lambda m: f"{m.group(1)}{m.group(3)}到{m.group(2)}{m.group(3)}",
        s,
    )
    # 「1万2」→「12000」（阿拉伯口语简写）
    s = re.sub(
        r"(\d+(?:\.\d+)?)\s*万\s*([1-9])(?![\d万千百十])",
        lambda m: str(float(m.group(1)) * 10000.0 + float(m.group(2)) * 1000.0),
        s,
    )
    # 「1万2千」→「12000」
    s = re.sub(
        r"(\d+(?:\.\d+)?)\s*万\s*([1-9])\s*千",
        lambda m: str(float(m.group(1)) * 10000.0 + float(m.group(2)) * 1000.0),
        s,
    )
    return s


def _money_hits(text: str) -> list[_Hit]:
    hits: list[_Hit] = []
    for m in _MONEY_RE.finditer(text):
        num_text = m.group("num")
        val = parse_number(num_text)
        if val is None:
            continue
        unit = m.group("unit") or ""
        # 单个中文数字且无量词（如「一家」被排除后残留的「统一」）不作为金额
        if unit == "" and len(num_text) == 1 and num_text in "零〇一二两三四五六七八九十百千万":
            continue
        mult = {"万元": 10000.0, "万块": 10000.0, "万": 10000.0, "千元": 1000.0, "千": 1000.0}.get(unit, 1.0)
        value = val * mult
        if value <= 0:
            continue
        hits.append(_Hit(m.start(), m.end(), value, unit, m.group(0)))
    return hits


def _area_hits(text: str) -> list[_Hit]:
    hits: list[_Hit] = []
    for m in _AREA_RE.finditer(text):
        val = parse_number(m.group("num"))
        if val is None or val <= 0:
            continue
        hits.append(_Hit(m.start(), m.end(), val, "㎡", m.group(0)))
    return hits


# ---------------------------------------------------------------------------
# 纠正句
# ---------------------------------------------------------------------------


def _apply_spans(text: str, spans: list[tuple[int, int, str]]) -> str:
    if not spans:
        return text
    ordered = sorted(spans)
    merged: list[tuple[int, int, str]] = []
    for start, end, repl in ordered:
        if merged and start < merged[-1][1]:
            continue  # 与已处理区间重叠，跳过
        merged.append((start, end, repl))
    out: list[str] = []
    cursor = 0
    for start, end, repl in merged:
        out.append(text[cursor:start])
        out.append(repl)
        cursor = end
    out.append(text[cursor:])
    return "".join(out)


def _field_from_keyword(text: str) -> Optional[str]:
    for alias, fid in _ALIAS_ORDER:
        if alias in text:
            return fid
    return None


def _money_field_from_keywords(text: str) -> Optional[str]:
    for fid, kws in _MONEY_KEYWORDS:
        if any(kw in text for kw in kws):
            return fid
    if "面积" in text:
        return "area_sqm"
    return None


def _field_by_existing_value(value: float, existing: Mapping[str, Any]) -> Optional[str]:
    best: Optional[str] = None
    for fid, old in existing.items():
        if old is None or isinstance(old, bool) or not isinstance(old, (int, float)):
            continue
        if fid not in MONEY_FIELDS and fid != "area_sqm":
            continue
        denom = max(1.0, abs(float(old)))
        if abs(float(old) - float(value)) / denom <= 0.02:
            best = fid
            break
    return best


def _parse_enum_any(token: str) -> Optional[tuple[str, str]]:
    raw = (token or "").strip()
    if not raw:
        return None
    for fid in ENUM_FIELDS:
        got = normalize_enum(fid, raw)
        if got is not None:
            return fid, got
    return None


def _extract_corrections(
    text: str,
    expected_field: Optional[str],
    existing: Mapping[str, Any],
) -> tuple[str, dict[str, Any], list[tuple[int, int, str]]]:
    corrections: dict[str, Any] = {}
    spans: list[tuple[int, int, str]] = []

    # 金额纠正：不是 30 万，是 25 万
    for m in _CORR_MONEY_RE.finditer(text):
        old = parse_amount_text(m.group("old"))
        new = parse_amount_text(m.group("new"))
        if old is None or new is None or new <= 0:
            continue
        ctx = text[max(0, m.start() - 18): min(len(text), m.end() + 12)]
        field = _money_field_from_keywords(ctx)
        if field not in MONEY_FIELDS:
            field = _field_by_existing_value(old, existing)
        if field is None and expected_field in MONEY_FIELDS:
            field = expected_field
        if field not in MONEY_FIELDS:
            continue
        corrections[field] = round(float(new), 2)
        spans.append((m.start(), m.end(), "，"))

    # 面积纠正：不是 40 平，是 50 平
    for m in _CORR_AREA_RE.finditer(text):
        old = parse_amount_text(m.group("old"))
        new = parse_amount_text(m.group("new"))
        if old is None or new is None or new <= 0:
            continue
        if not re.search(r"[平㎡]|m²", m.group("old") + m.group("new")):
            continue
        corrections["area_sqm"] = round(float(new), 2)
        spans.append((m.start(), m.end(), "，"))

    # 枚举纠正：不是商场店，是社区店
    for m in _CORR_ENUM_RE.finditer(text):
        old_p = _parse_enum_any(m.group("old"))
        new_p = _parse_enum_any(m.group("new"))
        if old_p and new_p and old_p[0] == new_p[0]:
            corrections[old_p[0]] = new_p[1]
            spans.append((m.start(), m.end(), "，"))

    # 关键词 + 更新动词：预算改成 28 万
    for m in _UPDATE_RE.finditer(text):
        kw = m.group("kw")
        raw_val = m.group("val").strip()
        fid = FIELD_ALIASES.get(kw) or kw
        val = _parse_raw_value(fid, raw_val)
        if val is None:
            continue
        corrections[fid] = val
        spans.append((m.start(), m.end(), "，"))

    masked = _apply_spans(text, spans)
    return masked, corrections, spans


def _parse_raw_value(field_id: str, raw: str) -> Any:
    raw = (raw or "").strip()
    if not raw:
        return None
    if field_id in MONEY_FIELDS:
        val = parse_amount_text(raw)
        return round(val, 2) if val is not None and val > 0 else None
    if field_id == "area_sqm":
        m = _AREA_RE.search(raw)
        if m:
            val = parse_number(m.group("num"))
            return float(val) if val is not None and val > 0 else None
        val = parse_amount_text(raw)
        return float(val) if val is not None and val > 0 else None
    if field_id in ENUM_FIELDS:
        return normalize_enum(field_id, raw)
    if field_id in ("city", "business_district", "category", "brand"):
        cleaned = raw.strip("的了吧呢 ")
        return cleaned or None
    return None


# ---------------------------------------------------------------------------
# 确认 / 拒绝 / 默认
# ---------------------------------------------------------------------------


def _detect_reply(text: str) -> tuple[bool, bool, list[str], bool]:
    s = (text or "").strip()
    if not s:
        return False, False, [], False
    if _USE_DEFAULT_RE.fullmatch(s) or s in _USE_DEFAULT_ALSO:
        return False, False, [], True

    has_strong_confirm = any(w in s for w in _STRONG_CONFIRM)
    has_weak_confirm = any(w in s for w in _WEAK_CONFIRM) or s.lower() in ("ok", "okay", "yes", "y")
    # 风险偏好否定式（「不要太激进」「不要冒险」「别太保守」）是取值表达，不是拒绝回复：
    # 先把这些片段抹掉再识别拒绝词（单说「不要」仍算拒绝）。
    risk_negation_spans = [
        (m.start(), m.end(), "，") for m in _RISK_NEGATION_RE.finditer(s)
    ]
    reject_view = _apply_spans(s, risk_negation_spans) if risk_negation_spans else s
    has_strong_reject = any(w in reject_view for w in _STRONG_REJECT)

    residual = s
    for w in _ALL_REPLY_WORDS:
        residual = residual.replace(w, "")
    for alias, _ in _ALIAS_ORDER:
        residual = residual.replace(alias, "")
    for fid in SLOT_ORDER:
        residual = residual.replace(fid, "")
    for ch in _FILLER_CHARS:
        residual = residual.replace(ch, "")
    residual = re.sub(r"[\s，,。.！!？?、~～…：:]+", "", residual)
    pure = residual == ""

    # 只有「纯确认 / 纯拒绝」（没有附带新信息）才把回复里的字段名当作确认目标；
    # 带新内容的消息（如「确认，预算25万」）按「确认/拒绝全部待确认项」处理。
    targets = _confirm_targets(s) if pure else []
    if has_strong_reject:
        starts_with_reject = reject_view.lstrip("， ").startswith(_STRONG_REJECT)
        is_reject = pure or starts_with_reject or not re.search(r"\d", reject_view)
        return False, is_reject, targets if is_reject else [], False

    confirm = False
    if has_strong_confirm:
        confirm = True
    elif pure and has_weak_confirm:
        confirm = True
    if not confirm:
        return False, False, [], False
    return True, False, targets, False


def _confirm_targets(text: str) -> list[str]:
    targets: list[str] = []
    for alias, fid in _ALIAS_ORDER:
        if alias in text and fid not in targets:
            targets.append(fid)
    for fid in SLOT_ORDER:
        if fid in text and fid not in targets:
            targets.append(fid)
    return targets


# ---------------------------------------------------------------------------
# 分句抽取：候选点位 / 参考店 / 金额 / 面积
# ---------------------------------------------------------------------------


def _extract_candidate_sites(text: str, ex: Extraction) -> str:
    """抽取候选点位列表，并把该段从文本中抹掉（避免点位名被当成商圈/城市）。"""
    m = re.search(r"(?:候选点位|候选点|备选点位|备选点)(?:是|为|有|：|:)?\s*([^。；;！!？?\n]+)", text)
    if not m:
        return text
    raw = m.group(1).strip()
    if not raw:
        return text
    parts = [p for p in re.split(r"[、,，/]", raw) if p.strip()]
    if len(parts) == 1 and "和" in parts[0]:
        parts = [p for p in parts[0].split("和") if p.strip()]
    names: list[str] = []
    for p in parts:
        item = p.strip(" 　的")
        item = re.sub(r"(等|两个|三个|几个)?(候选点位|候选点|备选点位|备选点|门店)$", "", item).strip()
        if item:
            names.append(item)
    if names:
        ex.explicit["candidate_sites"] = names
    return text[: m.start()] + "，" + text[m.end():]


def _extract_clauses(text: str, ex: Extraction) -> str:
    """分句抽取；返回「去掉参考店分句后」的普通文本（供文本级抽取用）。"""
    if not _REF_STORE_RE.search(text):
        for sentence in _SENTENCE_SPLIT.split(text):
            sentence = sentence.strip()
            if not sentence:
                continue
            for clause in _CLAUSE_SPLIT.split(sentence):
                clause = clause.strip()
                if clause:
                    _extract_plain_clause(clause, ex)
        return text

    plain: list[str] = []
    for sentence in _SENTENCE_SPLIT.split(text):
        sentence = sentence.strip()
        if not sentence:
            continue
        in_ref = False
        for clause in _CLAUSE_SPLIT.split(sentence):
            clause = clause.strip()
            if not clause:
                continue
            if _REF_STORE_RE.search(clause):
                in_ref = True
                _extract_reference_clause(clause, ex)
                continue
            if in_ref:
                if _OWN_RE.search(clause) or _NON_REF_RE.search(clause):
                    in_ref = False
                elif _REF_CONTENT_RE.search(clause):
                    _extract_reference_clause(clause, ex)
                    continue
                else:
                    in_ref = False
            _extract_plain_clause(clause, ex)
            plain.append(clause)
    return "，".join(plain)


def _extract_reference_clause(clause: str, ex: Extraction) -> None:
    disp = _normalize_text(clause)
    ref: dict[str, Any] = dict(ex.explicit.get("reference_store") or {})

    m = re.search(rf"(?:客流指数|指数)\s*(?:是|为|有|大概|约|：|:)?\s*({_NUM_SRC})", disp)
    if m:
        val = parse_number(m.group(1))
        if val is not None and val > 0:
            ref["traffic_index"] = float(val)
    else:
        m = re.search(
            rf"(?:日客流|日均客流|每天客流|日客流|客流)\s*(?:是|为|有|大概|约|：|:)?\s*({_NUM_SRC})\s*(?:人|位)?",
            disp,
        )
        if m:
            val = parse_number(m.group(1))
            if val is not None and val > 0:
                ref["daily_customers"] = float(val)

    m = re.search(rf"客单价\s*(?:是|为|有|大概|约|：|:)?\s*({_NUM_SRC})", disp)
    if m:
        val = parse_number(m.group(1))
        if val is not None and val > 0:
            ref["average_order_value"] = float(val)

    m = re.search(rf"(?:月营收|月营业额|月销售额|营业额)\s*(?:是|为|有|大概|约|：|:)?\s*({_NUM_SRC})\s*(万元|万|元|千元)?", disp)
    if m:
        val = parse_number(m.group(1))
        unit = m.group(2) or ""
        if val is not None and val > 0:
            val = val * {"万元": 10000.0, "万": 10000.0, "千元": 1000.0}.get(unit, 1.0)
            if _ANNUAL_REVENUE_RE.search(disp):
                val = val / 12.0
            ref["monthly_revenue"] = round(float(val), 2)

    m = re.search(rf"(?:月租金|租金|房租)\s*(?:是|为|有|大概|约|：|:)?\s*({_NUM_SRC}\s*(?:万元|万|千元|千|元|块)?)", disp)
    if m:
        val = parse_amount_text(m.group(1))
        if val is not None and val > 0:
            if _ANNUAL_RE.search(disp):
                val = val / 12.0
            ref["monthly_rent"] = round(float(val), 2)

    nm = re.search(r"参考店(?:叫|是|名字是)?[：:\s]?([\u4e00-\u9fa5A-Za-z0-9]{2,12})", disp)
    if nm:
        cand = nm.group(1)
        if not any(k in cand for k in ("日客流", "客单价", "月租金", "租金", "月营收", "营业额", "客流", "指数")):
            ref["store_name"] = cand

    if ref:
        ex.explicit["reference_store"] = ref


def _extract_plain_clause(clause: str, ex: Extraction) -> None:
    disp = _normalize_text(clause)
    money_hits = _money_hits(disp)
    area_hits = _area_hits(disp)
    used: set[int] = set()

    # 面积（带单位：40平 / 50 平米 / 60㎡）
    if area_hits:
        ex.explicit["area_sqm"] = round(float(area_hits[0].value), 2)
        for idx, h in enumerate(money_hits):
            if h.start < area_hits[0].end and h.end > area_hits[0].start:
                used.add(idx)

    # 金额字段：按关键词就近取数
    for fid, kws in _MONEY_KEYWORDS:
        pos = _find_keyword_pos(disp, kws)
        if pos is None:
            continue
        hit_idx = _nearest_hit(money_hits, pos, used)
        if hit_idx is None:
            continue
        hit = money_hits[hit_idx]
        value = hit.value
        if fid == "monthly_rent" and _ANNUAL_RE.search(disp):
            value = value / 12.0
        ex.explicit[fid] = round(float(value), 2)
        used.add(hit_idx)

    # 「面积40」这类无单位面积
    if "area_sqm" not in ex.explicit and "面积" in disp:
        pos = disp.find("面积")
        hit_idx = _nearest_hit(money_hits, pos, used, allow_units=("", "元", "块"))
        if hit_idx is not None:
            hit = money_hits[hit_idx]
            ex.explicit["area_sqm"] = round(float(hit.value), 2)
            used.add(hit_idx)


def _find_keyword_pos(text: str, keywords: tuple[str, ...]) -> Optional[int]:
    best: Optional[int] = None
    for kw in keywords:
        idx = text.find(kw)
        if idx >= 0 and (best is None or idx < best):
            best = idx
    return best


def _nearest_hit(
    hits: list[_Hit],
    pos: int,
    used: set[int],
    *,
    allow_units: Optional[tuple[str, ...]] = None,
) -> Optional[int]:
    best_idx: Optional[int] = None
    best_dist: Optional[int] = None
    for idx, h in enumerate(hits):
        if idx in used:
            continue
        if allow_units is not None and h.unit not in allow_units:
            continue
        # 优先关键词之后的数字（15 字内），其次关键词之前（10 字内）
        if h.start >= pos:
            dist = h.start - pos
            if dist > 16:
                continue
            score = dist
        else:
            dist = pos - h.end
            if dist > 10:
                continue
            score = dist + 100  # 之后的数字优先
        if best_dist is None or score < best_dist:
            best_dist = score
            best_idx = idx
    return best_idx


# ---------------------------------------------------------------------------
# 文本级抽取
# ---------------------------------------------------------------------------


def _extract_text_level(text: str, ex: Extraction) -> None:
    if not text:
        return

    # ---- 品牌 ----
    brand: Optional[str] = None
    occupied: list[tuple[int, int]] = []
    for name in _BRAND_ORDER:
        idx = text.find(name)
        if idx >= 0:
            brand = name
            occupied.append((idx, idx + len(name)))
            break
    if brand is None:
        m = re.search(r"加盟(?!费|金|后|前|店|条件|要求|模式|流程)\s*(?:一个|一家|个)?\s*([\u4e00-\u9fa5A-Za-z0-9]{2,12})", text)
        if m:
            cand = m.group(1)
            for stop in ("需要", "怎么", "多少", "大概", "怎么样", "好不", "行吗", "可以", "要多少"):
                cut = cand.find(stop)
                if cut > 0:
                    cand = cand[:cut]
            cand = cand.strip("的了吧呢 ")
            if (
                len(cand) >= 2
                and not any(k in cand for k in _BRAND_NOUN_STOP)
                and cand not in ("自己", "品牌", "项目")
            ):
                brand = cand
    if brand is None:
        ms = _BRAND_SELF_RE.search(text)
        if ms:
            brand = "自营"
        else:
            mn = _BRAND_NEG_RE.search(text)
            if mn and ("品牌" in text or "加盟" in text):
                brand = "待定"
    if brand:
        ex.explicit["brand"] = brand

    # ---- 品类 ----
    category: Optional[str] = None
    for kw, canonical in _CATEGORY_ORDER:
        idx = text.find(kw)
        if idx >= 0:
            category = canonical
            occupied.append((idx, idx + len(kw)))
            break
    if category:
        ex.explicit["category"] = category

    # ---- 店型 ----
    store_type: Optional[str] = None
    for value, kws in _STORE_TYPE_KEYWORDS:
        if any(kw in text for kw in kws):
            store_type = value
            break
    if store_type:
        ex.explicit["store_type"] = store_type

    # ---- 经验 ----
    experience: Optional[str] = None
    for value, pattern in _EXPERIENCE_RULES:
        if re.search(pattern, text):
            experience = value
            break
    if experience:
        ex.explicit["experience"] = experience

    # ---- 在店程度 ----
    involvement: Optional[str] = None
    for value, pattern in _INVOLVEMENT_RULES:
        if re.search(pattern, text):
            involvement = value
            break
    if involvement:
        ex.explicit["involvement"] = involvement

    # ---- 风险偏好 ----
    risk = _extract_risk_preference(text)
    if risk:
        ex.explicit["risk_preference"] = risk

    # ---- 商圈 / 区域 ----
    district: Optional[str] = None
    for name in DISTRICTS:
        idx = text.find(name)
        if idx >= 0 and not _overlaps(idx, idx + len(name), occupied):
            district = name
            occupied.append((idx, idx + len(name)))
            break
    if district is None:
        m = re.search(
            r"([\u4e00-\u9fa5A-Za-z]{2,8})(商圈|步行街|大学城|太古里|科技园|软件园|产业园|商业街|CBD)",
            text,
        )
        if m and not _overlaps(m.start(1), m.end(1), occupied):
            core = re.sub(r"^(?:我?想?开?在|去|到|于|位于|想在|开在|这边|这里)", "", m.group(1))
            for city_name in CITIES:
                if core.startswith(city_name) and len(core) > len(city_name):
                    core = core[len(city_name):]
                    break
            if len(core) >= 2:
                district = core + m.group(2)
    if district is None:
        m = re.search(r"(?:商圈|区域|地段)(?:是|为|选|在|：|:)?\s*([\u4e00-\u9fa5A-Za-z]{2,8})", text)
        if m and not _overlaps(m.start(1), m.end(1), occupied):
            cand = m.group(1)
            if not any(k in cand for k in ("的", "开店", "开店", "附近", "这边", "那边", "怎么样")):
                district = cand
    if district:
        ex.explicit["business_district"] = district

    # ---- 城市 ----
    city: Optional[str] = None
    for name in CITIES:
        idx = text.find(name)
        if idx >= 0 and not _overlaps(idx, idx + len(name), occupied):
            city = name
            occupied.append((idx, idx + len(name)))
            break
    if city is None:
        m = re.search(r"([\u4e00-\u9fa5]{2,3})市", text)
        if m:
            cand = m.group(1)
            bad_tail = ("超", "菜", "夜", "门", "集", "街", "场", "闹", "早", "城", "都", "上", "集贸", "股")
            if not cand.endswith(bad_tail) and not _overlaps(m.start(1), m.end(1), occupied):
                city = cand
    if city:
        ex.explicit["city"] = city


def _overlaps(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(start < s_end and end > s_start for s_start, s_end in spans)


def _extract_risk_preference(text: str) -> Optional[str]:
    """风险偏好抽取：先消除否定式（「不想冒太大风险」「不想激进」），再扫正向表达。

    - 否定「风险/冒险/激进/进取/高风险/高回报」→ 保守（conservative）；
    - 否定「保守/稳健/求稳/稳妥/低风险」→ 均衡（balanced），不误判为保守；
    - 否定片段先抹掉，避免把「不想激进」误判为 aggressive。
    """
    if not text:
        return None
    fallback: Optional[str] = None
    spans: list[tuple[int, int, str]] = []
    for match in _RISK_NEGATION_RE.finditer(text):
        target = match.group(1)
        value = "balanced" if target in _NEGATED_CONSERVATIVE_TARGETS else "conservative"
        if fallback is None:
            fallback = value
        spans.append((match.start(), match.end(), "，"))
    masked = _apply_spans(text, spans) if spans else text
    for value, pattern in _RISK_RULES:
        if re.search(pattern, masked):
            return value
    return fallback


# ---------------------------------------------------------------------------
# 规则推断
# ---------------------------------------------------------------------------


def _apply_rule_inferences(text: str, ex: Extraction) -> None:
    # 品牌 → 品类
    brand = ex.explicit.get("brand")
    if "category" not in ex.explicit and isinstance(brand, str) and brand in BRAND_CATEGORY:
        ex.inferred["category"] = BRAND_CATEGORY[brand]

    # 品类 → 默认店型（只在用户没提过任何店型词时）
    eff_category = ex.explicit.get("category") or ex.inferred.get("category")
    if "store_type" not in ex.explicit and eff_category in STORE_TYPE_BY_CATEGORY:
        if not any(kw in text for kw in _ALL_STORE_TYPE_WORDS):
            ex.inferred["store_type"] = STORE_TYPE_BY_CATEGORY[eff_category]


# ---------------------------------------------------------------------------
# 短回答按期望字段归一
# ---------------------------------------------------------------------------


_NEGATIVE_ANSWERS = (
    "还没想好", "没想好", "还没定", "没定", "不知道", "不确定", "随便", "都行", "你定", "不记得",
    "确认", "确定", "没问题", "好的", "可以", "不对", "取消", "算了", "不是", "默认", "嗯", "好",
)


def _coerce_expected(expected_field: str, text: str, ex: Extraction) -> None:
    # 确认/拒绝/默认回复不是对某个字段的取值，不做短回答归一
    if ex.confirm or ex.reject or ex.use_default:
        return
    if ex.explicit or ex.inferred or ex.corrections:
        return
    if expected_field in ex.explicit:
        return
    s = (text or "").strip().strip("。！!？?，,；; ")
    if not s:
        return

    if expected_field in MONEY_FIELDS:
        if re.search(r"\d|[零〇一二两三四五六七八九十百千万]", s) and len(s) <= 24:
            val = parse_amount_text(s)
            if val is not None and val > 0:
                ex.explicit[expected_field] = round(float(val), 2)
        return

    if expected_field == "area_sqm":
        m = re.search(rf"({_NUM_SRC})\s*(?:平方米|平方|平米|㎡|m²|平)?", s)
        if m and len(s) <= 16:
            val = parse_number(m.group(1))
            if val is not None and val > 0:
                ex.explicit["area_sqm"] = round(float(val), 2)
        return

    if expected_field in ENUM_FIELDS:
        norm = normalize_enum(expected_field, s)
        if norm is not None:
            ex.explicit[expected_field] = norm
        else:
            parsed = _parse_enum_any(s)
            if parsed and parsed[0] == expected_field:
                ex.explicit[expected_field] = parsed[1]
        return

    if expected_field in ("city", "business_district", "category", "brand"):
        if len(s) > 16 or re.search(r"[？?]", s):
            return
        if any(alias in s for alias in FIELD_ALIASES):
            return
        cleaned = re.sub(r"^(?:就|是|在|想开|开|做|加盟|叫|选|要)", "", s).strip("的吧了呢 ")
        if not cleaned or len(cleaned) > 12:
            return
        if cleaned in _NEGATIVE_ANSWERS:
            if expected_field == "brand":
                ex.explicit["brand"] = "待定"
            return
        if expected_field == "brand" and _BRAND_SELF_RE.search(s):
            ex.explicit["brand"] = "自营"
            return
        ex.explicit[expected_field] = cleaned


__all__ = [
    "Extraction",
    "extract_message",
    "STORE_TYPE_BY_CATEGORY",
    "BRAND_CATEGORY",
    "CATEGORY_SYNONYMS",
    "CITIES",
    "DISTRICTS",
    "FIELD_ALIASES",
    "slot_label",
]
