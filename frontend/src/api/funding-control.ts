import { request } from './client'

export type ControlRow = Record<string, any>

export type ControlState = {
  rounds: ControlRow[]
  vouchers: ControlRow[]
  requests: ControlRow[]
  receipts: ControlRow[]
  procurements: ControlRow[]
  review_approvals: ControlRow[]
  summary: Record<string, number>
}

export type ControlAction = {
  ok: boolean
  message: string
  entry?: ControlRow | null
  [key: string]: any
}

const BASE = '/api/funding-control'

async function postControl<T = ControlAction>(path: string, body: Record<string, any> = {}): Promise<T> {
  const response = await request(`${BASE}${path}`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  const data = (await response.json()) as T & { detail?: string }
  if (!response.ok) {
    throw new Error(data.detail || `接口返回 ${response.status}`)
  }
  return data
}

export async function loadControlState(): Promise<ControlState> {
  const response = await request(`${BASE}/state`)
  if (!response.ok) throw new Error('代办核拨工作台读取失败')
  return (await response.json()) as ControlState
}

export const seedScenario = () => postControl('/scenario/seed')
export const createRound = (values: Record<string, any>) => postControl('/rounds', values)
export const createVoucher = (values: Record<string, any>) => postControl('/vouchers', values)
export const revokeVoucher = (id: number | string, reason: string) =>
  postControl(`/vouchers/${encodeURIComponent(String(id))}/revoke`, { reason })
export const createRequest = (values: Record<string, any>) => postControl('/requests', values)
export const allocateFunding = (values: Record<string, any>) => postControl('/allocate', values)
export const createProcurement = (values: Record<string, any>) => postControl('/procurements', values)
export const rolloverRound = (roundId: number | string) =>
  postControl('/rounds/rollover', { round_id: roundId })

export async function reconcileVoucher(id: number | string): Promise<ControlAction> {
  const response = await request(`${BASE}/vouchers/${encodeURIComponent(String(id))}/reconciliation`)
  return (await response.json()) as ControlAction
}
