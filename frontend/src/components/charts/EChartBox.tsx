import { useEffect, useRef } from 'react';
import * as echarts from 'echarts';
import { BarChart3 } from 'lucide-react';
import { useTheme } from '@/app/ThemeContext';
import { cn } from '@/lib/cn';
import {
  ECHARTS_THEME_DARK,
  ECHARTS_THEME_LIGHT,
  ensureEChartsThemesRegistered,
} from './echartsTheme';

export interface EChartBoxProps {
  option: Record<string, unknown> | null | undefined;
  height?: number;
  emptyText?: string;
  className?: string;
}

function isEmptyOption(option: Record<string, unknown> | null | undefined): boolean {
  if (!option || typeof option !== 'object') return true;
  const keys = Object.keys(option);
  if (keys.length === 0) return true;
  if ('series' in option) {
    const series = option.series;
    if (Array.isArray(series) && series.length === 0) return true;
  }
  return false;
}

export function EChartBox({
  option,
  height = 280,
  emptyText = '当前数据集暂不支持该图表或暂无数据',
  className,
}: EChartBoxProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const { theme } = useTheme();
  const isEmpty = isEmptyOption(option);

  useEffect(() => {
    if (isEmpty || !containerRef.current) return;
    ensureEChartsThemesRegistered();
    const themeName = theme === 'dark' ? ECHARTS_THEME_DARK : ECHARTS_THEME_LIGHT;
    const chart = echarts.init(containerRef.current, themeName);
    chart.setOption(option as echarts.EChartsOption, true);

    const observer = new ResizeObserver(() => {
      chart.resize();
    });
    observer.observe(containerRef.current);

    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [option, theme, isEmpty]);

  if (isEmpty) {
    return (
      <div
        style={{ height }}
        className={cn(
          'flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-[var(--border-subtle)] bg-[var(--bg-elevated)]/40 px-4 text-center text-xs text-[var(--text-muted)]',
          className
        )}
      >
        <BarChart3 className="h-5 w-5 opacity-60" />
        <span>{emptyText}</span>
      </div>
    );
  }

  return <div ref={containerRef} style={{ width: '100%', height }} className={className} />;
}
