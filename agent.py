"""
Agent 核心 — LangChain Agent + Ollama + Qwen2.5
用户用自然语言提问，Agent 自动选择合适的工具并综合回答。
"""
from langchain.agents import create_agent
from langchain_ollama import ChatOllama
from config import OLLAMA_BASE_URL, LLM_MODEL, AGENT_TEMPERATURE
from sql_rag.ollama_model import create_ollama_model_callable
from sql_rag.response_guard import ground_agent_messages
from tools import ALL_TOOLS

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


def finalize_answer(messages):
    """Ground the final answer in exact string values returned by tools."""
    guard_model = create_ollama_model_callable(
        temperature=0.0,
        num_predict=512,
    )
    return ground_agent_messages(messages, guard_model)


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
    agent = create_my_agent()
    result = agent.invoke(
        {"messages": [{"role": "user", "content": question}]}
    )
    messages = result.get("messages", [])
    answer = finalize_answer(messages)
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
            result = agent.invoke(
                {"messages": [{"role": "user", "content": user_input}]}
            )

            messages = result.get("messages", [])
            answer = finalize_answer(messages)
            print(f"\nAgent: {answer or '(No response)'}\n")

            print("-" * 60)

        except KeyboardInterrupt:
            print("\nBye!")
            break
        except Exception as e:
            print(f"\nError: {e}\n")


if __name__ == "__main__":
    interactive()
