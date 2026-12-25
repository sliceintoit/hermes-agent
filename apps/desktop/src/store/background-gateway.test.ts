import { expect, it, vi } from 'vitest'
import { ensureGatewayForProfile, pruneSecondaryGateways, closeSecondaryGateways } from './gateway'

const sockets = vi.hoisted(() => new Map<string, any>())
vi.mock('@/store/session', () => ({ setGatewayState: vi.fn() }))
vi.mock('@/lib/gateway-ws-url', () => ({ resolveGatewayWsUrl: (_: unknown, p: string) => p }))
vi.mock('@/hermes', () => ({ HermesGateway: class {
  event: any
  state: any
  onEvent(fn: unknown) { this.event = fn; return vi.fn() }
  onState(fn: unknown) { this.state = fn; return vi.fn() }
  connect(p: string) { sockets.set(p, this); this.state('open') }
  close = vi.fn()
  request = vi.fn().mockResolvedValue({ running: true })
} }))

it('expires an unreachable background socket without pruning it on transient loss', async () => {
  vi.useFakeTimers()
  vi.stubGlobal('hermesDesktop', { getConnection: async (p: string) => p })
  try {
    await ensureGatewayForProfile('data')
    const data = sockets.get('data')
    data.event({ type: 'message.start', session_id: 'bg' })
    await ensureGatewayForProfile('manufacturing')
    data.connect = async () => { throw new Error('offline') }
    data.state('closed')
    pruneSecondaryGateways(new Set())
    expect(data.close).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(301_000)
    expect(data.close).toHaveBeenCalledOnce()
  } finally {
    closeSecondaryGateways()
    vi.useRealTimers()
    vi.unstubAllGlobals()
  }
})

it('retains a busy secondary despite stale sidebar data and restores it on reconnect', async () => {
  vi.stubGlobal('hermesDesktop', { getConnection: async (p: string) => p })
  try {
    await ensureGatewayForProfile('data')
    const data = sockets.get('data')
    data.event({ type: 'message.start', session_id: 'bg' })
    await ensureGatewayForProfile('manufacturing')
    pruneSecondaryGateways(new Set())
    expect(data.close).not.toHaveBeenCalled()
    data.state('closed')
    data.state('open')
    expect(data.request).toHaveBeenCalledWith('session.rebind_running', { session_id: 'bg' })
    data.event({ type: 'message.complete', session_id: 'bg' })
    pruneSecondaryGateways(new Set())
    expect(data.close).toHaveBeenCalledOnce()
  } finally {
    closeSecondaryGateways()
    vi.unstubAllGlobals()
  }
})
