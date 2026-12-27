import { useEffect, useState } from 'react';
import { api, ChatMessage, ConversationItem, DatasetItem, JobItem, ReportItem } from './api';
import { EChartBox } from './components/EChartBox';

type PageKey = 'overview' | 'data' | 'chat' | 'reports' | 'jobs' | 'account';

interface DashboardPayload {
  status?: string;
  subtitle?: string;
  footnote?: string;
  kpis?: Array<{ slot: string; label: string; value: string; note: string }>;
  charts?: Record<string, Record<string, unknown>>;
}

export function App() {
  const [token, setToken] = useState<string>(() => localStorage.getItem('analytics_token') || '');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [authError, setAuthError] = useState('');
  const [page, setPage] = useState<PageKey>('overview');

  const [datasets, setDatasets] = useState<DatasetItem[]>([]);
  const [activeDatasetId, setActiveDatasetId] = useState<string>('');
  const [dashboard, setDashboard] = useState<DashboardPayload | null>(null);
  const [olapSummary, setOlapSummary] = useState<Record<string, unknown> | null>(null);
  const [timeGrain, setTimeGrain] = useState('month');

  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [csvPreview, setCsvPreview] = useState<Record<string, unknown> | null>(null);
  const [uploadMsg, setUploadMsg] = useState('');

  const [conversations, setConversations] = useState<ConversationItem[]>([]);
  const [activeConvId, setActiveConvId] = useState('');
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [question, setQuestion] = useState('');
  const [asking, setAsking] = useState(false);

  const [reports, setReports] = useState<ReportItem[]>([]);
  const [previewHtml, setPreviewHtml] = useState('');
  const [reportUseLlm, setReportUseLlm] = useState(false);
  const [reportMsg, setReportMsg] = useState('');

  const [jobs, setJobs] = useState<JobItem[]>([]);
  const [profile, setProfile] = useState<Record<string, unknown> | null>(null);
  const [usage, setUsage] = useState<Record<string, unknown> | null>(null);

  const handleAuth = async (mode: 'login' | 'register') => {
    setAuthError('');
    try {
      const res =
        mode === 'login'
          ? await api.login(username, password)
          : await api.register(username, password);
      localStorage.setItem('analytics_token', res.token);
      setToken(res.token);
      setActiveDatasetId(res.default_dataset_id);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleLogout = async () => {
    if (token) {
      try {
        await api.logout(token);
      } catch {
        /* ignore */
      }
    }
    localStorage.removeItem('analytics_token');
    setToken('');
    setDashboard(null);
  };

  const refreshDatasets = async (tok: string) => {
    const res = await api.listDatasets(tok);
    setDatasets(res.datasets);
    if (!activeDatasetId && res.datasets.length > 0) {
      setActiveDatasetId(res.datasets[0].id);
    }
  };

  useEffect(() => {
    if (!token) return;
    refreshDatasets(token).catch(() => handleLogout());
    api.listConversations(token).then((r) => setConversations(r.conversations)).catch(() => {});
    api.listReports(token).then((r) => setReports(r.reports)).catch(() => {});
    api.listJobs(token).then((r) => setJobs(r.jobs)).catch(() => {});
    api.getProfile(token).then((r) => setProfile(r.profile)).catch(() => {});
    api.getUsage(token).then((r) => setUsage(r.usage)).catch(() => {});
  }, [token]);

  useEffect(() => {
    if (!token || !activeDatasetId) return;
    api.getDashboard(token, activeDatasetId).then((d) => setDashboard(d as DashboardPayload)).catch(() => {});
    api
      .queryOlapScenes(token, { dataset_id: activeDatasetId, time_grain: timeGrain })
      .then((s) => setOlapSummary((s.summary as Record<string, unknown>) || null))
      .catch(() => {});
  }, [token, activeDatasetId, timeGrain]);

  useEffect(() => {
    if (!token) return;
    const hasActiveJob = jobs.some((j) => j.status === 'pending' || j.status === 'running');
    if (!hasActiveJob) return;
    const timer = window.setInterval(() => {
      api.listJobs(token).then((r) => {
        setJobs(r.jobs);
        refreshDatasets(token).catch(() => {});
        api.listReports(token).then((rep) => setReports(rep.reports)).catch(() => {});
      });
    }, 2000);
    return () => window.clearInterval(timer);
  }, [token, jobs]);

  if (!token) {
    return (
      <div className="auth-shell">
        <div className="auth-card">
          <h1>电商 AI 数据分析平台</h1>
          <p className="muted">Phase 3 独立前端 · FastAPI REST API + 多租户 Token 鉴权</p>
          <input
            placeholder="用户名"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
          <input
            placeholder="密码"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          {authError && <div className="error-box">{authError}</div>}
          <div className="row">
            <button className="primary" onClick={() => handleAuth('login')}>登录</button>
            <button onClick={() => handleAuth('register')}>注册</button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">AI Analytics v3</div>
        <nav>
          {(
            [
              ['overview', '经营总览'],
              ['data', '数据导入'],
              ['chat', '智能对话'],
              ['reports', '报告中心'],
              ['jobs', `异步任务 (${jobs.filter((j) => j.status === 'running' || j.status === 'pending').length})`],
              ['account', '用户中心'],
            ] as Array<[PageKey, string]>
          ).map(([key, label]) => (
            <button
              key={key}
              className={page === key ? 'nav-btn active' : 'nav-btn'}
              onClick={() => setPage(key)}
            >
              {label}
            </button>
          ))}
        </nav>
        <div className="sidebar-foot">
          <label className="small">激活数据集</label>
          <select value={activeDatasetId} onChange={(e) => setActiveDatasetId(e.target.value)}>
            {datasets.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name} ({d.schema_pack})
              </option>
            ))}
          </select>
          <button className="secondary" onClick={handleLogout}>退出登录</button>
        </div>
      </aside>

      <main className="content">
        {page === 'overview' && (
          <section>
            <div className="header-row">
              <h2>经营总览（离线本地 ECharts）</h2>
              <select value={timeGrain} onChange={(e) => setTimeGrain(e.target.value)}>
                <option value="day">按日</option>
                <option value="week">按周</option>
                <option value="month">按月</option>
                <option value="quarter">按季</option>
              </select>
            </div>
            {olapSummary && (
              <div className="banner">
                OLAP 有效 GMV: ¥{Number(olapSummary.total_gmv || 0).toLocaleString()} · 有效订单:{' '}
                {Number(olapSummary.total_orders || 0).toLocaleString()} · AOV: ¥
                {Number(olapSummary.aov || 0).toLocaleString()}
              </div>
            )}
            <div className="kpi-grid">
              {(dashboard?.kpis || []).map((k) => (
                <div key={k.slot} className="kpi-card">
                  <div className="kpi-label">{k.label}</div>
                  <div className="kpi-val">{k.value}</div>
                  <div className="kpi-note">{k.note}</div>
                </div>
              ))}
            </div>
            <div className="chart-grid">
              <div className="card"><h3>销售趋势</h3><EChartBox option={dashboard?.charts?.trend} /></div>
              <div className="card"><h3>品类占比</h3><EChartBox option={dashboard?.charts?.pie} /></div>
              <div className="card"><h3>区域分布</h3><EChartBox option={dashboard?.charts?.region} /></div>
              <div className="card"><h3>退货率对比</h3><EChartBox option={dashboard?.charts?.return} /></div>
            </div>
          </section>
        )}

        {page === 'data' && (
          <section className="card">
            <h2>数据导入与异步 ETL 管道</h2>
            <input
              type="file"
              accept=".csv"
              onChange={async (e) => {
                const f = e.target.files?.[0] || null;
                setUploadFile(f);
                setUploadMsg('');
                if (f) {
                  try {
                    const prev = await api.previewCsv(token, f);
                    setCsvPreview(prev);
                  } catch (err) {
                    setUploadMsg(err instanceof Error ? err.message : String(err));
                  }
                }
              }}
            />
            {csvPreview && (
              <pre className="code-box">{JSON.stringify(csvPreview.mapping, null, 2)}</pre>
            )}
            <div className="row">
              <button
                className="primary"
                disabled={!uploadFile}
                onClick={async () => {
                  if (!uploadFile) return;
                  try {
                    const res = await api.uploadCsv(token, uploadFile, {}, true);
                    setUploadMsg(`已提交异步 ETL 任务: ${JSON.stringify(res.job)}`);
                    const j = await api.listJobs(token);
                    setJobs(j.jobs);
                  } catch (err) {
                    setUploadMsg(err instanceof Error ? err.message : String(err));
                  }
                }}
              >
                提交异步分析任务 (202)
              </button>
              <button
                onClick={async () => {
                  const res = await api.restoreBuiltin(token);
                  setActiveDatasetId(res.dataset.id);
                  setUploadMsg('已切回内置 3,000 订单数据集');
                }}
              >
                恢复内置数据
              </button>
            </div>
            {uploadMsg && <p>{uploadMsg}</p>}
          </section>
        )}

        {page === 'chat' && (
          <section className="chat-layout">
            <div className="conv-list card">
              <button
                className="primary"
                onClick={async () => {
                  const res = await api.createConversation(token, activeDatasetId);
                  setActiveConvId(res.conversation.id);
                  setMessages([]);
                  const list = await api.listConversations(token);
                  setConversations(list.conversations);
                }}
              >
                + 新建对话
              </button>
              {conversations.map((c) => (
                <div
                  key={c.id}
                  className={activeConvId === c.id ? 'conv-item active' : 'conv-item'}
                  onClick={async () => {
                    setActiveConvId(c.id);
                    const res = await api.getMessages(token, c.id);
                    setMessages(res.messages);
                  }}
                >
                  {c.title}
                </div>
              ))}
            </div>
            <div className="chat-main card">
              <div className="messages">
                {messages.map((m, idx) => (
                  <div key={idx} className={`msg ${m.role}`}>
                    <strong>{m.role === 'user' ? '我' : 'AI 助手'}</strong>
                    <pre className="msg-body">{m.content}</pre>
                    {m.sql_used && <code className="sql-pill">SQL: {m.sql_used}</code>}
                  </div>
                ))}
              </div>
              <div className="row">
                <input
                  placeholder="输入自然语言分析问题..."
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                />
                <button
                  className="primary"
                  disabled={asking}
                  onClick={async () => {
                    if (!question.trim()) return;
                    setAsking(true);
                    try {
                      const res = await api.askQuestion(token, question, activeDatasetId, activeConvId || undefined);
                      setActiveConvId(res.conversation_id);
                      setMessages((prev) => [
                        ...prev,
                        { role: 'user', content: question },
                        { role: 'assistant', content: res.answer, sql_used: res.sql_used, tool_trace: res.tool_trace },
                      ]);
                      setQuestion('');
                    } finally {
                      setAsking(false);
                    }
                  }}
                >
                  {asking ? '分析中...' : '发送'}
                </button>
              </div>
            </div>
          </section>
        )}

        {page === 'reports' && (
          <section className="card">
            <h2>分析报告中心（安全沙箱预览 + 鉴权下载）</h2>
            <div className="row">
              <label>
                <input
                  type="checkbox"
                  checked={reportUseLlm}
                  onChange={(e) => setReportUseLlm(e.target.checked)}
                />
                启用 LLM 叙事
              </label>
              <button
                className="primary"
                onClick={async () => {
                  try {
                    const res = await api.generateReport(token, {
                      dataset_id: activeDatasetId,
                      use_llm: reportUseLlm,
                      force_refresh: false,
                      async_mode: true,
                    });
                    setReportMsg(`已提交异步报告任务: ${JSON.stringify(res.job)}`);
                    const j = await api.listJobs(token);
                    setJobs(j.jobs);
                  } catch (err) {
                    setReportMsg(err instanceof Error ? err.message : String(err));
                  }
                }}
              >
                异步生成报告 (202)
              </button>
            </div>
            {reportMsg && <p>{reportMsg}</p>}
            <ul className="list">
              {reports.map((r) => (
                <li key={r.id} className="row">
                  <span>{r.id.slice(0, 8)} · {r.created_at}</span>
                  <button onClick={async () => setPreviewHtml(await api.fetchReportHtml(token, r.id))}>安全预览</button>
                  <button onClick={() => api.downloadReport(token, r.id, 'pdf')}>下载 PDF</button>
                  <button onClick={() => api.downloadReport(token, r.id, 'md')}>下载 MD</button>
                </li>
              ))}
            </ul>
            {previewHtml && (
              <iframe
                title="report-preview"
                sandbox="allow-same-origin"
                srcDoc={previewHtml}
                style={{ width: '100%', height: 520, border: '1px solid #cbd5e1', borderRadius: 8 }}
              />
            )}
          </section>
        )}

        {page === 'jobs' && (
          <section className="card">
            <h2>异步任务监控队列</h2>
            <button onClick={() => api.listJobs(token).then((r) => setJobs(r.jobs))}>刷新任务列表</button>
            <table className="table">
              <thead>
                <tr><th>任务 ID</th><th>类型</th><th>状态</th><th>进度</th><th>操作</th></tr>
              </thead>
              <tbody>
                {jobs.map((j) => (
                  <tr key={j.id}>
                    <td>{j.id.slice(0, 8)}</td>
                    <td>{j.job_type}</td>
                    <td>{j.status}</td>
                    <td>{Math.round(j.progress * 100)}%</td>
                    <td>
                      {(j.status === 'pending' || j.status === 'running') && (
                        <button
                          onClick={async () => {
                            await api.cancelJob(token, j.id);
                            const r = await api.listJobs(token);
                            setJobs(r.jobs);
                          }}
                        >
                          取消
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}

        {page === 'account' && (
          <section className="card">
            <h2>用户中心与工作空间配额</h2>
            <pre className="code-box">{JSON.stringify({ profile, usage }, null, 2)}</pre>
            <button
              onClick={async () => {
                await api.revokeSessions(token);
                handleLogout();
              }}
            >
              强制下线所有设备 (token_version +1)
            </button>
          </section>
        )}
      </main>
    </div>
  );
}
