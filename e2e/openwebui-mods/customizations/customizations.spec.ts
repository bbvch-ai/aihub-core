import { createServer, type Server } from 'node:http'
import { expect, test, type Frame, type Locator } from '@playwright/test'

const native = process.env.OPENWEBUI_MODS_URL ?? 'http://127.0.0.1:18081'
const parent = process.env.OPENWEBUI_MODS_TEST_PARENT ?? 'http://127.0.0.1:18082'
let server: Server

declare global {
  interface Window {
    voiceEvents?: EventTarget
    settingsOpeningRequests: number
    audioEnded: number
    pdfExports: number
    notices: { reason?: string }[]
  }
}

test.beforeAll(async () => {
  server = createServer((_request, response) => {
    response.setHeader('Content-Type', 'text/html')
    response.end(`<!doctype html><script>
      window.notices = [];
      addEventListener('message', e => {
        if (e.origin !== '${native}' || e.source !== document.querySelector('iframe').contentWindow) return;
        if (e.data.type === 'aihub:mods:ready') e.source.postMessage({type:'aihub:mods',version:1,tenantId:'one',locale:'en'}, '${native}');
        else window.notices.push(e.data);
      });
      </script><iframe title="Chat" src="${native}/auth" allow="microphone; autoplay" style="width:100%;height:95vh"></iframe>`)
  })
  const url = new URL(parent)
  await new Promise<void>(resolve => server.listen(Number(url.port), url.hostname, resolve))
})

test.afterAll(async () => {
  await new Promise<void>((resolve, reject) => server.close(error => error ? reject(error) : resolve()))
})

test.beforeEach(async ({ context, page }) => {
  const response = await page.request.get(`${native}/__test__/credentials`, {
    headers: { Authorization: `Bearer ${process.env.OPENWEBUI_MODS_CONTROL_TOKEN ?? 'disposable-control-token'}` },
  })
  expect(response.ok()).toBe(true)
  await context.addCookies([{ name: 'token', value: (await response.json()).token, url: native, sameSite: 'Lax' }])
  const releaseNotes = page.frameLocator('iframe').getByRole('button', { name: "Okay, Let's Go!" })
  await page.addLocatorHandler(releaseNotes, () => releaseNotes.click())
})

async function createChat(frame: Frame, title: string, models: string[]) {
  return frame.evaluate(async ({ title, models }) => {
    const question = crypto.randomUUID()
    const answers = models.map((model, modelIdx) => ({ id: crypto.randomUUID(), role: 'assistant', content: `Answer from ${model}`,
      parentId: question, childrenIds: [], model, modelIdx, done: true, timestamp: 2 }))
    const messages = [{ id: question, role: 'user', content: 'Question', parentId: null, childrenIds: answers.map(a => a.id), models, timestamp: 1 }, ...answers]
    const response = await fetch('/api/v1/chats/new', {
      method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${localStorage.token}` },
      body: JSON.stringify({ chat: { id: crypto.randomUUID(), title, models, messages, params: {},
        history: { messages: Object.fromEntries(messages.map(message => [message.id, message])), currentId: answers[0].id } } }),
    })
    if (!response.ok) throw new Error(`Create chat: ${response.status}`)
    return (await response.json()).id as string
  }, { title, models })
}

async function pdfMenu(frame: Frame, trigger: Locator) {
  await trigger.click()
  await frame.getByRole('menu').getByText('Download', { exact: true }).click()
  await expect(frame.getByRole('menu').getByText(/\.txt/)).toBeEnabled()
  await expect(frame.getByRole('menu').getByText(/\.json/)).toBeEnabled()
  return frame.locator('button[data-aihub-pdf-guard]')
}

async function closeMenu(frame: Frame) {
  await frame.locator('body').click({ position: { x: 1000, y: 700 }, force: true })
  await expect(frame.getByRole('menu')).toHaveCount(0)
}

for (const [saved, expected] of [
  ['de', 'en-US'], ['de-CH', 'en-US'], ['it-CH', 'en-US'], ['en', 'en-US'],
  ['de-DE', 'de-DE'], ['vi-VN', 'vi-VN'], ['fr-CH', 'fr-FR'],
]) {
  test(`bootstrap repairs or preserves saved locale ${saved} before native settings load`, async ({ page }) => {
    await page.addInitScript(({ saved, native }) => { if (location.origin === native) localStorage.locale = saved }, { saved, native })
    await page.goto(parent)
    const frame = page.frameLocator('iframe')
    await expect(frame.locator('#chat-input')).toBeVisible()
    const child = page.frames().find(frame => frame.url().startsWith(native))!
    expect(await child.evaluate(() => localStorage.locale)).toBe(expected)
    await frame.locator('#chat-input').focus()
    await page.keyboard.press('Escape')
    await child.evaluate(async () => {
      const runtime = await import(/* @vite-ignore */ `${location.origin}/_aihub/mods/runtime.js`)
      runtime.getModule('@openwebui/stores').showSettings.set(true)
    })
    const dialog = frame.getByRole('dialog').last()
    await expect(dialog.getByRole('button').first()).toBeVisible()
    expect(await dialog.innerText()).not.toMatch(/\bsettings\.(admin|personal)\.[\w.]+/)
  })
}

test('native menus, failed voice playback, styles and mod disposal', async ({ page, context }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await context.grantPermissions(['microphone'])
  await page.addInitScript((native) => {
    if (location.origin !== native) return
    localStorage.locale = 'en-US'
    localStorage.sidebar = 'true'
    // Observe native voice events and real media completion without changing playback.
    const add = EventTarget.prototype.addEventListener
    EventTarget.prototype.addEventListener = function (type, ...args) {
      if (type === 'chat:start') window.voiceEvents = this
      return add.call(this, type, ...args)
    }
    window.audioEnded = 0
    document.addEventListener('ended', () => window.audioEnded++, true)
  }, native)
  await context.route('**/api/v1/audio/transcriptions', route => route.fulfill({ json: { text: '' } }))
  await page.goto(parent)
  await expect(page.frameLocator('iframe').locator('#chat-input')).toBeVisible()
  const frame = page.frames().find(frame => frame.url().startsWith(native))!
  await expect(frame.locator('[data-aihub-chat-disclaimer]')).toHaveText('AI can make mistakes. Please verify answers.')
  const multi = await createChat(frame, 'Side by side', ['model-a', 'model-b'])
  const single = await createChat(frame, 'One model', ['model-a'])
  try {
    await frame.goto(`${native}/c/${multi}`)
    await expect(frame.getByText('Answer from model-b', { exact: true })).toBeVisible()
    let button = await pdfMenu(frame, frame.locator('#chat-context-menu-button'))
    await expect(button).toHaveAttribute('data-aihub-pdf-guard', 'blocked')
    await expect(button).toBeDisabled()
    await frame.evaluate(() => {
      const clone = Node.prototype.cloneNode
      window.pdfExports = 0
      Node.prototype.cloneNode = function (deep) {
        if ((this as Element).id === 'full-messages-container') window.pdfExports++
        return clone.call(this, deep)
      }
    })
    await button.click({ force: true })
    // A blocked click must not start the asynchronous native PDF renderer.
    await page.waitForTimeout(500)
    expect(await frame.evaluate(() => window.pdfExports)).toBe(0)
    await closeMenu(frame)
    await frame.goto(`${native}/c/${single}`)
    await expect(frame.getByText('Answer from model-a', { exact: true })).toBeVisible()
    const sidebar = frame.locator('#sidebar-chat-group', { has: frame.locator(`a[href="/c/${multi}"]`) })
    await sidebar.hover()
    button = await pdfMenu(frame, sidebar.locator('button[aria-label="Chat Menu"]'))
    await expect(button).toHaveAttribute('data-aihub-pdf-guard', 'blocked')
    await closeMenu(frame)
    button = await pdfMenu(frame, frame.locator('#chat-context-menu-button'))
    await expect(button).toHaveAttribute('data-aihub-pdf-guard', 'allowed')
    const download = page.waitForEvent('download')
    await button.click()
    expect((await download).suggestedFilename()).toBe('chat-One model.pdf')
    await closeMenu(frame)

    let speechRequests = 0
    await context.route('**/api/v1/audio/speech', async (route) => {
      speechRequests++
      await new Promise(resolve => setTimeout(resolve, 500))
      await route.fulfill({ status: 503, json: { detail: 'Fixture speech service unavailable' } })
    })
    await frame.evaluate(async () => {
      const runtime = await import(/* @vite-ignore */ `${location.origin}/_aihub/mods/runtime.js`)
      const stores = runtime.getModule('@openwebui/stores')
      stores.config.update((config: { audio: { tts: object } }) => ({ ...config, audio: { ...config.audio, tts: { ...config.audio.tts, engine: 'openai', voice: 'alloy' } } }))
      stores.showControls.set(true)
      stores.showCallOverlay.set(true)
    })
    await frame.waitForFunction(() => Boolean(window.voiceEvents))
    await frame.evaluate(() => {
      const detail = { id: 'voice-recovery-probe', content: 'A spoken test answer.' }
      for (const type of ['chat:start', 'chat', 'chat:finish']) window.voiceEvents!.dispatchEvent(new CustomEvent(type, { detail }))
    })
    await expect(frame.getByText('Tap to interrupt', { exact: true })).toBeVisible()
    await expect(frame.locator('[data-aihub-tts-status]')).toHaveText('Voice reply unavailable. The answer is shown as text.')
    await expect.poll(() => frame.evaluate(() => window.audioEnded)).toBeGreaterThan(0)
    await expect(frame.getByText('Listening...', { exact: true })).toBeVisible()
    expect(speechRequests).toBe(1)
    const ordinary = await frame.evaluate(async () => {
      const runtime = await import(/* @vite-ignore */ `${location.origin}/_aihub/mods/runtime.js`)
      runtime.getModule('@openwebui/stores').showCallOverlay.set(false)
      return (await runtime.getModule('@aihub/mods').fetch('/api/v1/audio/speech', { method: 'POST', body: '{}' })).status
    })
    expect(ordinary).toBe(503)
    await expect(frame.locator('[data-aihub-tts-status]')).toHaveCount(0)

    const style = await frame.evaluate(() => {
      const fixture = document.createElement('div')
      fixture.id = 'response-content-container'
      fixture.dataset.probe = 'true'
      fixture.innerHTML = '<div><span class="animate-cursor-pulse align-text-bottom"></span></div>'
      document.body.append(fixture)
      const span = fixture.querySelector('span')!
      const width = getComputedStyle(span).width
      const animation = getComputedStyle(span, '::before').animationName
      fixture.insertAdjacentHTML('beforeend', '<div class="shimmer">Thinking</div>')
      const hidden = getComputedStyle(span.parentElement!).display
      fixture.lastElementChild!.remove()
      return { width, animation, hidden }
    })
    expect(style).toEqual({ width: '26px', animation: 'aihub-typing-dots', hidden: 'none' })
    await page.emulateMedia({ reducedMotion: 'reduce' })
    expect(await frame.evaluate(() => getComputedStyle(document.querySelector('[data-probe] span')!, '::before').animationName)).toBe('none')
    await page.evaluate(native => document.querySelector('iframe')!.contentWindow!.postMessage({ type: 'aihub:mods', version: 1, tenantId: null }, native), native)
    await expect(frame.locator('[data-aihub-chat-disclaimer]')).toHaveCount(0)
    await expect.poll(() => frame.evaluate(() => [...document.querySelectorAll('style')].some(style => style.textContent?.includes('@keyframes aihub-typing-dots')))).toBe(false)
    expect(errors).toEqual([])
    expect(await page.evaluate(() => window.notices.some(notice => notice.reason === 'failed'))).toBe(false)
  }
  finally {
    await frame.evaluate(async (ids) => {
      for (const id of ids) await fetch(`/api/v1/chats/${id}`, { method: 'DELETE', headers: { Authorization: `Bearer ${localStorage.token}` } })
    }, [multi, single])
  }
})

test.describe('admin shortcut', () => {
  test.beforeEach(async ({ page }) => {
    await page.addInitScript(native => {
      if (location.origin !== native) return
      localStorage.locale = 'en-US'
      localStorage.sidebar = 'false'
    }, native)
  })

  test('opens the admin panel directly and retains the shared settings dialog', async ({ page }) => {
    const errors: string[] = []
    page.on('pageerror', error => errors.push(error.message))
    await page.goto(parent)
    await expect(page.frameLocator('iframe').locator('#chat-input')).toBeVisible()
    const frame = page.frames().find(frame => frame.url().startsWith(native))!
    const link = frame.locator('[data-aihub-admin-link]:not([inert] *)')
    await expect(link).toHaveAccessibleName('Admin Panel')
    await expect(link).toHaveAttribute('href', '/admin')
    await expect(link.locator('span')).toHaveCount(0)
    await expect(frame.locator('img[src$="/profile/image"]')).toHaveCount(0)
    await expect(frame.getByRole('button', { name: 'User menu', exact: true })).toHaveCount(0)
    expect((await link.boundingBox())!.height).toBe(32)
    await link.focus()
    await link.press('Enter')
    await expect.poll(() => new URL(frame.url()).pathname.startsWith('/admin')).toBe(true)
    await expect(frame.getByRole('menu')).toHaveCount(0)
    for (const href of ['/admin', '/admin/evaluations', '/admin/functions', '/admin/settings']) {
      await expect(frame.locator(`a[href="${href}"]:not([inert] *)`).last()).toBeVisible()
    }

    await frame.locator('a[href="/admin/settings"]').click()
    const tabs = frame.locator('#settings-tabs-container')
    await expect(tabs).toBeVisible()
    const adminTabs = ['general', 'models', 'subagents', 'evaluations',
      'analytics', 'integrations', 'documents', 'web', 'code-execution', 'pipelines', 'interface', 'audio', 'images']
    for (const tab of adminTabs) {
      await expect(tabs.locator(`[role="tab"][aria-controls="tab-admin-${tab}"]`)).toHaveCount(1)
    }
    await expect(tabs.getByRole('tab')).toHaveCount(14)
    for (const tab of ['authentication', 'connections', 'db']) {
      await expect(tabs.locator(`[aria-controls="tab-admin-${tab}"]`)).toHaveCount(0)
    }
    await expect(tabs.getByText('Data', { exact: true })).toHaveCount(0)
    await expect(tabs.getByText('System', { exact: true })).toBeVisible()
    await expect(tabs.getByText('AI', { exact: true })).toBeVisible()
    await expect(tabs.locator('[aria-controls="tab-account"], [aria-controls="tab-general"]')).toHaveCount(0)
    for (const [tab, panel] of [
      ['admin-general', frame.getByRole('dialog').getByRole('switch', { name: 'Community Sharing', exact: true })],
      ['about', frame.locator('#tab-about')],
    ] as const) {
      const button = tabs.locator(`[role="tab"][aria-controls="tab-${tab}"]`)
      await button.click()
      await expect(button).toHaveAttribute('aria-selected', 'true')
      await expect(panel).toBeVisible()
    }
    const search = frame.getByRole('dialog').getByRole('textbox', { name: 'Search', exact: true })
    await search.fill('LDAP')
    await expect(tabs.getByRole('tab')).toHaveCount(0)
    await expect(tabs.getByRole('status')).toHaveText('No matches')
    await search.fill('Community Sharing')
    await expect(tabs.getByRole('tab')).toHaveCount(1)
    await expect(tabs.getByRole('tab', { name: 'General', exact: true })).toBeVisible()
    await search.fill('')
    await tabs.locator('[aria-controls="tab-admin-general"]').click()
    const saved = page.waitForResponse(response => response.url().includes('/auths/admin/config') && response.request().method() === 'POST')
    await frame.getByRole('dialog').getByRole('button', { name: 'Save', exact: true }).click()
    expect((await saved).ok()).toBe(true)
    await expect(frame.getByText('Settings saved successfully!', { exact: true })).toBeVisible()
    expect(errors).toEqual([])
  })

  test('hides the entire account control for a signed-in regular user', async ({ page, context }) => {
    const response = await page.request.get(`${native}/__test__/credentials?role=user`, {
      headers: { Authorization: `Bearer ${process.env.OPENWEBUI_MODS_CONTROL_TOKEN ?? 'disposable-control-token'}` },
    })
    expect(response.ok()).toBe(true)
    await context.addCookies([{ name: 'token', value: (await response.json()).token, url: native, sameSite: 'Lax' }])
    await page.goto(parent)
    await expect(page.frameLocator('iframe').locator('#chat-input')).toBeVisible()
    const frame = page.frames().find(frame => frame.url().startsWith(native))!
    await expect(frame.locator('[data-aihub-chat-disclaimer]')).toBeVisible()
    for (const expanded of [false, true]) {
      if (expanded) await frame.getByRole('button', { name: 'Open Sidebar', exact: true }).first().click()
      await expect(frame.locator('[data-aihub-admin-link]')).toHaveCount(0)
      await expect(frame.getByRole('button', { name: 'User menu', exact: true })).toHaveCount(0)
      await expect(frame.locator('img[src$="/profile/image"]')).toHaveCount(0)
    }
    await page.setViewportSize({ width: 390, height: 844 })
    await expect(frame.locator('[data-aihub-admin-link]')).toHaveCount(0)
    await expect(frame.locator('img[src$="/profile/image"]')).toHaveCount(0)
  })

  test('blocks settings entry points for regular users while other shortcuts and commands remain usable', async ({ page, context }) => {
    const response = await page.request.get(`${native}/__test__/credentials?role=user`, {
      headers: { Authorization: `Bearer ${process.env.OPENWEBUI_MODS_CONTROL_TOKEN ?? 'disposable-control-token'}` },
    })
    await context.addCookies([{ name: 'token', value: (await response.json()).token, url: native, sameSite: 'Lax' }])
    await page.goto(parent)
    await expect(page.frameLocator('iframe').locator('#chat-input')).toBeVisible()
    const frame = page.frames().find(frame => frame.url().startsWith(native))!
    await expect(frame.locator('[data-aihub-chat-disclaimer]')).toBeVisible()
    await frame.evaluate(async () => {
      const runtime = await import(/* @vite-ignore */ `${location.origin}/_aihub/mods/runtime.js`)
      window.settingsOpeningRequests = 0
      runtime.getModule('@openwebui/stores').showSettings.subscribe((value: unknown) => { if (value) window.settingsOpeningRequests++ })
    })
    const modifier = await frame.evaluate(() => /Mac/.test(navigator.platform) ? 'Meta' : 'Control')
    const input = frame.locator('#chat-input')
    await input.focus()
    await page.keyboard.press(`${modifier}+.`)
    await page.keyboard.press(`${modifier}+/`)
    await frame.evaluate(async () => {
      const runtime = await import(/* @vite-ignore */ `${location.origin}/_aihub/mods/runtime.js`)
      runtime.getModule('@openwebui/shortcuts').keybindings.update((bindings: object) => ({ ...bindings, openSettings: 'Ctrl+Alt+Q' }))
    })
    await page.keyboard.press('Control+Alt+q')
    expect(await frame.evaluate(() => window.settingsOpeningRequests)).toBe(0)
    await expect(frame.getByRole('dialog')).toHaveCount(0)
    await page.keyboard.press(`${modifier}+Shift+s`)
    await expect(frame.getByRole('button', { name: 'Close Sidebar', exact: true }).first()).toBeVisible()

    await input.fill('/')
    await expect(frame.getByRole('button', { name: 'Model: show or switch the current model.', exact: true })).toBeVisible()
    await expect(frame.getByRole('button', { name: 'Settings: open settings.', exact: true })).toHaveCount(0)
    await input.press('Escape')
    await input.fill('')
    await frame.evaluate(async () => {
      const runtime = await import(/* @vite-ignore */ `${location.origin}/_aihub/mods/runtime.js`)
      runtime.getModule('@openwebui/stores').showSettings.set('account')
    })
    await expect(frame.getByRole('dialog')).toHaveCount(0)
    await frame.goto(`${native}/?settings=about`)
    await expect(frame.locator('#chat-input')).toBeVisible()
    await expect.poll(() => new URL(frame.url()).searchParams.has('settings')).toBe(false)
    await expect(frame.getByRole('dialog')).toHaveCount(0)
  })

  test('admin slash command and personal deep links open only allowed tabs', async ({ page }) => {
    await page.goto(parent)
    await expect(page.frameLocator('iframe').locator('#chat-input')).toBeVisible()
    const frame = page.frames().find(frame => frame.url().startsWith(native))!
    await frame.locator('#chat-input').fill('/settings')
    await expect(frame.getByRole('button', { name: 'Settings: open settings.', exact: true })).toBeVisible()
    await frame.locator('#chat-input').press('Enter')
    await expect(frame.locator('[aria-controls="tab-admin-general"]')).toHaveAttribute('aria-selected', 'true')
    await expect(frame.locator('#settings-tabs-container').getByRole('tab')).toHaveCount(14)
    for (const requested of ['account', 'admin:authentication', 'admin:connections', 'admin:db']) {
      await frame.goto(`${native}/?settings=${encodeURIComponent(requested)}`)
      await expect(frame.locator('[aria-controls="tab-admin-general"]')).toHaveAttribute('aria-selected', 'true')
      await expect(frame.locator('#settings-tabs-container').getByRole('tab')).toHaveCount(14)
      await expect(frame.locator('#tab-account')).toHaveCount(0)
    }
  })

  test('hides personal terminal settings while retaining terminal selection and admin configuration', async ({ page }) => {
    await page.goto(parent)
    await expect(page.frameLocator('iframe').locator('#chat-input')).toBeVisible()
    const frame = page.frames().find(frame => frame.url().startsWith(native))!
    const chat = await createChat(frame, 'Terminal settings access', ['terminal-fixture'])
    try {
      await frame.goto(`${native}/c/${chat}`)
      await expect(frame.locator('#chat-input')).toBeVisible()
      await frame.evaluate(async () => {
        const runtime = await import(/* @vite-ignore */ `${location.origin}/_aihub/mods/runtime.js`)
        const stores = runtime.getModule('@openwebui/stores')
        stores.models.set([{ id: 'terminal-fixture', name: 'Terminal fixture', owned_by: 'openai', info: { meta: { capabilities: { terminal: true } } } }])
        stores.settings.update((settings: object) => ({ ...settings, terminalServers: [{ url: 'http://127.0.0.1:9', name: 'Personal terminal fixture' }] }))
        stores.terminalServers.set([{ id: 'system-fixture', name: 'System terminal fixture' }])
        stores.selectedTerminalId.set('system-fixture')
      })
      await frame.getByRole('button', { name: 'System terminal fixture', exact: true }).and(frame.locator('button')).click()
      const menu = frame.getByRole('menu')
      await expect(menu.getByText('Personal terminal fixture', { exact: true })).toBeVisible()
      await expect(menu.getByText('System terminal fixture', { exact: true })).toBeVisible()
      await expect(menu.getByRole('menuitem', { name: 'Add Terminal', exact: true })).toHaveCount(1)
      await menu.getByRole('menuitem', { name: 'Add Terminal', exact: true }).click()
      await expect(frame.locator('[aria-controls="tab-admin-integrations"]')).toHaveAttribute('aria-selected', 'true')
      await frame.getByRole('dialog').getByRole('button', { name: 'Back', exact: true }).click()
      await frame.evaluate(async () => {
        const runtime = await import(/* @vite-ignore */ `${location.origin}/_aihub/mods/runtime.js`)
        runtime.getModule('@openwebui/stores').user.update((user: { permissions: { features: object } }) => ({
          ...user, role: 'user', permissions: { ...user.permissions, features: { ...user.permissions.features, direct_tool_servers: true } },
        }))
      })
      await frame.getByRole('button', { name: 'System terminal fixture', exact: true }).and(frame.locator('button')).click()
      await expect(menu.getByText('Personal terminal fixture', { exact: true })).toBeVisible()
      await expect(menu.getByRole('menuitem', { name: 'Add Terminal', exact: true })).toHaveCount(0)
    } finally {
      await frame.evaluate(async id => {
        await fetch(`/api/v1/chats/${id}`, { method: 'DELETE', headers: { Authorization: `Bearer ${localStorage.token}` } })
      }, chat)
    }
  })

  test('reacts to role changes and restores the native account menu on disposal', async ({ page, context }) => {
    await page.goto(parent)
    await expect(page.frameLocator('iframe').locator('#chat-input')).toBeVisible()
    const frame = page.frames().find(frame => frame.url().startsWith(native))!
    const trigger = frame.locator('[data-aihub-admin-link]:not([inert] *)')
    await expect(trigger).toBeVisible()
    await frame.evaluate(async () => {
      const runtime = await import(/* @vite-ignore */ `${location.origin}/_aihub/mods/runtime.js`)
      runtime.getModule('@openwebui/stores').showSettings.set('admin:general')
    })
    await expect(frame.getByRole('dialog')).toBeVisible()
    for (const role of ['user', 'pending', undefined, 'admin']) {
      await frame.evaluate(async role => {
        const runtime = await import(/* @vite-ignore */ `${location.origin}/_aihub/mods/runtime.js`)
        runtime.getModule('@openwebui/stores').user.update((user: object) => ({ ...user, role }))
      }, role)
      await expect(frame.getByRole('dialog')).toHaveCount(0)
      if (role === 'admin') await expect(trigger).toBeVisible()
      else await expect(frame.locator('[data-aihub-admin-link]')).toHaveCount(0)
    }
    await page.evaluate(native => document.querySelector('iframe')!.contentWindow!.postMessage({ type: 'aihub:mods', version: 1, tenantId: null }, native), native)
    await expect(frame.locator('[data-aihub-admin-link]')).toHaveCount(0)
    const original = frame.locator('button[aria-label="User menu"]:not([inert] *)')
    await expect(original).toBeVisible()
    await original.focus()
    await original.press('Enter')
    await expect(frame.getByRole('menu')).toBeVisible()
    await page.keyboard.press('Tab')
    await page.keyboard.press('Escape')
    await expect(frame.getByRole('menu')).toHaveCount(0)
    await frame.locator('#chat-input').focus()
    const modifier = await frame.evaluate(() => /Mac/.test(navigator.platform) ? 'Meta' : 'Control')
    await page.keyboard.press(`${modifier}+/`)
    await expect(frame.locator('[aria-controls="tab-shortcuts"]')).toHaveAttribute('aria-selected', 'true')
    await expect(frame.locator('[aria-controls="tab-account"]')).toBeVisible()

    const standalone = await context.newPage()
    await standalone.goto(native)
    await expect(standalone.locator('#chat-input')).toBeVisible()
    await expect(standalone.locator('[data-aihub-admin-link]')).toHaveCount(0)
    await expect(standalone.getByRole('button', { name: 'User menu', exact: true }).first()).toBeVisible()
  })

  test('matches native sidebar buttons and closes the mobile sidebar on direct navigation', async ({ page }) => {
    await page.goto(parent)
    await expect(page.frameLocator('iframe').locator('#chat-input')).toBeVisible()
    const frame = page.frames().find(frame => frame.url().startsWith(native))!
    const loginToast = page.frameLocator('iframe').locator('[data-sonner-toast]').filter({ hasText: "You're now logged in." })
    await page.addLocatorHandler(loginToast, () => loginToast.getByRole('button', { name: 'Close toast' }).click())
    await frame.getByRole('button', { name: 'Open Sidebar', exact: true }).first().click()
    const link = frame.locator('[data-aihub-admin-link]:not([inert] *)')
    await expect(link.locator('span')).toHaveText('Admin Panel')
    const geometry = async (element: Locator) => element.evaluate(element => {
      const style = getComputedStyle(element)
      return { height: style.height, padding: style.padding, borderRadius: style.borderRadius,
        color: style.color, iconWidth: getComputedStyle(element.querySelector('svg')!).width }
    })
    expect(await geometry(link)).toEqual(await geometry(frame.locator('#sidebar-new-chat-button:visible')))
    await page.setViewportSize({ width: 390, height: 844 })
    await frame.getByRole('button', { name: 'Open Sidebar', exact: true }).first().click()
    await expect(link).toBeInViewport({ ratio: 1 })
    await link.click()
    await expect.poll(() => new URL(frame.url()).pathname.startsWith('/admin')).toBe(true)
    expect(await frame.evaluate(async () => {
      const runtime = await import(/* @vite-ignore */ `${location.origin}/_aihub/mods/runtime.js`)
      return runtime.getModule('svelte/store').get(runtime.getModule('@openwebui/stores').showSidebar)
    })).toBe(false)
    await frame.locator('a[href="/admin/settings"]').click()
    await expect(frame.locator('#settings-tabs-container')).toBeVisible()
  })
})

const answerText = '## Forecast\n\nIt is sunny.\n\n> [!NOTE]\n> Check again tomorrow.'
const storedAnswer = [
  { type: 'reasoning', id: 'r1', content: [{ type: 'output_text', text: 'Checking the forecast' }], summary: null, status: 'completed' },
  { type: 'function_call', id: 'fc1', call_id: 'c1', name: 'search_weather', arguments: '{"city": "Bern"}', status: 'completed' },
  { type: 'function_call_output', id: 'fco1', call_id: 'c1', status: 'completed', output: [{ type: 'input_text', text: 'Sunny, 21 degrees' }] },
  { type: 'message', id: 'm1', role: 'assistant', status: 'completed', content: [{ type: 'output_text', text: answerText }] },
]

async function createAnsweredChat(frame: Frame) {
  return frame.evaluate(async ({ output, content }) => {
    const question = crypto.randomUUID()
    const answer = { id: crypto.randomUUID(), role: 'assistant', content, output, parentId: question, childrenIds: [],
      model: 'model-a', modelIdx: 0, done: true, timestamp: 2 }
    const messages = [{ id: question, role: 'user', content: 'Weather?', parentId: null, childrenIds: [answer.id], models: ['model-a'], timestamp: 1 }, answer]
    const response = await fetch('/api/v1/chats/new', {
      method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${localStorage.token}` },
      body: JSON.stringify({ chat: { id: crypto.randomUUID(), title: 'Edit view', models: ['model-a'], messages, params: {},
        history: { messages: Object.fromEntries(messages.map(message => [message.id, message])), currentId: answer.id } } }),
    })
    if (!response.ok) throw new Error(`Create chat: ${response.status}`)
    return { chatId: (await response.json()).id as string, answerId: answer.id }
  }, { output: storedAnswer, content: answerText })
}

async function storedOutput(frame: Frame, chatId: string, answerId: string) {
  return frame.evaluate(async ({ chatId, answerId }) => {
    const response = await fetch(`/api/v1/chats/${chatId}`, { headers: { Authorization: `Bearer ${localStorage.token}` } })
    return (await response.json()).chat.history.messages[answerId].output
  }, { chatId, answerId })
}

test('edit view keeps thoughts and tool calls read-only and stores only real answer edits', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.addInitScript((native) => { if (location.origin === native) localStorage.locale = 'en-US' }, native)
  await page.goto(parent)
  await expect(page.frameLocator('iframe').locator('#chat-input')).toBeVisible()
  const frame = page.frames().find(frame => frame.url().startsWith(native))!
  const { chatId, answerId } = await createAnsweredChat(frame)
  const saved = () => page.waitForResponse(response => response.url().endsWith(`/api/v1/chats/${chatId}`) && response.request().method() === 'POST')
  try {
    await frame.goto(`${native}/c/${chatId}`)
    const message = frame.locator(`#message-${answerId}`)
    await expect(message.getByText('It is sunny.')).toBeVisible()

    await message.getByRole('button', { name: 'Edit', exact: true }).click()
    const view = frame.locator('.aihub-edit-view')
    await expect(view.getByText('read-only', { exact: true })).toHaveCount(2)
    await expect(view.getByText('Checking the forecast')).toBeVisible()
    await expect(view.getByText('search_weather')).toBeVisible()
    await expect(view.getByText('Sunny, 21 degrees')).toBeVisible()
    await expect(view.locator('[contenteditable="true"]')).toHaveCount(1)
    await expect(view.locator('textarea')).toHaveCount(0)

    // Moving the cursor is a transaction the editor reports as a change; it must not store a round-trip of the text.
    const answer = view.locator('.aihub-edit-answer [contenteditable="true"]')
    await answer.click()
    await page.keyboard.press('ArrowRight')
    await page.keyboard.press('End')
    let request = saved()
    await frame.getByRole('button', { name: 'Save', exact: true }).click()
    await request
    expect(await storedOutput(frame, chatId, answerId)).toEqual(storedAnswer)

    // A word made bold with the formatting toolbar alone, without typing, is an edit and must be stored.
    await message.getByRole('button', { name: 'Edit', exact: true }).click()
    await answer.click()
    await frame.evaluate(() => {
      const paragraph = [...document.querySelectorAll('.aihub-edit-answer [contenteditable="true"] p')].find(p => p.textContent === 'It is sunny.')!
      const text = paragraph.firstChild!
      const range = document.createRange()
      range.setStart(text, 'It is '.length)
      range.setEnd(text, 'It is sunny'.length)
      getSelection()!.removeAllRanges()
      getSelection()!.addRange(range)
    })
    // Outside a list, Open WebUI's toolbar is H1, H2, H3, bullet, ordered and task list, then Bold.
    await frame.locator('#bubble-menu').filter({ visible: true }).getByRole('button').nth(6).click()
    request = saved()
    await frame.getByRole('button', { name: 'Save', exact: true }).click()
    await request
    const edited = await storedOutput(frame, chatId, answerId)
    expect(edited.slice(0, 3)).toEqual(storedAnswer.slice(0, 3))
    expect(edited[3].id).toBe('m1')
    expect(edited[3].content[0].text).toContain('It is **sunny**.')
    expect(errors).toEqual([])
  }
  finally {
    await frame.evaluate(async (id) => {
      await fetch(`/api/v1/chats/${id}`, { method: 'DELETE', headers: { Authorization: `Bearer ${localStorage.token}` } })
    }, chatId)
  }
})
