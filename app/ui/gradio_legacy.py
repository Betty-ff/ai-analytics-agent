"""
商务智能分析平台 — Gradio 网页界面
启动: python gradio_app_v3.py
端口: 7862
"""
import sys
import io
import os
import re
import json
import traceback
import html as _html

# Windows GBK 编码处理 & 本地回环绕过系统代理
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")
os.environ.setdefault("no_proxy", "localhost,127.0.0.1")

# 历史 Gradio UI 入口已移入 app/ui/gradio_legacy.py，禁止导入期修改工作目录。
sys.path.insert(0, '.')

import gradio as gr
import pandas as pd

from app.core.agent import run_agent_question
from app.analytics.auto_pipeline import detect_columns_report, detect_columns, run_full_pipeline, pipeline_summary, collect_model_warnings
from app.config import AUTOML_TIME_BUDGET
from app.analytics.visualization_module import (
    _load_data, sales_trend_chart, category_pie_chart, region_bar_chart,
    rfm_scatter_3d, return_rate_chart, feature_importance_chart, profit_chart,
)
from app.ui.overview_dashboard import (
    MARKUP as OVD_MARKUP, CSS as OVD_CSS, JS as OVD_JS,
    SUBTITLE as OVD_SUBTITLE,
    build_payload as ovd_build_payload,
)
from app.analytics import overview_metrics
from app.analytics.report_module import generate_full_report, REPORT_SECTIONS
from app.ui.ui_icons import icon_svg as ico, icon_vars as _icon_vars
from app.core import tools
from app import config
from app.core import dataset_state
from app.core.auth import AuthError, AuthService
from app.core.meta_db import MetaDatabase
from app.core.tenant_context import TenantContext, TenantStore, compute_report_cache_key

# ═══════════════════════════════════════════════════════════
# Phase 1 多租户元数据 / 鉴权服务（单例懒加载）
# ═══════════════════════════════════════════════════════════

_META_DB = None
_AUTH_SERVICE = None
_TENANT_STORE = None


def _get_tenant_services():
    global _META_DB, _AUTH_SERVICE, _TENANT_STORE
    if _META_DB is None:
        _META_DB = MetaDatabase()
        _AUTH_SERVICE = AuthService(_META_DB)
        _TENANT_STORE = TenantStore(_META_DB)
    return _META_DB, _AUTH_SERVICE, _TENANT_STORE


def _require_tenant_ctx(auth_token: str | None, active_dataset_id: str | None = None) -> TenantContext:
    """每个已登录回调必须通过服务端验签，拒绝裸 workspace_id / user_id。"""
    _, auth_svc, store = _get_tenant_services()
    info = auth_svc.authenticate_token(auth_token or "")
    ctx = TenantContext(
        user_id=info["user_id"],
        workspace_id=info["workspace_id"],
        username=info["username"],
        role=info["role"],
        dataset_id=active_dataset_id,
    )
    if not active_dataset_id:
        ds = store.ensure_builtin_dataset(ctx)
        ctx = TenantContext(
            user_id=ctx.user_id,
            workspace_id=ctx.workspace_id,
            username=ctx.username,
            role=ctx.role,
            dataset_id=ds["id"],
        )
    return ctx


def _auth_login(username: str, password: str):
    """登录：成功返回 (auth_token, dataset_id, conv_id, status_msg, auth_panel_upd, main_panel_upd, user_label, conv_choices, chat_html, chat_hist)。"""
    try:
        _, auth_svc, store = _get_tenant_services()
        sess = auth_svc.login(username, password)
        ctx = TenantContext(
            user_id=sess["user_id"],
            workspace_id=sess["workspace_id"],
            username=sess["username"],
            role=sess["role"],
        )
        ds = store.ensure_builtin_dataset(ctx)
        convs = store.list_conversations(ctx)
        if convs:
            active_cid = convs[0]["id"]
            msgs = store.get_messages(ctx, active_cid)
            hist = [{"role": m["role"], "content": m["content"]} for m in msgs]
        else:
            active_cid = ""
            hist = []
        choices = [(c["title"], c["id"]) for c in convs]
        return (
            sess["token"],
            ds["id"],
            active_cid,
            "",
            gr.update(visible=False),
            gr.update(visible=True),
            f"当前用户：{sess['username']}",
            gr.update(choices=choices, value=active_cid or None),
            _chat_bubbles_html(hist),
            hist,
            source_chip(),
        )
    except AuthError as exc:
        return (
            "", "", "", f"⚠️ {exc}",
            gr.update(visible=True), gr.update(visible=False),
            "未登录", gr.update(choices=[], value=None),
            _chat_bubbles_html([]), [], source_chip(),
        )


def _auth_register(username: str, password: str):
    try:
        _, auth_svc, _ = _get_tenant_services()
        auth_svc.register(username, password)
        return _auth_login(username, password)
    except AuthError as exc:
        return (
            "", "", "", f"⚠️ {exc}",
            gr.update(visible=True), gr.update(visible=False),
            "未登录", gr.update(choices=[], value=None),
            _chat_bubbles_html([]), [], source_chip(),
        )


def _auth_logout():
    return (
        "", "", "", "已退出登录",
        gr.update(visible=True), gr.update(visible=False),
        "未登录", gr.update(choices=[], value=None),
        _chat_bubbles_html([]), [],
    )


def _tenant_chat_step(message, history, auth_token, active_dataset_id, active_conv_id):
    """多租户持久化对话回调：服务端验签 → 隔离工具查询 → 消息落盘（含 sql_used / tool_trace）。"""
    question = (message or "").strip()
    history = list(history or [])
    if not question:
        return _chat_bubbles_html(history), history, "", active_conv_id, gr.update()
    try:
        ctx = _require_tenant_ctx(auth_token, active_dataset_id)
        _, _, store = _get_tenant_services()
        ds = store.get_dataset(ctx, ctx.dataset_id)
        cid = active_conv_id
        if not cid:
            conv = store.create_conversation(ctx, title=question[:24], dataset_id=ds["id"])
            cid = conv["id"]
        is_dynamic = ds["schema_pack"] != "builtin"
        metrics_path = config.WIDE_METRICS_PATH if is_dynamic else config.SQL_METRICS_PATH
        result = run_agent_question(
            question,
            history=history,
            db_path=ds["db_path"],
            artifacts_dir=ds["artifacts_dir"],
            is_dynamic=is_dynamic,
            metrics_path=metrics_path,
            schema_pack=ds["schema_pack"],
            version_key=ds["version_hash"],
        )
        answer = result.get("answer") or ""
        if not answer and result.get("messages"):
            answer = str(result["messages"][-1].content)
        store.append_message(ctx, cid, role="user", content=question)
        store.append_message(
            ctx,
            cid,
            role="assistant",
            content=answer,
            sql_used=result.get("sql_used"),
            tool_trace=result.get("tool_trace"),
        )
        history.append({"role": "user", "content": question})
        history.append({"role": "assistant", "content": answer})
        convs = store.list_conversations(ctx)
        choices = [(c["title"], c["id"]) for c in convs]
        return _chat_bubbles_html(history), history, "", cid, gr.update(choices=choices, value=cid)
    except AuthError as exc:
        return _chat_bubbles_html(history + [{"role": "assistant", "content": f"登录已失效：{exc}"}]), history, "", active_conv_id, gr.update()
    except Exception as exc:
        return _chat_bubbles_html(history + [{"role": "assistant", "content": f"请求失败：{exc}"}]), history, "", active_conv_id, gr.update()


def _tenant_load_conv(conv_id, auth_token, active_dataset_id):
    if not conv_id:
        return _chat_bubbles_html([]), [], ""
    try:
        ctx = _require_tenant_ctx(auth_token, active_dataset_id)
        _, _, store = _get_tenant_services()
        msgs = store.get_messages(ctx, conv_id)
        hist = [{"role": m["role"], "content": m["content"]} for m in msgs]
        return _chat_bubbles_html(hist), hist, conv_id
    except Exception as exc:
        return _chat_bubbles_html([{"role": "assistant", "content": f"加载会话失败：{exc}"}]), [], ""


def _tenant_init_olap_filters(auth_token, active_dataset_id):
    """按当前登录租户数据集加载 OLAP 筛选器候选项与默认日期范围。"""
    try:
        ctx = _require_tenant_ctx(auth_token, active_dataset_id)
        _, _, store = _get_tenant_services()
        ds = store.get_dataset(ctx, ctx.dataset_id)
        from app.analytics.overview_metrics import get_overview_filter_options
        opts = get_overview_filter_options(ds["db_path"], schema_pack=ds["schema_pack"])
        ch_choices = ["全部"] + list(opts["channels"])
        rg_choices = ["全部"] + list(opts["regions"])
        cat_choices = ["全部"] + list(opts["categories"])
        return (
            opts["date_from"],
            opts["date_to"],
            gr.update(choices=ch_choices, value="全部"),
            gr.update(choices=rg_choices, value="全部"),
            gr.update(choices=cat_choices, value="全部"),
        )
    except Exception:
        return (
            "", "",
            gr.update(choices=["全部"], value="全部"),
            gr.update(choices=["全部"], value="全部"),
            gr.update(choices=["全部"], value="全部"),
        )


def _tenant_apply_olap(date_from, date_to, time_grain, channel, region, category, auth_token, active_dataset_id):
    """执行受控参数化 OLAP 切片/上卷/下钻查询，返回 5 大场景视图全部数据表与面包屑摘要。"""
    grain_map = {"日": "day", "周": "week", "月": "month", "季": "quarter", "年": "year"}
    grain_key = grain_map.get(time_grain, time_grain or "month")
    clean = lambda v: None if (v is None or str(v).strip() in ("", "全部")) else str(v).strip()
    try:
        ctx = _require_tenant_ctx(auth_token, active_dataset_id)
        _, _, store = _get_tenant_services()
        ds = store.get_dataset(ctx, ctx.dataset_id)
        from app.analytics.overview_metrics import OverviewQueryFilter, query_overview_scenes
        flt = OverviewQueryFilter(
            date_from=clean(date_from),
            date_to=clean(date_to),
            time_grain=grain_key,
            channel=clean(channel),
            region=clean(region),
            category=clean(category),
            drill_level="category->product" if clean(category) else "all",
        )
        res = query_overview_scenes(
            ds["db_path"],
            ds["artifacts_dir"],
            schema_pack=ds["schema_pack"],
            filters=flt,
        )
        if res.get("error"):
            return (f"⚠️ {res['error']}", None, None, None, None, None, None, None, None, None, [], [], [], [], [], [], [], [], [])
        from app.analytics.overview_metrics import build_scene_charts
        figs = build_scene_charts(res)
        s = res["summary"]
        crumbs = ["全部"]
        if flt.date_from or flt.date_to:
            crumbs.append(f"{flt.date_from or '最早'} ~ {flt.date_to or '最新'}")
        if flt.channel:
            crumbs.append(f"渠道:{flt.channel}")
        if flt.region:
            crumbs.append(f"城市:{flt.region}")
        if flt.category:
            crumbs.append(f"品类:{flt.category}（已下钻商品明细）")
        summary_md = (
            f"**当前切片**：`{' > '.join(crumbs)}` · **时间粒度**：`{time_grain or '月'}`  \n"
            f"**有效 GMV**：`¥{s['total_gmv']:,.2f}` &nbsp;|&nbsp; "
            f"**有效订单数**：`{s['total_orders']:,}` &nbsp;|&nbsp; "
            f"**客单价 (AOV)**：`¥{s['aov']:,.2f}`  \n"
            f"<span style='color:#64748b;font-size:12px;'>口径说明：下方 5 个场景图与表均与智能问数共用 <code>completed/paid</code> 有效订单口径（品类退货率按订单级归因，退款额按明细去扇出汇总）。</span>"
        )
        return (
            summary_md,
            figs["trend"], figs["channel"], figs["city"],
            figs["category"], figs["product"], figs["rfm"], figs["acq"],
            figs["cat_return"], figs["return_reason"],
            res["trend"],
            res["by_channel"],
            res["by_city"],
            res["by_category"],
            res["drill_products"],
            res["by_rfm"],
            res["by_acq_channel"],
            res["by_cat_return"],
            res["by_return_reason"],
        )
    except AuthError as exc:
        return (f"⚠️ 登录已失效：{exc}", None, None, None, None, None, None, None, None, None, [], [], [], [], [], [], [], [], [])
    except Exception as exc:
        return (f"⚠️ OLAP 查询失败：{exc}", None, None, None, None, None, None, None, None, None, [], [], [], [], [], [], [], [], [])


def _tenant_refresh_overview(auth_token, active_dataset_id):
    """按当前登录租户的激活数据集刷新经营总览，禁止回退全局 config。"""
    try:
        ctx = _require_tenant_ctx(auth_token, active_dataset_id)
        _, _, store = _get_tenant_services()
        ds = store.get_dataset(ctx, ctx.dataset_id)
        is_wide = ds["schema_pack"] != "builtin"
        metrics_path = config.WIDE_METRICS_PATH if is_wide else config.SQL_METRICS_PATH
        from app.analytics.overview_metrics import build_overview_payload_for_dataset
        payload = build_overview_payload_for_dataset(
            db_path=ds["db_path"],
            metrics_path=metrics_path,
            artifacts_dir=ds["artifacts_dir"],
        )
        return ovd_build_payload(
            charts=payload["plotly_charts"],
            status=payload["basis_label"],
            footnote=payload["footnote"],
            governed_kpis=payload["kpis"],
        )
    except AuthError as exc:
        return ovd_build_payload(charts={}, status=f"登录已失效：{exc}", footnote="")
    except Exception as exc:
        return ovd_build_payload(charts={}, status=f"总览加载失败：{exc}", footnote="")


def _tenant_dataset_state(auth_token, active_dataset_id):
    """按租户当前激活数据集加载字段映射与数据质量摘要（严禁回退全局 config）。"""
    try:
        ctx = _require_tenant_ctx(auth_token, active_dataset_id)
        _, _, store = _get_tenant_services()
        ds = store.get_dataset(ctx, ctx.dataset_id)
    except AuthError as exc:
        return [], _dataset_info_html(), _quality_stats_html(None), f"⚠️ 登录已失效：{exc}"
    except Exception as exc:
        return [], _dataset_info_html(), _quality_stats_html(None), f"⚠️ 加载数据集失败：{exc}"

    path = os.path.join(ds["artifacts_dir"], "预处理结果.csv")
    if not os.path.exists(path):
        return [], _dataset_info_html(), _quality_stats_html(None), ""
    try:
        df = pd.read_csv(path, nrows=20000)
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            total = max(0, sum(1 for _ in f) - 1)
        mapping = detect_columns(df)
        rows = _map_rows(df, mapping)
        source = "内置电商数据" if ds["schema_pack"] == "builtin" else "上传数据集"
        info = _dataset_info_html(
            ds["name"], total, len(df.columns),
            pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"), source,
        )
        return rows, info, _quality_stats_html(df), _mapping_summary(mapping, list(df.columns))
    except Exception:
        return [], _dataset_info_html(), _quality_stats_html(None), ""


def _tenant_on_file_upload(file, auth_token, active_dataset_id):
    try:
        _require_tenant_ctx(auth_token, active_dataset_id)
    except AuthError as exc:
        return [], _dataset_info_html(), _quality_stats_html(None), f"⚠️ 登录已失效：{exc}"
    return on_file_upload(file)


def _tenant_apply_mapping(file, table, auth_token, active_dataset_id):
    try:
        _require_tenant_ctx(auth_token, active_dataset_id)
    except AuthError as exc:
        return table, f"⚠️ 登录已失效：{exc}"
    return apply_mapping(file, table)


def _tenant_reload_mapping(file, auth_token, active_dataset_id):
    try:
        _require_tenant_ctx(auth_token, active_dataset_id)
    except AuthError as exc:
        return [], _dataset_info_html(), _quality_stats_html(None), "", f"⚠️ 登录已失效：{exc}"
    if file is not None:
        rows, info, stats, summary = on_file_upload(file)
        return rows, info, stats, summary, ""
    rows, info, stats, summary = _tenant_dataset_state(auth_token, active_dataset_id)
    return rows, info, stats, summary, ""


def _tenant_reset_all(auth_token, active_dataset_id):
    """切回当前租户的内置数据集（不改动全局 config 状态）。"""
    try:
        ctx = _require_tenant_ctx(auth_token, active_dataset_id)
        _, _, store = _get_tenant_services()
        builtin_ds = store.ensure_builtin_dataset(ctx)
        rows, info, stats, summary = _tenant_dataset_state(auth_token, builtin_ds["id"])
        chip = f'<span class="source-chip"><span class="source-chip-text">{_html.escape(builtin_ds["name"])}</span></span>'
        return (
            "已恢复为内置电商数据",
            f"数据源：{builtin_ds['name']}",
            chip,
            info, stats, rows, summary, None, "", builtin_ds["id"],
        )
    except AuthError as exc:
        return (
            f"⚠️ 登录已失效：{exc}", "", source_chip(),
            _dataset_info_html(), _quality_stats_html(None), [], "", None, "", active_dataset_id,
        )


def _tenant_clear_chat_step(auth_token, active_dataset_id):
    try:
        _require_tenant_ctx(auth_token, active_dataset_id)
    except AuthError as exc:
        return _chat_bubbles_html([{"role": "assistant", "content": f"⚠️ 登录已失效：{exc}"}]), [], ""
    return _chat_bubbles_html([]), [], ""


def _tenant_run_from_table(file, table_data, auth_token, active_dataset_id):
    """多租户 CSV 上传入口：强制验签并在租户独立沙箱运行管道（activate_wide=False）。"""
    if file is None:
        return "⚠️ 请先上传 CSV 文件", "", source_chip(), active_dataset_id
    try:
        ctx = _require_tenant_ctx(auth_token, active_dataset_id)
        _, _, store = _get_tenant_services()
    except AuthError as exc:
        return f"⚠️ 登录已失效：{exc}", "", source_chip(), active_dataset_id

    file_path = getattr(file, "name", None) or str(file)

    overrides = {}
    if table_data is not None:
        rows = table_data.values.tolist() if hasattr(table_data, "values") else list(table_data)
        for row in rows:
            if len(row) >= 2 and row[0] and row[1]:
                overrides[str(row[0]).strip()] = str(row[1]).strip()

    import hashlib
    import shutil
    import uuid
    import app.analytics.auto_pipeline as ap

    dataset_id = uuid.uuid4().hex
    out_dir = ctx.dataset_dir(dataset_id, root=store.tenant_root)
    try:
        raw_bytes = Path(file_path).read_bytes()
        vh = hashlib.sha256(
            raw_bytes + json.dumps(overrides, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        results = ap.run_full_pipeline(
            file_path,
            output_dir=str(out_dir),
            time_budget=int(AUTOML_TIME_BUDGET),
            column_overrides=overrides,
            activate_wide=False,
        )
        ds_rec = store.register_dataset(
            ctx,
            name=os.path.basename(file_path),
            db_path=str(out_dir / "current_wide.db"),
            artifacts_dir=str(out_dir),
            schema_pack="custom",
            row_count=int(results.get("preprocessing", {}).get("rows", 0)),
            version_hash=vh,
        )
        store.record_audit(ctx, "dataset.upload", {"dataset_id": ds_rec["id"], "name": ds_rec["name"]})
        summary = pipeline_summary(results)
        return (
            summary,
            f"分析完成 | 数据源: {ds_rec['name']}",
            f'<span class="source-chip"><span class="source-chip-text">{_html.escape(ds_rec["name"])}</span></span>',
            ds_rec["id"],
        )
    except Exception as exc:
        if out_dir.exists():
            shutil.rmtree(out_dir, ignore_errors=True)
        return f"分析失败：{exc}", "", source_chip(), active_dataset_id


def _format_conv_choices(convs):
    choices = []
    for c in convs:
        label = c["title"] or "新对话"
        if c.get("updated_at"):
            label = f"{label} · {c['updated_at']}"
        choices.append((label, c["id"]))
    return choices


def _tenant_new_conv(auth_token, active_dataset_id):
    try:
        ctx = _require_tenant_ctx(auth_token, active_dataset_id)
        _, _, store = _get_tenant_services()
        conv = store.create_conversation(ctx, title="新对话", dataset_id=ctx.dataset_id, reuse_empty=True)
        convs = store.list_conversations(ctx)
        choices = _format_conv_choices(convs)
        cap = int(getattr(config, "MAX_CONVERSATIONS_PER_USER", 50))
        note = f"当前 {len(convs)} / {cap} 个会话"
        if conv.get("reused"):
            note += " · 已复用当前空对话"
        return _chat_bubbles_html([]), [], conv["id"], gr.update(choices=choices, value=conv["id"]), note
    except ValueError as exc:
        return _chat_bubbles_html([]), [], "", gr.update(), f"⚠️ {exc}"
    except Exception:
        return _chat_bubbles_html([]), [], "", gr.update(), ""


def _tenant_rename_conv(new_title, conv_id, auth_token, active_dataset_id):
    try:
        ctx = _require_tenant_ctx(auth_token, active_dataset_id)
        _, _, store = _get_tenant_services()
        if not conv_id:
            return gr.update(), "⚠️ 请先选择一个会话"
        store.rename_conversation(ctx, conv_id, new_title)
        convs = store.list_conversations(ctx)
        cap = int(getattr(config, "MAX_CONVERSATIONS_PER_USER", 50))
        return gr.update(choices=_format_conv_choices(convs), value=conv_id), f"已重命名 · 当前 {len(convs)} / {cap} 个会话"
    except Exception as exc:
        return gr.update(), f"⚠️ {exc}"


def _tenant_delete_conv(conv_id, auth_token, active_dataset_id):
    try:
        ctx = _require_tenant_ctx(auth_token, active_dataset_id)
        _, _, store = _get_tenant_services()
        if not conv_id:
            return _chat_bubbles_html([]), [], "", gr.update(), "⚠️ 请先选择一个会话"
        store.delete_conversation(ctx, conv_id)
        convs = store.list_conversations(ctx)
        cap = int(getattr(config, "MAX_CONVERSATIONS_PER_USER", 50))
        if convs:
            next_cid = convs[0]["id"]
            msgs = store.get_messages(ctx, next_cid)
            hist = [{"role": m["role"], "content": m["content"]} for m in msgs]
            return (
                _chat_bubbles_html(hist), hist, next_cid,
                gr.update(choices=_format_conv_choices(convs), value=next_cid),
                f"已删除 · 当前 {len(convs)} / {cap} 个会话",
            )
        return (
            _chat_bubbles_html([]), [], "",
            gr.update(choices=[], value=None),
            f"已删除 · 当前 0 / {cap} 个会话",
        )
    except Exception as exc:
        return _chat_bubbles_html([]), [], "", gr.update(), f"⚠️ {exc}"


def _load_account_panel(auth_token, active_dataset_id):
    """刷新用户中心：个人资料、工作空间配额用量、安全审计日志与管理员用户列表。"""
    try:
        ctx = _require_tenant_ctx(auth_token, active_dataset_id)
        _, auth_svc, store = _get_tenant_services()
        profile = auth_svc.get_profile(ctx.user_id)
        usage = store.get_workspace_usage(ctx)
        logs = store.list_my_audit_logs(ctx, limit=25)
        usage_md = (
            f"- **角色**：{'管理员' if profile['role'] == 'admin' else '普通成员'}\n"
            f"- **注册时间**：`{profile['created_at'][:19]}`\n"
            f"- **最近登录**：`{profile['last_login_at'][:19] or '首次登录'}`\n"
            f"- **活跃数据集**：{usage['dataset_count']} 个\n"
            f"- **活跃会话**：{usage['conversation_count']} / {usage['conversation_limit']} 个\n"
            f"- **已缓存报告**：{usage['report_count']} 份\n"
            f"- **工作空间磁盘占用**：{usage['storage_mb']} MB"
        )
        log_rows = [[r["time"], r["action"], r["detail"]] for r in logs]
        is_admin = profile["role"] == "admin"
        admin_rows = []
        if is_admin:
            users = auth_svc.admin_list_users(ctx.user_id)
            admin_rows = [
                [u["user_id"], u["username"], u["display_name"], u["role"], "启用" if u["is_active"] else "停用", u["last_login_at"][:19]]
                for u in users
            ]
        return (
            profile["display_name"],
            profile["email"],
            usage_md,
            log_rows,
            gr.update(visible=is_admin),
            admin_rows,
            "",
        )
    except Exception as exc:
        return "", "", f"⚠️ 加载失败：{exc}", [], gr.update(visible=False), [], ""


def _save_profile_step(display_name, email, auth_token):
    try:
        ctx = _require_tenant_ctx(auth_token)
        _, auth_svc, _ = _get_tenant_services()
        prof = auth_svc.update_profile(ctx.user_id, display_name=display_name, email=email)
        return f"✅ 资料已更新：{prof['display_name']}", f"当前用户：{prof['display_name']}"
    except Exception as exc:
        return f"⚠️ {exc}", gr.update()


def _change_password_step(old_pw, new_pw, confirm_pw, auth_token):
    if new_pw != confirm_pw:
        return auth_token, "⚠️ 两次输入的新密码不一致", "", "", ""
    try:
        ctx = _require_tenant_ctx(auth_token)
        _, auth_svc, _ = _get_tenant_services()
        res = auth_svc.change_password(ctx.user_id, old_pw, new_pw)
        return res["token"], "✅ 密码已修改，其他设备的旧登录态已全部失效", "", "", ""
    except Exception as exc:
        return auth_token, f"⚠️ {exc}", "", "", ""


def _revoke_all_step(auth_token):
    try:
        ctx = _require_tenant_ctx(auth_token)
        _, auth_svc, _ = _get_tenant_services()
        auth_svc.revoke_all_sessions(ctx.user_id)
        return "", "已强制下线所有设备，请重新登录", gr.update(visible=True), gr.update(visible=False)
    except Exception as exc:
        return auth_token, f"⚠️ {exc}", gr.update(), gr.update()


def _admin_toggle_user_step(target_uid, enable_flag, auth_token):
    try:
        ctx = _require_tenant_ctx(auth_token)
        _, auth_svc, _ = _get_tenant_services()
        auth_svc.admin_set_active(ctx.user_id, (target_uid or "").strip(), bool(enable_flag))
        users = auth_svc.admin_list_users(ctx.user_id)
        rows = [
            [u["user_id"], u["username"], u["display_name"], u["role"], "启用" if u["is_active"] else "停用", u["last_login_at"][:19]]
            for u in users
        ]
        return rows, "✅ 账号状态已更新，目标账号旧令牌已失效"
    except Exception as exc:
        return gr.update(), f"⚠️ {exc}"


def _admin_reset_pw_step(target_uid, temp_pw, auth_token):
    try:
        ctx = _require_tenant_ctx(auth_token)
        _, auth_svc, _ = _get_tenant_services()
        auth_svc.admin_reset_password(ctx.user_id, (target_uid or "").strip(), temp_pw)
        return "✅ 已重置临时密码并强制目标账号重新登录", ""
    except Exception as exc:
        return f"⚠️ {exc}", ""


def _tenant_generate_report(
    include_overview, include_customer, include_sales,
    include_models, include_features, include_insights,
    use_llm, force_refresh, auth_token, active_dataset_id,
):
    """多租户报告生成：支持 cache_key 命中缓存、持久化到 storage/workspaces/ 与失败清理。"""
    section_flags = {
        "overview": include_overview,
        "customer": include_customer,
        "sales": include_sales,
        "models": include_models,
        "features": include_features,
        "insights": include_insights,
    }
    selected = [k for k, v in section_flags.items() if v]
    if not selected:
        return (
            '<div style="padding:24px;"><div class="notice is-error">'
            + ico("alert", "#b91c1c", 15)
            + '<span>请至少选择一个报告章节后再生成报告。</span></div></div>',
            None, None, "未选择章节",
        )
    if not auth_token:
        return (
            '<div style="padding:24px;"><div class="notice is-error">请先登录后再生成报告。</div></div>',
            None, None, "未登录",
        )
    try:
        ctx = _require_tenant_ctx(auth_token, active_dataset_id)
        _, _, store = _get_tenant_services()
        ds = store.get_dataset(ctx, ctx.dataset_id)
        cache_key = compute_report_cache_key(
            dataset_version_hash=ds["version_hash"],
            sections=selected,
            use_llm=bool(use_llm),
        )
        if not force_refresh:
            cached = store.find_cached_report(ctx, cache_key)
            if cached is not None:
                html_content = ""
                if cached.get("html_path") and os.path.exists(cached["html_path"]):
                    html_content = open(cached["html_path"], "r", encoding="utf-8").read()
                status = f"命中历史缓存（生成于 {cached['created_at']}）"
                return html_content, cached.get("pdf_path"), cached.get("md_path"), status

        import shutil
        import uuid
        report_id = uuid.uuid4().hex
        out_dir = str(ctx.report_dir(report_id, root=store.tenant_root))
        try:
            progress_lines = []
            result = generate_full_report(
                data_dir=ds["artifacts_dir"],
                output_dir=out_dir,
                sections=selected,
                use_llm=use_llm,
                progress_callback=progress_lines.append,
                db_path=ds["db_path"],
            )
            store.save_report_record(
                ctx,
                dataset_id=ds["id"],
                sections=selected,
                use_llm=bool(use_llm),
                cache_key=cache_key,
                pdf_path=result.get("pdf_path"),
                md_path=result.get("markdown_path"),
                html_path=result.get("html_path"),
            )
            store.record_audit(ctx, "report.generate", {"dataset_id": ds["id"], "cache_key": cache_key})
            progress_text = "\n".join(progress_lines)
            status = f"报告生成完成 · {pd.Timestamp.now().strftime('%H:%M:%S')}\n\n```\n{progress_text}\n```"
            return result["html"], result.get("pdf_path"), result.get("markdown_path"), status
        except Exception:
            if out_dir and os.path.exists(out_dir):
                shutil.rmtree(out_dir, ignore_errors=True)
            raise
    except Exception as exc:
        return (
            f'<div style="padding:24px;"><div class="notice is-error">{_html.escape(str(exc))}</div></div>',
            None, None, f"失败: {exc}",
        )

# ═══════════════════════════════════════════════════════════
# 全局状态
# ═══════════════════════════════════════════════════════════

_current_data_label = config.get_dataset_label()

QUICK_QUESTIONS = [
    "本月 GMV 与环比情况如何？",
    "哪些品类退货率最高？",
    "客户分群情况，高价值客户占比多少？",
    "哪些特征对销售额影响最大？",
    "帮我预测最近一个月的销售额",
]


def source_chip():
    """顶栏「当前数据源」chip 的 HTML。"""
    safe_label = _html.escape(str(_current_data_label or ""))
    return f'<span class="source-chip" title="{safe_label}"><span class="source-chip-text">{safe_label}</span></span>'


# ═══════════════════════════════════════════════════════════
# Tab 1: 智能对话
# ═══════════════════════════════════════════════════════════

try:
    from markdown_it import MarkdownIt

    _MD = MarkdownIt("commonmark", {"html": False, "linkify": False})
    _MD.enable(["table", "strikethrough"])
except Exception:  # pragma: no cover
    _MD = None


def _fix_glued_tables(text):
    """修复模型把多行表格挤成一行（``||`` 连接）的 Markdown。"""
    lines = (text or "").split("\n")
    out, i = [], 0
    sep = re.compile(r"^\s*\|[\s:|-]+\|\s*$")
    while i < len(lines):
        line = lines[i]
        strip = line.strip()
        if strip.startswith("|") and i + 1 < len(lines) and sep.match(lines[i + 1]):
            header = [c for c in strip.strip("|").split("|") if c.strip()]
            n = max(len(header), 1)
            out.append(line)
            out.append(lines[i + 1])
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                raw = lines[i].strip()
                for piece in raw.split("||"):
                    p = piece.strip().strip("|").strip()
                    if not p:
                        continue
                    cells = [c.strip() for c in p.split("|")]
                    if len(cells) == n and any(cells):
                        out.append("| " + " | ".join(cells) + " |")
                    else:
                        out.append(piece)
                i += 1
            if i < len(lines) and lines[i].strip():
                out.append("")
            continue
        out.append(line)
        i += 1
    return "\n".join(out)


def _chat_md(text):
    """智能体回答的 Markdown → 气泡内 HTML。"""
    text = _fix_glued_tables(str(text or ""))
    if _MD is not None:
        try:
            return _MD.render(text)
        except Exception:
            pass
    return _html.escape(text).replace("\n", "<br>")


def _chat_bubbles_html(history):
    """对话历史 → 气泡 HTML。"""
    history = list(history or [])
    if not history:
        return (
            '<div class="chat-body">'
            '<div class="bubble bot"><div class="avatar">AI</div>'
            '<div class="msg">你好，我是数据分析助手。直接用自然语言提问即可，例如：'
            '<strong>本月 GMV 与环比</strong>、<strong>退货率最高的品类</strong>、'
            '<strong>高价值客户占比</strong>。回答会自动基于当前激活的数据集生成。</div></div>'
            '</div>'
        )
    parts = []
    for m in history:
        role = (m or {}).get("role")
        content = (m or {}).get("content")
        if role == "user":
            parts.append('<div class="bubble user"><div class="avatar">我</div>'
                         '<div class="msg">' + _chat_md(content) + '</div></div>')
        else:
            parts.append('<div class="bubble bot"><div class="avatar">AI</div>'
                         '<div class="msg">' + _chat_md(content) + '</div></div>')
    return '<div class="chat-body">' + "".join(parts) + '</div>'


def chat_step(message, history):
    """一轮问答：调用智能体，返回 (气泡 HTML, 新历史, 清空后的输入框)。"""
    history = list(history or [])
    question = (message or "").strip()
    if not question:
        return _chat_bubbles_html(history), history, ""
    try:
        result = run_agent_question(question, history=history)
        answer = result.get("answer") or ""
        if not answer and result.get("messages"):
            answer = str(result["messages"][-1].content)
    except Exception as e:
        answer = f"请求失败：{e}"
    history.append({"role": "user", "content": question})
    history.append({"role": "assistant", "content": answer})
    return _chat_bubbles_html(history), history, ""


def clear_chat_step():
    return _chat_bubbles_html([]), [], ""


# 气泡区贴底（js_on_load 注入，聊天 HTML 重新渲染后自动滚到最新一条）
CHAT_JS = """
(function () {
  function toBottom() {
    var body = element.querySelector('.chat-body');
    if (body) { body.scrollTop = body.scrollHeight; }
  }
  toBottom();
  setTimeout(toBottom, 80);
  try {
    var mo = new MutationObserver(function () { toBottom(); });
    mo.observe(element, { childList: true, subtree: true });
  } catch (e) {}
  if (typeof watch === 'function') {
    watch('value', function () { setTimeout(toBottom, 40); });
  }
})();
"""


# ═══════════════════════════════════════════════════════════
# ═══════════════════════════════════════════════════════════
# Tab 0: 数据导入
# ═══════════════════════════════════════════════════════════

def _detect_encoding(file_path):
    with open(file_path, 'rb') as f:
        raw = f.read()
    for enc in ["utf-8", "gb18030", "gbk", "gb2312", "latin-1"]:
        try:
            raw.decode(enc)
            return enc
        except (UnicodeDecodeError, UnicodeError):
            continue
    return "latin-1"


ROLE_LABELS = {
    "order_id": "订单号", "customer_id": "客户ID", "order_date": "下单日期",
    "total_amount": "销售额", "category": "品类", "returned": "是否退货",
    "region": "地区", "quantity": "数量", "product_id": "商品ID",
    "payment_method": "支付方式", "customer_gender": "客户性别",
    "shipping_fee": "运费", "cost_price": "成本价", "profit_margin": "利润率",
}
LABEL_ROLES = {v: k for k, v in ROLE_LABELS.items()}
# 映射校验时同时接受中文标准字段名和英文角色名（如 order_date）。
ROLE_ALIASES = {**LABEL_ROLES, **{k: k for k in ROLE_LABELS}}
REQUIRED_ROLES = ("order_date", "total_amount")
STANDARD_FIELD_GUIDE = (
    "可选标准字段：" + "、".join(
        ("*" if role in REQUIRED_ROLES else "") + label
        for role, label in ROLE_LABELS.items()
    ) + "（* 为必填，留空表示不映射）"
)


def _role_from_label(text):
    """把用户填写的中文标准字段名/英文角色名解析成角色键，无法识别返回 None。"""
    value = str(text).strip() if text is not None else ""
    if not value or value.lower() == "nan":
        return None
    return ROLE_ALIASES.get(value)


def _mapping_summary(mapping, columns=None):
    """生成映射表的摘要行：已识别列数 + 未映射提示 + 必填字段状态。"""
    n = len([v for v in mapping.values() if v])
    summary = f"已识别 {n} 个关键列"
    if columns is not None:
        unused = [c for c in columns if c not in set(v for v in mapping.values() if v)]
        if unused:
            summary += f" · 未映射 {len(unused)} 列将作为特征保留"
    required = " · ".join(
        f"{ROLE_LABELS[role]} {'✅ ' + mapping[role] if mapping.get(role) else '❌ 未指定'}"
        for role in REQUIRED_ROLES
    )
    return f"{summary} ｜ 必填字段：{required}"


def _dataset_info_html(file_name=None, rows=None, cols=None, updated=None, source="上传数据集"):
    def row(k, v):
        return f'<div class="ds-row"><span>{k}</span><span>{v}</span></div>'
    if not file_name:
        return (row("文件名", "—") + row("行数", "—") + row("列数", "—")
                + row("更新时间", "—") + row("数据源", "—"))
    return (row("文件名", file_name)
            + row("行数", f"{rows:,}" if rows else "—")
            + row("列数", cols if cols else "—")
            + row("更新时间", updated or "—")
            + row("数据源", source))


def _quality_stats_html(df):
    if df is None:
        items = [("完整度", "—", "上传后自动计算"), ("缺失值", "—", "—"),
                 ("重复行", "—", "—"), ("异常值", "—", "—")]
    else:
        miss = int(df.isna().sum().sum())
        completeness = 100.0 * (1 - miss / df.size) if df.size else 100.0
        dup = int(df.duplicated().sum())
        top_miss = ""
        if miss:
            try:
                col = df.isna().sum().sort_values(ascending=False).index[0]
                top_miss = f"集中在「{col}」列"
            except Exception:
                top_miss = ""
        anom, anom_note = 0, "金额 > P99.9"
        hit = False
        for c in ("total_amount", "price", "销售额", "amount"):
            if c in df.columns:
                s_num = pd.to_numeric(df[c], errors="coerce")
                q = s_num.quantile(0.999)
                if pd.notna(q):
                    anom = int((s_num > q).sum())
                hit = True
                break
        if not hit:
            anom_note = "无数值金额列"
        items = [("完整度", f"{completeness:.1f}%", f"缺失值占比 {100 - completeness:.1f}%"),
                 ("缺失值", f"{miss}", top_miss or "无缺失"),
                 ("重复行", f"{dup}", "按整行去重"),
                 ("异常值", f"{anom}", anom_note)]
    cards = "".join(
        f'<div class="stat"><div class="k">{k}</div><div class="v">{v}</div><div class="s">{sub}</div></div>'
        for k, v, sub in items
    )
    return f'<div class="stat-grid">{cards}</div>'


def _map_rows(df, mapping):
    col_role = {c: r for r, c in mapping.items() if c}
    rows = []
    for c in df.columns:
        role = col_role.get(c)
        if role:
            status = "必填 · 已映射" if role in REQUIRED_ROLES else "可选 · 已映射"
        else:
            status = "未映射"
        rows.append([str(c), ROLE_LABELS.get(role, "") if role else "", status])
    return rows


def _read_sample(file, nrows=20000):
    enc = _detect_encoding(file.name)
    return pd.read_csv(file.name, encoding=enc, nrows=nrows), enc


def _table_to_lists(table):
    if table is None:
        return []
    if hasattr(table, "values"):
        return table.values.tolist()
    if isinstance(table, list):
        return [list(r) for r in table]
    return []


def _parse_mapping(table, columns):
    mapping, problems = {}, []
    for row in _table_to_lists(table):
        if len(row) < 2:
            continue
        raw = str(row[0]).strip() if row[0] is not None else ""
        std = str(row[1]).strip() if row[1] is not None else ""
        if not std or not raw or std.lower() == "nan":
            continue
        role = _role_from_label(std)
        if role is None:
            problems.append(f"「{std}」不是可识别的标准字段（{STANDARD_FIELD_GUIDE}）")
            continue
        if raw not in columns:
            problems.append(f"原始列「{raw}」不在文件中")
            continue
        mapping[role] = raw
    if "order_date" not in mapping:
        problems.append("必须指定「下单日期」")
    if "total_amount" not in mapping:
        problems.append("必须指定「销售额」")
    return mapping, "；".join(problems)


def _initial_dataset_state():
    artifacts_dir = config.get_artifacts_dir()
    path = os.path.join(artifacts_dir, "预处理结果.csv")
    if not os.path.exists(path):
        return [], _dataset_info_html(), _quality_stats_html(None), ""
    try:
        df = pd.read_csv(path, nrows=20000)
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            total = max(0, sum(1 for _ in f) - 1)
        mapping = detect_columns(df)
        rows = _map_rows(df, mapping)
        mode = config.get_data_mode()
        name = config.get_dataset_label()
        source = "内置电商数据" if mode == "builtin" else "上传数据集"
        info = _dataset_info_html(name, total, len(df.columns),
                                  pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"), source)
        return rows, info, _quality_stats_html(df), _mapping_summary(mapping, list(df.columns))
    except Exception:
        return [], _dataset_info_html(), _quality_stats_html(None), ""


def on_file_upload(file):
    if file is None:
        return [], _dataset_info_html(), _quality_stats_html(None), ""
    try:
        df, enc = _read_sample(file)
        with open(file.name, "r", encoding=enc) as f:
            total_rows = max(0, sum(1 for _ in f) - 1)
        mapping = detect_columns(df)
        rows = _map_rows(df, mapping)
        info = _dataset_info_html(os.path.basename(file.name), total_rows, len(df.columns),
                                  pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"), "上传数据集")
        stats = _quality_stats_html(df)
        summary = _mapping_summary(mapping, list(df.columns))
        return rows, info, stats, summary
    except Exception as e:
        return [], _dataset_info_html(), _quality_stats_html(None), f"读取失败: {e}"


def apply_mapping(file, table):
    if file is None:
        return table, "请先上传 CSV 文件"
    try:
        df, _ = _read_sample(file, nrows=200)
    except Exception as e:
        return table, f"读取失败: {e}"
    rows = _table_to_lists(table)
    mapping, err = _parse_mapping(rows, df.columns)
    new_rows = []
    for row in rows:
        raw = str(row[0]).strip() if row and row[0] is not None else ""
        std = row[1] if len(row) > 1 else ""
        role = _role_from_label(std)
        if role is None:
            status = "❌ 无法识别" if str(std).strip() not in ("", "nan") else "未映射"
        elif raw not in df.columns:
            status = "❌ 原始列不存在"
        else:
            status = "必填 · 已映射" if role in REQUIRED_ROLES else "可选 · 已映射"
        new_rows.append([raw, std, status])
    if err:
        return new_rows, f"⚠️ {err}"
    return new_rows, f"✅ 映射已应用：{len(mapping)} 个标准字段（必填字段已齐）"


def run_from_table(file, table):
    if file is None:
        return "请先上传 CSV 文件", "", source_chip()
    try:
        df, _ = _read_sample(file, nrows=200)
    except Exception as e:
        return f"读取失败: {e}", "", source_chip()
    mapping, err = _parse_mapping(table, df.columns)
    if err:
        return f"⚠️ {err}", "", source_chip()
    return run_pipeline(
        file,
        mapping.get("order_id"), mapping.get("customer_id"),
        mapping.get("total_amount"), mapping.get("order_date"),
        mapping.get("category"), mapping.get("returned"),
        extra_mapping=mapping,
    )


def reload_mapping(file):
    """「重新载入」：按当前上传的文件重新识别字段，不切换数据源。"""
    if file is not None:
        rows, info, stats, summary = on_file_upload(file)
        return rows, info, stats, summary, ""
    rows, info, stats, summary = _initial_dataset_state()
    return rows, info, stats, summary, ""


def reset_all():
    """「恢复内置数据」：切回内置数据集，并清空已上传文件控件与映射提示。"""
    out = reset_data()
    rows, info, stats, summary = _initial_dataset_state()
    return (out[0], out[1], out[2], info, stats, rows, summary, None, "")


def run_pipeline(file, order_id, customer_id, amount_col, date_col,
                 category_col, returned_col, time_budget=AUTOML_TIME_BUDGET,
                 extra_mapping=None):
    global _current_data_label

    if file is None:
        return "请先上传 CSV 文件", "", source_chip()

    if not amount_col or not amount_col.strip():
        return "请至少指定「销售金额」列", "", source_chip()
    if not date_col or not date_col.strip():
        return "请至少指定「订单日期」列", "", source_chip()

    overrides = {}
    # 界面字段映射里所有标准字段都传给管道（地区 / 数量 / 商品ID / 支付方式 /
    # 性别 / 运费 / 成本价 / 利润率等），不只前面六个必填/常用字段。
    for role, col in (extra_mapping or {}).items():
        if col and str(col).strip():
            overrides[role] = str(col).strip()
    if order_id and order_id.strip():
        overrides["order_id"] = order_id.strip()
    if customer_id and customer_id.strip():
        overrides["customer_id"] = customer_id.strip()
    if amount_col and amount_col.strip():
        overrides["total_amount"] = amount_col.strip()
    if date_col and date_col.strip():
        overrides["order_date"] = date_col.strip()
    if category_col and category_col.strip():
        overrides["category"] = category_col.strip()
    if returned_col and returned_col.strip():
        overrides["returned"] = returned_col.strip()

    progress_lines = []
    before = dataset_state.snapshot()
    previous_label = _current_data_label

    def progress_callback(msg):
        progress_lines.append(msg)

    try:
        progress_callback("开始全流程分析...")
        progress_callback(f"文件: {os.path.basename(file.name)}")

        import app.analytics.auto_pipeline as ap
        original_detect = ap.detect_columns

        def patched_detect(df):
            result = original_detect(df)
            for role, col in overrides.items():
                if col in df.columns:
                    result[role] = col
            return result

        ap.detect_columns = patched_detect

        try:
            results = ap.run_full_pipeline(
                file.name,
                output_dir=config.DYNAMIC_DATA_DIR,
                time_budget=int(time_budget),
                progress_callback=progress_callback,
            )
        finally:
            ap.detect_columns = original_detect

        tools.reload_from_dir(config.DYNAMIC_DATA_DIR)
        _current_data_label = os.path.basename(file.name)

        summary = pipeline_summary(results)
        problems = collect_model_warnings(results)
        status = (
            f"分析完成（部分模型异常） | 数据源: {_current_data_label}"
            if problems
            else f"分析完成 | 数据源: {_current_data_label}"
        )
        progress_text = "\n".join(progress_lines)

        return f"{summary}\n\n---\n### 执行日志\n```\n{progress_text}\n```", status, source_chip()

    except Exception as e:
        progress_text = "\n".join(progress_lines)
        rollback_note = ""
        try:
            dataset_state.restore(before)
            _current_data_label = previous_label
        except Exception as rollback_exc:  # 回滚失败时至少让用户看到原因
            rollback_note = f"\n\n⚠️ 数据源回滚失败: {rollback_exc}"
        return (
            f"分析失败: {e}{rollback_note}\n\n---\n### 执行日志\n```\n"
            f"{progress_text}\n```\n\n```\n{traceback.format_exc()}\n```",
            "",
            source_chip(),
        )

def reset_data():
    global _current_data_label
    dataset_state.reset_to_builtin()
    _current_data_label = config.get_dataset_label()
    return "已恢复为内置电商数据", f"数据源：{config.DEFAULT_DATASET_LABEL}", source_chip()


# ═══════════════════════════════════════════════════════════
# Tab: 可视化面板 (新增)
# ═══════════════════════════════════════════════════════════

def refresh_visualization():
    """刷新经营总览看板（ECharts），返回给 gr.HTML 的 JSON 字符串。

    每张图单独 try/except：某张图（比如模型特征重要性）失败时只让它显示
    「暂无数据」，不会拖垮整个看板。
    """
    artifacts_dir = config.get_artifacts_dir()

    def _safe(fn):
        try:
            return fn(data_dir=artifacts_dir)
        except Exception:
            return None

    charts = {
        "sales_trend": _safe(sales_trend_chart),
        "category_pie": _safe(category_pie_chart),
        "region_bar": _safe(region_bar_chart),
        "rfm_scatter": _safe(rfm_scatter_3d),
        "return_rate": _safe(return_rate_chart),
        "feature_importance": _safe(feature_importance_chart),
        "profit": _safe(profit_chart),
    }

    # 口径层：KPI 与金额类图表改用指标注册表（与「智能问数」同一条 SQL）。
    # 拿不到就整体回退到上面的 CSV 结果，看板不会因此报错。
    governed_kpis = {}
    governed_charts = {}
    basis = ""
    footnote = ""
    try:
        governed_kpis = overview_metrics.governed_kpis()
        governed_charts = overview_metrics.governed_charts()
        basis = overview_metrics.basis_label()
        footnote = overview_metrics.footnote()
    except Exception:
        governed_kpis, governed_charts, basis, footnote = {}, {}, "", ""
    charts.update(governed_charts)

    try:
        df, rfm_df, _, _, _ = _load_data(artifacts_dir)
    except Exception:
        df, rfm_df = None, None

    missing = sum(1 for v in charts.values() if v is None)
    note = f" · {missing} 项无数据" if missing else ""
    status = (
        f"更新于 {pd.Timestamp.now().strftime('%H:%M:%S')}"
        f" · 数据源: {_current_data_label}{note}"
    )
    subtitle = f"{OVD_SUBTITLE} · 口径：{basis}" if basis else OVD_SUBTITLE
    return ovd_build_payload(
        charts, df, rfm_df, status,
        footnote=footnote, governed_kpis=governed_kpis, subtitle=subtitle,
    )


def _empty_chart(title="暂无数据"):
    """返回空状态图表"""
    import plotly.graph_objects as go
    fig = go.Figure()
    fig.add_annotation(
        text="暂无数据<br><span style='font-size:12px;color:#9aa5b4;'>请先在「数据导入」标签页上传 CSV</span>",
        x=0.5, y=0.5, showarrow=False,
        font=dict(size=14, color="#9aa5b4"),
    )
    fig.update_layout(
        template="plotly_white",
        title=title,
        margin=dict(l=20, r=20, t=45, b=20),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )
    return fig


# ═══════════════════════════════════════════════════════════
# Tab: 报告生成 (新增)
# ═══════════════════════════════════════════════════════════

def generate_report(include_overview, include_customer, include_sales,
                    include_models, include_features, include_insights,
                    use_llm):
    """生成完整报告，返回 HTML 预览 + 文件路径"""
    # 构建章节列表
    section_flags = {
        "overview": include_overview,
        "customer": include_customer,
        "sales": include_sales,
        "models": include_models,
        "features": include_features,
        "insights": include_insights,
    }
    selected = [k for k, v in section_flags.items() if v]

    if not selected:
        return (
            '<div style="padding:24px;"><div class="notice is-error">'
            + ico("alert", "#b91c1c", 15)
            + '<span>请至少选择一个报告章节后再生成报告。</span></div></div>',
            None,
            None,
            "未选择章节",
        )

    progress_lines = []

    def progress_cb(msg):
        progress_lines.append(msg)

    try:
        result = generate_full_report(
            data_dir=config.get_artifacts_dir(),
            sections=selected,
            use_llm=use_llm,
            progress_callback=progress_cb,
        )

        html_preview = result["html"]
        pdf_path = result.get("pdf_path")
        md_path = result.get("markdown_path")
        progress_text = "\n".join(progress_lines)

        status = f"报告生成完成 · {pd.Timestamp.now().strftime('%H:%M:%S')}\n\n```\n{progress_text}\n```"

        return html_preview, pdf_path, md_path, status

    except Exception as e:
        error_html = (
            '<div style="padding:24px;">'
            '<div class="notice is-error">'
            + ico("alert", "#b91c1c", 15)
            + f'<div><strong>报告生成失败</strong><div style="margin-top:4px;">{_html.escape(str(e))}</div></div>'
            + '</div>'
            + f'<pre style="margin-top:12px;padding:12px;background:#f8fafc;border:1px solid #e5e7eb;'
            + f'border-radius:8px;font-size:11.5px;overflow-x:auto;color:#334155;">{_html.escape(traceback.format_exc())}</pre>'
            + '</div>'
        )
        return error_html, None, None, f"失败: {e}"


# ═══════════════════════════════════════════════════════════
# 主题、外部样式与客户端交互脚本加载
# ═══════════════════════════════════════════════════════════

_UI_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_ui_asset(filename):
    path = os.path.join(_UI_DIR, filename)
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


CSS_THEME = ":root {\n" + _icon_vars() + "\n}\n\n" + _load_ui_asset("theme.css")
CLIENT_UX_JS = _load_ui_asset("client_ux.js")

APP_THEME = gr.themes.Base(
    primary_hue=gr.themes.colors.blue,
    secondary_hue=gr.themes.colors.slate,
    neutral_hue=gr.themes.colors.slate,
    radius_size=gr.themes.sizes.radius_md,
).set(
    body_background_fill="#f6f7f9",
    body_text_color="#0f172a",
    body_text_color_subdued="#64748b",
    background_fill_primary="#ffffff",
    background_fill_secondary="#f9fafb",
    border_color_primary="#e5e7eb",
    border_color_accent="#1d4ed8",
    border_color_accent_subdued="#bfdbfe",
    color_accent="#1d4ed8",
    color_accent_soft="#eff6ff",
    link_text_color="#1d4ed8",
    link_text_color_hover="#1e40af",
    code_background_fill="#f1f5f9",
)


# ═══════════════════════════════════════════════════════════
# 界面构建
# ═══════════════════════════════════════════════════════════

PAGE_KEYS = ["overview", "data", "chat", "reports", "account"]
PAGE_LABELS = {
    "overview": "经营总览", "data": "数据导入", "chat": "智能对话",
    "reports": "报告中心", "account": "用户中心",
}
NAV_ICON_CLASSES = {
    "overview": "nav-overview",
    "data": "nav-data",
    "chat": "nav-chat",
    "reports": "nav-reports",
    "account": "nav-account",
}


def switch_page(target):
    """导航：更新标题 + 按钮选中态 + 页面可见性"""
    title = f'<div class="page-title">{PAGE_LABELS[target]}</div>'
    btn_updates = []
    for key in PAGE_KEYS:
        cls = f"nav-btn {NAV_ICON_CLASSES[key]}" + (" selected" if key == target else "")
        btn_updates.append(gr.update(variant="primary" if key == target else "secondary",
                                     elem_classes=cls))
    page_updates = [gr.update(visible=(key == target)) for key in PAGE_KEYS]
    return [title] + btn_updates + page_updates


def build_ui():
    # 构建时直接算出首屏数据，打开即可看到完整看板
    _initial = refresh_visualization()
    _init_rows, _init_info, _init_stats, _init_summary = _initial_dataset_state()

    with gr.Blocks(title="电商数据分析平台") as app:
        auth_token_state = gr.State("")
        active_dataset_state = gr.State("")
        active_conv_state = gr.State("")

        # ── 登录 / 注册门禁（Phase 1：Gradio + 鉴权层先行） ──
        with gr.Column(visible=True, elem_classes="auth-gate") as auth_panel:
            gr.HTML('<div style="text-align:center;margin-top:48px;"><h2>电商数据分析平台</h2><p style="color:#64748b;">请登录或注册账号以进入独立工作空间</p></div>')
            with gr.Row():
                with gr.Column(scale=1):
                    pass
                with gr.Column(scale=2, elem_classes="card-panel"):
                    auth_username = gr.Textbox(label="用户名", placeholder="至少 3 位字符")
                    auth_password = gr.Textbox(label="密码", type="password", placeholder="至少 6 位字符")
                    with gr.Row():
                        login_btn = gr.Button("登录", variant="primary", elem_classes="primary")
                        register_btn = gr.Button("注册并登录", variant="secondary", elem_classes="secondary")
                    auth_status = gr.Markdown("")
                with gr.Column(scale=1):
                    pass

        with gr.Row(visible=False, elem_classes="app-shell") as main_shell:
            # ══ 左侧导航栏（固定 100vh：顶栏固定 / 中间可滚 / 底栏贴底；移动端为抽屉）══
            with gr.Column(scale=0, min_width=0, elem_classes="nav-col"):
                gr.HTML(
                    '<div class="nav-brand-bar">'
                    '<div class="brand"><span class="logo">' + ico("chart", "#ffffff", 15) +
                    '</span><span class="brand-text">电商数据分析平台</span></div>'
                    '<button type="button" class="mobile-nav-close" data-agy-nav-close aria-label="关闭导航菜单">'
                    + ico("close", "currentColor", 16) + '</button>'
                    '</div>',
                    elem_classes="nav-head-wrap",
                )
                nav_buttons = {}
                with gr.Column(elem_classes="nav-scroll"):
                    gr.HTML('<div class="nav-group-label first">分析洞察</div>')
                    for key in ("overview", "chat", "reports"):
                        cls = f"nav-btn {NAV_ICON_CLASSES[key]}" + (" selected" if key == "overview" else "")
                        nav_buttons[key] = gr.Button(
                            PAGE_LABELS[key],
                            variant="primary" if key == "overview" else "secondary",
                            elem_classes=cls,
                        )
                    gr.HTML('<div class="nav-group-label">数据管理</div>')
                    nav_buttons["data"] = gr.Button(
                        PAGE_LABELS["data"],
                        variant="secondary",
                        elem_classes=f"nav-btn {NAV_ICON_CLASSES['data']}",
                    )
                    gr.HTML('<div class="nav-group-label">账号与安全</div>')
                    nav_buttons["account"] = gr.Button(
                        PAGE_LABELS["account"],
                        variant="secondary",
                        elem_classes=f"nav-btn {NAV_ICON_CLASSES['account']}",
                    )
                gr.HTML(
                    '<div class="sidebar-foot">'
                    '<div class="foot-row"><span class="foot-dot" aria-hidden="true"></span><span>本地运行 · 数据不出端</span></div>'
                    '</div>',
                    elem_classes="nav-foot-wrap",
                )

            # ══ 主内容区（顶栏固定 + 右侧内容独立滚动）══
            with gr.Column(scale=1, elem_classes="main-col"):
                with gr.Row(elem_classes="topbar"):
                    gr.HTML(
                        '<button type="button" class="mobile-nav-toggle" data-agy-nav-toggle '
                        'aria-label="打开导航菜单" aria-expanded="false">'
                        + ico("menu", "currentColor", 18) + '</button>'
                    )
                    page_title = gr.HTML('<div class="page-title">经营总览</div>')
                    gr.HTML('<span class="spacer"></span>')
                    gr.HTML('<span class="topbar-label">当前数据源</span>')
                    header_source = gr.HTML(source_chip())
                    user_badge = gr.Markdown("未登录", elem_classes="topbar-label")
                    logout_btn = gr.Button("退出", variant="secondary", scale=0, elem_classes="secondary")

                with gr.Column(elem_classes="main-scroll"):
                    # ── 经营总览（OLAP 切片/上卷/下钻 + 5 大场景分类视图）──
                    with gr.Column(visible=True, elem_classes="page page-overview") as page_overview:
                        with gr.Row(elem_classes="ov-toolbar"):
                            gr.HTML(
                                '<div class="ov-toolbar-left">'
                                '<span class="ov-toolbar-sub">支持时间上卷（日/周/月/季/年）、维度切片与品类下钻商品明细</span>'
                                '</div>'
                            )
                            ov_refresh = gr.Button(
                                "刷新图表", variant="secondary", scale=0,
                                elem_classes="secondary ic-refresh ov-refresh-btn",
                            )
                        with gr.Column(elem_classes="card-panel"):
                            with gr.Row():
                                olap_date_from = gr.Textbox(label="开始日期", placeholder="YYYY-MM-DD", scale=2)
                                olap_date_to = gr.Textbox(label="结束日期", placeholder="YYYY-MM-DD", scale=2)
                                olap_grain = gr.Radio(
                                    label="时间粒度（上卷）",
                                    choices=["日", "周", "月", "季", "年"],
                                    value="月",
                                    scale=3,
                                )
                            with gr.Row():
                                olap_channel = gr.Dropdown(label="渠道切片", choices=["全部"], value="全部", scale=2)
                                olap_region = gr.Dropdown(label="城市/地区切片", choices=["全部"], value="全部", scale=2)
                                olap_category = gr.Dropdown(label="品类切片（选定后下钻商品）", choices=["全部"], value="全部", scale=2)
                                olap_apply_btn = gr.Button("应用筛选", variant="primary", elem_classes="primary", scale=1)
                                olap_reset_btn = gr.Button("重置筛选", variant="secondary", elem_classes="secondary", scale=1)
                            olap_summary_md = gr.Markdown("点击「应用筛选」或登录刷新后查看切片汇总与 5 大场景分类数据。")

                        with gr.Tabs(elem_classes="ov-scene-tabs"):
                            with gr.Tab("经营总览"):
                                olap_trend_plot = gr.Plot(show_label=False)
                                gr.HTML('<div class="card-header" style="margin-top:8px;">时间序列趋势汇总（随粒度上卷与筛选实时变化）</div>')
                                olap_trend_tbl = gr.Dataframe(
                                    headers=["周期", "有效订单数", "GMV (¥)"],
                                    interactive=False,
                                )
                                with gr.Accordion("全量基线 ECharts 驾驶舱（默认全量口径参考）", open=False):
                                    ov_dashboard = gr.HTML(
                                        value=_initial,
                                        html_template=OVD_MARKUP,
                                        css_template=OVD_CSS,
                                        js_on_load=OVD_JS,
                                        apply_default_css=False,
                                        container=False,
                                        padding=False,
                                        elem_classes="ovd-component",
                                    )
                            with gr.Tab("渠道与城市"):
                                with gr.Row():
                                    with gr.Column(scale=1):
                                        olap_channel_plot = gr.Plot(show_label=False)
                                        gr.HTML('<div class="card-header">按渠道拆解表</div>')
                                        olap_channel_tbl = gr.Dataframe(
                                            headers=["渠道", "有效订单数", "GMV (¥)", "客单价 (¥)", "GMV 占比 (%)"],
                                            interactive=False,
                                        )
                                    with gr.Column(scale=1):
                                        olap_city_plot = gr.Plot(show_label=False)
                                        gr.HTML('<div class="card-header">按城市/地区拆解表</div>')
                                        olap_city_tbl = gr.Dataframe(
                                            headers=["城市/地区", "有效订单数", "GMV (¥)", "客单价 (¥)", "GMV 占比 (%)"],
                                            interactive=False,
                                        )
                            with gr.Tab("商品与类目"):
                                with gr.Row():
                                    with gr.Column(scale=1):
                                        olap_cat_plot = gr.Plot(show_label=False)
                                        gr.HTML('<div class="card-header">按品类汇总表</div>')
                                        olap_cat_tbl = gr.Dataframe(
                                            headers=["品类", "销量", "GMV (¥)", "GMV 占比 (%)"],
                                            interactive=False,
                                        )
                                    with gr.Column(scale=1):
                                        olap_prod_plot = gr.Plot(show_label=False)
                                        gr.HTML('<div class="card-header">商品下钻明细表（TOP 20）</div>')
                                        olap_prod_tbl = gr.Dataframe(
                                            headers=["商品名称", "品类", "销量", "GMV (¥)"],
                                            interactive=False,
                                        )
                            with gr.Tab("客户与RFM"):
                                with gr.Row():
                                    with gr.Column(scale=1):
                                        olap_rfm_plot = gr.Plot(show_label=False)
                                        gr.HTML('<div class="card-header">RFM 客户分群分布表</div>')
                                        olap_rfm_tbl = gr.Dataframe(
                                            headers=["分群", "客户数", "占比 (%)", "平均消费 (¥)"],
                                            interactive=False,
                                        )
                                    with gr.Column(scale=1):
                                        olap_acq_plot = gr.Plot(show_label=False)
                                        gr.HTML('<div class="card-header">客户首次获客渠道分布表</div>')
                                        olap_acq_tbl = gr.Dataframe(
                                            headers=["获客渠道", "下单客户数"],
                                            interactive=False,
                                        )
                            with gr.Tab("退货与服务"):
                                with gr.Row():
                                    with gr.Column(scale=1):
                                        olap_cat_ret_plot = gr.Plot(show_label=False)
                                        gr.HTML('<div class="card-header">各品类退货率与退款额表</div>')
                                        olap_cat_ret_tbl = gr.Dataframe(
                                            headers=["品类", "有效订单数", "退货订单数", "退货率 (%)", "退款金额 (¥)"],
                                            interactive=False,
                                        )
                                    with gr.Column(scale=1):
                                        olap_ret_reason_plot = gr.Plot(show_label=False)
                                        gr.HTML('<div class="card-header">退货原因分布表</div>')
                                        olap_ret_reason_tbl = gr.Dataframe(
                                            headers=["退货原因", "退货次数", "退款金额 (¥)"],
                                            interactive=False,
                                        )

                    # ── 数据导入（三步递进工作台）──
                    with gr.Column(visible=False, elem_classes="page page-data") as page_data:
                        gr.HTML('<div class="page-sub">上传 CSV 后自动体检并匹配标准字段；确认「下单日期」与「销售额」后即可全站切换分析。</div>')
                        with gr.Row(elem_classes="two-col"):
                            with gr.Column(scale=14, elem_classes="card"):
                                gr.HTML(
                                    '<div class="card-header"><span class="step-pill">01</span>'
                                    + ico("upload", "currentColor", 15)
                                    + '上传数据文件<span class="card-sub">支持 .csv · ≤ 50 MB · 自动识别 UTF-8 / GBK</span></div>'
                                )
                                file_input = gr.File(file_types=[".csv"], type="filepath",
                                                     show_label=False, elem_classes="upload-file")
                            with gr.Column(scale=10, elem_classes="card dataset-card"):
                                gr.HTML(
                                    '<div class="card-header">'
                                    + ico("layers", "currentColor", 15)
                                    + '当前数据集<span class="tag ok">已载入</span></div>'
                                )
                                dataset_info = gr.HTML(_init_info)
                        quality_stats = gr.HTML(_init_stats)
                        with gr.Column(elem_classes="card"):
                            gr.HTML(
                                '<div class="card-header"><span class="step-pill">02</span>'
                                + ico("sliders", "currentColor", 15)
                                + '字段映射核验<span class="card-sub">双击「标准字段」列可修改</span></div>'
                            )
                            gr.HTML('<div class="map-guide">' + STANDARD_FIELD_GUIDE + '</div>')
                            map_summary = gr.Markdown(_init_summary, elem_classes="map-summary-box")
                            mapping_table = gr.Dataframe(
                                value=_init_rows,
                                headers=["原始列名", "标准字段", "状态"],
                                datatype=["str", "str", "str"],
                                interactive=True, wrap=True, show_label=False,
                                elem_classes="mapping-table",
                            )
                            with gr.Row(elem_classes="map-actions"):
                                apply_btn = gr.Button("应用映射", variant="secondary", elem_classes="secondary ic-check", scale=0)
                                reset_btn = gr.Button("重新载入", variant="secondary", elem_classes="secondary ic-reset", scale=0)
                                restore_btn = gr.Button("恢复内置数据", variant="secondary", elem_classes="secondary btn-danger-subtle", scale=0)
                            map_status = gr.Markdown("")
                        with gr.Column(elem_classes="card"):
                            gr.HTML(
                                '<div class="card-header"><span class="step-pill">03</span>'
                                + ico("play", "currentColor", 15)
                                + '生成分析结果<span class="card-sub">执行数据清洗、RFM 客户分群与 AutoML 预测，约需 1 分钟</span></div>'
                            )
                            with gr.Row(elem_classes="run-bar"):
                                run_btn = gr.Button("生成分析结果", variant="primary", elem_classes="primary ic-play", scale=0)
                            pipeline_status = gr.Markdown("")
                            gr.HTML('<div class="card-divider"></div>')
                            pipeline_output = gr.Markdown(
                                '<div class="empty-state">'
                                '<div class="empty-state-icon">' + ico("chart", "currentColor", 20) + '</div>'
                                '<div class="empty-state-title">尚未生成新的分析结果</div>'
                                '<div class="empty-state-desc">上传 CSV 并确认字段映射后，点击上方「生成分析结果」查看模型摘要与执行日志。</div>'
                                '</div>',
                                elem_classes="output-panel",
                            )

                    # ── 智能对话 ──
                    with gr.Column(visible=False, elem_classes="page page-chat") as page_chat:
                        gr.HTML('<div class="page-sub">使用自然语言查询核心指标、拆解退货与客群原因，或触发销量预测；基于当前激活数据集。</div>')
                        with gr.Row(elem_classes="chat-wrap"):
                            with gr.Column(elem_classes="card-panel chat-panel"):
                                gr.HTML(
                                    '<div class="card-header chat-head">'
                                    + ico("chat", "currentColor", 15)
                                    + f'智能问数<span class="chat-note">历史永久保存 · 模型记忆最近 {int(getattr(config, "MAX_HISTORY_TURNS", 6))} 轮</span></div>'
                                )
                                chat_state = gr.State([])
                                with gr.Row():
                                    conv_selector = gr.Dropdown(
                                        label="历史会话", choices=[], value=None,
                                        interactive=True, scale=4, container=False,
                                    )
                                    new_conv_btn = gr.Button("新建对话", variant="secondary", scale=1, elem_classes="secondary")
                                    del_conv_btn = gr.Button("删除", variant="secondary", scale=0, elem_classes="secondary btn-danger-subtle")
                                with gr.Row():
                                    rename_input = gr.Textbox(
                                        placeholder="输入新会话标题后点「重命名」",
                                        show_label=False, container=False, scale=4,
                                    )
                                    rename_conv_btn = gr.Button("重命名", variant="secondary", scale=1, elem_classes="secondary")
                                    conv_quota_note = gr.Markdown("", elem_classes="side-note")
                                chat_view = gr.HTML(
                                    _chat_bubbles_html([]),
                                    elem_classes="chat-view",
                                    container=False, padding=False, js_on_load=CHAT_JS,
                                )
                                with gr.Row(elem_classes="chat-input"):
                                    msg_input = gr.Textbox(
                                        placeholder="输入问题，按 Enter 发送，例如：本月 GMV 是多少？",
                                        show_label=False, container=False, scale=8,
                                        elem_classes="chat-text",
                                    )
                                    send_btn = gr.Button("发送", variant="primary", scale=1,
                                                         elem_classes="primary ic-send chat-send")
                                gr.HTML('<div class="side-note">回答基于只读 SQL 与分析工具生成，数据全程保留在本地。</div>')
                            with gr.Column(elem_classes="card-panel chat-side"):
                                gr.HTML(
                                    '<div class="card-header">'
                                    + ico("search", "currentColor", 15)
                                    + '快捷提问<span class="card-sub">点击直接发送</span></div>'
                                )
                                gr.HTML(
                                    '<div class="prompt-search-wrap">'
                                    '<span class="prompt-search-icon">' + ico("search", "currentColor", 13) + '</span>'
                                    '<input type="search" class="prompt-search" data-agy-prompt-search '
                                    'placeholder="筛选快捷问题…" aria-label="筛选快捷问题" />'
                                    '<button type="button" class="prompt-search-clear" data-agy-prompt-clear aria-label="清空筛选">'
                                    + ico("close", "currentColor", 13) + '</button>'
                                    '</div>'
                                    '<div class="prompt-search-empty" data-agy-prompt-empty>没有匹配的快捷问题，可直接在左侧输入</div>'
                                )
                                q1 = gr.Button(QUICK_QUESTIONS[0], elem_classes="quick-btn")
                                q2 = gr.Button(QUICK_QUESTIONS[1], elem_classes="quick-btn")
                                q3 = gr.Button(QUICK_QUESTIONS[2], elem_classes="quick-btn")
                                q4 = gr.Button(QUICK_QUESTIONS[3], elem_classes="quick-btn")
                                q5 = gr.Button(QUICK_QUESTIONS[4], elem_classes="quick-btn")
                                gr.HTML('<div class="card-divider"></div>')
                                clear_btn = gr.Button(
                                    "清空对话", variant="secondary",
                                    elem_classes="secondary btn-danger-subtle ic-trash quick-clear",
                                )

                    # ── 报告中心 ──
                    with gr.Column(visible=False, elem_classes="page page-reports") as page_reports:
                        gr.HTML('<div class="page-sub">勾选章节后一键生成综合分析报告，支持在线目录阅览及 PDF / Markdown 导出。</div>')
                        with gr.Row(elem_classes="report-row"):
                            with gr.Column(scale=1, elem_classes="stack"):
                                with gr.Column(elem_classes="card-panel report-checks"):
                                    gr.HTML(
                                        '<div class="card-header">'
                                        + ico("report", "currentColor", 15)
                                        + '报告章节<span class="card-sub">至少选择一项</span></div>'
                                    )
                                    with gr.Column(elem_classes="report-checks-grid"):
                                        with gr.Row(elem_classes="report-check-row"):
                                            chk_overview = gr.Checkbox(label="数据概览", value=True, container=False)
                                            chk_customer = gr.Checkbox(label="客户分析 (RFM)", value=True, container=False)
                                        with gr.Row(elem_classes="report-check-row"):
                                            chk_sales = gr.Checkbox(label="销售分析", value=True, container=False)
                                            chk_models = gr.Checkbox(label="模型结果", value=True, container=False)
                                        with gr.Row(elem_classes="report-check-row"):
                                            chk_features = gr.Checkbox(label="特征洞察", value=True, container=False)
                                            chk_insights = gr.Checkbox(label="AI 业务建议", value=True, container=False)
                                    gr.HTML('<div class="card-divider"></div>')
                                    chk_use_llm = gr.Checkbox(
                                        label="使用 AI 生成报告叙事", value=True,
                                        container=False,
                                        elem_classes="report-llm-toggle",
                                    )
                                    chk_force_refresh = gr.Checkbox(
                                        label="强制重新生成（忽略缓存）", value=False,
                                        container=False,
                                    )
                                    report_btn = gr.Button("生成报告", variant="primary", elem_classes="primary ic-play")
                                    with gr.Accordion("执行日志", open=False, elem_classes="report-log-accordion"):
                                        report_status = gr.Markdown("点击「生成报告」后在此查看进度日志。")
                                with gr.Column(elem_classes="card-panel report-downloads-card"):
                                    gr.HTML(
                                        '<div class="card-header">'
                                        + ico("download", "currentColor", 15)
                                        + '下载文件<span class="card-sub">生成后可下载</span></div>'
                                    )
                                    report_pdf = gr.File(
                                        label="PDF 报告", height=74,
                                        elem_classes="report-download-file",
                                    )
                                    report_md = gr.File(
                                        label="Markdown 源文件", height=74,
                                        elem_classes="report-download-file",
                                    )
                            with gr.Column(scale=2, elem_classes="card-panel col-report-preview"):
                                gr.HTML(
                                    '<div class="card-header">'
                                    + ico("eye", "currentColor", 15)
                                    + '报告预览<span class="card-sub">生成后可通过顶部目录快速跳转章节</span></div>'
                                )
                                report_preview = gr.HTML(
                                    '<div class="empty-state">'
                                    '<div class="empty-state-icon">' + ico("report", "currentColor", 22) + '</div>'
                                    '<div class="empty-state-title">尚未生成报告</div>'
                                    '<div class="empty-state-desc">在左侧选择需要包含的分析章节并点击「生成报告」，即可在此阅览完整排版与图表。</div>'
                                    '</div>',
                                    elem_classes="report-preview",
                                )

                    # ── 用户中心（个人资料 / 改密与强退 / 用量 / 审计 / 管理员管理）──
                    with gr.Column(visible=False, elem_classes="page page-account") as page_account:
                        gr.HTML('<div class="page-sub">管理个人资料、密码安全、会话配额与操作审计记录。</div>')
                        with gr.Row():
                            with gr.Column(scale=1, elem_classes="card-panel"):
                                gr.HTML('<div class="card-header">个人资料</div>')
                                acc_display_name = gr.Textbox(label="显示名 / 姓名")
                                acc_email = gr.Textbox(label="邮箱（选填）")
                                acc_save_btn = gr.Button("保存资料", variant="primary", elem_classes="primary")
                                acc_profile_status = gr.Markdown("")
                                gr.HTML('<div class="card-divider"></div>')
                                gr.HTML('<div class="card-header">工作空间与配额</div>')
                                acc_usage_md = gr.Markdown("请先点击刷新查看用量。")
                                acc_refresh_btn = gr.Button("刷新账号信息", variant="secondary", elem_classes="secondary")
                            with gr.Column(scale=1, elem_classes="card-panel"):
                                gr.HTML('<div class="card-header">账号安全</div>')
                                acc_old_pw = gr.Textbox(label="原密码", type="password")
                                acc_new_pw = gr.Textbox(label="新密码（≥8位，含字母与数字）", type="password")
                                acc_confirm_pw = gr.Textbox(label="确认新密码", type="password")
                                with gr.Row():
                                    acc_pw_btn = gr.Button("修改密码", variant="primary", elem_classes="primary")
                                    acc_revoke_btn = gr.Button("退出所有设备", variant="secondary", elem_classes="secondary btn-danger-subtle")
                                acc_sec_status = gr.Markdown("")
                        with gr.Column(elem_classes="card-panel"):
                            gr.HTML('<div class="card-header">最近操作审计日志（脱敏）</div>')
                            acc_audit_table = gr.Dataframe(
                                headers=["时间", "操作", "详情"],
                                interactive=False,
                                wrap=True,
                            )
                        with gr.Accordion("管理员专区：团队账号管理", open=False, visible=False) as acc_admin_panel:
                            acc_users_table = gr.Dataframe(
                                headers=["用户ID", "用户名", "显示名", "角色", "状态", "最近登录"],
                                interactive=False,
                            )
                            with gr.Row():
                                adm_target_uid = gr.Textbox(label="目标用户ID", scale=2)
                                adm_temp_pw = gr.Textbox(label="临时密码（重置时填写）", type="password", scale=2)
                            with gr.Row():
                                adm_disable_btn = gr.Button("停用账号", variant="secondary", elem_classes="secondary btn-danger-subtle")
                                adm_enable_btn = gr.Button("启用账号", variant="secondary", elem_classes="secondary")
                                adm_reset_btn = gr.Button("重置密码", variant="primary", elem_classes="primary")
                            adm_status = gr.Markdown("")

        # ══ 事件绑定（统一放在组件定义之后）══
        overview_outputs = [ov_dashboard]
        page_map = {
            "overview": page_overview, "data": page_data, "chat": page_chat,
            "reports": page_reports, "account": page_account,
        }
        for key, btn in nav_buttons.items():
            btn.click(
                lambda target=key: switch_page(target),
                None,
                [page_title] + [nav_buttons[k] for k in PAGE_KEYS] + [page_map[k] for k in PAGE_KEYS],
            )

        file_input.change(
            _tenant_on_file_upload, [file_input, auth_token_state, active_dataset_state],
            [mapping_table, dataset_info, quality_stats, map_summary],
        )
        apply_btn.click(
            _tenant_apply_mapping,
            [file_input, mapping_table, auth_token_state, active_dataset_state],
            [mapping_table, map_status],
        )
        run_btn.click(
            _tenant_run_from_table,
            [file_input, mapping_table, auth_token_state, active_dataset_state],
            [pipeline_output, pipeline_status, header_source, active_dataset_state],
        ).then(_tenant_refresh_overview, [auth_token_state, active_dataset_state], overview_outputs).then(
            _tenant_dataset_state, [auth_token_state, active_dataset_state],
            [mapping_table, dataset_info, quality_stats, map_summary],
        )
        reset_btn.click(
            _tenant_reload_mapping, [file_input, auth_token_state, active_dataset_state],
            [mapping_table, dataset_info, quality_stats, map_summary, map_status],
        )
        restore_btn.click(
            _tenant_reset_all, [auth_token_state, active_dataset_state],
            [pipeline_output, pipeline_status, header_source,
             dataset_info, quality_stats, mapping_table, map_summary,
             file_input, map_status, active_dataset_state],
        ).then(_tenant_refresh_overview, [auth_token_state, active_dataset_state], overview_outputs)
        ov_refresh.click(_tenant_refresh_overview, [auth_token_state, active_dataset_state], overview_outputs)

        login_outputs = [
            auth_token_state, active_dataset_state, active_conv_state,
            auth_status, auth_panel, main_shell, user_badge,
            conv_selector, chat_view, chat_state, header_source,
        ]
        olap_filter_inputs = [
            olap_date_from, olap_date_to, olap_grain,
            olap_channel, olap_region, olap_category,
            auth_token_state, active_dataset_state,
        ]
        olap_scene_outputs = [
            olap_summary_md,
            olap_trend_plot, olap_channel_plot, olap_city_plot,
            olap_cat_plot, olap_prod_plot, olap_rfm_plot, olap_acq_plot,
            olap_cat_ret_plot, olap_ret_reason_plot,
            olap_trend_tbl, olap_channel_tbl, olap_city_tbl,
            olap_cat_tbl, olap_prod_tbl, olap_rfm_tbl, olap_acq_tbl,
            olap_cat_ret_tbl, olap_ret_reason_tbl,
        ]
        olap_opt_outputs = [olap_date_from, olap_date_to, olap_channel, olap_region, olap_category]

        login_btn.click(_auth_login, [auth_username, auth_password], login_outputs).then(
            _tenant_init_olap_filters, [auth_token_state, active_dataset_state], olap_opt_outputs,
        ).then(
            _tenant_apply_olap, olap_filter_inputs, olap_scene_outputs,
        )
        register_btn.click(_auth_register, [auth_username, auth_password], login_outputs).then(
            _tenant_init_olap_filters, [auth_token_state, active_dataset_state], olap_opt_outputs,
        ).then(
            _tenant_apply_olap, olap_filter_inputs, olap_scene_outputs,
        )
        olap_apply_btn.click(_tenant_apply_olap, olap_filter_inputs, olap_scene_outputs)
        olap_grain.change(_tenant_apply_olap, olap_filter_inputs, olap_scene_outputs)
        olap_channel.change(_tenant_apply_olap, olap_filter_inputs, olap_scene_outputs)
        olap_region.change(_tenant_apply_olap, olap_filter_inputs, olap_scene_outputs)
        olap_category.change(_tenant_apply_olap, olap_filter_inputs, olap_scene_outputs)
        olap_reset_btn.click(
            _tenant_init_olap_filters, [auth_token_state, active_dataset_state], olap_opt_outputs,
        ).then(
            _tenant_apply_olap, olap_filter_inputs, olap_scene_outputs,
        )
        logout_btn.click(
            _auth_logout, None,
            [
                auth_token_state, active_dataset_state, active_conv_state,
                auth_status, auth_panel, main_shell, user_badge,
                conv_selector, chat_view, chat_state,
            ],
        )

        conv_selector.change(
            _tenant_load_conv,
            [conv_selector, auth_token_state, active_dataset_state],
            [chat_view, chat_state, active_conv_state],
        )
        new_conv_btn.click(
            _tenant_new_conv,
            [auth_token_state, active_dataset_state],
            [chat_view, chat_state, active_conv_state, conv_selector, conv_quota_note],
        )
        rename_conv_btn.click(
            _tenant_rename_conv,
            [rename_input, active_conv_state, auth_token_state, active_dataset_state],
            [conv_selector, conv_quota_note],
        )
        del_conv_btn.click(
            _tenant_delete_conv,
            [active_conv_state, auth_token_state, active_dataset_state],
            [chat_view, chat_state, active_conv_state, conv_selector, conv_quota_note],
        )

        # 用户中心事件绑定
        acc_outputs = [
            acc_display_name, acc_email, acc_usage_md, acc_audit_table,
            acc_admin_panel, acc_users_table, adm_status,
        ]
        nav_buttons["account"].click(
            _load_account_panel,
            [auth_token_state, active_dataset_state],
            acc_outputs,
        )
        acc_refresh_btn.click(
            _load_account_panel,
            [auth_token_state, active_dataset_state],
            acc_outputs,
        )
        acc_save_btn.click(
            _save_profile_step,
            [acc_display_name, acc_email, auth_token_state],
            [acc_profile_status, user_badge],
        )
        acc_pw_btn.click(
            _change_password_step,
            [acc_old_pw, acc_new_pw, acc_confirm_pw, auth_token_state],
            [auth_token_state, acc_sec_status, acc_old_pw, acc_new_pw, acc_confirm_pw],
        )
        acc_revoke_btn.click(
            _revoke_all_step,
            [auth_token_state],
            [auth_token_state, auth_status, auth_panel, main_shell],
        )
        adm_disable_btn.click(
            lambda uid, tok: _admin_toggle_user_step(uid, False, tok),
            [adm_target_uid, auth_token_state],
            [acc_users_table, adm_status],
        )
        adm_enable_btn.click(
            lambda uid, tok: _admin_toggle_user_step(uid, True, tok),
            [adm_target_uid, auth_token_state],
            [acc_users_table, adm_status],
        )
        adm_reset_btn.click(
            _admin_reset_pw_step,
            [adm_target_uid, adm_temp_pw, auth_token_state],
            [adm_status, adm_temp_pw],
        )

        send_btn.click(
            _tenant_chat_step,
            [msg_input, chat_state, auth_token_state, active_dataset_state, active_conv_state],
            [chat_view, chat_state, msg_input, active_conv_state, conv_selector],
        )
        msg_input.submit(
            _tenant_chat_step,
            [msg_input, chat_state, auth_token_state, active_dataset_state, active_conv_state],
            [chat_view, chat_state, msg_input, active_conv_state, conv_selector],
        )
        clear_btn.click(
            _tenant_clear_chat_step,
            [auth_token_state, active_dataset_state],
            [chat_view, chat_state, msg_input],
        )
        for _btn, _q in zip([q1, q2, q3, q4, q5], QUICK_QUESTIONS):
            _btn.click(
                lambda _history, _tok, _ds, _cid, _question=_q: _tenant_chat_step(_question, _history, _tok, _ds, _cid),
                [chat_state, auth_token_state, active_dataset_state, active_conv_state],
                [chat_view, chat_state, msg_input, active_conv_state, conv_selector],
            )

        report_btn.click(
            _tenant_generate_report,
            [chk_overview, chk_customer, chk_sales, chk_models, chk_features,
             chk_insights, chk_use_llm, chk_force_refresh, auth_token_state, active_dataset_state],
            [report_preview, report_pdf, report_md, report_status],
        )

    return app


if __name__ == "__main__":
    app = build_ui()
    print("\n" + "=" * 60)
    print("  商务智能分析平台 已启动")
    print("  请手动打开浏览器访问: http://127.0.0.1:7862")
    print("=" * 60 + "\n")
    app.launch(
        server_name="127.0.0.1",
        server_port=7862,
        inbrowser=False,
        share=False,
        theme=APP_THEME,
        css=CSS_THEME,
        js=CLIENT_UX_JS,
    )
