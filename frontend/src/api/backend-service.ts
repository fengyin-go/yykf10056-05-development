import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

/** 称重联批量结清：按车各田提交实称重量，返回逐田可办或等待的凭据。 */
export async function settleWeighBatch(payload: {
  车辆编号: string
  趟次?: string
  田块: { 田块编号: string; 趟次?: string; 实称重量公斤?: string | number }[]
  操作人?: string
  备注说明?: string
}): Promise<Record<string, unknown>> {
  const response = await request('/api/business/weigh-settle', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  if (!response.ok) throw new Error('批量结清提交失败')
  return response.json()
}

/** 称重联同车分田账本 */
export async function loadWeighLedger(truck: string, trip?: string): Promise<Record<string, unknown>> {
  const query = new URLSearchParams({ truck })
  if (trip) query.set('trip', trip)
  const response = await request(`/api/business/weigh-ledger?${query}`)
  if (!response.ok) throw new Error('称重账本读取失败')
  return response.json()
}

/** 收获安排凭实收结清联核验 */
export async function loadHarvestSettlement(harvestId: number): Promise<Record<string, unknown>> {
  const response = await request(`/api/business/harvest-settlement/${harvestId}`)
  if (!response.ok) throw new Error('实收结清联读取失败')
  return response.json()
}

/** 跨模块业务 API */
export async function fetchBusinessApi(endpoint: string): Promise<Record<string, unknown>> {
  const response = await request(`/api/business/${endpoint}`)
  if (!response.ok) throw new Error('跨模块数据加载失败')
  return response.json()
}

/** 跨模块路由映射：当前页面关联哪些跨模块接口 */
export const CROSS_MODULE_MAP: Record<string, Array<{ label: string; endpoint: string }>> = {
  field: [
    { label: '土壤检测匹配', endpoint: 'field-soil' },
    { label: '灌溉水源匹配', endpoint: 'field-water' },
  ],
  seed: [
    { label: '种植计划关联', endpoint: 'seed-seaplan' },
  ],
  fertilize: [
    { label: '肥力质检建议', endpoint: 'fertilize-quality' },
  ],
  pesticide: [
    { label: '药残检测建议', endpoint: 'pesticide-quality' },
  ],
  harvest: [
    { label: '仓储入库建议', endpoint: 'harvest-storage' },
    { label: '实收结清联', endpoint: 'harvest-settlement' },
    { label: '收尾核验', endpoint: 'harvest-completion' },
  ],
  weighslip: [
    { label: '同车分田账本', endpoint: 'weigh-ledger' },
  ],
  settlement: [
    { label: '称重联原始凭据', endpoint: 'weigh-slip' },
  ],
  drying: [
    { label: '水分质检建议', endpoint: 'drying-quality' },
  ],
  task: [
    { label: '农机调配匹配', endpoint: 'task-machine' },
  ],
  change: [
    { label: '计划阻塞检查', endpoint: 'change-hold-plan' },
  ],
  progress: [
    { label: '全模块看板', endpoint: 'progress-dashboard' },
  ],
  handover: [
    { label: '未完成项冻结', endpoint: 'handover-freeze' },
    { label: '计划阻塞检查', endpoint: 'change-hold-plan' },
  ],
  seasonplan: [
    { label: '计划阻塞检查', endpoint: 'change-hold-plan' },
    { label: '全模块看板', endpoint: 'progress-dashboard' },
  ],
}
