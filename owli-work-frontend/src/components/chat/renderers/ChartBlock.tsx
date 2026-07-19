/**
 * ECharts 数据图表组件：支持 17 种图表类型。
 */
import { useEffect, useRef, useState } from 'react'
import * as echarts from 'echarts/core'
import {
  BarChart, LineChart, PieChart, ScatterChart, RadarChart,
  FunnelChart, GaugeChart, TreemapChart, HeatmapChart, SunburstChart, CandlestickChart,
  BoxplotChart, PictorialBarChart, SankeyChart, TreeChart, GraphChart,
} from 'echarts/charts'
import {
  TitleComponent, TooltipComponent, LegendComponent,
  GridComponent, RadarComponent, VisualMapComponent,
  CalendarComponent,
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { BarChart3, Code } from 'lucide-react'
import { hljs, CHART_PALETTE } from './shared'

echarts.use([
  BarChart, LineChart, PieChart, ScatterChart, RadarChart,
  FunnelChart, GaugeChart, TreemapChart, HeatmapChart, SunburstChart, CandlestickChart,
  BoxplotChart, PictorialBarChart, SankeyChart, TreeChart, GraphChart,
  TitleComponent, TooltipComponent, LegendComponent, GridComponent, RadarComponent,
  VisualMapComponent, CalendarComponent,
  CanvasRenderer,
])

type ChartView = 'preview' | 'code'

interface ChartConfig {
  type: 'bar' | 'line' | 'pie' | 'scatter' | 'radar' | 'area'
    | 'funnel' | 'gauge' | 'treemap' | 'heatmap' | 'sunburst' | 'candlestick'
    | 'boxplot' | 'pictorialBar' | 'sankey' | 'tree' | 'graph'
  title?: string
  xAxis?: string[]
  yAxis?: string[]
  series: Array<{
    name?: string
    data: unknown[]
    children?: unknown[]
    value?: number
    links?: Array<{ source: string; target: string; value?: number }>
    nodes?: Array<{ name: string; value?: number; symbolSize?: number }>
  }>
  legend?: boolean
  smooth?: boolean
  stack?: boolean
  min?: number
  max?: number
  unit?: string
  orient?: string
  shape?: string
  layout?: string
  roam?: boolean
  edgeLabel?: boolean
  symbolSize?: number
}

/** Chart.js 兼容格式：{ type, data: { labels, datasets: [{ label, data }] }, options } */
interface ChartJsConfig {
  data?: { labels?: string[]; datasets?: Array<{ label?: string; data?: unknown[] }> }
  options?: { title?: string | { text?: string }; plugins?: { title?: { text?: string } } }
}

/**
 * 归一化图表配置：兼容 Chart.js 格式。
 * ECharts 原生格式（含顶层 series）直接返回；
 * Chart.js 格式（含 data.datasets）转换为 ECharts ChartConfig。
 */
function normalizeChartConfig(raw: unknown): ChartConfig {
  const obj = (raw ?? {}) as Record<string, unknown>
  // 已是 ECharts 原生格式
  if (Array.isArray(obj.series)) return obj as unknown as ChartConfig

  // Chart.js 格式：含 data.datasets
  const data = obj.data as ChartJsConfig['data'] | undefined
  if (data && Array.isArray(data.datasets)) {
    const typeMap: Record<string, ChartConfig['type']> = {
      doughnut: 'pie', pie: 'pie', polararea: 'pie',
      bar: 'bar', horizontalbar: 'bar', line: 'line',
      radar: 'radar', scatter: 'scatter', bubble: 'scatter',
    }
    const cjType = String(obj.type ?? 'bar').toLowerCase()
    const options = obj.options as ChartJsConfig['options'] | undefined
    const title = typeof options?.title === 'string'
      ? options.title
      : options?.title?.text ?? options?.plugins?.title?.text ?? (obj.title as string | undefined)
    return {
      type: typeMap[cjType] ?? 'bar',
      title,
      xAxis: data.labels ?? [],
      series: data.datasets.map((ds, i) => ({
        name: ds.label ?? `系列${i + 1}`,
        data: (ds.data ?? []) as unknown[],
      })),
    }
  }

  return obj as unknown as ChartConfig
}

function buildOption(cfg: ChartConfig): echarts.EChartsCoreOption {
  const type = cfg.type === 'area' ? 'line' : cfg.type
  const colors = CHART_PALETTE

  // 饼图
  if (type === 'pie') {
    const data = (cfg.series[0]?.data ?? []).map((v, i) => ({
      name: cfg.xAxis?.[i] ?? cfg.series[0]?.name ?? `项${i + 1}`,
      value: typeof v === 'number' ? v : 0,
    }))
    return {
      color: colors,
      title: cfg.title ? { text: cfg.title, left: 'center', textStyle: { fontSize: 14, fontWeight: 600, color: '#1e293b' } } : undefined,
      tooltip: { trigger: 'item', formatter: '{b}: {c} ({d}%)' },
      legend: cfg.legend !== false ? { bottom: 8, textStyle: { fontSize: 12 } } : undefined,
      series: [{ type: 'pie', radius: ['35%', '65%'], center: ['50%', '50%'], data, label: { show: true, fontSize: 11 }, emphasis: { itemStyle: { shadowBlur: 10, shadowColor: 'rgba(0,0,0,0.15)' } } }],
    }
  }

  // 雷达图
  if (type === 'radar') {
    const indicator = (cfg.xAxis ?? []).map((name) => ({ name, max: Math.max(...cfg.series.flatMap((s) => s.data as number[])) * 1.2 || 100 }))
    return {
      color: colors,
      title: cfg.title ? { text: cfg.title, left: 'center', textStyle: { fontSize: 14, fontWeight: 600, color: '#1e293b' } } : undefined,
      tooltip: { trigger: 'item' },
      legend: cfg.legend !== false ? { bottom: 8, textStyle: { fontSize: 12 } } : undefined,
      radar: { indicator, radius: '60%' },
      series: [{ type: 'radar', data: cfg.series.map((s, i) => ({ name: s.name || `系列${i + 1}`, value: s.data })) }],
    }
  }

  // 散点图
  if (type === 'scatter') {
    return {
      color: colors,
      title: cfg.title ? { text: cfg.title, left: 'center', textStyle: { fontSize: 14, fontWeight: 600, color: '#1e293b' } } : undefined,
      tooltip: { trigger: 'item' },
      legend: cfg.legend !== false && cfg.series.length > 1 ? { bottom: 8, textStyle: { fontSize: 12 } } : undefined,
      xAxis: { type: 'value', splitLine: { lineStyle: { color: '#e2e8f0' } }, axisLine: { lineStyle: { color: '#94a3b8' } } },
      yAxis: { type: 'value', splitLine: { lineStyle: { color: '#e2e8f0' } }, axisLine: { lineStyle: { color: '#94a3b8' } } },
      grid: { left: 50, right: 20, top: cfg.title ? 40 : 20, bottom: cfg.legend !== false && cfg.series.length > 1 ? 50 : 30 },
      series: cfg.series.map((s, i) => ({
        name: s.name || `系列${i + 1}`,
        type: 'scatter',
        symbolSize: 10,
        data: s.data as Array<[number, number]>,
      })),
    }
  }

  // 漏斗图
  if (type === 'funnel') {
    const data = (cfg.series[0]?.data ?? []).map((v, i) => ({
      name: cfg.xAxis?.[i] ?? `项${i + 1}`,
      value: typeof v === 'number' ? v : 0,
    }))
    return {
      color: colors,
      title: cfg.title ? { text: cfg.title, left: 'center', textStyle: { fontSize: 14, fontWeight: 600, color: '#1e293b' } } : undefined,
      tooltip: { trigger: 'item', formatter: '{b}: {c}' },
      legend: cfg.legend !== false ? { bottom: 8, textStyle: { fontSize: 12 } } : undefined,
      series: [{
        type: 'funnel', left: '15%', right: '15%', top: cfg.title ? 50 : 20, bottom: cfg.legend !== false ? 50 : 20,
        min: cfg.min ?? 0, max: cfg.max ?? Math.max(...data.map((d) => d.value)) * 1.1,
        sort: 'descending', gap: 2,
        label: { show: true, position: 'inside', fontSize: 12, color: '#fff' },
        itemStyle: { borderWidth: 0 },
        data,
      }],
    }
  }

  // 仪表盘
  if (type === 'gauge') {
    const val = typeof cfg.series[0]?.data?.[0] === 'number'
      ? cfg.series[0].data[0] as number
      : (cfg.series[0]?.value ?? 0)
    return {
      color: colors,
      title: cfg.title ? { text: cfg.title, left: 'center', top: 10, textStyle: { fontSize: 14, fontWeight: 600, color: '#1e293b' } } : undefined,
      tooltip: { formatter: `{b}: ${val}${cfg.unit || '%'}` },
      series: [{
        type: 'gauge',
        radius: '85%',
        min: cfg.min ?? 0,
        max: cfg.max ?? 100,
        progress: { show: true, width: 14, roundCap: true },
        axisLine: { lineStyle: { width: 14, color: [[1, '#e2e8f0']] } },
        axisTick: { show: false },
        splitLine: { length: 8, lineStyle: { width: 2, color: '#94a3b8' } },
        axisLabel: { distance: 20, fontSize: 11, color: '#64748b' },
        pointer: { width: 4, length: '60%' },
        anchor: { show: true, size: 12, itemStyle: { borderWidth: 2, borderColor: colors[0] } },
        detail: {
          valueAnimation: true, fontSize: 24, fontWeight: 700, color: '#1e293b',
          offsetCenter: [0, '70%'],
          formatter: `${val}${cfg.unit || '%'}`,
        },
        data: [{ value: val, name: cfg.series[0]?.name || '' }],
      }],
    }
  }

  // 矩形树图
  if (type === 'treemap') {
    const buildTreemapData = (items: unknown[]): Array<{ name: string; value?: number; children?: unknown[] }> => {
      if (!Array.isArray(items)) return []
      return items.map((item) => {
        if (typeof item === 'object' && item !== null) {
          const obj = item as Record<string, unknown>
          return {
            name: String(obj.name ?? ''),
            value: typeof obj.value === 'number' ? obj.value : undefined,
            children: obj.children ? buildTreemapData(obj.children as unknown[]) : undefined,
          }
        }
        return { name: String(item), value: 1 }
      })
    }
    return {
      color: colors,
      title: cfg.title ? { text: cfg.title, left: 'center', textStyle: { fontSize: 14, fontWeight: 600, color: '#1e293b' } } : undefined,
      tooltip: { trigger: 'item', formatter: '{b}: {c}' },
      series: [{
        type: 'treemap',
        top: cfg.title ? 40 : 10,
        breadcrumb: { show: false },
        label: { show: true, fontSize: 12, color: '#fff', formatter: '{b}\n{c}' },
        itemStyle: { borderColor: '#1e293b', borderWidth: 1, gapWidth: 1 },
        levels: [
          { itemStyle: { borderWidth: 2, borderColor: '#334155', gapWidth: 2 }, upperLabel: { show: false } },
          { colorSaturation: [0.35, 0.5], itemStyle: { borderColorSaturation: 0.6, gapWidth: 1, borderWidth: 1 } },
        ],
        data: buildTreemapData(cfg.series[0]?.children ?? cfg.series[0]?.data ?? []),
      }],
    }
  }

  // 旭日图
  if (type === 'sunburst') {
    const buildSunburstData = (items: unknown[]): Array<{ name: string; value?: number; children?: unknown[] }> => {
      if (!Array.isArray(items)) return []
      return items.map((item) => {
        if (typeof item === 'object' && item !== null) {
          const obj = item as Record<string, unknown>
          return {
            name: String(obj.name ?? ''),
            value: typeof obj.value === 'number' ? obj.value : undefined,
            children: obj.children ? buildSunburstData(obj.children as unknown[]) : undefined,
          }
        }
        return { name: String(item), value: 1 }
      })
    }
    return {
      color: colors,
      title: cfg.title ? { text: cfg.title, left: 'center', textStyle: { fontSize: 14, fontWeight: 600, color: '#1e293b' } } : undefined,
      tooltip: { trigger: 'item', formatter: '{b}: {c}' },
      series: [{
        type: 'sunburst',
        radius: ['15%', '85%'],
        top: cfg.title ? 40 : 10,
        label: { fontSize: 11, color: '#1e293b', minAngle: 15 },
        itemStyle: { borderColor: '#1e293b', borderWidth: 1, borderRadius: 2 },
        emphasis: { itemStyle: { shadowBlur: 10, shadowColor: 'rgba(0,0,0,0.2)' } },
        data: buildSunburstData(cfg.series[0]?.children ?? cfg.series[0]?.data ?? []),
      }],
    }
  }

  // 热力图
  if (type === 'heatmap') {
    const xData = cfg.xAxis ?? []
    const yData = cfg.yAxis ?? []
    const heatData = cfg.series[0]?.data ?? []
    const allValues = heatData.map((d) => (Array.isArray(d) ? d[2] : 0)) as number[]
    const minVal = cfg.min ?? Math.min(...allValues)
    const maxVal = cfg.max ?? Math.max(...allValues)
    return {
      color: colors,
      title: cfg.title ? { text: cfg.title, left: 'center', textStyle: { fontSize: 14, fontWeight: 600, color: '#1e293b' } } : undefined,
      tooltip: { position: 'top', formatter: (p: unknown) => { const d = (p as { data: number[] }).data; return `${xData[d[0]] ?? d[0]} / ${yData[d[1]] ?? d[1]}: ${d[2]}` } },
      xAxis: { type: 'category', data: xData, axisLine: { lineStyle: { color: '#94a3b8' } }, axisLabel: { color: '#475569', fontSize: 11 }, splitArea: { show: true } },
      yAxis: { type: 'category', data: yData, axisLine: { lineStyle: { color: '#94a3b8' } }, axisLabel: { color: '#475569', fontSize: 11 }, splitArea: { show: true } },
      visualMap: {
        min: minVal, max: maxVal, calculable: true,
        orient: 'horizontal', left: 'center', bottom: 8,
        inRange: { color: ['#dbeafe', '#3b82f6', '#1e3a5f'] },
        textStyle: { fontSize: 11 },
      },
      grid: { left: 60, right: 20, top: cfg.title ? 45 : 20, bottom: 60 },
      series: [{ type: 'heatmap', data: heatData as number[][], label: { show: true, fontSize: 11 }, emphasis: { itemStyle: { shadowBlur: 10, shadowColor: 'rgba(0,0,0,0.2)' } } }],
    }
  }

  // K线图
  if (type === 'candlestick') {
    const candleData = cfg.series[0]?.data ?? []
    return {
      color: colors,
      title: cfg.title ? { text: cfg.title, left: 'center', textStyle: { fontSize: 14, fontWeight: 600, color: '#1e293b' } } : undefined,
      tooltip: { trigger: 'axis', axisPointer: { type: 'cross' } },
      xAxis: {
        type: 'category',
        data: cfg.xAxis ?? candleData.map((_, i) => `${i + 1}`),
        axisLine: { lineStyle: { color: '#94a3b8' } },
        axisLabel: { color: '#475569', fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        scale: true,
        splitLine: { lineStyle: { color: '#e2e8f0' } },
        axisLine: { show: false },
        axisLabel: { color: '#475569', fontSize: 11 },
      },
      grid: { left: 55, right: 20, top: cfg.title ? 40 : 20, bottom: 30 },
      series: [{
        type: 'candlestick',
        data: candleData,
        itemStyle: {
          color: '#ef4444', color0: '#22c55e',
          borderColor: '#ef4444', borderColor0: '#22c55e',
        },
      }],
    }
  }

  // 箱线图
  if (type === 'boxplot') {
    const boxData = cfg.series[0]?.data ?? []
    return {
      color: colors,
      title: cfg.title ? { text: cfg.title, left: 'center', textStyle: { fontSize: 14, fontWeight: 600, color: '#1e293b' } } : undefined,
      tooltip: { trigger: 'item', formatter: (p: unknown) => { const d = (p as { data: number[] }).data; return `最小: ${d[1]}<br/>Q1: ${d[2]}<br/>中位数: ${d[3]}<br/>Q3: ${d[4]}<br/>最大: ${d[5]}` } },
      xAxis: {
        type: 'category',
        data: cfg.xAxis ?? boxData.map((_, i) => `${i + 1}`),
        axisLine: { lineStyle: { color: '#94a3b8' } },
        axisLabel: { color: '#475569', fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        scale: true,
        splitLine: { lineStyle: { color: '#e2e8f0' } },
        axisLine: { show: false },
        axisLabel: { color: '#475569', fontSize: 11 },
      },
      grid: { left: 55, right: 20, top: cfg.title ? 40 : 20, bottom: 30 },
      series: [{
        type: 'boxplot',
        data: boxData,
        itemStyle: { color: '#fff', borderColor: colors[0], borderWidth: 2 },
        emphasis: { itemStyle: { shadowBlur: 10, shadowColor: 'rgba(0,0,0,0.15)' } },
      }],
    }
  }

  // 象形柱图
  if (type === 'pictorialBar') {
    const maxVal = Math.max(...(cfg.series[0]?.data as number[] ?? [100]))
    return {
      color: colors,
      title: cfg.title ? { text: cfg.title, left: 'center', textStyle: { fontSize: 14, fontWeight: 600, color: '#1e293b' } } : undefined,
      tooltip: { trigger: 'axis' },
      legend: cfg.legend !== false && cfg.series.length > 1 ? { bottom: 8, textStyle: { fontSize: 12 } } : undefined,
      xAxis: {
        type: 'category',
        data: cfg.xAxis ?? (cfg.series[0]?.data as number[] ?? []).map((_, i) => `${i + 1}`),
        axisLine: { lineStyle: { color: '#94a3b8' } },
        axisLabel: { color: '#475569', fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        max: maxVal * 1.2,
        splitLine: { lineStyle: { color: '#e2e8f0' } },
        axisLine: { show: false },
        axisLabel: { color: '#475569', fontSize: 11 },
      },
      grid: { left: 50, right: 20, top: cfg.title ? 40 : 20, bottom: cfg.legend !== false && cfg.series.length > 1 ? 50 : 30 },
      series: cfg.series.map((s, i) => ({
        name: s.name || `系列${i + 1}`,
        type: 'pictorialBar',
        barCategoryGap: '40%',
        symbol: cfg.shape || 'roundRect',
        barWidth: '50%',
        symbolRepeat: false,
        symbolClip: true,
        symbolPosition: 'start',
        symbolSize: ['100%', '100%'],
        data: s.data,
        itemStyle: { color: colors[i % colors.length] },
        emphasis: { itemStyle: { color: colors[(i + 1) % colors.length] } },
      })),
    }
  }

  // 桑基图
  if (type === 'sankey') {
    const nodes = cfg.series[0]?.nodes ?? []
    const links = cfg.series[0]?.links ?? []
    // DAG 循环检测
    const adj = new Map<string, Set<string>>()
    for (const l of links as Array<{ source: string; target: string; value?: number }>) {
      if (!adj.has(l.source)) adj.set(l.source, new Set())
      adj.get(l.source)!.add(l.target)
    }
    const visited = new Set<string>()
    const stack = new Set<string>()
    const hasCycle = (node: string): boolean => {
      if (stack.has(node)) return true
      if (visited.has(node)) return false
      visited.add(node)
      stack.add(node)
      for (const next of adj.get(node) ?? []) { if (hasCycle(next)) return true }
      stack.delete(node)
      return false
    }
    for (const n of nodes as Array<{ name: string }>) {
      if (hasCycle(n.name)) throw new Error('桑基图数据存在循环（DAG 要求单向流动，不能有 A→B→A 的回流）')
    }
    return {
      color: colors,
      title: cfg.title ? { text: cfg.title, left: 'center', textStyle: { fontSize: 14, fontWeight: 600, color: '#1e293b' } } : undefined,
      tooltip: { trigger: 'item', formatter: (p: unknown) => { const d = p as { dataType?: string; name?: string; data?: { source?: string; target?: string; value?: number } }; return d.dataType === 'edge' ? `${d.data?.source} → ${d.data?.target}: ${d.data?.value}` : `${d.name}` } },
      series: [{
        type: 'sankey',
        top: cfg.title ? 40 : 10,
        bottom: 20,
        left: 30,
        right: 30,
        orient: (cfg.orient as 'horizontal' | 'vertical') || 'horizontal',
        layoutIterations: 32,
        nodeAlign: 'justify',
        nodeWidth: 20,
        nodeGap: 12,
        label: { show: true, fontSize: 12, color: '#1e293b' },
        lineStyle: { color: 'gradient', opacity: 0.4, curveness: 0.5 },
        emphasis: { focus: 'adjacency', lineStyle: { opacity: 0.6 } },
        data: nodes.map((n: { name: string; value?: number }) => ({ name: n.name, value: n.value })),
        links: links.map((l: { source: string; target: string; value?: number }) => ({ source: l.source, target: l.target, value: l.value ?? 0 })),
      }],
    }
  }

  // 树图
  if (type === 'tree') {
    const buildTreeData = (items: unknown[]): Array<{ name: string; value?: number; children?: unknown[] }> => {
      if (!Array.isArray(items)) return []
      return items.map((item) => {
        if (typeof item === 'object' && item !== null) {
          const obj = item as Record<string, unknown>
          return {
            name: String(obj.name ?? ''),
            value: typeof obj.value === 'number' ? obj.value : undefined,
            children: obj.children ? buildTreeData(obj.children as unknown[]) : undefined,
          }
        }
        return { name: String(item), value: 1 }
      })
    }
    return {
      color: colors,
      title: cfg.title ? { text: cfg.title, left: 'center', textStyle: { fontSize: 14, fontWeight: 600, color: '#1e293b' } } : undefined,
      tooltip: { trigger: 'item', formatter: '{b}' },
      series: [{
        type: 'tree',
        top: cfg.title ? 40 : 10,
        bottom: 20,
        left: 60,
        right: 60,
        orient: (cfg.orient as 'horizontal' | 'vertical') || 'horizontal',
        symbol: 'circle',
        symbolSize: 8,
        initialTreeDepth: 3,
        label: { position: 'left', verticalAlign: 'middle', align: 'right', fontSize: 12, color: '#1e293b' },
        leaves: { label: { position: 'right', verticalAlign: 'middle', align: 'left' } },
        expandAndCollapse: true,
        animationDuration: 550,
        animationDurationUpdate: 750,
        emphasis: { focus: 'descendant' },
        data: buildTreeData(cfg.series[0]?.children ?? cfg.series[0]?.data ?? []),
      }],
    }
  }

  // 关系图
  if (type === 'graph') {
    const nodes = cfg.series[0]?.nodes ?? []
    const links = cfg.series[0]?.links ?? []
    return {
      color: colors,
      title: cfg.title ? { text: cfg.title, left: 'center', textStyle: { fontSize: 14, fontWeight: 600, color: '#1e293b' } } : undefined,
      tooltip: { trigger: 'item' },
      legend: cfg.legend !== false && cfg.series.length > 1 ? { bottom: 8, textStyle: { fontSize: 12 } } : undefined,
      series: [{
        type: 'graph',
        top: cfg.title ? 40 : 10,
        bottom: 20,
        layout: (cfg.layout as 'force' | 'circular' | 'none') || 'force',
        roam: cfg.roam !== false,
        draggable: true,
        symbolSize: cfg.symbolSize || 40,
        label: { show: true, fontSize: 11, color: '#fff' },
        edgeLabel: cfg.edgeLabel ? { show: true, fontSize: 10, formatter: (p: unknown) => (p as { data?: { value?: number } }).data?.value ?? '' } : undefined,
        force: cfg.layout !== 'circular' ? { repulsion: 300, edgeLength: [80, 200], gravity: 0.1 } : undefined,
        emphasis: { focus: 'adjacency', lineStyle: { width: 3 } },
        lineStyle: { color: 'source', curveness: 0.2, opacity: 0.6 },
        categories: cfg.series.length > 1 ? cfg.series.map((s, i) => ({ name: s.name || `分类${i + 1}` })) : undefined,
        data: nodes.map((n: { name: string; value?: number; symbolSize?: number }, i: number) => ({
          name: n.name,
          value: n.value,
          symbolSize: n.symbolSize,
          category: cfg.series.length > 1 ? i % cfg.series.length : undefined,
        })),
        links: links.map((l: { source: string; target: string; value?: number }) => ({ source: l.source, target: l.target, value: l.value })),
      }],
    }
  }

  // 柱状图 / 折线图 / 面积图
  const isArea = cfg.type === 'area'
  return {
    color: colors,
    title: cfg.title ? { text: cfg.title, left: 'center', textStyle: { fontSize: 14, fontWeight: 600, color: '#1e293b' } } : undefined,
    tooltip: { trigger: 'axis' },
    legend: cfg.legend !== false && cfg.series.length > 1 ? { bottom: 8, textStyle: { fontSize: 12 } } : undefined,
    xAxis: {
      type: 'category',
      data: cfg.xAxis ?? cfg.series[0]?.data?.map((_, i) => `${i + 1}`),
      axisLine: { lineStyle: { color: '#94a3b8' } },
      axisLabel: { color: '#475569', fontSize: 11 },
    },
    yAxis: {
      type: 'value',
      splitLine: { lineStyle: { color: '#e2e8f0' } },
      axisLine: { show: false },
      axisLabel: { color: '#475569', fontSize: 11 },
    },
    grid: { left: 50, right: 20, top: cfg.title ? 40 : 20, bottom: cfg.legend !== false && cfg.series.length > 1 ? 50 : 30 },
    series: cfg.series.map((s, i) => ({
      name: s.name || `系列${i + 1}`,
      type: type as 'bar' | 'line',
      data: s.data,
      smooth: cfg.smooth !== false && type === 'line',
      stack: cfg.stack ? 'total' : undefined,
      areaStyle: isArea ? { opacity: 0.15 } : undefined,
      itemStyle: type === 'bar' ? { borderRadius: [4, 4, 0, 0] } : undefined,
    })),
  }
}

export function ChartBlock({ code }: { code: string }) {
  const chartRef = useRef<HTMLDivElement>(null)
  const codeRef = useRef<HTMLElement>(null)
  const [error, setError] = useState<string>('')
  const [view, setView] = useState<ChartView>('preview')
  const [config, setConfig] = useState<ChartConfig | null>(null)

  // 解析 JSON
  useEffect(() => {
    try {
      const parsed = normalizeChartConfig(JSON.parse(code))
      if (!parsed.type || !parsed.series) throw new Error('缺少 type 或 series 字段')
      setConfig(parsed)
      setError('')
    } catch (e) {
      setError(String(e instanceof Error ? e.message : e))
    }
  }, [code])

  // 渲染图表
  useEffect(() => {
    if (!chartRef.current || !config) return
    const chart = echarts.init(chartRef.current)
    const onResize = () => chart.resize()
    window.addEventListener('resize', onResize)
    try {
      chart.setOption(buildOption(config))
    } catch (e) {
      setError(String(e instanceof Error ? e.message : e))
    }
    // 确保卸载时正确清理：移除监听器 + 销毁图表实例
    return () => {
      window.removeEventListener('resize', onResize)
      chart.dispose()
    }
  }, [config])

  // 代码视图时高亮
  useEffect(() => {
    if (view === 'code' && codeRef.current) {
      try { hljs.highlightElement(codeRef.current) } catch { /* ignore */ }
    }
  }, [view])

  if (error) {
    return (
      <div className="chart-block chart-error-block">
        <div className="chart-toolbar">
          <span className="chart-label">Chart</span>
          <span className="chart-error-label">解析失败</span>
        </div>
        <pre className="chart-error">
          <code>{code}</code>
          <div className="chart-error-msg">{error}</div>
        </pre>
      </div>
    )
  }

  return (
    <div className="chart-block">
      <div className="chart-toolbar">
        <span className="chart-label">Chart</span>
        <div className="chart-view-toggle">
          <button
            className={`chart-view-btn${view === 'preview' ? ' active' : ''}`}
            onClick={() => setView('preview')}
            title="查看图表"
          >
            <BarChart3 size={14} />
            <span>图表</span>
          </button>
          <button
            className={`chart-view-btn${view === 'code' ? ' active' : ''}`}
            onClick={() => setView('code')}
            title="查看数据"
          >
            <Code size={14} />
            <span>数据</span>
          </button>
        </div>
      </div>
      {view === 'preview' ? (
        <div ref={chartRef} className="chart-canvas" />
      ) : (
        <div className="chart-code-view">
          <pre>
            <code ref={codeRef} className="language-json">{code}</code>
          </pre>
        </div>
      )}
    </div>
  )
}
