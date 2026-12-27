# -*- coding: utf-8 -*-
"""报告 LLM 叙事生成、图表编织与离线降级模板。"""
from __future__ import annotations

import os
import re
from datetime import datetime
from typing import Optional

def generate_narrative(data_summary: dict, section: str = "all") -> str:
    """
    使用 Ollama LLM 生成报告叙事文本

    Args:
        data_summary: ReportDataCollector.get_summary() 返回的数据摘要
        section: 指定章节 ("all" / "overview" / "customer" / "sales" / "insights")

    Returns:
        叙事文本 (Markdown 格式)
    """
    # 将摘要转为简洁的 JSON 字符串（去除预计算洞察以节省空间，它们已融入 prompt）
    summary_compact = {k: v for k, v in data_summary.items() if k != "computed_insights"}
    summary_str = json.dumps(summary_compact, ensure_ascii=False, indent=2)
    if len(summary_str) > 6000:
        summary_str = summary_str[:6000] + "\n... (截断)"

    section_prompts = {
        "overview": """你是一名资深电商数据分析师，正在为管理层撰写一份专业的电商数据分析报告。请根据以下数据摘要，撰写"数据概览"章节（400-600字）：

### 内容要求
1. **数据规模与范围**：描述数据集的时间跨度、记录数、覆盖的维度（品类数、地区数等），并解释这些数据的业务含义
2. **核心经营指标**：总销售额、平均客单价、总利润等关键财务指标，并与行业一般水平做对比判断
3. **数据质量评估**：对数据完整性、一致性做简要评估，说明是否适合深度分析
4. **分析框架说明**：简要说明本报告采用的分析方法（RFM 客户分群、机器学习预测建模、多维度交叉分析等）

### 输出格式
- 使用 Markdown 格式，## 一、数据概览 作为标题
- 关键数字用 **加粗** 突出
- 使用分项列表组织信息
- 中文输出，专业但不晦涩，让非技术管理者也能理解""",

        "customer": """你是一名资深电商数据分析师，专精于客户运营与用户增长。请根据以下 RFM 客户分群数据，撰写"客户分析"章节（500-700字）：

### 内容要求
1. **RFM 分群画像**：详细描述每个客户群体（高价值/潜力/一般/流失风险）的规模、消费特征、行为模式。不仅要列出数字，更要解释每个群体背后的消费心理和行为逻辑
2. **高价值客户深度剖析**：这类客户的核心行为特征是什么？他们的购买频次、客单价、品类偏好有何规律？贡献了多少收入和利润？
3. **流失风险客户诊断**：识别流失风险客户的早期信号（如购买间隔延长、客单价下降、负面品类集中等），量化流失风险敞口
4. **客户生命周期策略矩阵**：针对不同客群，给出具体的运营策略：
   - 高价值客户 → 如何维系和 upsell
   - 潜力客户 → 如何提升客单价和频次
   - 一般客户 → 如何激活和培养
   - 流失风险客户 → 如何挽回
5. **可量化的目标**：每条策略给出可量化的目标（如"预计可提升复购率 X%"）

### 输出格式
- 使用 Markdown 格式，## 二、客户分析 作为标题
- 使用表格展示 RFM 分群统计
- 策略建议用编号列表，每条包含「对象→策略→预期效果」
- 中文输出，数据驱动，避免空洞的营销术语""",

        "sales": """你是一名资深电商数据分析师，专精于品类管理和供应链优化。请根据以下销售数据，撰写"销售分析"章节（500-700字）：

### 内容要求
1. **品类结构分析**：
   - 各品类销售额排名和占比（使用帕累托分析思路：哪些 20% 品类贡献了 80% 收入？）
   - 识别明星品类（高增长+高利润）、现金牛品类（稳定+高利润）、问题品类（低增长+低利润）
   - 分析品类之间的关联购买模式
2. **区域市场分析**：
   - 各区域销售贡献和增长潜力
   - 识别高渗透率区域和待开发区域
   - 区域间的客单价和品类偏好差异
3. **退货与风险分析**：
   - 整体退货率及行业对标
   - 按品类拆解退货率，识别高风险品类
   - 分析退货的可能原因（质量问题/描述不符/物流损坏等）
   - 量化退货造成的利润损失
4. **利润效率分析**：
   - 各品类的利润率排名
   - 识别"高销售额但低利润"的陷阱品类
   - 建议优化方向

### 输出格式
- 使用 Markdown 格式，## 三、销售分析 作为标题
- 使用表格展示品类/区域排名
- 中文输出，每个分析点都要有数据支撑""",

        "insights": """你是一名资深电商战略顾问，曾为多家头部电商平台提供咨询服务。请根据以上所有分析数据，撰写"综合业务建议"章节（600-800字）：

### 内容要求
基于数据洞察，给出 4-6 条**具体、可执行、有量化目标**的业务建议。每条建议必须包含：

1. **背景与问题**（1-2 句）：当前数据反映出的具体问题或机会
2. **建议措施**（2-3 句）：具体的执行方案，包括负责部门、执行周期、所需资源
3. **预期效果**（1-2 句）：量化预估（如"预计可提升销售额 X%"、"预计降低退货率 X 个百分点"）
4. **风险与注意事项**（1 句）：执行中可能遇到的障碍和应对思路

### 建议需覆盖以下维度（每条建议一个维度）：
- 💰 **收入增长**：如何通过品类优化、定价策略提升销售额
- 👥 **客户运营**：如何提升客户 LTV、降低 CAC
- 📦 **风险管控**：如何降低退货率、优化库存
- 📊 **数据能力**：如何建立持续监控体系，形成数据驱动决策闭环
- 🔄 **运营效率**：如何提升利润率、降低运营成本

### 输出格式
- 使用 Markdown 格式，## 四、综合业务建议 作为标题
- 每条建议使用 ### 标题（如 ### 建议一：xxxx）
- 每条建议内用编号列表展开
- 最后附一段总结语，强调最重要的 1-2 个优先事项
- 中文输出，避免空泛的管理咨询套话，每句话都要有数据锚点""",

        "all": """你是一名拥有 15 年经验的电商数据分析总监，曾为京东、天猫等头部平台提供战略咨询服务。你的分析报告以「数据密度高、逻辑链条完整、图文互证、建议可落地」著称。

请根据以下数据摘要，撰写一份专业电商数据分析报告（2000-3000 字），使用 Markdown 格式。

═══ 写作风格规范 ═══

你必须遵循以下写作原则：
1. **因果穿透**：不只说「退货率 8.3%」，要说「退货率 8.3%，高于行业基准 5-8%，主要因为某高风险品类拉高整体均值，推测与品控或商品详情页信息完整度相关」
2. **行业对标**：每个指标尽可能给出行业参考范围，判断当前处于什么水平（优秀/良好/警戒/落后）
3. **数据互证**：不同章节的结论要相互印证，避免各章孤立
4. **量化一切**：禁止使用「显著」「较为」「一定的」「比较」等模糊词汇，用具体数字、百分比、倍数替代
5. **图文融合编排（强制）**：不要把图表留到报告末尾！必须在对应章节、对应论点附近单独一行插入以下图表占位标记，并在每个标记**之前写 1-2 句简短引导语**（交代图表说明什么问题、为何放在这里）、**之后写 2-3 句基于真实数据的图表解读**（点明该图支撑的核心结论）：
   - `[[CHART:sales_trend]]` → 放在「一、数据概览」核心指标表之后，用于展示月度销售额走势与均线波动
   - `[[CHART:rfm_scatter]]` → 放在「二、客户分析」RFM 分群表之后、客群诊断之前，用于展示客户在最近购买间隔与消费金额上的分布边界
   - `[[CHART:category_pie]]` → 放在「三、销售分析」品类结构表之后、帕累托分析处，用于直观呈现品类销售额占比结构
   - `[[CHART:region_bar]]` → 放在「三、销售分析」区域市场表之后、区域差异分析处，用于对比各地区销售额梯队落差
   - `[[CHART:return_rate]]` → 放在「三、销售分析」退货与风险分析处，用于拆解各品类退货率并定位高风险品类
   - `[[CHART:profit]]` → 放在「三、销售分析」利润效率分析处（若摘要无利润数据则不插此标记），用于对比各品类毛利贡献
   - `[[CHART:feature_importance]]` → 放在「模型与特征洞察」章节，用于解释预测模型中影响销售额的核心驱动特征

═══ 报告结构 ═══

## 一、数据概览

先写一段开场白（2-3 句），概括本报告的分析目的和数据基础，随后插入核心经营指标表（总销售额、总利润、平均客单价、总订单数、整体退货率、品类数、覆盖区域）。

表后用 1-2 句引导语引出月度销售走势，插入 `[[CHART:sales_trend]]`，紧接 2-3 句解读（说明峰值月份、近期走势稳定性及其对整体营收判断的支撑），再简述分析方法论。

## 二、客户分析

先写一段引入文字并插入 RFM 客群画像表（客群名称、人数、占比、人均消费、人均频次、平均最近购买天数、核心行为特征）。

表后写简短引导语，插入 `[[CHART:rfm_scatter]]`，紧接图后解读（印证高价值客群与流失风险客群在二维空间上的分化），再展开高价值客户剖析、流失风险诊断与分群运营策略矩阵表。

## 三、销售分析

### 3.1 品类结构分析
插入品类结构表，写引导语 → 插入 `[[CHART:category_pie]]` → 紧接帕累托集中度与明星/问题品类解读。

### 3.2 区域市场分析
插入区域市场表，写引导语 → 插入 `[[CHART:region_bar]]` → 紧接区域梯队落差与渗透机会解读。

### 3.3 退货与风险分析
先给整体退货率评估，写引导语 → 插入 `[[CHART:return_rate]]` → 紧接按品类拆解高风险品类与潜在利润损失解读。

### 3.4 利润效率分析
若数据摘要包含利润指标，先给整体利润率判断，写引导语 → 插入 `[[CHART:profit]]` → 紧接「高销低利」陷阱排查与核心利润品类解读；若无利润字段则如实说明不可用且不插入利润图。

## 四、模型与特征洞察

概述销售/退货预测模型（AutoML）及关键特征排序，写引导语 → 插入 `[[CHART:feature_importance]]` → 紧接图后解读，说明头部驱动特征如何为下一章定价、促销和运营建议提供依据。

## 五、综合业务建议

基于以上全维度分析，提炼 4-5 条有明确量化目标和 ROI 预估的可执行建议（涵盖收入增长、客户运营、风险管控、运营效率/数据能力），每条包含问题诊断、建议措施、预期效果、风险与应对。

## 六、总结与展望

提炼本次分析最核心的 3 个发现、下阶段重点方向及 P0/P1/P2 优先级行动矩阵表。

═══ 关键要求 ═══
- 每个观点必须有具体数字支撑，引用摘要中的真实数据，不得编造或保留 XXX 占位符
- 关键数字用 **加粗**
- 每张 `[[CHART:...]]` 前后必须都有简短引导语和图后解读，不能只放图不解释
- 中文输出，专业但不晦涩，跨章节结论逻辑自洽""",
    }

    prompt_template = section_prompts.get(section, section_prompts["all"])
    insights_text = ""
    if data_summary.get("computed_insights"):
        insights_text = "\n".join(f"• {ins}" for ins in data_summary["computed_insights"])
    full_prompt = f"""{prompt_template}

---

**预计算数据洞察（请在你的分析中引用）：**
{insights_text}

**详细数据摘要：**
```json
{summary_str}
```

请直接输出内容，不要输出 JSON 或解释性文字。"""

    # 按当前 LLM provider 走：外部 OpenAI 兼容接口（DeepSeek 等）或本地 Ollama。
    # 之前这里写死 ollama.Client，LLM_PROVIDER=openai 时会把 "deepseek-flash"
    # 发给本地 Ollama，必然 404，然后整篇报告退化成模板。
    try:
        from app.sql_rag.ollama_model import create_ollama_model_callable
        call = create_ollama_model_callable(temperature=0.3, num_predict=6144)
        return call(full_prompt).strip()
    except Exception as e:
        print(f"⚠️ AI 叙事生成失败，改用本地模板：{e}")
        return _fallback_narrative(data_summary, section)


# ═══════════════════════════════════════════════════════════
# 图文协同编排引擎（按论点就近插图 + 数据驱动引导与解读）
# ═══════════════════════════════════════════════════════════

_CHART_MARKER_RE_PATTERN = r'^\[\[CHART:([a-zA-Z0-9_]+)\]\]$'


def _build_chart_specs(data_summary: dict) -> dict:
    """为每张可视化图表构建数据驱动的论证角色、引导语与解读。

    每张图都明确四件事：
    - purpose: 说明什么问题
    - supports: 支撑哪个结论
    - placement_reason: 放在对应章节/论点附近的编排原因
    - lead_in / takeaway: 贴合当前真实数据的图前引导语与图后解读
    """
    ds = data_summary or {}
    total_sales = ds.get("total_sales", 0) or 0
    total_profit = ds.get("total_profit")
    profit_available = total_profit is not None and total_sales > 0
    overall_rr = ds.get("overall_return_rate_pct", ds.get("overall_return_rate", 0)) or 0

    # 1. 月度销售额趋势
    monthly = ds.get("monthly_trend") or {}
    if monthly:
        m_items = list(monthly.items())
        peak_m, peak_v = max(m_items, key=lambda kv: kv[1].get("sales", 0))
        low_m, low_v = min(m_items, key=lambda kv: kv[1].get("sales", 0))
        last_m, last_v = m_items[-1]
        trend_lead = (
            f"上述汇总表反映了报告期内的静态规模，但静态总额难以看出经营节奏是否稳定。"
            f"为排查阶段性波动与近期走势，下图展示各月销售额及 3 月移动平均趋势："
        )
        trend_takeaway = (
            f"从近期月度走势来看，最高峰出现在 **{peak_m}**（约 **¥{peak_v.get('sales', 0):,.0f}**），"
            f"低谷位于 **{low_m}**（约 **¥{low_v.get('sales', 0):,.0f}**），最新统计月 **{last_m}** "
            f"实现销售额 **¥{last_v.get('sales', 0):,.0f}**（{last_v.get('orders', 0):,} 单）。"
            f"结合 3 月移动平均线可见营收整体波动节奏，直接支撑「数据规模充足且需持续跟踪近期环比变化」的概览判断。"
        )
    else:
        trend_lead = "为在静态指标表之外进一步检验营收随时间的稳定性，下图展示各月销售额与 3 月移动平均走势："
        trend_takeaway = "该趋势图将报告期总销售额拆解至月度粒度，帮助判断销售增长是否平稳、是否存在明显的淡旺季波动，为后续品类与客户拆解定调。"

    # 2. RFM 客户分群
    rfm_counts = ds.get("rfm_segments") or {}
    rfm_details = ds.get("rfm_segment_details") or {}
    total_cust = sum(rfm_counts.values()) if rfm_counts else ds.get("rfm_total_customers", 0)
    hv_cnt = rfm_counts.get("高价值客户", 0)
    hv_pct = (hv_cnt / total_cust * 100) if total_cust else 0
    hv_m = (rfm_details.get("高价值客户") or {}).get("avg_Monetary")
    churn_cnt = rfm_counts.get("流失风险客户", 0)
    churn_pct = (churn_cnt / total_cust * 100) if total_cust else 0
    churn_r = (rfm_details.get("流失风险客户") or {}).get("avg_Recency")
    rfm_lead = (
        "分群汇总表给出了各客群的人数占比，但尚未展现不同客群在活跃度与消费额上的边界分布。"
        "下图以最近购买间隔（Recency）为横轴、消费金额（Monetary）为纵轴绘制客户散点分布，用于直观看清分层结构："
    )
    rfm_extra = []
    if hv_cnt:
        m_part = f"、人均消费约 **¥{hv_m:,.0f}**" if hv_m else ""
        rfm_extra.append(f"**高价值客户**（{hv_cnt} 人，占比 **{hv_pct:.1f}%**{m_part}）集中在左侧高消费区域")
    if churn_cnt:
        r_part = f"、平均沉睡约 **{churn_r:.0f} 天**" if churn_r else ""
        rfm_extra.append(f"**流失风险客户**（{churn_cnt} 人，占比 **{churn_pct:.1f}%**{r_part}）分布在右侧低频沉睡带")
    if rfm_extra:
        rfm_takeaway = (
            "散点分布清晰印证了表中的客群分化：" + "；".join(rfm_extra)
            + "。这种明显的象限分离表明「一刀切」营销效率较低，直接支撑下文对高价值维系与流失召回实施差异化运营策略的结论。"
        )
    else:
        rfm_takeaway = "散点图清晰展示了不同客群在活跃度（R）与消费额（M）上的分布边界，为下文制定分层维系与召回策略提供直观依据。"

    # 3. 品类销售占比
    cat_analysis = ds.get("category_analysis") or {}
    if not cat_analysis and ds.get("top_categories"):
        t_c = sum(ds["top_categories"].values()) or 1
        cat_analysis = {
            k: {"total_sales": v, "sales_pct": v / t_c * 100}
            for k, v in ds["top_categories"].items()
        }
    cat_items = sorted(cat_analysis.items(), key=lambda kv: kv[1].get("total_sales", 0), reverse=True)
    cat_lead = (
        "品类明细表列出了各品类的具体成交额，为了更直观地衡量头部集中度与整体收入结构是否均衡，"
        "紧接品类排名呈现各品类销售额占比图："
    )
    if len(cat_items) >= 2:
        c1, c1d = cat_items[0]
        c2, c2d = cat_items[1]
        top2_pct = c1d.get("sales_pct", 0) + c2d.get("sales_pct", 0)
        cat_takeaway = (
            f"从占比结构可见，头部品类 **{c1}**（**{c1d.get('sales_pct', 0):.1f}%**）与 **{c2}**（**{c2d.get('sales_pct', 0):.1f}%**）"
            f"合计贡献 **{top2_pct:.1f}%** 的销售额。"
            + ("品类分布相对均衡，不存在单一品类过度依赖风险。" if top2_pct < 50 else "头部效应明显，需在保供头部的同时警惕结构集中风险。")
        )
    else:
        cat_takeaway = "该占比图直观呈现了各品类对全店 GMV 的贡献权重，支撑品类集中度判断与资源倾斜决策。"

    # 4. 区域销售分布
    reg_analysis = ds.get("region_analysis") or {}
    if not reg_analysis and ds.get("top_regions"):
        t_r = sum(ds["top_regions"].values()) or 1
        reg_analysis = {
            k: {"total_sales": v, "sales_pct": v / t_r * 100}
            for k, v in ds["top_regions"].items()
        }
    reg_items = sorted(reg_analysis.items(), key=lambda kv: kv[1].get("total_sales", 0), reverse=True)
    reg_lead = (
        "在看完品类维度后，需要进一步核查销售产出在地理空间上是否均衡。"
        "下图按地区销售额从高到低排序，用于对比核心市场与待开发市场之间的梯队落差："
    )
    if len(reg_items) >= 2:
        r1, r1d = reg_items[0]
        r_last, r_lastd = reg_items[-1]
        ratio = (r1d.get("total_sales", 0) / r_lastd.get("total_sales", 1)) if r_lastd.get("total_sales", 0) > 0 else 0
        reg_takeaway = (
            f"区域梯队差异直观呈现：**{r1}** 以 **¥{r1d.get('total_sales', 0):,.0f}**（占比 **{r1d.get('sales_pct', 0):.1f}%**）稳居第一，"
            f"约为末位区域 **{r_last}**（¥{r_lastd.get('total_sales', 0):,.0f}）的 **{ratio:.1f} 倍**。"
            f"这支撑了「稳固核心高渗透城市、针对低渗透区域试点增量拓展」的区域运营判断。"
        )
    else:
        reg_takeaway = "横向对比清晰展示了各区域市场的销售体量排序，帮助区分成熟核心区与潜在增长区。"

    # 5. 退货率分析
    hi_ret = ds.get("highest_return_category") or {}
    lo_ret = ds.get("lowest_return_category") or {}
    ret_lead = (
        f"全店整体退货率为 **{overall_rr:.1f}%**，但全店均值容易掩盖局部品类的品控或履约短板。"
        f"下图将退货率下钻至各品类进行横向对比，以定位真正的退货风险来源："
    )
    if hi_ret and lo_ret:
        gap_pp = hi_ret.get("rate", 0) - lo_ret.get("rate", 0)
        ret_takeaway = (
            f"品类下钻显示，**{hi_ret.get('name')}** 退货率最高（**{hi_ret.get('rate', 0):.2f}%**），"
            f"最低为 **{lo_ret.get('name')}**（**{lo_ret.get('rate', 0):.2f}%**），两者极差 **{gap_pp:.2f} 个百分点**。"
            + ("各品类退货率整体接近，风险呈全盘分布而非单品类爆发，需从通用履约与详情页标准入手排查。"
               if gap_pp < 2.0 else
               f"退货风险明显向 **{hi_ret.get('name')}** 集中，直接锁定下文退货专项整改的首要对象。")
        )
    else:
        ret_takeaway = "按品类对比退货率可快速识别高于全店均值的风险品类，为售后排查与详情页优化确定优先级。"

    # 6. 利润分析
    profit_lead = (
        "高销售额并不等同于高盈利能力，需结合毛利产出甄别「高销低利」陷阱品类。"
        "下图对比各品类的毛利贡献，用于验证核心利润支柱与品类结构效率："
    )
    profit_cats = sorted(
        [(k, v) for k, v in cat_analysis.items() if v.get("total_profit", 0) > 0],
        key=lambda kv: kv[1].get("total_profit", 0),
        reverse=True,
    )
    if profit_available and profit_cats:
        p1, p1d = profit_cats[0]
        p_last, p_lastd = profit_cats[-1]
        profit_takeaway = (
            f"利润拆解显示，**{p1}** 贡献最高毛利（约 **¥{p1d.get('total_profit', 0):,.0f}**），"
            f"**{p_last}** 毛利贡献最低（约 **¥{p_lastd.get('total_profit', 0):,.0f}**）；"
            f"结合全店 **{total_profit / total_sales * 100:.1f}%** 的整体毛利率，明确了营销资源应优先向高毛利核心品类倾斜。"
        )
    else:
        profit_takeaway = "该图横向对比各品类毛利产出，辅助区分引流品类与核心利润支柱，直接支撑后续品类组合优化建议。"

    # 7. 特征重要性
    top_feats = (ds.get("model_info") or {}).get("top_features") or []
    sales_model_name = (ds.get("model_info") or {}).get("sales_model_type") or "AutoML 回归模型"
    feat_lead = (
        f"前述章节从业务维度拆解了「发生了什么」，为进一步量化「哪些因素最直接驱动单笔成交金额」，"
        f"下图展示 **{sales_model_name}** 训练得到的 Top 特征重要性排名："
    )
    if top_feats:
        f1_name, f1_val = top_feats[0]
        extra_f = f"，其次为 `{top_feats[1][0]}`（{top_feats[1][1]:.4f}）" if len(top_feats) > 1 else ""
        feat_takeaway = (
            f"模型特征贡献度表明，**`{f1_name}`** 对销售额预测影响权重最高（**{f1_val:.4f}**）{extra_f}。"
            f"这一量化排序验证了核心业务杠杆所在，直接衔接下一章围绕客单与转化抓手制定的可执行业务建议。"
        )
    else:
        feat_takeaway = "特征重要性排序直观揭示了预测模型中最具解释力的关键变量，帮助业务团队把运营干预聚焦到高杠杆因素上。"

    return {
        "sales_trend": {
            "title": "月度销售额趋势与 3 月移动平均",
            "section_key": "overview",
            "anchor_keywords": ["核心经营指标", "数据概览", "数据规模"],
            "purpose": "刻画报告期内各月销售额波动节奏与近期趋势",
            "supports": "验证整体营收规模的稳定性及淡旺季特征",
            "placement_reason": "紧承「数据概览」静态汇总表，补全时间序列动态视角",
            "lead_in": trend_lead,
            "takeaway": trend_takeaway,
        },
        "rfm_scatter": {
            "title": "RFM 客户分群散点分布（活跃间隔 × 消费金额）",
            "section_key": "customer",
            "anchor_keywords": ["RFM 客户分群", "客群画像", "客户分析"],
            "purpose": "展示各客群在最近购买间隔与消费额二维空间的分布边界",
            "supports": "印证高价值客群与流失风险客群的显著分化，支撑分层运营",
            "placement_reason": "置于「客户分析」分群统计表后，先看全局分布再下钻客群诊断",
            "lead_in": rfm_lead,
            "takeaway": rfm_takeaway,
        },
        "category_pie": {
            "title": "各品类销售额占比结构",
            "section_key": "sales",
            "anchor_keywords": ["品类结构", "品类分析", "销售分析"],
            "purpose": "衡量各品类对全店 GMV 的贡献权重与头部集中度",
            "supports": "支撑帕累托集中度判断与明星/长尾品类资源配置结论",
            "placement_reason": "紧邻「品类结构分析」明细表，直观呈现份额占比并衔接帕累托解读",
            "lead_in": cat_lead,
            "takeaway": cat_takeaway,
        },
        "region_bar": {
            "title": "区域市场销售额分布对比",
            "section_key": "sales",
            "anchor_keywords": ["区域市场", "地区销售", "区域分析"],
            "purpose": "对比各地区销售额梯队落差与核心市场分布",
            "supports": "支撑核心高渗透市场深耕与低渗透区域拓展策略",
            "placement_reason": "嵌入「区域市场分析」紧贴地区排名表，突出头部与尾部的倍差",
            "lead_in": reg_lead,
            "takeaway": reg_takeaway,
        },
        "return_rate": {
            "title": "各品类退货率横向对比",
            "section_key": "sales",
            "anchor_keywords": ["退货与风险", "退货分析", "退货率"],
            "purpose": "将全店退货率下钻至品类粒度，排查局部高风险品类",
            "supports": "支撑品控排查、详情页优化与售后整改优先级排序",
            "placement_reason": "紧跟「退货与风险分析」整体评估，明确风险是否集中于特定品类",
            "lead_in": ret_lead,
            "takeaway": ret_takeaway,
        },
        "profit": {
            "title": "各品类毛利贡献分析",
            "section_key": "sales",
            "anchor_keywords": ["利润效率", "利润分析", "盈利"],
            "purpose": "对比各品类实际毛利产出，识别高销低利陷阱",
            "supports": "区分引流品类与利润支柱，支撑品类组合优化建议",
            "placement_reason": "嵌入「利润效率分析」末段，直接为下一章利润优化举措提供依据",
            "lead_in": profit_lead,
            "takeaway": profit_takeaway,
        },
        "feature_importance": {
            "title": "销售预测模型 Top 特征重要性",
            "section_key": "features",
            "anchor_keywords": ["特征洞察", "模型与特征", "特征重要性", "模型结果", "分析框架"],
            "purpose": "量化各业务特征对单笔销售额预测的贡献权重",
            "supports": "识别驱动成交额的关键业务杠杆，衔接可落地运营建议",
            "placement_reason": "置于「模型与特征洞察」论点处，架起数据归因与业务建议的桥梁",
            "lead_in": feat_lead,
            "takeaway": feat_takeaway,
        },
    }


def _find_insertion_index(lines: list, keywords: list) -> int | None:
    """在 Markdown 行列表中找到匹配关键词的章节标题，并定位到其首个表格/段落后的插入点。"""
    heading_idx = None
    for kw in keywords:
        for i, line in enumerate(lines):
            stripped = line.strip()
            if (stripped.startswith("## ") or stripped.startswith("### ")) and kw in stripped:
                heading_idx = i
                break
        if heading_idx is not None:
            break

    if heading_idx is None:
        return None

    # 在该标题所属范围内，定位到首个表格之后或首个非空正文段落之后（但不跨越下一个同级/上级标题）
    heading_level = 2 if lines[heading_idx].strip().startswith("## ") else 3
    end_idx = len(lines)
    for j in range(heading_idx + 1, len(lines)):
        s = lines[j].strip()
        if heading_level == 2 and s.startswith("## "):
            end_idx = j
            break
        if heading_level == 3 and (s.startswith("## ") or s.startswith("### ")):
            end_idx = j
            break

    # 优先插在该节首个表格结束处
    saw_table = False
    for j in range(heading_idx + 1, end_idx):
        s = lines[j].strip()
        if s.startswith("|"):
            saw_table = True
        elif saw_table and not s.startswith("|"):
            return j

    # 无表格则插在首个正文段落结束处
    saw_text = False
    for j in range(heading_idx + 1, end_idx):
        s = lines[j].strip()
        if s and not s.startswith("#"):
            saw_text = True
        elif saw_text and not s:
            return j

    return end_idx


def _weave_charts_into_narrative(
    narrative: str,
    available_charts: set,
    data_summary: dict,
    selected_sections: list = None,
) -> tuple[str, dict, dict]:
    """确保所有可用图表都按论证逻辑编排进对应章节，绝不堆叠在文末。

    Returns:
        (woven_narrative, chart_specs, figure_numbers)
    """
    import re

    specs = _build_chart_specs(data_summary)
    available = set(available_charts or ())
    selected = set(selected_sections) if selected_sections is not None else None
    profit_ok = data_summary.get("total_profit") is not None

    # 过滤掉不在已选章节内或无数据的图表（例如无利润字段时过滤 profit）
    active_charts = []
    for key in ("sales_trend", "rfm_scatter", "category_pie", "region_bar", "return_rate", "profit", "feature_importance"):
        if key not in available:
            continue
        if key == "profit" and not profit_ok:
            continue
        sec_key = specs[key]["section_key"]
        if selected is not None:
            if sec_key == "features" and not ({"features", "models"} & selected):
                continue
            elif sec_key != "features" and sec_key not in selected:
                continue
        active_charts.append(key)

    active_set = set(active_charts)

    # 先清理叙事中指向不可用图表的占位符
    marker_re = re.compile(_CHART_MARKER_RE_PATTERN)
    cleaned_lines = []
    already_placed = set()
    for line in (narrative or "").split("\n"):
        m = marker_re.match(line.strip())
        if m:
            ck = m.group(1)
            if ck in active_set and ck not in already_placed:
                cleaned_lines.append(f"[[CHART:{ck}]]")
                already_placed.add(ck)
            continue
        cleaned_lines.append(line)

    # 若选中了模型/特征洞察且 feature_importance 可用但叙事里缺少对应章节，在综合业务建议前补充该章节
    if (
        "feature_importance" in active_set
        and "feature_importance" not in already_placed
        and _find_insertion_index(cleaned_lines, ["特征洞察", "模型与特征", "特征重要性", "模型结果"]) is None
    ):
        f_spec = specs["feature_importance"]
        sec_block = [
            "",
            "## 模型与特征洞察",
            "",
            f_spec["lead_in"],
            "",
            "[[CHART:feature_importance]]",
            "",
            f"> **图表解读**：{f_spec['takeaway']}",
            "",
        ]
        # 插在「综合业务建议」或「总结与展望」之前
        insert_before = None
        for idx, line in enumerate(cleaned_lines):
            s = line.strip()
            if s.startswith("## ") and ("业务建议" in s or "综合建议" in s or "总结与展望" in s):
                insert_before = idx
                break
        if insert_before is None:
            cleaned_lines.extend(sec_block)
        else:
            cleaned_lines[insert_before:insert_before] = sec_block
        already_placed.add("feature_importance")

    # 对 LLM 遗漏占位符的其余可用图表，按论点关键词自动编排进对应章节（带引导语+解读）
    for key in active_charts:
        if key in already_placed:
            continue
        spec = specs[key]
        idx = _find_insertion_index(cleaned_lines, spec["anchor_keywords"])
        if idx is None:
            # 该图所属章节未被包含在当前叙事中时，不强行塞到报告末尾
            continue
        block = [
            "",
            spec["lead_in"],
            "",
            f"[[CHART:{key}]]",
            "",
            f"> **图表解读**：{spec['takeaway']}",
            "",
        ]
        cleaned_lines[idx:idx] = block
        already_placed.add(key)

    # 按实际出现顺序给图表编号（图 1, 图 2, ...）
    figure_numbers = {}
    fig_seq = 0
    for line in cleaned_lines:
        m = marker_re.match(line.strip())
        if m:
            ck = m.group(1)
            if ck not in figure_numbers:
                fig_seq += 1
                figure_numbers[ck] = fig_seq

    return "\n".join(cleaned_lines), specs, figure_numbers


def _fallback_narrative(data_summary: dict, section: str = "all", selected_sections: list = None) -> str:
    """LLM 不可用时的备用叙事模板 — 按论点就近编排图表，图前引导、图后解读"""
    parts = []
    selected = set(selected_sections) if selected_sections is not None else None
    specs = _build_chart_specs(data_summary)

    def _want(sec_key: str) -> bool:
        if section != "all":
            return section == sec_key
        if selected is None:
            return True
        if sec_key == "summary":
            return True
        return sec_key in selected

    total_rows = data_summary.get("total_rows", 0)
    valid_rows = data_summary.get("valid_rows", total_rows)
    total_sales = data_summary.get("total_sales", 0)
    avg_sales = data_summary.get("avg_sales", 0)
    date_range = data_summary.get("date_range", "—")
    cat_count = data_summary.get("category_count", "—")
    overall_return_rate = data_summary.get("overall_return_rate_pct", data_summary.get("overall_return_rate", 0))
    total_profit = data_summary.get("total_profit")  # 利润不可用时为 None
    profit_available = total_profit is not None
    profit_display = f"¥{total_profit:,.0f}" if profit_available else "—（缺少成本/利润列，未估算）"
    profit_pct_display = (f"{total_profit / total_sales * 100:.1f}%" if profit_available and total_sales > 0
                          else "—（缺少成本/利润列，未估算）")

    # 兼容 category_analysis / top_categories 以及 region_analysis / top_regions
    cat_analysis = data_summary.get("category_analysis") or {}
    if cat_analysis:
        top_cats = {k: v.get("total_sales", 0) for k, v in cat_analysis.items()}
    else:
        top_cats = data_summary.get("top_categories", {})

    reg_analysis = data_summary.get("region_analysis") or {}
    if reg_analysis:
        top_regions = {k: v.get("total_sales", 0) for k, v in reg_analysis.items()}
    else:
        top_regions = data_summary.get("top_regions", {})

    rfm = data_summary.get("rfm_segments", {})
    model_info = data_summary.get("model_info", {})

    if _want("overview"):
        st = specs["sales_trend"]
        parts.append(f"""## 一、数据概览

### 1.1 数据规模

本数据集共包含 **{total_rows:,}** 条交易记录（其中有效订单 **{valid_rows:,}** 笔，口径 completed/paid），时间跨度为 **{date_range}**，覆盖 **{cat_count}** 个品类。数据已通过 ETL 管道完成清洗、去重和特征工程处理，可用于深度分析。

### 1.2 核心经营指标与销售趋势

| 指标 | 数值 | 说明 |
|------|------|------|
| 总销售额 | ¥{total_sales:,.0f} | 有效订单成交额（已扣折扣） |
| 平均客单价 | ¥{avg_sales:,.2f} | 有效订单的平均交易金额 |
| 总利润 | {profit_display} | 有效订单毛利（已扣成本） |
| 整体利润率 | {profit_pct_display} | 毛利占有效订单销售额的比例 |
| 整体退货率 | {overall_return_rate:.1f}% | 退货订单占有效订单的比例 |

{st['lead_in']}

[[CHART:sales_trend]]

> **图表解读**：{st['takeaway']}

### 1.3 分析框架与数据质量

本报告采用「经营大盘 → 客户资产（RFM 分群） → 商品与区域结构 → 预测模型特征驱动 → 业务落地建议」的递进式框架，综合运用 RFM 分群、{model_info.get('sales_model_type', 'LightGBM')} 销售预测模型与多维度交叉分析。数据经自动预处理管道检测，缺失值与异常值已按规则处理，满足深度分析要求。
""")

    if _want("customer"):
        parts.append("## 二、客户分析\n")
        if rfm:
            total_cust = sum(rfm.values())
            rfm_spec = specs["rfm_scatter"]
            parts.append("### 2.1 RFM 客户分群概览\n")
            parts.append(f"基于 RFM 模型（Recency / Frequency / Monetary），将 **{total_cust}** 位客户划分为 **{len(rfm)}** 个群体：\n")
            parts.append("| 客户群体 | 人数 | 占比 | 特征描述 | 运营策略 |")
            parts.append("|----------|------|------|----------|----------|")

            segment_insights = {
                "高价值客户": ("购买频次高、客单价高、最近活跃", "VIP 专属权益、个性化推荐、新品优先体验"),
                "潜力客户": ("消费能力较强但购买频次偏低", "定向满减券、品类搭配推荐、会员升级引导"),
                "一般客户": ("消费频次和金额处于中位水平", "签到有礼、限时折扣激活、社交裂变引导"),
                "流失风险客户": ("最近未购买、购买间隔拉长", "大额挽回券、个性化召回触达、客服回访"),
            }

            for seg, count in sorted(rfm.items(), key=lambda x: x[1], reverse=True):
                pct = count / total_cust * 100 if total_cust > 0 else 0
                insight = segment_insights.get(seg, ("需进一步分析", "持续观察"))
                parts.append(f"| **{seg}** | {count} 人 | {pct:.1f}% | {insight[0]} | {insight[1]} |")

            parts.append(f"""
{rfm_spec['lead_in']}

[[CHART:rfm_scatter]]

> **图表解读**：{rfm_spec['takeaway']}
""")

            # 高价值客户贡献度分析
            high_value = rfm.get("高价值客户", 0)
            high_value_pct = high_value / total_cust * 100 if total_cust > 0 else 0
            parts.append(f"""
### 2.2 高价值客户深度剖析

高价值客户共 **{high_value}** 人，占总客户数的 **{high_value_pct:.1f}%**。结合上方 RFM 分布图，这类客户具备典型的低 Recency、高 Monetary 行为模式：最近购买活跃、复购频次显著高于均值、客单价与累计消费处于头部区间。

> ⚠️ **关键发现**：高价值客户占比若不足 15%，说明客户资产运营存在较大提升空间，需重点从潜力客群中加速孵化。

### 2.3 流失风险客户诊断

流失风险客户位于 RFM 散点图右侧高间隔区，早期信号包括购买间隔持续拉长、客单价回落与高退货品类触达增加。

> 📊 **风险敞口量化**：按平均客单价的 3 倍估算年消费潜力，流失风险客群的潜在收入敞口约为 **¥{data_summary.get('avg_sales', 0) * rfm.get('流失风险客户', 0) * 3:,.0f}**。

### 2.4 客户生命周期策略矩阵

1. **高价值客户 — 维系 + Upsell**：建立 VIP 分级体系与专属客服，基于购买历史推荐互补品类，目标将客单价提升 15-20%
2. **潜力客户 — 提频 + 提额**：通过品类搭配推荐和阶梯满减引导复购，目标将月均购买频次提升 1 次
3. **一般客户 — 激活 + 培养**：通过签到积分、限时活动保持日常触达，目标将月活提升 30%
4. **流失风险客户 — 预警 + 挽回**：在客户进入沉默期第 30 天自动触发召回优惠券，目标挽回率 15-25%
""")
        else:
            parts.append("### 2.1 说明\n\n当前数据未包含客户维度的分群信息。建议在后续版本中引入客户 ID，以便进行 RFM 分析和客户生命周期管理。\n")

    if _want("sales"):
        parts.append("## 三、销售分析\n")

        sales_sub = 0

        if top_cats:
            sales_sub += 1
            cat_spec = specs["category_pie"]
            parts.append(f"### 3.{sales_sub} 品类结构分析\n")
            parts.append("| 排名 | 品类 | 销售额 | 占比 | 累计占比 |")
            parts.append("|------|------|--------|------|----------|")
            total_top_sales = sum(top_cats.values())
            cum_pct = 0
            for i, (cat, sales) in enumerate(list(top_cats.items()), 1):
                pct = sales / total_top_sales * 100 if total_top_sales > 0 else 0
                cum_pct += pct
                parts.append(f"| {i} | {cat} | ¥{sales:,.0f} | {pct:.1f}% | {cum_pct:.1f}% |")

            parts.append(f"""
{cat_spec['lead_in']}

[[CHART:category_pie]]

> **图表解读**：{cat_spec['takeaway']}
""")

        if top_regions:
            sales_sub += 1
            reg_spec = specs["region_bar"]
            parts.append(f"### 3.{sales_sub} 区域市场分析\n")
            parts.append("| 排名 | 区域 | 销售额 | 占比 |")
            parts.append("|------|------|--------|------|")
            total_region_sales = sum(top_regions.values())
            for i, (region, sales) in enumerate(list(top_regions.items()), 1):
                pct = sales / total_region_sales * 100 if total_region_sales > 0 else 0
                parts.append(f"| {i} | {region} | ¥{sales:,.0f} | {pct:.1f}% |")

            parts.append(f"""
{reg_spec['lead_in']}

[[CHART:region_bar]]

> **图表解读**：{reg_spec['takeaway']}
""")

        sales_sub += 1
        ret_spec = specs["return_rate"]
        parts.append(f"""
### 3.{sales_sub} 退货与风险分析

全店整体退货率为 **{overall_return_rate:.1f}%**。

| 退货率区间 | 评估 | 建议动作 |
|------------|------|----------|
| < 3% | ✅ 健康 | 维持现有品控标准 |
| 3% - 7% | ⚠️ 关注 | 分析退货原因，优化商品描述 |
| > 7% | 🔴 警戒 | 立即排查品控和物流环节 |

{ret_spec['lead_in']}

[[CHART:return_rate]]

> **图表解读**：{ret_spec['takeaway']}
""")

        sales_sub += 1
        profit_spec = specs["profit"]
        if profit_available and total_sales > 0:
            parts.append(f"""
### 3.{sales_sub} 利润效率分析

报告期内总利润为 **¥{total_profit:,.0f}**，整体毛利率为 **{total_profit / total_sales * 100:.1f}%**（总毛利/有效销售额）。

{profit_spec['lead_in']}

[[CHART:profit]]

> **图表解读**：{profit_spec['takeaway']}
""")
        else:
            parts.append(f"""
### 3.{sales_sub} 利润效率分析

总利润与利润率 **—（缺少成本/利润列，未估算）**，本报告不插入利润图表，也不做利润口径的业务推演。补充成本数据后即可启用该维度分析。
""")

    if _want("models") or _want("features"):
        feat_spec = specs["feature_importance"]
        sales_m = model_info.get("sales_model_type", "LightGBM")
        return_m = model_info.get("return_model_type", "XGBoost")
        top_feats = model_info.get("top_features") or []
        feat_table_lines = []
        if top_feats:
            feat_table_lines.append("| 排名 | 特征名称 | 重要性权重 |")
            feat_table_lines.append("|------|----------|------------|")
            for idx, (fname, fval) in enumerate(top_feats, 1):
                feat_table_lines.append(f"| {idx} | `{fname}` | {fval:.4f} |")
        feat_table = "\n".join(feat_table_lines)
        parts.append(f"""## 四、模型与特征洞察

### 4.1 AutoML 预测模型与驱动因素

系统已基于当前数据集完成自动化建模：销售额回归预测采用 **{sales_m}**，退货风险分类预测采用 **{return_m}**。

{feat_table}

{feat_spec['lead_in']}

[[CHART:feature_importance]]

> **图表解读**：{feat_spec['takeaway']}
""")

    if _want("insights"):
        parts.append("## 五、综合业务建议\n")

        profit_pct = (total_profit / total_sales * 100
                      if profit_available and total_sales > 0 else None)
        high_value_pct = (rfm.get("高价值客户", 0) / sum(rfm.values()) * 100) if rfm and sum(rfm.values()) > 0 else 0

        rec_id = 1
        profit_bg = (f"结合前文品类占比与毛利对比分析，当前整体利润率为 {profit_pct:.1f}%，仍有优化空间。"
                     if profit_pct is not None
                     else "当前数据没有可用的成本/利润字段，无法计算利润率；建议先补全成本列，再按本建议分析。")
        profit_effect = ("**预期效果**：整体利润率有望提升 2-5 个百分点\n" if profit_pct is not None else "")
        parts.append(f"""### 建议{rec_id}：优化品类组合，提升整体利润率

**背景**：{profit_bg}

**建议措施**：
- 按品类计算 ROI（利润率 × 销售额占比），对低 ROI 品类做深入分析
- 对利润率低于平均水平 50% 的品类，评估是否可以通过提价、优化供应链或缩减资源投入来改善
- 将营销资源向高利润品类倾斜，目标将高利润品类销售额占比提升 10%

{profit_effect}
**风险提示**：注意区分引流品和利润品，引流品即使利润低也不能简单砍掉，需评估其带动关联销售的能力
""")
        rec_id += 1

        parts.append(f"""### 建议{rec_id}：建立客户分层运营体系，提升 LTV

**背景**：结合 RFM 散点分布，当前高价值客户占比为 {high_value_pct:.1f}%，{'低于健康水平（建议 ≥15%）' if high_value_pct < 15 else '处于合理水平，可进一步扩大'}。

**建议措施**：
- 为高价值客户建立专属服务通道（VIP 客服、优先售后），提升留存率
- 针对潜力客户设计"升级路径"：设置阶梯式消费奖励，引导其向高价值客户转化
- 对流失风险客户建立 30 天静默预警机制，自动触发 win-back 优惠券

**预期效果**：高价值客户留存率提升 10%，潜力→高价值转化率提升 5%

**风险提示**：优惠券成本需要做 ROI 测算，避免补贴过度侵蚀利润；建议先用小批量 A/B 测试确定最优面额
""")
        rec_id += 1

        parts.append(f"""### 建议{rec_id}：建立退货监控与预警机制

**背景**：结合各品类退货率对比，当前整体退货率为 {overall_return_rate:.1f}%，{'已超过警戒线' if overall_return_rate >= 5 else '在可控范围内，但需持续监控'}。

**建议措施**：
- 按品类 × 区域双维度建立退货率监控，优先治理退货率靠前品类
- 逐单排查高退货品类的退货原因（质量问题 / 描述不符 / 物流损坏 / 无理由）
- 优化商品详情页（增加实拍图、详细规格参数、尺寸对照表）

**预期效果**：3-6 个月内将整体退货率降低 1-3 个百分点

**风险提示**：改善商品描述需要运营团队配合，建议先在 1-2 个高危品类试点
""")
        rec_id += 1

        parts.append(f"""### 建议{rec_id}：深耕优势区域市场，挖掘增量第二曲线

**背景**：结合区域销售梯队对比，头部区域贡献核心收入，尾部区域渗透率仍有较大提升空间。

**建议措施**：
- 对高渗透区域：增加 SKU 丰富度、提升配送时效（次日达/当日达），巩固优势
- 对低渗透区域：分析品类偏好差异，推出区域定制化商品组合与前置仓试点
- 结合预测模型关键特征建立周度监控与 A/B 实验闭环

**预期效果**：新区域 6 个月内贡献增量销售额 10-15%，策略迭代效率提升 50% 以上

**风险提示**：区域扩张需要物流和仓储配合，建议先小规模试点验证单位经济模型
""")

    if _want("summary"):
        parts.append("""## 六、总结与展望

### 本期核心发现

1. **营收与时间节奏清晰**：月度趋势与核心指标相互印证，数据基础满足持续复盘与预测建模需求
2. **客户资产分层显著**：RFM 分布呈现明显的价值与活跃度分化，为精细化运营提供了精准切入点
3. **品类、区域与退货结构明确**：通过图文对照已定位核心品类、优势区域与重点退货治理方向

### 下阶段重点关注

1. **客户资产化运营**：从「流量思维」转向「客户资产思维」，持续提升高价值客户留存与潜力转化
2. **数据驱动决策闭环**：建立「监控 → 图文复盘 → 策略实验 → 效果验证」的周度经营闭环
3. **预测模型业务化**：围绕高贡献特征深化销量预测与退货预警在补货、定价和品控中的落地

> 💡 **一句话总结**：数据与模型基础设施已就绪，核心抓手是将上述图文诊断结论转化为可量化跟踪的运营动作。
""")

    return "\n".join(parts)
