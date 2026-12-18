import { _electron as electron, expect, type Page, test } from '@playwright/test'

const tab = (window: Page, name: string) => window.getByRole('tab', { name }).click()

// Requires `npm run build` first (npm run test:e2e does both).
test('app launches, starts the backend, connects, and stops the backend on quit', async () => {
  // E2E_EXECUTABLE=release/win-unpacked/OpenSkydive.exe tests the packaged app instead of the dev build.
  const executablePath = process.env['E2E_EXECUTABLE']
  const app = await electron.launch(executablePath ? { executablePath } : { args: ['.'] })
  let port: number | null = null
  app.process().stdout?.on('data', (chunk: Buffer) => {
    const m = /healthy on port (\d+)/.exec(chunk.toString())
    if (m?.[1]) port = Number(m[1])
  })

  const window = await app.firstWindow()
  // The window mode is a saved preference: start from the expanded view.
  const expand = window.getByRole('button', { name: 'Expand' })
  if (await expand.isVisible()) await expand.click()

  // Phase 8: the connection details live in Settings.
  await tab(window, 'Settings')
  const settings = window.getByRole('tabpanel', { name: 'Settings' })
  await expect(settings.getByRole('status')).toHaveText('Connected', { timeout: 150_000 })
  await expect(settings.getByText(/^v\d+\.\d+\.\d+$/)).toBeVisible()
  expect(port).not.toBeNull()

  // Phase 2 + 8: capture is blocked until allowed in Settings, then a real screenshot is shown in Tools.
  const allowScreen = settings.getByRole('checkbox', { name: /Allow screen capture/ })
  await allowScreen.click() // controlled by the backend's permission.state reply
  await expect(allowScreen).toBeChecked()
  await tab(window, 'Tools')
  const tools = window.getByRole('tabpanel', { name: 'Tools' })
  await tools.getByRole('button', { name: 'Capture', exact: true }).click()
  const shot = tools.getByRole('img', { name: /Screenshot of display/ })
  await expect(shot).toBeVisible({ timeout: 10_000 })
  expect(await shot.evaluate((img) => (img as unknown as { naturalWidth: number }).naturalWidth)).toBeGreaterThan(0)

  // Phase 7: watching reports changes (with the active window) without sending images.
  await tools.getByRole('checkbox', { name: /Watch for changes/ }).check()
  await expect(tools.getByText(/Changed at .* · Active:/)).toBeVisible({ timeout: 5_000 })
  await tools.getByRole('checkbox', { name: /Watch for changes/ }).uncheck()

  // Phase 4: allowlisted actions run only after consent; Stop revokes it.
  const control = tools.getByRole('region', { name: 'Computer control' })
  const allowControl = control.getByRole('checkbox', { name: 'Allow computer control' })
  await allowControl.click()
  await expect(allowControl).toBeChecked()
  await control.getByRole('combobox').selectOption('List windows')
  await control.getByRole('button', { name: 'Run actions' }).click()
  await expect(control.getByText('Batch succeeded.')).toBeVisible({ timeout: 15_000 })
  await control.getByRole('button', { name: /Stop/ }).click()
  await expect(allowControl).not.toBeChecked()

  await expect(tools.getByRole('region', { name: 'Phone tools' })).toBeVisible()

  // Phase 8: the action and the permission changes are on the activity timeline.
  await tab(window, 'Activity')
  const timeline = window.getByRole('region', { name: 'Activity timeline' })
  await expect(timeline.getByText('list_windows')).toBeVisible()
  await expect(timeline.getByText(/computer control off/).first()).toBeVisible()

  // Phase 3, 5, 6: the assistant view has the model list, a task box that needs both permissions,
  // and push-to-talk (not pressed here: it would open the microphone).
  await tab(window, 'Assistant')
  const assistant = window.getByRole('tabpanel', { name: 'Assistant' })
  const vision = assistant.getByRole('region', { name: 'Ask about the screen' })
  await expect(vision.getByText(/Ollama is not running/).or(vision.locator('select:enabled'))).toBeVisible()
  await expect(assistant.getByPlaceholder('Allow computer control first')).toBeVisible()
  await expect(assistant.getByRole('button', { name: 'Start task' })).toBeDisabled()
  await expect(assistant.getByRole('button', { name: 'Hold to talk' })).toBeVisible()

  // Phase 6 + 8: microphones are listed in Settings.
  await tab(window, 'Settings')
  await expect.poll(() => settings.getByRole('combobox', { name: 'Microphone' }).locator('option').count()).toBeGreaterThan(1)

  // Cloud model: screenshots never go to Anthropic until this is turned on (off every launch).
  await expect(settings.getByRole('checkbox', { name: /Allow sending screenshots to the cloud model/ })).not.toBeChecked()

  // Phase 10: the phone section reports real adb state (a phone may or may not be plugged in).
  const phone = settings.getByRole('region', { name: 'Phone' })
  await expect(phone.getByText(/No phone connected|— connected|Allow USB debugging|ADB was not found/).first()).toBeVisible({ timeout: 15_000 })
  await expect(phone.getByRole('checkbox', { name: /Allow phone control/ })).not.toBeChecked()

  // Phase 8: the compact floating bar shows status, push-to-talk and Stop, and stays on top.
  await window.getByRole('button', { name: 'Compact view' }).click()
  await expect(window.getByRole('status', { name: 'Assistant status' })).toBeVisible()
  await expect(window.getByRole('button', { name: 'Hold to talk' })).toBeVisible()
  await expect(window.getByRole('button', { name: 'Stop', exact: true })).toBeVisible()
  await expect
    .poll(() => app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0]?.isAlwaysOnTop()))
    .toBe(true)
  await window.getByRole('button', { name: 'Expand' }).click()
  await expect
    .poll(() => app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0]?.isAlwaysOnTop()))
    .toBe(false)

  // Phase 8: closing the window hides it to the tray; the app (and backend) keep running.
  await window.getByRole('button', { name: 'Hide to tray' }).click()
  await expect.poll(() => app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0]?.isVisible())).toBe(false)
  expect((await fetch(`http://127.0.0.1:${port}/health`)).ok).toBe(true)

  // The renderer's sandbox: no Node globals.
  expect(await window.evaluate(() => typeof (globalThis as { require?: unknown }).require)).toBe('undefined')

  await app.close() // quits for real (app.quit), stopping the backend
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
