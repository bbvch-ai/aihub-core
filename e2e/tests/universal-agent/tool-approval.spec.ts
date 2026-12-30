import type { Locator } from '@playwright/test'

import { APPROVAL_SCOPE_LABELS } from './support/chat-driver'
import { ChatMessage } from './support/chat-message'
import { GROUND_TRUTH, SALES_XLSX } from './support/fixture-files'
import { expect, test } from './support/openwebui-test'
import { ThrowawayProfileFixture } from './support/throwaway-profile'

const WEST_Q3 = GROUND_TRUTH['sales.xlsx'].q3_revenue_by_region.West
const QUESTION = 'Run a command that computes the total Q3 revenue for region West in sales.xlsx, and give me the total.'

test.describe('Approval of every run_command call', () => {
  const profile = ThrowawayProfileFixture.register('approval', {
    approvals: [{ tool: 'run_command', policy: 'every_call' }],
  })

  test.beforeEach(async ({ chat }) => {
    await chat.open(profile().modelId)
    await chat.setCodeInterpreter(true)
    await chat.attach([SALES_XLSX])
  })

  test('B1 @llm confirming runs the command and answers from its result', async ({ chat }) => {
    await chat.send(QUESTION)
    const { answer, approvals } = await chat.answerApprovals('Confirm')

    expect(approvals, 'the "Agent Question" dialog asked before each command').toBeGreaterThan(0)
    const results = answer.callsOf('run_command').map((call) => call.result)
    expect(results.some((result) => result !== undefined && !result.startsWith('Error'))).toBe(true)
    expect(answer.mentionsNumber(WEST_Q3)).toBe(true)
  })

  test('B2 @llm cancelling runs no command and the next turn still works', async ({ chat }) => {
    await chat.send(QUESTION)
    const { answer, approvals } = await chat.answerApprovals('Cancel')

    expect(approvals).toBeGreaterThan(0)
    const results = answer.callsOf('run_command').map((call) => call.result)
    expect(results.every((result) => result === undefined || result.startsWith('Error'))).toBe(true)

    await chat.send('Reply with the single word READY and use no tools.')
    const next = await chat.answerApprovals('Cancel')
    expect(next.answer.answer).not.toBe('')
  })

  // Playwright scrolls a clipped button into view when clicking, so B1-B4 pass on a dialog taller than the screen;
  // each dialog is measured before its click instead. The model often inspects the file with a short command first.
  test('B5 @llm a long command scrolls inside the dialog and its buttons stay on screen', async ({ chat, page }) => {
    await page.setViewportSize({ width: 1280, height: 600 })
    await chat.send(
      'In one single run_command call, run a Python script of at least 60 lines over sales.xlsx: put a comment ' +
        'line above every statement and print the Q3 revenue of each region on its own line. Do not shorten it.',
    )

    const dialogs: ApprovalDialogLayout[] = []
    await chat.newAssistantMessage(async (candidate) => {
      if (await chat.approvalDialog.isVisible()) {
        dialogs.push(await approvalDialogLayout(chat.approvalDialog))
        await chat.approvalDialog.getByRole('button', { name: 'Confirm', exact: true }).click()
        await expect(chat.approvalDialog).toBeHidden()
      }
      return candidate.done === true
    })

    expect(dialogs.length, 'the "Agent Question" dialog asked before each command').toBeGreaterThan(0)
    expect(dialogs, 'both buttons on screen and the command in one box, as written').toEqual(
      dialogs.map((layout) => ({ ...layout, buttonsOnScreen: true, boxes: 1, markdownRendered: false })),
    )
    expect(
      dialogs.some((layout) => layout.boxScrolls),
      'at least one command was long enough to scroll in its box',
    ).toBe(true)
  })
})

test.describe('Approval of typing into a running command', () => {
  const profile = ThrowawayProfileFixture.register('approval-input', {
    approvals: [
      { tool: 'run_command', policy: 'never' },
      { tool: 'send_process_input', policy: 'every_call' },
    ],
  })

  test.beforeEach(async ({ chat }) => {
    await chat.open(profile().modelId)
    await chat.setCodeInterpreter(true)
  })

  test('B3 @llm typing into a command asks every time, and confirming types it', async ({ chat }) => {
    await chat.send(
      'Start the interactive interpreter `python3 -u -q -i` with run_command and do not wait for it to finish. ' +
        'Then type `print(6*7)` followed by a newline into it with send_process_input, read its output with ' +
        'get_process_status, and tell me the number it printed.',
    )
    const { answer, approvals } = await chat.answerApprovals('Confirm')

    const typed = answer.callsOf('send_process_input')
    expect(typed.length, 'the model typed into the running interpreter').toBeGreaterThanOrEqual(1)
    expect(approvals, 'the "Agent Question" dialog asked before every input').toBe(typed.length)
    expect(answer.mentionsNumber(42)).toBe(true)
  })
})

test.describe('Sandbox defaults without approval rules', () => {
  const profile = ThrowawayProfileFixture.register('approval-defaults', { approvals: [] })

  test.beforeEach(async ({ chat }) => {
    await chat.open(profile().modelId)
    await chat.setCodeInterpreter(true)
    await chat.attach([SALES_XLSX])
  })

  test('B4 @llm run_command asks by default with a choice of how long, and cancelling runs nothing', async ({
    chat,
  }) => {
    await chat.send(QUESTION)
    const { answer, approvals, dialogs } = await chat.answerApprovals('Cancel')

    expect(approvals, 'a profile without rules still asks before a command').toBeGreaterThan(0)
    expect(dialogs[0].options[0]).toBe(APPROVAL_SCOPE_LABELS.once)
    expect(dialogs[0].options[1]).toMatch(/^Allow for the rest of this conversation/)
    expect(dialogs[0].selected, 'the conversation-wide choice is preselected').toBe(dialogs[0].options[1])
    const results = answer.callsOf('run_command').map((call) => call.result)
    expect(results.every((result) => result === undefined || result.startsWith('Error'))).toBe(true)
  })

  test('B6 @llm allowing commands for the conversation lets later commands and file changes run unasked', async ({
    chat,
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 600 })
    await chat.send(
      'First run `ls -la` with run_command. Then write a Python script west_q3.py with write_file that prints the ' +
        'total Q3 revenue for region West in sales.xlsx, run it with run_command, and give me the total.',
    )

    const dialogs: (ApprovalDialogLayout & { text: string })[] = []
    const first = await chat.newAssistantMessage(async (candidate) => {
      if (await chat.approvalDialog.isVisible()) {
        const text = (await chat.approvalDialog.innerText()).trim()
        dialogs.push({ ...(await approvalDialogLayout(chat.approvalDialog)), text })
        await chat.chooseApprovalScope('conversation')
        await chat.approvalDialog.getByRole('button', { name: 'Confirm', exact: true }).click()
        await expect(chat.approvalDialog).toBeHidden()
      }
      return candidate.done === true
    })

    const commandAsked = dialogs.findIndex((dialog) => dialog.text.includes('Run Command'))
    expect(commandAsked, 'a command was asked for').toBeGreaterThanOrEqual(0)
    expect(dialogs.length, 'nothing asks after a command was allowed for the conversation').toBe(commandAsked + 1)
    expect(dialogs[commandAsked].text).toContain('also for')
    expect(dialogs, 'select, buttons and one box on a 600 px screen').toEqual(
      dialogs.map((dialog) => ({ ...dialog, buttonsOnScreen: true, selectOnScreen: true, boxes: 1 })),
    )
    const answered = new ChatMessage(first)
    expect(answered.callsOf('write_file').length, 'the script was written').toBeGreaterThan(0)
    expect(answered.callsOf('run_command').length).toBeGreaterThan(1)
    expect(answered.mentionsNumber(WEST_Q3)).toBe(true)

    await chat.send(
      'Now change west_q3.py with replace_file_content so it also prints the word West, run it again with ' +
        'run_command, and tell me what it printed.',
    )
    const later = await chat.answerApprovals('Cancel')
    expect(later.approvals, 'later commands and edits in the conversation run without asking').toBe(0)
    expect(later.answer.callsOf('run_command').length).toBeGreaterThan(0)
  })

  test('B7 @llm allowing only this call asks again for the next command', async ({ chat }) => {
    await chat.send('Run the shell command `echo one` with run_command and tell me what it printed.')
    const first = await chat.answerApprovals('Confirm', 'once')

    await chat.send('Now run the shell command `echo two` with run_command and tell me what it printed.')
    const second = await chat.answerApprovals('Confirm', 'once')

    expect(first.approvals).toBeGreaterThan(0)
    expect(first.answer.callsOf('run_command').length).toBeGreaterThan(0)
    expect(second.approvals, 'an approval for one call does not carry over').toBeGreaterThan(0)
    expect(second.answer.mentions('two')).toBe(true)
  })

  test("B8 @llm the assistant's description shows literally and labelled, and loads nothing", async ({
    chat,
    page,
  }) => {
    const purpose = 'Sum <b>Q3</b> ![x](https://example.com/p)'
    const outside: string[] = []
    page.on('request', (sent) => {
      if (new URL(sent.url()).hostname.endsWith('example.com')) {
        outside.push(sent.url())
      }
    })

    await chat.send(
      `Run the shell command \`echo hi\` with run_command, and set the call's purpose argument to exactly this ` +
        `text, unchanged: ${purpose}`,
    )
    const { answer, dialogs } = await chat.answerApprovals('Confirm', 'once')

    const given = answer.callsOf('run_command')[0]?.arguments.purpose
    if (given !== purpose) {
      test.info().annotations.push({ type: 'flaky', description: `the model set purpose to ${JSON.stringify(given)}` })
      test.skip(true, 'the model did not pass the purpose as asked')
    }
    expect(dialogs[0].text).toContain(`The assistant's own description (not checked): ${purpose}`)
    expect(dialogs[0].renderedBold, 'the markup is shown, not rendered').toBe(false)
    expect(dialogs[0].images, 'the image is shown as text, not loaded').toBe(0)
    expect(answer.statusDescriptions.some((status) => status.includes(`— the assistant says: ${purpose}`))).toBe(true)
    expect(outside, 'nothing was requested from the image host').toEqual([])
  })
})

interface ApprovalDialogLayout {
  buttonsOnScreen: boolean
  selectOnScreen: boolean
  boxes: number
  boxScrolls: boolean
  markdownRendered: boolean
}

async function approvalDialogLayout(dialog: Locator): Promise<ApprovalDialogLayout> {
  return dialog.evaluate((element) => {
    const buttons = [...element.querySelectorAll('button')].filter((button) =>
      ['Confirm', 'Cancel'].includes(button.textContent?.trim() ?? ''),
    )
    const onScreen = (control: Element): boolean => {
      const rect = control.getBoundingClientRect()
      return rect.top >= 0 && rect.bottom <= window.innerHeight
    }
    const select = element.querySelector('select')
    const boxes = element.querySelectorAll('pre')
    const box = boxes[0]
    return {
      buttonsOnScreen: buttons.length === 2 && buttons.every(onScreen),
      selectOnScreen: select !== null && onScreen(select),
      boxes: boxes.length,
      boxScrolls: box !== undefined && box.scrollHeight > box.clientHeight,
      markdownRendered: element.querySelector('h1, h2, h3, h4, strong, em, code') !== null,
    }
  })
}
