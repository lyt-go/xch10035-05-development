/** 苗批分批移栽核销接口封装（繁殖培育扩展视图）。 */
import { request } from './client'

// 台账结构随领域服务演进，视图内以宽松记录类型承接，字段均来自后端契约。
export type WoRecord = Record<string, any>

async function getJson<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) throw new Error(`接口返回 ${response.status}，数据未更新`)
  return (await response.json()) as T
}

async function postJson<T>(path: string, body: unknown = {}): Promise<T> {
  const response = await request(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!response.ok) throw new Error(`接口返回 ${response.status}，操作未完成`)
  return (await response.json()) as T
}

const BASE = '/api/propagation/writeoff'

export const writeoffApi = {
  view: () => getJson<WoRecord>(`${BASE}/view`),
  createBatch: (body: Record<string, unknown>) => postJson<WoRecord>(`${BASE}/batches`, body),
  batchDetail: (batchNo: string) =>
    getJson<WoRecord>(`${BASE}/batches/${encodeURIComponent(batchNo)}`),
  recount: (batchNo: string, body: { survival: number; reason?: string; operator?: string }) =>
    postJson<WoRecord>(`${BASE}/batches/${encodeURIComponent(batchNo)}/recount`, body),
  generateSheet: (batchNo: string) =>
    postJson<WoRecord>(`${BASE}/batches/${encodeURIComponent(batchNo)}/sheet/generate`),
  confirmReplant: (batchNo: string, body: Record<string, unknown>) =>
    postJson<WoRecord>(`${BASE}/batches/${encodeURIComponent(batchNo)}/confirm-replant`, body),

  createClaim: (body: Record<string, unknown>) => postJson<WoRecord>(`${BASE}/claims`, body),
  qualifyClaim: (claimId: number, body: Record<string, unknown> = {}) =>
    postJson<WoRecord>(`${BASE}/claims/${claimId}/qualify`, body),
  selectQty: (claimId: number, qty: number) =>
    postJson<WoRecord>(`${BASE}/claims/${claimId}/select`, { qty }),
  notifyLoaders: (claimId: number, note?: string) =>
    postJson<WoRecord>(`${BASE}/claims/${claimId}/notify-loaders`, { note }),
  submitRemainder: (claimId: number, qty?: number) =>
    postJson<WoRecord>(`${BASE}/claims/${claimId}/remainder`, qty ? { qty } : {}),
  confirmPickup: (claimId: number, body: { actual_qty: number; confirmed_by?: string; note?: string }) =>
    postJson<WoRecord>(`${BASE}/claims/${claimId}/confirm-pickup`, body),
  voidReceipt: (receiptId: number, reason?: string) =>
    postJson<WoRecord>(`${BASE}/receipts/${receiptId}/void`, { reason }),

  verifyArchive: (archiveNo: string) =>
    postJson<WoRecord>(`${BASE}/archives/${encodeURIComponent(archiveNo)}/verify`),
  adjustDeclared: (archiveNo: string, qty: number) =>
    postJson<WoRecord>(`${BASE}/archives/${encodeURIComponent(archiveNo)}/adjust-declared`, { qty }),
  submitArchive: (archiveNo: string) =>
    postJson<WoRecord>(`${BASE}/archives/${encodeURIComponent(archiveNo)}/submit`),
  approveArchive: (archiveNo: string, reviewer?: string) =>
    postJson<WoRecord>(`${BASE}/archives/${encodeURIComponent(archiveNo)}/approve`, { reviewer }),

  reset: () => postJson<WoRecord>(`${BASE}/reset`),
}
