<script>
  import { getContext } from 'svelte';
  import { getOriginalComponent } from '@aihub/mods';
  import { jsonTokens, outputRows, withMessageText } from './rows.js';

  export let output = [];
  export let onChange = () => {};

  const i18n = getContext('i18n');
  const Markdown = nativeComponent('src/lib/components/chat/Messages/Markdown.svelte');
  const RichTextInput = nativeComponent('src/lib/components/common/RichTextInput.svelte');

  // The editor round-trips Markdown through HTML, which can rewrite text nobody touched, so an answer row is written
  // back only after it was typed in, and the editor keeps the text it started with.
  const startingText = new Map(outputRows(output).filter(row => row.kind === 'message').map(row => [row.index, row.text]));
  const typedIn = new Set();

  $: rows = outputRows(output);

  function nativeComponent(id) {
    try {
      return getOriginalComponent(id);
    } catch {
      return null;
    }
  }

  function markTyped(index) {
    typedIn.add(index);
  }

  function saveText(index, text) {
    if (!typedIn.has(index)) return;
    output = withMessageText(output, index, text);
    onChange(output);
  }
</script>

<div class="aihub-edit-view">
  {#each rows as row (row.index)}
    <div class="aihub-edit-row">
      <div class="aihub-edit-label">
        <span>{row.kind === 'message' ? $i18n.t('Text') : row.label}</span>
        {#if row.kind !== 'message'}
          <span class="aihub-edit-lock">{$i18n.t('read-only')}</span>
        {/if}
      </div>

      <div class="aihub-edit-body">
        {#if row.kind === 'message'}
          <!-- The editor inside handles the input; these listeners only note that the row was typed in. -->
          <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
          <div
            class="aihub-edit-answer"
            role="group"
            aria-label={$i18n.t('Text')}
            on:beforeinput={() => markTyped(row.index)}
            on:keydown={() => markTyped(row.index)}
            on:paste={() => markTyped(row.index)}
            on:cut={() => markTyped(row.index)}
            on:drop={() => markTyped(row.index)}
          >
            {#if RichTextInput}
              <svelte:component
                this={RichTextInput}
                id={`aihub-edit-view-${row.index}`}
                className="input-prose min-h-fit h-full"
                value={startingText.get(row.index) ?? ''}
                placeholder={$i18n.t('Message text...')}
                onChange={event => saveText(row.index, (event?.md ?? '').replace(/<br\/>/g, ''))}
              />
            {:else}
              <textarea
                class="aihub-edit-plain-input"
                rows="6"
                value={startingText.get(row.index) ?? ''}
                placeholder={$i18n.t('Message text...')}
                on:input={event => saveText(row.index, event.currentTarget.value)}
              ></textarea>
            {/if}
          </div>
        {:else if row.kind === 'reasoning'}
          <div class="aihub-edit-readonly" aria-readonly="true">
            {#if Markdown}
              <svelte:component
                this={Markdown}
                id={`aihub-edit-view-${row.index}`}
                content={row.text}
                allowHtml={false}
                allowRemoteContent={false}
                editCodeBlock={false}
              />
            {:else}
              <div class="aihub-edit-plain">{row.text}</div>
            {/if}
          </div>
        {:else if row.kind === 'tool'}
          <div class="aihub-edit-readonly" aria-readonly="true">
            {#if row.arguments}
              <pre class="aihub-edit-code">{#each jsonTokens(row.arguments) as token}<span class="aihub-json-{token.kind}">{token.text}</span>{/each}</pre>
            {/if}
            {#if row.result}
              <div class="aihub-edit-sublabel">{$i18n.t('Result')}</div>
              <div class="aihub-edit-result">
                {#if Markdown}
                  <svelte:component
                    this={Markdown}
                    id={`aihub-edit-view-${row.index}-result`}
                    content={row.result}
                    allowHtml={false}
                    allowRemoteContent={false}
                    editCodeBlock={false}
                  />
                {:else}
                  <div class="aihub-edit-plain">{row.result}</div>
                {/if}
              </div>
            {/if}
          </div>
        {:else if row.kind === 'code'}
          <div class="aihub-edit-readonly" aria-readonly="true">
            {#if row.code}
              <pre class="aihub-edit-code">{row.code}</pre>
            {/if}
            {#if row.result}
              <div class="aihub-edit-sublabel">{$i18n.t('Result')}</div>
              <pre class="aihub-edit-result aihub-edit-plain">{row.result}</pre>
            {/if}
          </div>
        {:else if row.text}
          <div class="aihub-edit-readonly" aria-readonly="true">{row.text}</div>
        {/if}
      </div>
    </div>
  {/each}

  {#if rows.length === 0}
    <div class="aihub-edit-empty">{$i18n.t('No output items')}</div>
  {/if}
</div>

<style>
  .aihub-edit-view {
    display: flex;
    flex-direction: column;
    gap: 0.75rem;
    padding: 0.75rem 0.5rem 0.25rem;
  }

  .aihub-edit-row {
    display: flex;
    gap: 0.75rem;
  }

  .aihub-edit-label {
    display: flex;
    flex-direction: column;
    flex: none;
    width: 7rem;
    padding-top: 0.2rem;
    font-size: 0.6875rem;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: #9ca3af;
    overflow-wrap: anywhere;
  }

  .aihub-edit-lock {
    margin-top: 0.15rem;
    font-size: 0.625rem;
    letter-spacing: 0;
    text-transform: none;
    color: #b4b9c2;
  }

  .aihub-edit-body {
    flex: 1;
    min-width: 0;
  }

  .aihub-edit-readonly {
    font-size: 0.9375rem;
    color: #6b7280;
    cursor: default;
  }

  .aihub-edit-code {
    margin: 0;
    padding: 0.4rem 0.6rem;
    border-radius: 0.5rem;
    background: #1e1e1e;
    color: #cbd5e1;
    font: 0.75rem/1.5 ui-monospace, SFMono-Regular, Consolas, monospace;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }

  .aihub-json-key {
    color: #93c5fd;
  }

  .aihub-json-string {
    color: #86efac;
  }

  .aihub-json-literal {
    color: #fcd34d;
  }

  .aihub-edit-sublabel {
    margin: 0.5rem 0 0.15rem;
    font-size: 0.625rem;
    letter-spacing: 0.05em;
    text-transform: uppercase;
    color: #9ca3af;
  }

  .aihub-edit-result {
    max-height: 9.5rem;
    overflow-y: auto;
    padding-left: 0.65rem;
    border-left: 2px solid #e5e7eb;
    font-size: 0.8125rem;
  }

  .aihub-edit-plain {
    margin: 0;
    font: inherit;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }

  .aihub-edit-answer {
    padding: 0.5rem 0.65rem;
    border: 1px solid #d1d5db;
    border-radius: 0.65rem;
    background: #ffffff;
    font-size: 0.9375rem;
    cursor: text;
  }

  .aihub-edit-answer:focus-within {
    border-color: #9ca3af;
    box-shadow: 0 0 0 2px rgba(147, 197, 253, 0.55);
  }

  .aihub-edit-plain-input {
    width: 100%;
    border: 0;
    outline: none;
    resize: vertical;
    background: transparent;
    font: inherit;
    color: inherit;
  }

  .aihub-edit-empty {
    padding: 0 0.25rem;
    font-size: 0.875rem;
    font-style: italic;
    color: #9ca3af;
  }

  :global(.dark) .aihub-edit-label,
  :global(.dark) .aihub-edit-sublabel,
  :global(.dark) .aihub-edit-empty {
    color: #6b7280;
  }

  :global(.dark) .aihub-edit-lock {
    color: #4b5563;
  }

  :global(.dark) .aihub-edit-readonly {
    color: #9ca3af;
  }

  :global(.dark) .aihub-edit-result {
    border-left-color: #374151;
  }

  :global(.dark) .aihub-edit-answer {
    border-color: #4b5563;
    background: #111827;
  }

  :global(.dark) .aihub-edit-answer:focus-within {
    border-color: #9ca3af;
    box-shadow: 0 0 0 2px rgba(55, 65, 81, 0.6);
  }
</style>
