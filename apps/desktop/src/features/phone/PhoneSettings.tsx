import { type FormEvent, useState } from 'react'
import { type BackendClient, envelope } from '../../services/ws/client'
import { useLatest } from '../connection/useLatest'

const STATE_TEXT: Record<string, string> = {
  device: 'connected',
  unauthorized: 'waiting: tap “Allow USB debugging” on the phone',
  offline: 'offline: unplug and reconnect',
}

/** Phone connection status, setup steps, wireless pairing and the phone-control permission. */
export function PhoneSettings({ client }: { client: BackendClient }) {
  const phones = useLatest(client, 'phone.devices')?.payload
  const allowed = useLatest(client, 'permission.state')?.payload.phone ?? false
  const [pair, setPair] = useState({ host: '', pair_port: '', code: '', connect_port: '' })
  const refresh = () => client.send({ ...envelope('phone.devices.list'), payload: {} })

  const submitPair = (e: FormEvent) => {
    e.preventDefault()
    client.send({
      ...envelope('phone.pair'),
      payload: {
        host: pair.host.trim(),
        pair_port: Number(pair.pair_port),
        code: pair.code.trim(),
        connect_port: Number(pair.connect_port),
      },
    })
  }
  const field = (key: keyof typeof pair, label: string, width: string) => (
    <input
      aria-label={label}
      placeholder={label}
      value={pair[key]}
      onChange={(e) => setPair({ ...pair, [key]: e.target.value })}
      className={`${width} rounded border border-zinc-300 bg-transparent px-2 py-1 text-sm dark:border-zinc-700`}
    />
  )

  return (
    <section aria-label="Phone" className="flex flex-col gap-3 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
      <h2 className="font-medium">Phone (Android)</h2>
      {phones && !phones.available ? (
        <p className="text-sm text-amber-700 dark:text-amber-400">
          {phones.error} Then click{' '}
          <button type="button" className="underline" onClick={refresh}>
            refresh
          </button>
          .
        </p>
      ) : (
        <div className="flex flex-col gap-1 text-sm">
          {phones?.devices.length ? (
            phones.devices.map((d) => (
              <p key={d.serial}>
                📱 {d.model || d.serial} — {STATE_TEXT[d.state] ?? d.state}
              </p>
            ))
          ) : (
            <p className="text-zinc-500">No phone connected.</p>
          )}
          <div>
            <button type="button" className="btn text-sm" onClick={refresh}>
              Refresh
            </button>
          </div>
        </div>
      )}

      <label className="flex items-start gap-2">
        <input
          type="checkbox"
          className="mt-1"
          checked={allowed}
          onChange={(e) =>
            client.send({ ...envelope('permission.set'), payload: { screen_capture: null, automation: null, phone: e.target.checked, cloud: null } })
          }
        />
        <span>
          Allow phone control
          <span className="block text-xs text-zinc-500">
            The agent may see the phone’s screen and tap, swipe and type on it. Opening apps, Enter and Delete ask first. It never
            types passwords or unlocks the phone. Resets every launch.
          </span>
        </span>
      </label>

      <details className="text-sm">
        <summary className="cursor-pointer">How to connect your phone</summary>
        <ol className="mt-2 list-decimal space-y-1 pl-5 text-zinc-600 dark:text-zinc-400">
          <li>On the phone: Settings → About phone → tap “Build number” 7 times to unlock Developer options.</li>
          <li>Settings → System → Developer options → turn on USB debugging.</li>
          <li>Connect the USB cable, tap “Allow” on the phone, then click Refresh here.</li>
        </ol>
      </details>

      <details className="text-sm">
        <summary className="cursor-pointer">Connect over Wi-Fi (Android 11+)</summary>
        <p className="mt-2 text-zinc-600 dark:text-zinc-400">
          Developer options → Wireless debugging → “Pair device with pairing code”. Enter what the phone shows, and the port listed
          on the Wireless debugging page.
        </p>
        <form onSubmit={submitPair} className="mt-2 flex flex-wrap gap-2">
          {field('host', 'Phone IP address', 'w-36')}
          {field('pair_port', 'Pairing port', 'w-24')}
          {field('code', 'Pairing code', 'w-24')}
          {field('connect_port', 'Connect port', 'w-24')}
          <button type="submit" className="btn text-sm">
            Pair
          </button>
        </form>
      </details>
    </section>
  )
}
