import { useEffect, useRef, useState } from 'react'
import type {
  Device,
  HciCommandEntry,
  HciPacket,
  SecurityState,
} from './types'

// MacLAN Phase 2 — Diagnostics panel (2026-12-22).
//
// Security & Encryption Analyzer + HCI Command Inspector, implemented
// as a thin React view over the canonical Python engine in the backend
// (app/diagnostics.py), per Taylor's decisions: React app only (the
// static demo is untouched), Python is the engine, and the logic is an
// adaptation of the filed variant-1 subsystems with their defects
// fixed — no DOM-id contract (F1), the completion toast is a panel
// notice fed by session state (F2), state comes from the API rather
// than a browser-global dictionary (F3), styling uses this app's CSS
// conventions, no Tailwind (F4), and React escapes all interpolated
// device names (F6).
//
// The panel polls the engine while it is open: security events and
// sessions every 900 ms (the SMP stages land at 400/800/1400 ms), HCI
// packets on the same tick (Command_Complete events land ~120 ms
// after their command).

const BASE = import.meta.env.BASE_URL.replace(/\/$/, '')

function url(path: string): string {
  return path.startsWith('/') ? BASE + path : path
}

async function api<T>(path: string, opts?: RequestInit): Promise<T> {
  const res = await fetch(url(path), opts)
  if (!res.ok) throw new Error(`${path} -> ${res.status}`)
  return res.json() as Promise<T>
}

function post<T>(path: string, body?: unknown): Promise<T> {
  return api<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}

const STATUS_COLORS: Record<string, string> = {
  SEC_INIT: '#ffd60a',
  PAIR_METHOD: '#0a84ff',
  PASSKEY_REQ: '#ffd60a',
  LINK_KEY: '#bf5af2',
  AUTH_SUCCESS: '#30d158',
}

export function DiagnosticsPanel({
  devices,
  bluetoothPower,
  onRefresh,
}: {
  devices: Device[]
  bluetoothPower: boolean
  onRefresh: () => void
}) {
  const [commands, setCommands] = useState<HciCommandEntry[]>([])
  const [packets, setPackets] = useState<HciPacket[]>([])
  const [security, setSecurity] = useState<SecurityState>({ sessions: [], events: [] })
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pairingId, setPairingId] = useState<number | null>(null)
  const termRef = useRef<HTMLDivElement>(null)
  const notified = useRef<Set<string>>(new Set())
  const onRefreshRef = useRef(onRefresh)
  onRefreshRef.current = onRefresh

  // Poll the engine while the panel is mounted.
  useEffect(() => {
    let cancelled = false
    const tick = async () => {
      try {
        const [sec, pk] = await Promise.all([
          api<SecurityState>('/api/diagnostics/security'),
          api<HciPacket[]>('/api/diagnostics/hci/packets?limit=80'),
        ])
        if (cancelled) return
        setSecurity(sec)
        setPackets(pk)
        setError(null)
        // A watched pairing that just completed: surface the notice
        // (the filed snippet's toast(), as panel state) and refresh
        // the app's device list once per session.
        for (const s of sec.sessions) {
          const key = `${s.device_id}@${s.started_at}`
          if (s.stage === 'complete' && !notified.current.has(key)) {
            notified.current.add(key)
            setNotice(`Security Handshake Complete: ${s.device_name} Link Encrypted.`)
            setPairingId((cur) => (cur === s.device_id ? null : cur))
            onRefreshRef.current()
          }
        }
      } catch {
        if (!cancelled) setError('Diagnostics engine unreachable — is the backend running?')
      }
    }
    void tick()
    const iv = window.setInterval(tick, 900)
    return () => {
      cancelled = true
      window.clearInterval(iv)
    }
  }, [])

  useEffect(() => {
    api<{ commands: HciCommandEntry[] }>('/api/diagnostics/hci/commands')
      .then((r) => setCommands(r.commands))
      .catch(() => {})
  }, [])

  // Keep the security terminal pinned to the newest event.
  useEffect(() => {
    const el = termRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [security.events])

  const runPairing = async (d: Device) => {
    setNotice(null)
    setPairingId(d.id)
    try {
      await post('/api/diagnostics/security/pair', { device_id: d.id })
    } catch (e) {
      setPairingId(null)
      setError((e as Error).message)
    }
  }

  const inject = async (opcode: string) => {
    try {
      await post('/api/diagnostics/hci/exchange', { opcode })
      const pk = await api<HciPacket[]>('/api/diagnostics/hci/packets?limit=80')
      setPackets(pk)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const btDevices = devices.filter((d) => d.kind === 'bluetooth')
  const sessionByDevice = new Map(security.sessions.map((s) => [s.device_id, s]))
  const encryptedCount = security.sessions.filter((s) => s.encrypted).length

  return (
    <div id="diagnosticsPanel">
      <h3>Diagnostics — Bluetooth Security &amp; HCI</h3>
      {error && <div className="error">{error}</div>}
      {notice && (
        <div className="notice">
          🔐 {notice}
          <button className="ghost" onClick={() => setNotice(null)}>dismiss</button>
        </div>
      )}

      <div className="cards">
        <div className="card"><h4>Encrypted Sessions</h4><p>{encryptedCount}</p></div>
        <div className="card"><h4>Security Events</h4><p>{security.events.length}</p></div>
        <div className="card"><h4>HCI Packets Logged</h4><p>{packets.length}</p></div>
        <div className="card"><h4>Engine</h4><p>Python · FastAPI</p></div>
      </div>

      <div className="card block">
        <h4>Security &amp; Encryption Analyzer — SMP Pairing</h4>
        {!bluetoothPower && (
          <p className="muted small">Bluetooth radio is off — pairing analysis is blocked, exactly as in Devices.</p>
        )}
        <table className="tbl">
          <thead>
            <tr><th>Device</th><th>State</th><th>Session</th><th></th></tr>
          </thead>
          <tbody>
            {btDevices.map((d) => {
              const s = sessionByDevice.get(d.id)
              const running = s !== undefined && s.stage !== 'complete'
              return (
                <tr key={d.id}>
                  <td>{d.name}</td>
                  <td className="cap">{bluetoothPower ? d.state : 'radio off'}</td>
                  <td>
                    {s ? (
                      s.encrypted ? (
                        <span className="mono small">🔒 {s.cipher} · LTK {s.link_key}</span>
                      ) : (
                        <span className="muted small">pairing… stage: {s.stage.replace('_', ' ')}</span>
                      )
                    ) : (
                      <span className="muted small">no session</span>
                    )}
                  </td>
                  <td>
                    <button
                      onClick={() => void runPairing(d)}
                      disabled={!bluetoothPower || running || pairingId === d.id}
                    >
                      {running || pairingId === d.id ? 'Analyzing…' : 'Run pairing analysis'}
                    </button>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        <div className="secterm" ref={termRef}>
          {security.events.length === 0 ? (
            <p className="muted small" style={{ margin: 0 }}>
              Security terminal — run a pairing analysis, or pair a device in the Devices tab.
              SMP stages (method → passkey → LTK) will appear here.
            </p>
          ) : (
            security.events.map((e) => (
              <div className="secevent" key={e.id}>
                <span className="stime">[{e.time}]</span>
                <span
                  className="sstatus"
                  style={{ color: STATUS_COLORS[e.status] ?? '#f5f5f7' }}
                >
                  [{e.status}]
                </span>
                <span>{e.message}</span>
              </div>
            ))
          )}
        </div>
        <p className="muted small">
          Simulated SMP handshake run by the Python engine (Phase 2 analyzer; the Phase 5
          security work — real key storage — is separate).
        </p>
      </div>

      <div className="card block">
        <h4>HCI Command Inspector</h4>
        <div className="hcibtns">
          {commands.map((c) => (
            <button key={c.opcode} className="ghost mono" onClick={() => void inject(c.opcode)}>
              {c.opcode}
            </button>
          ))}
        </div>
        <table className="tbl hcitable">
          <thead>
            <tr><th>Time</th><th>Direction</th><th>Type</th><th>Opcode</th><th>Raw Hex</th></tr>
          </thead>
          <tbody>
            {packets.length === 0 ? (
              <tr>
                <td colSpan={5} className="muted">
                  No packets yet — inject a command above, or connect/disconnect a device in Devices.
                </td>
              </tr>
            ) : (
              packets.map((p) => (
                <tr key={p.id} className="mono">
                  <td className="muted">{p.t_ms.toFixed(2)} ms</td>
                  <td style={{ color: p.direction === 'HOST -> CTRL' ? '#4cc3ff' : '#30d158' }}>
                    {p.direction}
                  </td>
                  <td
                    style={{
                      color: p.type === 'CMD' ? '#ffd60a' : p.type === 'EVT' ? '#bf5af2' : '#4cc3ff',
                    }}
                  >
                    {p.type}
                  </td>
                  <td>{p.opcode}</td>
                  <td className="muted">{p.raw_hex}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
        <p className="muted small">
          Host commands and controller Command_Complete events, logged by the Python engine.
          Pair/connect/disconnect actions anywhere in the app land here too.
        </p>
      </div>
    </div>
  )
}
