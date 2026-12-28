import * as echarts from 'echarts';

export const ECHARTS_THEME_LIGHT = 'analytics-light';
export const ECHARTS_THEME_DARK = 'analytics-dark';

const LIGHT_PALETTE = ['#2563eb', '#0891b2', '#059669', '#d97706', '#7c3aed', '#e11d48'];
const DARK_PALETTE = ['#60a5fa', '#22d3ee', '#34d399', '#fbbf24', '#a78bfa', '#fb7185'];

let registered = false;

export function ensureEChartsThemesRegistered(): void {
  if (registered) return;
  registered = true;

  echarts.registerTheme(ECHARTS_THEME_LIGHT, {
    color: LIGHT_PALETTE,
    backgroundColor: 'transparent',
    textStyle: {
      color: '#334155',
      fontFamily: "Inter, -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei', sans-serif",
    },
    title: {
      textStyle: { color: '#0f172a', fontWeight: 600 },
      subtextStyle: { color: '#64748b' },
    },
    legend: {
      textStyle: { color: '#475569' },
    },
    tooltip: {
      backgroundColor: '#ffffff',
      borderColor: '#e2e8f0',
      borderWidth: 1,
      textStyle: { color: '#0f172a', fontSize: 12 },
    },
    categoryAxis: {
      axisLine: { lineStyle: { color: '#cbd5e1' } },
      axisTick: { show: false },
      axisLabel: { color: '#64748b' },
      splitLine: { show: false },
    },
    valueAxis: {
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: '#64748b' },
      splitLine: { lineStyle: { color: '#e2e8f0', type: 'dashed' } },
    },
  });

  echarts.registerTheme(ECHARTS_THEME_DARK, {
    color: DARK_PALETTE,
    backgroundColor: 'transparent',
    textStyle: {
      color: '#cbd5e1',
      fontFamily: "Inter, -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei', sans-serif",
    },
    title: {
      textStyle: { color: '#f8fafc', fontWeight: 600 },
      subtextStyle: { color: '#94a3b8' },
    },
    legend: {
      textStyle: { color: '#cbd5e1' },
    },
    tooltip: {
      backgroundColor: '#1e293b',
      borderColor: '#334155',
      borderWidth: 1,
      textStyle: { color: '#f8fafc', fontSize: 12 },
    },
    categoryAxis: {
      axisLine: { lineStyle: { color: '#334155' } },
      axisTick: { show: false },
      axisLabel: { color: '#94a3b8' },
      splitLine: { show: false },
    },
    valueAxis: {
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: '#94a3b8' },
      splitLine: { lineStyle: { color: '#1e293b', type: 'dashed' } },
    },
  });
}
