// Open WebUI stores an answer as output items. Only the answer text (message items) is edited here; thoughts and tool
// calls are shown for context, because the conversation after them was built on what they actually were.

const NAMED_TOOLS = { web_search_call: 'Search', file_search_call: 'Files', computer_call: 'Computer' };

export function outputRows(output = []) {
  const results = new Map(
    output.filter(item => item?.type === 'function_call_output' && item.call_id).map(item => [item.call_id, item])
  );
  return output.flatMap((item, index) => {
    switch (item?.type) {
      case 'message':
        return [{ kind: 'message', index, label: 'Text', text: partsText(item.content) }];
      case 'reasoning':
        return [{ kind: 'reasoning', index, label: 'Thought', text: partsText(item.summary ?? item.content) }];
      case 'function_call':
        return [{
          kind: 'tool',
          index,
          label: item.name || 'Tool',
          arguments: prettyArguments(item.arguments),
          result: partsText(results.get(item.call_id ?? item.id)?.output)
        }];
      case 'open_webui:code_interpreter':
        return [{ kind: 'code', index, label: 'Code', code: item.code ?? '', result: resultText(item.output) }];
      default:
        return NAMED_TOOLS[item?.type]
          ? [{ kind: 'search', index, label: NAMED_TOOLS[item.type], text: (item.action?.queries ?? item.queries ?? []).join(', ') }]
          : [];
    }
  });
}

export function withMessageText(output, index, text) {
  const item = output[index];
  if (item?.type !== 'message') throw new Error(`Output item ${index} is not answer text`);
  const parts = (item.content ?? []).filter(part => part && (part.type === 'output_text' || 'text' in part));
  const next = [...output];
  next[index] = { ...item, content: [{ ...(parts[0] ?? { type: 'output_text' }), text }] };
  return next;
}

// While the editor holds what it opened with, the answer is put back exactly as it was stored, so opening Edit and
// saving never stores the editor's Markdown round-trip of text nobody changed.
export function withAnswer(output, original, index, text, unchanged) {
  if (!unchanged) return withMessageText(output, index, text);
  if (original[index]?.type !== 'message') throw new Error(`Output item ${index} is not answer text`);
  if (output[index] === original[index]) return output;
  const next = [...output];
  next[index] = original[index];
  return next;
}

// Splits indented JSON into keys, strings and other literals so the arguments can be coloured like code.
export function jsonTokens(text) {
  const tokens = [];
  const pattern = /("(?:[^"\\]|\\.)*")(\s*:)?|\b(?:true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g;
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    if (match.index > last) tokens.push({ kind: 'plain', text: text.slice(last, match.index) });
    if (match[1] && match[2]) {
      tokens.push({ kind: 'key', text: match[1] }, { kind: 'plain', text: match[2] });
    } else {
      tokens.push({ kind: match[1] ? 'string' : 'literal', text: match[0] });
    }
    last = match.index + match[0].length;
  }
  if (last < text.length) tokens.push({ kind: 'plain', text: text.slice(last) });
  return tokens;
}

function partsText(parts) {
  return (Array.isArray(parts) ? parts : [])
    .filter(part => part && typeof part.text === 'string')
    .map(part => part.text)
    .join('');
}

function prettyArguments(value) {
  if (!value) return '';
  if (typeof value !== 'string') return JSON.stringify(value, null, 2);
  try {
    return JSON.stringify(JSON.parse(value), null, 2);
  } catch {
    return value;
  }
}

function resultText(value) {
  if (value == null) return '';
  return typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value);
}
