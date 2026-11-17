"""
Agent 核心 — LangChain Agent + Ollama + Qwen2.5
用户用自然语言提问，Agent 自动选择合适的工具并综合回答。
"""
import json
import re
from dataclasses import replace
from pathlib import Path

from langchain.agents import create_agent
from langchain_ollama import ChatOllama
from config import (
    OLLAMA_BASE_URL,
    LLM_MODEL,
    AGENT_TEMPERATURE,
    INTENT_ROUTER_MODE,
    KNOWLEDGE_ROUTER_MODE,
    KNOWLEDGE_PLAN_MIN_CONFIDENCE,
    SQL_METRIC_ALIASES_PATH,
)
from sql_rag.knowledge_plan import (
    KnowledgePlan,
    apply_high_risk_guards,
    plan_knowledge_actions,
)
from sql_rag.ollama_model import create_ollama_model_callable
from sql_rag.metric_aliases import (
    is_metric_definition_question,
    select_metric_alias,
)
from sql_rag.response_guard import ground_agent_messages
from sql_rag.rag_tool import (
    format_insufficient_evidence_answer,
    is_insufficient_evidence,
)
from sql_rag.semantic_intent import (
    classify_semantic_intent,
    select_hybrid_intent,
)
from tools import ALL_TOOLS, search_metric_knowledge

_METRIC_ALIASES = json.loads(
    Path(SQL_METRIC_ALIASES_PATH).read_text(encoding="utf-8")
)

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
12. 如果工具返回 error、unsupported 或数据限制，必须如实说明"""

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

def create_my_agent():
    """创建 Agent 实例"""
    llm = ChatOllama(
        model=LLM_MODEL,
        base_url=OLLAMA_BASE_URL,
        temperature=AGENT_TEMPERATURE,
        num_predict=4096,
    )

    agent = create_agent(
        model=llm,
        tools=ALL_TOOLS,
        system_prompt=SYSTEM_PROMPT,
    )

    return agent


def finalize_answer(messages, rag_tool_results=None):
    """Ground the final answer in exact string values returned by tools."""
    guard_model = create_ollama_model_callable(
        temperature=0.0,
        num_predict=512,
    )
    return ground_agent_messages(
        messages,
        guard_model,
        rag_tool_results=rag_tool_results,
    )


def run_agent_question(
    question: str,
    *,
    agent=None,
    knowledge_tool=search_metric_knowledge,
    intent_router: str | None = None,
) -> dict:
    """Run one question through prefetch routing and the Agent."""
    router_mode = intent_router or INTENT_ROUTER_MODE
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
        return {
            "messages": messages,
            "answer": answer,
            "prefetched_rag_result": prefetched_result,
            "intent_router": router_mode,
            "router_source": plan.router_source,
            "knowledge_plan": plan.to_dict(),
            "short_circuited": True,
        }
    active_agent = agent or create_my_agent()
    result = active_agent.invoke(
        {"messages": [{"role": "user", "content": prepared_question}]}
    )
    messages = result.get("messages", [])
    rag_tool_results = [prefetched_result] if prefetched_result else None
    answer = finalize_answer(
        messages,
        rag_tool_results=rag_tool_results,
    )
    return {
        "messages": messages,
        "answer": answer,
        "prefetched_rag_result": prefetched_result,
        "intent_router": router_mode,
        "router_source": plan.router_source,
        "knowledge_plan": plan.to_dict(),
        "short_circuited": False,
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
