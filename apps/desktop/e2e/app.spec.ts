import { _electron as electron, expect, test } from '@playwright/test'

// Requires `npm run build` first (npm run test:e2e does both).
test('app launches, starts the backend, connects, and stops the backend on quit', async () => {
  const app = await electron.launch({ args: ['.'] })
  let port: number | null = null
  app.process().stdout?.on('data', (chunk: Buffer) => {
    const m = /healthy on port (\d+)/.exec(chunk.toString())
    if (m?.[1]) port = Number(m[1])
  })

  const window = await app.firstWindow()
  await expect(window.getByRole('status')).toHaveText('Connected', { timeout: 150_000 })
  await expect(window.getByText(/^v\d+\.\d+\.\d+$/)).toBeVisible()
  expect(port).not.toBeNull()

  // Phase 2: capture is blocked until allowed, then a real screenshot is shown.
  await expect(window.getByRole('button', { name: 'Capture' })).toBeDisabled()
  const allow = window.getByRole('checkbox', { name: 'Allow screen capture' })
  await allow.click() // controlled by the backend's permission.state reply
  await expect(allow).toBeChecked()
  await window.getByRole('button', { name: 'Capture' }).click()
  const shot = window.getByRole('img', { name: /Screenshot of display/ })
  await expect(shot).toBeVisible({ timeout: 10_000 })
  expect(await shot.evaluate((img) => (img as unknown as { naturalWidth: number }).naturalWidth)).toBeGreaterThan(0)

  // Phase 7: watching reports changes (with the active window) without sending images.
  await window.getByRole('checkbox', { name: /Watch for changes/ }).check()
  await expect(window.getByText(/Changed at .* · Active:/)).toBeVisible({ timeout: 5_000 })
  await window.getByRole('checkbox', { name: /Watch for changes/ }).uncheck()

  // Phase 3: the vision panel loads its model list (or explains that Ollama is not running).
  const vision = window.getByRole('region', { name: 'Ask about the screen' })
  await expect(vision.getByText(/Ollama is not running/).or(vision.locator('select:enabled'))).toBeVisible()

  // Phase 4: allowlisted actions run only after consent; Stop revokes it.
  const control = window.getByRole('region', { name: 'Computer control' })
  await expect(control.getByRole('button', { name: 'Run actions' })).toBeDisabled()
  const allowControl = control.getByRole('checkbox', { name: 'Allow computer control' })
  await allowControl.click()
  await expect(allowControl).toBeChecked()
  await control.getByRole('combobox').selectOption('List windows')
  await control.getByRole('button', { name: 'Run actions' }).click()
  await expect(control.getByText('Batch succeeded.')).toBeVisible({ timeout: 15_000 })
  await control.getByRole('button', { name: /Stop/ }).click()
  await expect(allowControl).not.toBeChecked()

  // Phase 5: the task panel refuses to start without both permissions (Stop just revoked control).
  const task = window.getByRole('region', { name: 'Agent task' })
  await expect(task.getByPlaceholder('Allow computer control first')).toBeVisible()
  await expect(task.getByRole('button', { name: 'Start task' })).toBeDisabled()

  // Phase 6: the voice bar lists microphones (holding talk is not exercised: it opens the mic).
  const voice = window.getByRole('region', { name: 'Voice' })
  await expect(voice.getByRole('button', { name: 'Hold to talk' })).toBeVisible()
  await expect.poll(() => voice.getByRole('combobox', { name: 'Microphone' }).locator('option').count()).toBeGreaterThan(1)

  // The renderer's sandbox: no Node globals.
  expect(await window.evaluate(() => typeof (globalThis as { require?: unknown }).require)).toBe('undefined')

  await app.close()
  await expect
    .poll(
      async () => {
        try {
          await fetch(`http://127.0.0.1:${port}/health`)
          return 'up'
        } catch {
          return 'down'
        }
      },
      { timeout: 10_000 },
    )
    .toBe('down')
})
