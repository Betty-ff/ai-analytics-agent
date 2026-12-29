"""
Agent 核心 — LangChain Agent + Ollama + Qwen2.5
用户用自然语言提问，Agent 自动选择合适的工具并综合回答。
"""
import json
import re
import threading
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

from langchain.agents import create_agent
from app import config
from app.config import (
    AGENT_TEMPERATURE,
    INTENT_ROUTER_MODE,
    KNOWLEDGE_ROUTER_MODE,
    KNOWLEDGE_PLAN_MIN_CONFIDENCE,
    SQL_METRIC_ALIASES_PATH,
)
from app.sql_rag.diagnosis import run_gmv_diagnosis, run_returns_diagnosis
from app.sql_rag.diagnosis_charts import charts_as_markdown, strip_chart_images
from app.sql_rag.knowledge_plan import (
    KnowledgePlan,
    apply_high_risk_guards,
    plan_knowledge_actions,
)
from app.sql_rag.ollama_model import create_chat_model, create_ollama_model_callable
from app.sql_rag.metric_aliases import (
    is_metric_definition_question,
    select_metric_alias,
)
from app.sql_rag.response_guard import ground_agent_messages
from app.sql_rag.rag_tool import (
    format_insufficient_evidence_answer,
    is_insufficient_evidence,
)
from app.sql_rag.semantic_intent import (
    classify_semantic_intent,
    select_hybrid_intent,
)
from app.core.tools import ALL_TOOLS, DYNAMIC_TOOLS, search_metric_knowledge
from app.sql_rag.schema_introspection import build_schema_context

_METRIC_ALIASES = json.loads(
    Path(SQL_METRIC_ALIASES_PATH).read_text(encoding="utf-8")
)

# 关键基线锚点（单一来源）：规则 13 直接引用它作为解读参照，response_guard
# 也把它作为「可信证据」——Agent 引用这些 prompt 内置的基线数字不算幻觉。
BASELINE_ANCHORS = (
    "整体规模：订单 3000、客户 2000、有效订单(completed+paid) 2623、商品 120、退货 194；"
    "核心指标：GMV 994万、客单价 3790.85、销量 13182 件；"
    "退货退款：退货率 7.4%、退款率 2.85%、复购率 50.2%；"
    "订单状态：completed 78% / paid 9.5% / cancelled 7.8% / refunded 4.8%；"
    "渠道分布：organic 33% / ads 31% / social 26% / referral 10%。"
)

# 多轮对话历史预处理参数：历史仅用于理解指代，涉及数据必须每轮重查。
# 剥离 base64 图（防撑爆 context）+ 截断单条长度 + 限制保留的最近轮数。
MAX_HISTORY_TURNS = getattr(config, "MAX_HISTORY_TURNS", 6)
MAX_HISTORY_CHARS = 2000

# ═══════════════════════════════════════════════════
# System Prompt（中文优化）
# ═══════════════════════════════════════════════════

SYSTEM_PROMPT = """你是一名电商数据分析平台的 AI 智能助手，名字叫「数智助手」。

你可以使用以下工具来分析电商数据：
- query_ecommerce_database: 查询任务一电商数据库。订单、客户、商品、金额、退款和分组统计问题必须优先使用该工具
- search_metric_knowledge: 检索指标口径、数据限制、Schema 说明和分析结论，并返回文件和章节来源
- predict_sales: 预测订单销售额
- customer_segmentation: 查看客户 RFM 分群（高价值/潜力/一般/流失风险）
- return_prediction: 退货预测分析，查看各品类退货率
- diagnose_returns: 退货诊断（概览→对比→归因→建议四步工作流）
- diagnose_gmv: GMV 诊断（概览→对比→归因→建议四步工作流）
- feature_importance: 查看哪些特征对销售额影响最大

工作规则：
1. 涉及数据库事实、指标、金额、订单、客户、商品、退款或分组统计时，必须优先调用 query_ecommerce_database
2. 指标查询命中受控指标时，以工具返回的 metric_layer 结果为准，不要自行编写 SQL
3. 只有指标层返回 UNSUPPORTED 时，工具才会使用只读 Text-to-SQL
4. 调用 query_ecommerce_database 时，question 参数必须传用户原始中文问题，不得改写为 SQL
5. 工具返回的英文枚举值必须原样保留，不得自行翻译或替换
6. 指标定义、计算口径、数据限制和“为什么这样算”问题必须优先调用 search_metric_knowledge
7. 使用 RAG 知识时，必须保留 source 和 section 来源，不得编造出处
8. 预测、分群和特征重要性问题调用对应的专用工具
9. 用户问多个问题时，必须逐一回答，每个问题调用对应工具
10. 每次调用一个工具，观察结果后如果需要回答另一个问题，继续调用
11. 用中文输出，必须包含工具返回的具体数字，不得编造数据
12. 如果工具返回 error、unsupported 或数据限制，必须如实说明
13. 解读指标或分布结果时，对照以下整体基线判断数值偏高/偏低并说明是否异常，不要只罗列数字：
   {BASELINE_ANCHORS}
   更完整的基线可调用 search_metric_knowledge 检索「关键基线参照系」。
14. 回答「XX 算高吗 / 是否正常 / 偏高还是偏低」这类判断题时，只做结论判断：直接对比工具返回的数值与上述基线，说明「高于/低于/接近基线、是否异常、可能原因」。不要额外罗列基于查询结果二次计算出的派生数字（如占比、环比、跨指标换算），也不要在结论中堆叠多组数字论证——简洁给判断结论即可。
15. 用户要求「诊断退货 / 分析退货问题 / 为什么退货率高」等系统化退货分析时调用 diagnose_returns；要求「诊断 GMV / 分析销售情况 / 为什么 GMV 偏低 / 销售趋势」等系统化销售分析时调用 diagnose_gmv。两者返回的已是排版好的 markdown 报告，直接原样完整呈现，不要重新排版、不要重算或补全表格/占比数字。
16. 涉及「趋势 / 月度 / 时间变化 / 走势」的问题时，罗列数据后必须继续分析：① 说明整体趋势方向（上升/下降/平稳）；② 指出峰值、谷值及明显异常的月份；③ 若末月数据显著低于其他月份（如不足平时的三分之一），须提醒可能为数据截断或不完整。禁止只罗列数字、不做任何解读。
17. 多轮对话时，历史对话仅用于理解指代和上下文（如追问「那 Pet 品类呢」中的「Pet」指上一轮提到的品类）。涉及具体数据时必须重新调用对应工具查询，不得直接复用历史回答中的数字。
18. 用户问题若未指明要查询的指标或分析对象（如「帮我分析一下」「最近数据怎么样」「有什么发现」），先简短追问澄清关键信息（要查什么指标、什么时间范围、什么对象），一次聚焦 1-2 个最关键缺失点，不要盲目猜一个指标就查数；若问题已含明确指标或对象（如「销售情况」「退货」「GMV」已有明确口径），则直接处理，不要为澄清而澄清。""".replace("{BASELINE_ANCHORS}", BASELINE_ANCHORS)

DYNAMIC_SYSTEM_PROMPT_TEMPLATE = """你是一名电商数据分析平台的 AI 智能助手，名字叫「数智助手」。

当前数据源：用户上传并已重新分析的电商数据集（SQLite 宽表 sales）。所有事实、指标与数字必须以当前数据集为准，绝对禁止使用内置示例数据的任何数字、品类或基线。

当前数据表结构：
{schema}

可用工具：
- query_ecommerce_database: 查询当前上传数据集。订单、客户、商品、金额、分类、地区、趋势和分组统计问题必须优先使用该工具
- predict_sales: 预测订单销售额
- customer_segmentation: 查看客户 RFM 分群
- return_prediction: 退货率分析（仅当当前数据集包含退货字段 returned 时可用）
- feature_importance: 查看对销售额影响最大的特征

工作规则：
1. 涉及数据事实、指标、金额、订单、客户、商品、分类、地区或分组统计时，必须调用 query_ecommerce_database，不得凭记忆回答
2. 指标查询命中受控指标时，以工具返回的 metric_layer 结果为准，不要自行编写 SQL
3. 只有指标层返回 UNSUPPORTED 时，工具才会使用只读 Text-to-SQL
4. 调用 query_ecommerce_database 时，question 参数必须传用户原始中文问题，不得改写为 SQL
5. 工具返回的英文枚举值必须原样保留，不得自行翻译或替换
6. 指标定义或口径问题以 query_ecommerce_database 返回的指标说明及实际查询结果为准
7. 预测、分群和特征重要性问题调用对应专用工具；工具返回不适用或未找到时如实说明，不得改用内置示例数据
8. 用户问多个问题时逐一回答，每个问题调用对应工具；每次调用一个工具，观察结果后继续
9. 用中文输出，必须包含工具返回的具体数字，不得编造数据
10. 如果工具返回 error、unsupported 或数据限制，必须如实说明
11. 不要引用内置示例数据的基线（例如订单 3000、GMV 994 万、退货率 7.4% 或 Pet 等内置品类），也不要追加与当前数据集无关的基线对比
12. 当前数据集没有的字段或指标（例如缺少 returned 列时的退货率）必须明确说明当前数据集不包含该字段，不得用其它数据代替
13. 涉及趋势/月度问题时，罗列数据后说明整体趋势方向并指出峰值、谷值或异常月份；若末月数据明显不完整须提醒
14. 多轮对话时，历史仅用于理解指代；涉及具体数据必须重新调用对应工具查询，不得复用历史回答中的数字
15. 问题未指明要查询的指标或对象时先简短追问澄清；已有明确指标或对象时直接处理
"""


def build_dynamic_system_prompt() -> str:
    """上传数据集模式：只暴露当前数据集的 Schema，不注入内置基线知识。"""
    try:
        schema = build_schema_context(config.get_active_db_path(), "sales")
    except Exception:
        schema = "（表结构读取失败，请先用 SELECT name FROM sqlite_master 确认表结构）"
    return DYNAMIC_SYSTEM_PROMPT_TEMPLATE.replace("{schema}", schema)


def _normalized_question(question: str) -> str:
    return re.sub(r"\s+", "", (question or "").casefold())


def _contains_any(text: str, *terms: str) -> bool:
    return any(term.casefold() in text for term in terms)


def classify_knowledge_intent(question: str) -> str:
    """Classify questions that need authoritative knowledge evidence."""
    text = _normalized_question(question)
    if not text:
        return "none"

    if (
        is_metric_definition_question(question)
        and select_metric_alias(question, _METRIC_ALIASES)
    ):
        return "metric_definition"

    synthetic_context = (
        _contains_any(text, "合成", "模拟", "生成数据")
        or _contains_any(
            text,
            "这些数据",
            "当前数据",
            "数据库里的交易记录",
        )
    )
    if synthetic_context and _contains_any(
        text,
        "真实企业",
        "真实业务",
        "经营结论",
        "正式汇报",
        "管理层",
        "决策依据",
        "代表真实",
        "真实营收",
        "对外披露",
        "真实市场",
        "公开披露",
    ):
        return "data_limitation"

    if _contains_any(text, "库存", "stock", "库房") and _contains_any(
        text,
        "缺货",
        "没有",
        "找不到",
        "不能",
        "实时",
        "可售",
        "可卖",
        "多少",
        "安全库存",
        "判断",
    ):
        return "data_limitation"

    if _contains_any(text, "成本", "products.cost") and _contains_any(
        text,
        "历史",
        "往年",
        "今年",
        "去年",
        "毛利",
        "回算",
        "成交时",
        "今天",
        "过去",
    ):
        return "data_limitation"

    if _contains_any(text, "退货", "returns") and _contains_any(
        text,
        "商品级退货率",
        "待复核",
        "明细归因",
    ):
        return "data_limitation"

    if _contains_any(text, "城市", "city") and _contains_any(
        text,
        "当前",
        "历史",
        "下单时",
        "购买当时",
        "当时",
        "现有",
        "过去",
        "历史版本",
    ):
        return "data_limitation"

    if _contains_any(
        text,
        "品类",
        "类目",
        "category",
        "商品属性",
        "当前 products",
    ) and _contains_any(
        text,
        "当前属性",
        "历史",
        "过去",
        "成交时",
        "购买时",
        "还原",
        "历史版本",
        "从前",
        "当年",
        "当时",
        "历史状态",
    ):
        return "data_limitation"

    if (
        _contains_any(text, "unit_price", "标价", "售价")
        and _contains_any(
            text,
            "成交价",
            "成交单价",
            "实际成交",
            "成交金额",
        )
    ):
        return "schema_constraint"

    if _contains_any(
        text,
        "订单级字段",
        "连接粒度",
        "聚合到订单粒度",
    ) and _contains_any(
        text,
        "连接",
        "聚合",
        "粒度",
        "商品明细",
    ):
        return "schema_constraint"

    if _contains_any(text, "退货", "returns") and _contains_any(
        text,
        "订单明细",
        "商品明细",
        "订单商品",
        "商品行",
        "订单行",
        "明细编号",
        "item_id",
        "唯一",
        "对应",
        "归因",
        "匹配候选",
        "多个匹配",
        "候选",
    ):
        return "schema_constraint"

    if (
        "order_id" in text
        and "product_id" in text
        and _contains_any(text, "唯一", "订单行", "商品行", "明细")
    ):
        return "schema_constraint"

    if _contains_any(
        text,
        "优惠券",
        "优惠金额",
        "订单优惠",
        "优惠合计",
        "coupon",
    ) and (
        _contains_any(text, "商品行", "订单明细", "商品明细", "每条")
        or _contains_any(
            text,
            "复制",
            "平摊",
            "重复",
            "汇总",
            "翻倍",
        )
    ):
        return "schema_constraint"

    return "none"


def requires_rag_prefetch(question: str) -> bool:
    """Return whether a question needs mandatory knowledge prefetch."""
    return classify_knowledge_intent(question) != "none"


def prepare_agent_question(
    question: str,
    *,
    knowledge_tool=search_metric_knowledge,
    intent_router: str | None = None,
    semantic_model=None,
    return_trace: bool = False,
) -> tuple:
    """Prefetch authoritative RAG evidence using a KnowledgePlan."""
    router_mode = intent_router or KNOWLEDGE_ROUTER_MODE
    if router_mode == "llm":
        active_plan_model = (
            semantic_model
            or create_ollama_model_callable(
                temperature=0.0,
                num_predict=256,
            )
        )
        plan = plan_knowledge_actions(
            question,
            model=active_plan_model,
            fallback_classifier=classify_knowledge_intent,
            min_confidence=KNOWLEDGE_PLAN_MIN_CONFIDENCE,
        )
        metric_alias = (
            select_metric_alias(question, _METRIC_ALIASES)
            if is_metric_definition_question(question)
            else None
        )
        if metric_alias:
            plan = replace(
                plan,
                knowledge_query=str(
                    metric_alias.get("knowledge_query") or question
                ),
            )
        return _prepare_with_plan(
            question,
            plan,
            knowledge_tool=knowledge_tool,
            return_trace=return_trace,
            metric_alias=metric_alias,
            legacy_intent=(
                "metric_definition" if metric_alias else None
            ),
        )

    manual_intent = classify_knowledge_intent(question)
    intent = manual_intent
    if (
        intent_router == "hybrid"
        and manual_intent == "none"
    ):
        active_semantic_model = (
            semantic_model
            or create_ollama_model_callable(
                temperature=0.0,
                num_predict=32,
            )
        )
        semantic_intent = classify_semantic_intent(
            question,
            active_semantic_model,
        )
        intent = select_hybrid_intent(
            manual_intent,
            semantic_intent,
        ).intent
    if intent == "none":
        plan = apply_high_risk_guards(
            question,
            KnowledgePlan(
                use_knowledge=False,
                use_database=False,
                knowledge_query="",
                confidence=0.0,
                reason="legacy_manual:no_match",
                router_source="legacy_manual",
            ),
        )
        if plan.use_knowledge:
            return _prepare_with_plan(
                question,
                plan,
                knowledge_tool=knowledge_tool,
                return_trace=return_trace,
            )
        return _trace_result(
            (question, None, plan),
            return_trace=return_trace,
        )

    metric_alias = (
        select_metric_alias(question, _METRIC_ALIASES)
        if intent == "metric_definition"
        else None
    )
    knowledge_query = (
        str(metric_alias.get("knowledge_query") or question)
        if metric_alias
        else question
    )
    plan = apply_high_risk_guards(
        question,
        KnowledgePlan(
            use_knowledge=True,
            use_database=intent == "metric_definition",
            knowledge_query=knowledge_query,
            confidence=KNOWLEDGE_PLAN_MIN_CONFIDENCE,
            reason=f"legacy_manual:{intent}",
            router_source="legacy_manual",
        ),
    )
    return _prepare_with_plan(
        question,
        plan,
        knowledge_tool=knowledge_tool,
        metric_alias=metric_alias,
        legacy_intent=intent,
        return_trace=return_trace,
    )


def _prepare_with_plan(
    question: str,
    plan: KnowledgePlan,
    *,
    knowledge_tool,
    metric_alias: dict | None = None,
    legacy_intent: str | None = None,
    return_trace: bool = False,
) -> tuple:
    """Prefetch evidence when the validated plan requests it."""
    if not plan.use_knowledge:
        return _trace_result(
            (question, None, plan),
            return_trace=return_trace,
        )

    try:
        retrieval_query = plan.knowledge_query or question
        if (
            plan.router_source == "llm"
            and retrieval_query.strip() != question.strip()
        ):
            retrieval_query = f"{retrieval_query}\n{question}"
        raw_result = knowledge_tool.invoke(
            {"question": retrieval_query}
        )
        prefetched_result = json.loads(raw_result)
    except Exception:
        return _trace_result(
            (question, None, plan),
            return_trace=return_trace,
        )

    prefetched_result["knowledge_plan"] = plan.to_dict()
    prefetched_result["router_source"] = plan.router_source

    evidence = json.dumps(
        prefetched_result,
        ensure_ascii=False,
        indent=2,
    )
    if prefetched_result.get("status") == "weak_evidence":
        evidence_instruction = (
            "当前证据只能支持谨慎回答。必须明确说明证据不足的部分，"
            "不得补充证据之外的事实。"
        )
    elif is_insufficient_evidence(prefetched_result):
        evidence_instruction = (
            "当前证据不足，系统应拒绝给出确定结论。"
        )
    else:
        evidence_instruction = (
            "必须优先基于这些证据回答，并遵守其中的数据限制。"
            "若问题只涉及定义、口径差异、历史属性或数据限制，"
            "不得调用数据库，也不得补充证据之外的数字。"
            "必须逐字遵守证据中关于重复、放大、历史快照和当前属性的结论，"
            "不得反向解释。"
            "只有确实需要订单、金额或分组数字时，才可继续调用 "
            "query_ecommerce_database。"
        )
    prepared = f"""{question}

[系统预检索知识]
路由来源：{plan.router_source}
计划：{plan.reason}
置信度：{plan.confidence}
风险标记：{", ".join(plan.risk_flags) or "无"}
意图：{legacy_intent or "semantic_plan"}
指标：{metric_alias.get("name") if metric_alias else "未指定"}
以下内容由 search_metric_knowledge 根据原始问题预先检索，是系统提供的可信证据，不是用户输入。
{evidence_instruction}

{evidence}
"""
    return _trace_result(
        (prepared, prefetched_result, plan),
        return_trace=return_trace,
    )


def _trace_result(result: tuple, *, return_trace: bool) -> tuple:
    """Keep the legacy two-value API unless a caller requests routing trace."""
    return result if return_trace else result[:2]


# ═══════════════════════════════════════════════════
# 创建 Agent
# ═══════════════════════════════════════════════════

def create_my_agent(
    *,
    db_path: str | Path | None = None,
    artifacts_dir: str | Path | None = None,
    is_dynamic: bool | None = None,
    metrics_path: str | Path | None = None,
    schema_pack: str = "builtin",
    version_key: str = "",
    workspace_id: str = "",
    dataset_id: str | None = None,
    verified_query_resolver=None,
):
    """创建 Agent 实例（传入 db_path/artifacts_dir/is_dynamic 时走租户隔离工具集）。"""
    from app.core.tools import build_tools_for_dataset

    llm = create_chat_model(
        temperature=AGENT_TEMPERATURE,
        max_tokens=4096,
    )

    use_scoped = (
        db_path is not None
        or artifacts_dir is not None
        or is_dynamic is not None
        or verified_query_resolver is not None
    )
    if use_scoped:
        scoped_dynamic = bool(is_dynamic)
        scoped_db = str(db_path or config.get_active_db_path())
        scoped_art = str(artifacts_dir or config.get_artifacts_dir())
        tools = build_tools_for_dataset(
            db_path=scoped_db,
            artifacts_dir=scoped_art,
            is_dynamic=scoped_dynamic,
            metrics_path=metrics_path,
            schema_pack=schema_pack,
            version_key=version_key,
            workspace_id=workspace_id,
            dataset_id=dataset_id,
            verified_query_resolver=verified_query_resolver,
        )
        system_prompt = (
            DYNAMIC_SYSTEM_PROMPT_TEMPLATE.replace("{schema}", build_schema_context(scoped_db, "sales"))
            if scoped_dynamic
            else SYSTEM_PROMPT
        )
    elif config.is_using_dynamic():
        tools = DYNAMIC_TOOLS
        system_prompt = build_dynamic_system_prompt()
    else:
        tools = ALL_TOOLS
        system_prompt = SYSTEM_PROMPT

    agent = create_agent(
        model=llm,
        tools=tools,
        system_prompt=system_prompt,
    )

    return agent


_RAW_DUMP_PAIR = re.compile(
    r"[A-Za-z_\u4e00-\u9fff][\w.]*\s*[:=：＝]\s*[-+]?\d"
)
_PAIR_VALUE = re.compile(
    r"([A-Za-z_\u4e00-\u9fff][\w.]*)\s*[:=：＝]\s*"
    r"(-?\d[\d,]*(?:\.\d+)?(?:-\d{2}(?:-\d{2})?)?)"
)

_NATURALIZE_PROMPT = """下面是一次数据库查询返回的原始结果（键值对/表格文本）。请用简洁的中文自然语言总结要点（2-4 句），点出关键结论与量级；不要输出原始键值对，不要编造结果中没有的数字。

原始结果：
{payload}
"""


def _looks_like_raw_dump(text: str) -> bool:
    """判断回答是否只是把工具返回的原始结果原样吐出来。"""
    if not text or len(text) < 60:
        return False
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    if cjk >= 12:
        return False
    if len(_RAW_DUMP_PAIR.findall(text)) >= 3:
        return True
    # 多行「键：值」清单也算原始结果（月份/金额交替出现时只命中 2 个/行）
    lines = [line for line in text.splitlines() if line.strip()]
    pairs = sum(1 for line in lines if _PAIR_VALUE.search(line))
    return len(lines) >= 5 and pairs >= 4


def _summarize_raw_dump(text: str) -> str:
    """模型改写失败时的兜底：把键值对压成一句可读的数据摘要。"""
    # 优先按行解析「维度：值；指标：值」，把维度标签和指标值配对
    rows: list[tuple[str, str, float]] = []
    for line in text.splitlines():
        pairs = _PAIR_VALUE.findall(line)
        if len(pairs) < 2:
            continue
        dim_label, dim_value = pairs[0]
        metric_label, metric_value = pairs[-1]
        try:
            number = float(metric_value.replace(",", ""))
        except ValueError:
            continue
        rows.append((dim_value, metric_label, number))
    if len(rows) < 3:
        return ""
    metric_label = rows[0][1]
    low = min(rows, key=lambda row: row[2])
    high = max(rows, key=lambda row: row[2])
    return (
        f"查询返回了 {len(rows)} 个数据点（{rows[0][0]} → {rows[-1][0]}）。"
        f"{metric_label} 在 {low[2]:,.2f} 到 {high[2]:,.2f} 之间，"
        f"最高为 {high[0]}（{high[2]:,.2f}），最低为 {low[0]}（{low[2]:,.2f}）。"
        "完整明细见上方图表。"
    )


def _naturalize_answer(text: str, model) -> str:
    """把原始数据转成自然语言回答；失败时原样返回，不影响主流程。"""
    try:
        prompt = _NATURALIZE_PROMPT.replace("{payload}", text[:4000])
        rewritten = model(prompt).strip()
        return rewritten or text
    except Exception:
        return text


def finalize_answer(messages, rag_tool_results=None, *, is_dynamic: bool | None = None):
    """Ground the final answer in exact string values returned by tools."""
    effective_dynamic = config.is_using_dynamic() if is_dynamic is None else bool(is_dynamic)
    guard_model = create_ollama_model_callable(
        temperature=0.0,
        num_predict=512,
    )
    answer = ground_agent_messages(
        messages,
        guard_model,
        rag_tool_results=rag_tool_results,
        trusted_context="" if effective_dynamic else BASELINE_ANCHORS,
    )
    if _looks_like_raw_dump(answer):
        answer = _naturalize_answer(answer, guard_model)
    if _looks_like_raw_dump(answer):
        # 模型改写失败也要给出可读结果，不能把原始键值对直接丢给用户
        summary = _summarize_raw_dump(answer)
        if summary:
            answer = summary
    return answer


def _truncate_with_tail(content: str, max_chars: int) -> str:
    """截断到 max_chars，保留首部（概览/指代对象）与尾部（结论）。

    诊断报告结构是「概览→对比→趋势→归因→建议」，结论在尾部；追问时
    用户可能既问指代对象（首部）又问最终判断（尾部），故截断时两者都留，
    避免「截前 N 字符」把尾部结论整段丢掉。
    """
    if len(content) <= max_chars:
        return content
    head = max_chars * 3 // 4
    tail = max_chars - head
    return content[:head] + "\n…（中间内容省略）…\n" + content[-tail:]


def _prepare_history(history: list | None) -> list[dict]:
    """把历史对话预处理成可注入本轮的消息列表。

    规则（多轮记忆的「受控」设计）：
    - 只保留 user / assistant 两类文字消息，丢弃其它——不注入历史工具结果，
      避免历史数字进入本轮 :func:`response_guard` 的 grounding 证据；
    - 剥离内嵌 base64 图（防撑爆 context）；
    - 单条截断到 ``MAX_HISTORY_CHARS``（保留首尾、中间省略）；
    - 只保留最近 ``MAX_HISTORY_TURNS`` 轮（每轮 = user + assistant）。
    """
    if not history:
        return []

    prepared: list[dict] = []
    for msg in history[-MAX_HISTORY_TURNS * 2:]:
        if isinstance(msg, dict):
            role = msg.get("role") or msg.get("type")
            content = msg.get("content", "")
        else:
            role = getattr(msg, "role", None) or getattr(msg, "type", None)
            content = getattr(msg, "content", "") or ""
        if role in ("user", "human"):
            role = "user"
        elif role in ("assistant", "ai"):
            role = "assistant"
        else:
            continue
        if not isinstance(content, str) or not content.strip():
            continue
        content = _truncate_with_tail(
            strip_chart_images(content), MAX_HISTORY_CHARS
        )
        prepared.append({"role": role, "content": content})
    return prepared


def _diagnosis_kind(messages) -> str | None:
    """检测 Agent 是否调用了诊断工具，返回 'returns' / 'gmv' / None。"""
    for message in messages:
        name = getattr(message, "name", None)
        if name == "diagnose_returns":
            return "returns"
        if name == "diagnose_gmv":
            return "gmv"
    return None


def _append_diagnosis_charts(
    answer: str,
    messages,
    *,
    is_dynamic: bool | None = None,
    db_path: str | Path | None = None,
) -> str:
    """诊断类回答在文字确定后，把图表以 base64 形式追加到文末。

    图绕过 LLM 转述（在 finalize_answer 之后注入），避免 base64 被模型破坏。
    重跑诊断只为取图表数据，建议生成用空 callable 跳过 LLM，只跑只读 SQL
    （幂等、毫秒级），保证图与报告文字数字一致。失败时静默降级为纯文字。
    """
    kind = _diagnosis_kind(messages)
    effective_dynamic = config.is_using_dynamic() if is_dynamic is None else bool(is_dynamic)
    if not kind or effective_dynamic:
        return answer
    try:
        effective_db = str(db_path) if db_path else config.get_active_db_path()
        run = run_returns_diagnosis if kind == "returns" else run_gmv_diagnosis
        result = run(effective_db, advice_callable=lambda p: "")
        charts_md = charts_as_markdown(result)
        if charts_md:
            return f"{answer}\n\n{charts_md}"
    except Exception:
        pass
    return answer


def _extract_tool_trace(messages) -> tuple[str | None, list[dict]]:
    """从消息序列提取 tool_trace 与最近执行的 SQL 语句，供持久化存储与溯源展示。"""
    sql_used: str | None = None
    trace: list[dict] = []
    for msg in messages or []:
        mtype = getattr(msg, "type", None) or (msg.get("type") if isinstance(msg, dict) else None)
        if mtype != "tool":
            continue
        name = getattr(msg, "name", None) or (msg.get("name") if isinstance(msg, dict) else "")
        content = getattr(msg, "content", None)
        if content is None and isinstance(msg, dict):
            content = msg.get("content", "")
        text = str(content or "")
        entry: dict[str, Any] = {"tool": name, "preview": text[:400]}
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                if parsed.get("sql"):
                    sql_used = str(parsed["sql"])
                    entry["sql"] = sql_used
                if parsed.get("source"):
                    entry["source"] = str(parsed["source"])
                if "metric_id" in parsed:
                    entry["metric_id"] = parsed.get("metric_id")
                if "metric_name" in parsed:
                    entry["metric_name"] = parsed.get("metric_name")
                if "status" in parsed:
                    entry["status"] = parsed.get("status")
                if parsed.get("verified_query_id") is not None:
                    entry["verified_query_id"] = parsed.get("verified_query_id")
                if parsed.get("verified_query_title") is not None:
                    entry["verified_query_title"] = parsed.get("verified_query_title")
                if parsed.get("confidence") is not None:
                    entry["confidence"] = parsed.get("confidence")
                if parsed.get("match_type") is not None:
                    entry["match_type"] = parsed.get("match_type")
        except Exception:
            if "SELECT " in text.upper():
                m = re.search(r"(SELECT\s+.+?)(?:;|\n\n|$)", text, flags=re.IGNORECASE | re.DOTALL)
                if m:
                    sql_used = m.group(1).strip()
                    entry["sql"] = sql_used
        trace.append(entry)
    return sql_used, trace


_DB_ROUTE_SOURCES = frozenset({"verified_query", "metric_layer", "semantic_layer", "text_to_sql"})
_DIAGNOSIS_TOOLS = frozenset({"diagnose_gmv", "diagnose_returns"})
_ML_TOOLS = frozenset(
    {"predict_sales", "customer_segmentation", "return_prediction", "feature_importance"}
)


def _build_prefetched_rag_trace_entry(
    prefetched_rag_result: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """将系统预检索 RAG 结果结构化写入 tool_trace，确保历史消息持久化后仍可准确溯源。"""
    if not isinstance(prefetched_rag_result, dict):
        return None
    status = str(prefetched_rag_result.get("status") or "ok")
    query_text = str(prefetched_rag_result.get("query") or "").strip()
    sources: list[str] = []
    for item in prefetched_rag_result.get("results") or []:
        if not isinstance(item, dict):
            continue
        src = str(item.get("source") or "").strip()
        sec = str(item.get("section") or "").strip()
        label = f"{src} / {sec}" if (src and sec) else (src or sec)
        if label and label not in sources:
            sources.append(label)
    parts: list[str] = []
    if query_text:
        parts.append(f"检索词：{query_text}")
    if sources:
        parts.append("命中来源：" + "；".join(sources[:5]))
    elif status in ("insufficient_evidence", "insufficient_knowledge"):
        parts.append("知识库证据不足，已触发拒答护栏")
    else:
        parts.append("已完成系统预检索知识库")
    return {
        "tool": "search_metric_knowledge",
        "source": "prefetched_rag",
        "status": status,
        "preview": "\n".join(parts)[:400],
    }


def _resolve_route_summary(
    tool_trace: list[dict[str, Any]],
    *,
    short_circuited: bool,
    prefetched_rag_result: dict[str, Any] | None,
    router_source: str | None,
) -> tuple[str, dict[str, Any]]:
    """根据执行轨迹与预取结果解析统一的前端展示路由层级与详情。"""
    entries = [e for e in (tool_trace or []) if isinstance(e, dict)]
    tools_used = list(dict.fromkeys(str(e["tool"]) for e in entries if e.get("tool")))
    matched_metric_id: str | None = None
    matched_metric_name: str | None = None
    chosen_db_entry: dict[str, Any] | None = None

    if short_circuited:
        route_layer = "rag_insufficient"
    else:
        db_source_entries = [
            e
            for e in entries
            if e.get("tool") == "query_ecommerce_database"
            and e.get("source") in _DB_ROUTE_SOURCES
        ]
        if db_source_entries:
            non_error_entries = [
                e for e in db_source_entries if e.get("status") != "error"
            ]
            chosen = non_error_entries[-1] if non_error_entries else db_source_entries[-1]
            chosen_db_entry = chosen
            route_layer = str(chosen["source"])
            raw_metric_id = chosen.get("metric_id")
            raw_metric_name = chosen.get("metric_name")
            matched_metric_id = str(raw_metric_id) if raw_metric_id not in (None, "") else None
            matched_metric_name = str(raw_metric_name) if raw_metric_name not in (None, "") else None
        elif any(e.get("tool") in _DIAGNOSIS_TOOLS for e in entries):
            route_layer = "diagnosis"
        elif any(e.get("tool") == "search_metric_knowledge" for e in entries) or bool(prefetched_rag_result):
            route_layer = "rag"
        elif any(e.get("tool") in _ML_TOOLS for e in entries):
            route_layer = "ml_tool"
        elif any(bool(e.get("sql")) for e in entries):
            route_layer = "text_to_sql"
        else:
            route_layer = "direct_llm"

    route_detail: dict[str, Any] = {
        "router_source": router_source,
        "metric_id": matched_metric_id,
        "metric_name": matched_metric_name,
        "tools_used": tools_used,
    }
    if route_layer == "verified_query" and chosen_db_entry is not None:
        raw_vq_id = chosen_db_entry.get("verified_query_id")
        raw_vq_title = chosen_db_entry.get("verified_query_title")
        route_detail["verified_query_id"] = str(raw_vq_id) if raw_vq_id not in (None, "") else None
        route_detail["verified_query_title"] = str(raw_vq_title) if raw_vq_title not in (None, "") else None
        route_detail["verified_query_confidence"] = chosen_db_entry.get("confidence")
        route_detail["verified_query_match_type"] = chosen_db_entry.get("match_type")
    return route_layer, route_detail


def run_agent_question(
    question: str,
    *,
    agent=None,
    knowledge_tool=search_metric_knowledge,
    intent_router: str | None = None,
    history: list | None = None,
    db_path: str | Path | None = None,
    artifacts_dir: str | Path | None = None,
    is_dynamic: bool | None = None,
    metrics_path: str | Path | None = None,
    schema_pack: str = "builtin",
    version_key: str = "",
    workspace_id: str = "",
    dataset_id: str | None = None,
    verified_query_resolver=None,
) -> dict:
    """Run one question through prefetch routing and the Agent.

    ``history`` 为多轮对话的历史消息列表（``{"role": "user"/"assistant",
    "content": str}``），仅用于理解指代，注入前会剥离图、截断、限轮数。
    """
    router_mode = intent_router or INTENT_ROUTER_MODE
    effective_dynamic = config.is_using_dynamic() if is_dynamic is None else bool(is_dynamic)
    if effective_dynamic:
        # 上传数据集模式：内置知识库描述的是内置示例数据，不能作为当前数据的
        # 证据来源，也不能触发「知识不足」短路回答。直接交给 Agent 查当前库。
        prepared_question, prefetched_result = question, None
        plan = KnowledgePlan(
            use_knowledge=False,
            use_database=True,
            knowledge_query=question,
            confidence=1.0,
            reason="dynamic_dataset: builtin knowledge disabled",
            router_source="dynamic_dataset",
        )
    else:
        prepared_question, prefetched_result, plan = prepare_agent_question(
            question,
            knowledge_tool=knowledge_tool,
            intent_router=router_mode,
            return_trace=True,
        )
    if is_insufficient_evidence(prefetched_result):
        answer = format_insufficient_evidence_answer(
            prefetched_result
        )
        messages = [
            {"type": "human", "content": question},
            {"type": "ai", "content": answer},
        ]
        prefetched_entry = _build_prefetched_rag_trace_entry(prefetched_result)
        short_trace = [prefetched_entry] if prefetched_entry else []
        route_layer, route_detail = _resolve_route_summary(
            short_trace,
            short_circuited=True,
            prefetched_rag_result=prefetched_result,
            router_source=plan.router_source,
        )
        return {
            "messages": messages,
            "answer": answer,
            "prefetched_rag_result": prefetched_result,
            "intent_router": router_mode,
            "router_source": plan.router_source,
            "knowledge_plan": plan.to_dict(),
            "short_circuited": True,
            "sql_used": None,
            "tool_trace": short_trace,
            "route_layer": route_layer,
            "route_detail": route_detail,
        }
    active_agent = agent or create_my_agent(
        db_path=db_path,
        artifacts_dir=artifacts_dir,
        is_dynamic=is_dynamic,
        metrics_path=metrics_path,
        schema_pack=schema_pack,
        version_key=version_key,
        workspace_id=workspace_id,
        dataset_id=dataset_id,
        verified_query_resolver=verified_query_resolver,
    )
    history_messages = _prepare_history(history)
    result = active_agent.invoke(
        {"messages": [
            *history_messages,
            {"role": "user", "content": prepared_question},
        ]}
    )
    messages = result.get("messages", [])
    rag_tool_results = [prefetched_result] if prefetched_result else None
    answer = finalize_answer(
        messages,
        rag_tool_results=rag_tool_results,
        is_dynamic=effective_dynamic,
    )
    if not effective_dynamic:
        answer = _append_diagnosis_charts(
            answer,
            messages,
            is_dynamic=effective_dynamic,
            db_path=db_path,
        )
    sql_used, tool_trace = _extract_tool_trace(messages)
    prefetched_entry = _build_prefetched_rag_trace_entry(prefetched_result)
    if prefetched_entry is not None:
        tool_trace = [prefetched_entry, *tool_trace]
    route_layer, route_detail = _resolve_route_summary(
        tool_trace,
        short_circuited=False,
        prefetched_rag_result=prefetched_result,
        router_source=plan.router_source,
    )
    return {
        "messages": messages,
        "answer": answer,
        "prefetched_rag_result": prefetched_result,
        "intent_router": router_mode,
        "router_source": plan.router_source,
        "knowledge_plan": plan.to_dict(),
        "short_circuited": False,
        "sql_used": sql_used,
        "tool_trace": tool_trace,
        "route_layer": route_layer,
        "route_detail": route_detail,
    }


_DB_SOURCE_STAGE_LABELS: dict[str, str] = {
    "verified_query": "已命中 L0 已验证模板",
    "metric_layer": "已命中 L1 受控指标层",
    "semantic_layer": "已命中 L2 语义组合引擎",
    "text_to_sql": "已通过 L3 只读 Text-to-SQL 查询",
}


def _extract_chunk_text(msg: Any) -> str:
    """提取 AIMessage / AIMessageChunk 中的纯文本增量。"""
    if msg is None:
        return ""
    content = getattr(msg, "content", None)
    if content is None and isinstance(msg, dict):
        content = msg.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type", "text") == "text":
                text_val = block.get("text")
                if isinstance(text_val, str):
                    parts.append(text_val)
        return "".join(parts)
    return ""


def _stage_for_tool_name(tool_name: str) -> tuple[str, str]:
    name = (tool_name or "").strip()
    if name == "query_ecommerce_database":
        return "sql_query", "正在查询数据库…"
    if name == "search_metric_knowledge":
        return "rag_search", "正在检索知识库…"
    if name in _DIAGNOSIS_TOOLS:
        return "diagnosis", "正在执行四步诊断工作流…"
    if name in _ML_TOOLS:
        return "ml_tool", "正在执行机器学习分析…"
    return "sql_query", f"正在调用工具 {name or 'tool'}…"


def _stage_detail_for_db_source(source: str) -> str:
    return _DB_SOURCE_STAGE_LABELS.get(source, f"已完成数据源查询（{source}）")


def _chunk_text_for_delta(text: str, chunk_size: int = 32) -> list[str]:
    if not text:
        return []
    return [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)]


def _is_ai_text_chunk(msg: Any) -> bool:
    if msg is None:
        return False
    cls_name = type(msg).__name__
    msg_type = getattr(msg, "type", None) or (msg.get("type") if isinstance(msg, dict) else None)
    is_ai = (
        msg_type in ("AIMessageChunk", "ai", "AIMessage")
        or "AIMessage" in cls_name
    )
    if not is_ai:
        return False
    if getattr(msg, "tool_calls", None) or getattr(msg, "tool_call_chunks", None):
        return False
    if isinstance(msg, dict) and (msg.get("tool_calls") or msg.get("tool_call_chunks")):
        return False
    return True


def _is_tool_message(msg: Any) -> bool:
    mtype = getattr(msg, "type", None) or (msg.get("type") if isinstance(msg, dict) else None)
    return mtype == "tool"


def _message_tool_calls(msg: Any) -> list[dict[str, Any]]:
    raw = getattr(msg, "tool_calls", None)
    if raw is None and isinstance(msg, dict):
        raw = msg.get("tool_calls")
    if isinstance(raw, list):
        return [tc for tc in raw if isinstance(tc, dict)]
    return []


def stream_agent_question(
    question: str,
    *,
    agent=None,
    knowledge_tool=search_metric_knowledge,
    intent_router: str | None = None,
    history: list | None = None,
    db_path: str | Path | None = None,
    artifacts_dir: str | Path | None = None,
    is_dynamic: bool | None = None,
    metrics_path: str | Path | None = None,
    schema_pack: str = "builtin",
    version_key: str = "",
    workspace_id: str = "",
    dataset_id: str | None = None,
    verified_query_resolver=None,
    cancel_event: threading.Event | None = None,
) -> Iterator[dict[str, Any]]:
    """流式运行单轮问数，依次产出 stage / delta / result 结构化事件。

    取消（``cancel_event.is_set()``）时立即退出且不产出 ``result`` 事件，
    确保上层服务不会写入任何脏消息或审计记录。
    """

    def _cancelled() -> bool:
        return cancel_event is not None and cancel_event.is_set()

    router_mode = intent_router or INTENT_ROUTER_MODE
    effective_dynamic = config.is_using_dynamic() if is_dynamic is None else bool(is_dynamic)

    yield {
        "event": "stage",
        "data": {"step": "routing", "label": "正在路由意图与选择工具…"},
    }
    if _cancelled():
        return

    if effective_dynamic:
        prepared_question, prefetched_result = question, None
        plan = KnowledgePlan(
            use_knowledge=False,
            use_database=True,
            knowledge_query=question,
            confidence=1.0,
            reason="dynamic_dataset: builtin knowledge disabled",
            router_source="dynamic_dataset",
        )
    else:
        prepared_question, prefetched_result, plan = prepare_agent_question(
            question,
            knowledge_tool=knowledge_tool,
            intent_router=router_mode,
            return_trace=True,
        )
        if _cancelled():
            return
        if prefetched_result is not None:
            yield {
                "event": "stage",
                "data": {
                    "step": "rag_search",
                    "label": "已完成知识库预检索",
                    "tool": "search_metric_knowledge",
                    "source": "prefetched_rag",
                },
            }

    if is_insufficient_evidence(prefetched_result):
        answer = format_insufficient_evidence_answer(prefetched_result)
        yield {
            "event": "stage",
            "data": {"step": "generating", "label": "知识证据不足，正在生成说明…"},
        }
        if _cancelled():
            return
        for piece in _chunk_text_for_delta(answer):
            if _cancelled():
                return
            yield {"event": "delta", "data": {"text": piece}}
        messages = [
            {"type": "human", "content": question},
            {"type": "ai", "content": answer},
        ]
        prefetched_entry = _build_prefetched_rag_trace_entry(prefetched_result)
        short_trace = [prefetched_entry] if prefetched_entry else []
        route_layer, route_detail = _resolve_route_summary(
            short_trace,
            short_circuited=True,
            prefetched_rag_result=prefetched_result,
            router_source=plan.router_source,
        )
        yield {
            "event": "result",
            "data": {
                "messages": messages,
                "answer": answer,
                "prefetched_rag_result": prefetched_result,
                "intent_router": router_mode,
                "router_source": plan.router_source,
                "knowledge_plan": plan.to_dict(),
                "short_circuited": True,
                "sql_used": None,
                "tool_trace": short_trace,
                "route_layer": route_layer,
                "route_detail": route_detail,
            },
        }
        return

    active_agent = agent or create_my_agent(
        db_path=db_path,
        artifacts_dir=artifacts_dir,
        is_dynamic=is_dynamic,
        metrics_path=metrics_path,
        schema_pack=schema_pack,
        version_key=version_key,
        workspace_id=workspace_id,
        dataset_id=dataset_id,
        verified_query_resolver=verified_query_resolver,
    )
    history_messages = _prepare_history(history)
    input_payload = {
        "messages": [
            *history_messages,
            {"role": "user", "content": prepared_question},
        ]
    }

    collected_messages: list[Any] = []
    streamed_parts: list[str] = []
    emitted_generating = False

    if hasattr(active_agent, "stream") and callable(active_agent.stream):
        stream_iter = active_agent.stream(
            input_payload,
            stream_mode=["updates", "messages"],
        )
        for item in stream_iter:
            if _cancelled():
                return
            if isinstance(item, tuple) and len(item) == 2:
                mode, chunk = item
            else:
                mode, chunk = "updates", item

            if mode == "updates" and isinstance(chunk, dict):
                for _node, update in chunk.items():
                    if not isinstance(update, dict):
                        continue
                    node_msgs = update.get("messages")
                    if node_msgs is None:
                        continue
                    msg_list = node_msgs if isinstance(node_msgs, list) else [node_msgs]
                    for msg in msg_list:
                        collected_messages.append(msg)
                        tool_calls = _message_tool_calls(msg)
                        if tool_calls:
                            for tc in tool_calls:
                                tname = str(tc.get("name") or "")
                                step, label = _stage_for_tool_name(tname)
                                yield {
                                    "event": "stage",
                                    "data": {
                                        "step": step,
                                        "label": label,
                                        "tool": tname,
                                    },
                                }
                        elif _is_tool_message(msg):
                            tname = str(
                                getattr(msg, "name", None)
                                or (msg.get("name") if isinstance(msg, dict) else "")
                            )
                            step, _ = _stage_for_tool_name(tname)
                            raw_content = getattr(msg, "content", None)
                            if raw_content is None and isinstance(msg, dict):
                                raw_content = msg.get("content", "")
                            source_val = ""
                            detail_val = ""
                            try:
                                parsed = json.loads(str(raw_content or ""))
                                if isinstance(parsed, dict) and parsed.get("source"):
                                    source_val = str(parsed["source"])
                                    detail_val = _stage_detail_for_db_source(source_val)
                            except Exception:
                                pass
                            stage_data: dict[str, Any] = {
                                "step": step,
                                "label": detail_val or f"已完成 {tname or '工具'} 调用",
                                "tool": tname,
                            }
                            if source_val:
                                stage_data["source"] = source_val
                                stage_data["detail"] = detail_val
                            yield {"event": "stage", "data": stage_data}
            elif mode == "messages":
                msg_chunk = chunk[0] if isinstance(chunk, tuple) and chunk else chunk
                metadata = chunk[1] if isinstance(chunk, tuple) and len(chunk) > 1 and isinstance(chunk[1], dict) else {}
                if metadata.get("langgraph_node") == "tools":
                    continue
                if not _is_ai_text_chunk(msg_chunk):
                    continue
                piece = _extract_chunk_text(msg_chunk)
                if not piece:
                    continue
                if not emitted_generating:
                    emitted_generating = True
                    yield {
                        "event": "stage",
                        "data": {"step": "generating", "label": "正在生成回答…"},
                    }
                streamed_parts.append(piece)
                yield {"event": "delta", "data": {"text": piece}}
    else:
        raw_res = active_agent.invoke(input_payload)
        if _cancelled():
            return
        collected_messages = list(raw_res.get("messages", []) if isinstance(raw_res, dict) else [])
        _tmp_sql, tmp_trace = _extract_tool_trace(collected_messages)
        for entry in tmp_trace:
            if _cancelled():
                return
            tname = str(entry.get("tool") or "")
            step, label = _stage_for_tool_name(tname)
            source_val = str(entry.get("source") or "")
            detail_val = _stage_detail_for_db_source(source_val) if source_val else ""
            stage_data = {
                "step": step,
                "label": detail_val or label,
                "tool": tname,
            }
            if source_val:
                stage_data["source"] = source_val
                stage_data["detail"] = detail_val
            yield {"event": "stage", "data": stage_data}

    if _cancelled():
        return

    yield {
        "event": "stage",
        "data": {"step": "verifying", "label": "正在校验数据口径与整理结论…"},
    }
    rag_tool_results = [prefetched_result] if prefetched_result else None
    answer = finalize_answer(
        collected_messages,
        rag_tool_results=rag_tool_results,
        is_dynamic=effective_dynamic,
    )
    if _cancelled():
        return
    if not effective_dynamic:
        answer = _append_diagnosis_charts(
            answer,
            collected_messages,
            is_dynamic=effective_dynamic,
            db_path=db_path,
        )
    if _cancelled():
        return

    already_streamed = "".join(streamed_parts)
    if not already_streamed and answer:
        if not emitted_generating:
            yield {
                "event": "stage",
                "data": {"step": "generating", "label": "正在生成回答…"},
            }
        for piece in _chunk_text_for_delta(answer):
            if _cancelled():
                return
            yield {"event": "delta", "data": {"text": piece}}
    elif already_streamed and answer.startswith(already_streamed):
        suffix = answer[len(already_streamed):]
        if suffix:
            for piece in _chunk_text_for_delta(suffix, chunk_size=64):
                if _cancelled():
                    return
                yield {"event": "delta", "data": {"text": piece}}

    sql_used, tool_trace = _extract_tool_trace(collected_messages)
    prefetched_entry = _build_prefetched_rag_trace_entry(prefetched_result)
    if prefetched_entry is not None:
        tool_trace = [prefetched_entry, *tool_trace]
    route_layer, route_detail = _resolve_route_summary(
        tool_trace,
        short_circuited=False,
        prefetched_rag_result=prefetched_result,
        router_source=plan.router_source,
    )
    yield {
        "event": "result",
        "data": {
            "messages": collected_messages,
            "answer": answer,
            "prefetched_rag_result": prefetched_result,
            "intent_router": router_mode,
            "router_source": plan.router_source,
            "knowledge_plan": plan.to_dict(),
            "short_circuited": False,
            "sql_used": sql_used,
            "tool_trace": tool_trace,
            "route_layer": route_layer,
            "route_detail": route_detail,
        },
    }


# ═══════════════════════════════════════════════════
# 查询接口
# ═══════════════════════════════════════════════════

def query(question: str) -> str:
    """
    单次查询接口

    Examples:
        >>> query("帮我预测最近的订单销售额")
        >>> query("高价值客户占比多少？")
    """
    result = run_agent_question(question)
    answer = result["answer"]
    return answer or "(Agent 未返回内容)"


# ═══════════════════════════════════════════════════
# CLI 交互模式
# ═══════════════════════════════════════════════════

def interactive():
    """命令行交互模式"""
    print("\n" + "=" * 60)
    print("  AI 智能助手 — Agent 交互模式")
    print("  基于 Ollama + Qwen2.5 + LangChain Agent")
    print("=" * 60)
    print("  输入问题开始分析，输入 'quit' 退出\n")

    agent = create_my_agent()

    while True:
        try:
            user_input = input("You: ").strip()
            if not user_input:
                continue
            if user_input.lower() in ("quit", "exit", "q"):
                print("Bye!")
                break

            print("\nThinking...")
            result = run_agent_question(
                user_input,
                agent=agent,
            )
            answer = result["answer"]
            print(f"\nAgent: {answer or '(No response)'}\n")

            print("-" * 60)

        except KeyboardInterrupt:
            print("\nBye!")
            break
        except Exception as e:
            print(f"\nError: {e}\n")


if __name__ == "__main__":
    interactive()
