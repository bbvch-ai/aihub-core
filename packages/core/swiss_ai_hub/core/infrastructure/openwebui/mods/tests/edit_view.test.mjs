import assert from 'node:assert/strict';
import test from 'node:test';
import { jsonTokens, outputRows, withAnswer, withMessageText } from '../bundled/edit-view/rows.js';

const answer = [
  { type: 'reasoning', id: 'r1', content: [{ type: 'output_text', text: 'Checking the request' }], summary: null },
  { type: 'function_call', id: 'fc1', call_id: 'c1', name: 'Read web pages', arguments: '{"urls": ["https://example.com"]}', status: 'completed' },
  { type: 'function_call_output', id: 'fco1', call_id: 'c1', status: 'completed', output: [{ type: 'input_text', text: 'Page text' }] },
  { type: 'message', id: 'm1', role: 'assistant', content: [{ type: 'output_text', text: '## Answer\n\nIt is sunny.' }] }
];

test('a stored answer becomes a thought, one tool row with its result, and the answer text', () => {
  assert.deepEqual(outputRows(answer), [
    { kind: 'reasoning', index: 0, label: 'Thought', text: 'Checking the request' },
    { kind: 'tool', index: 1, label: 'Read web pages', arguments: '{\n  "urls": [\n    "https://example.com"\n  ]\n}', result: 'Page text' },
    { kind: 'message', index: 3, label: 'Text', text: '## Answer\n\nIt is sunny.' }
  ]);
});

test('a tool call without a stored result shows no result', () => {
  const [row] = outputRows([{ type: 'function_call', call_id: 'c9', name: 'search', arguments: 'not json' }]);
  assert.deepEqual(row, { kind: 'tool', index: 0, label: 'search', arguments: 'not json', result: '' });
});

test('editing the answer replaces only its text and leaves every other item untouched', () => {
  const edited = withMessageText(answer, 3, 'It is sunny in Zurich.');
  assert.deepEqual(edited.slice(0, 3), answer.slice(0, 3));
  assert.equal(edited[3].id, 'm1');
  assert.deepEqual(edited[3].content, [{ type: 'output_text', text: 'It is sunny in Zurich.' }]);
  assert.equal(answer[3].content[0].text, '## Answer\n\nIt is sunny.');
});

test('only answer text can be edited', () => {
  for (const index of [0, 1, 2, 9]) {
    assert.throws(() => withMessageText(answer, index, 'changed'), /is not answer text/);
  }
});

test('an answer whose editor still holds what it opened with stays the stored output itself', () => {
  assert.equal(withAnswer(answer, answer, 3, '## Answer\n\nIt is sunny.', true), answer);
});

test('an answer edited and then changed back is restored exactly as it was stored', () => {
  const edited = withAnswer(answer, answer, 3, 'It is **sunny**.', false);
  assert.deepEqual(edited[3].content, [{ type: 'output_text', text: 'It is **sunny**.' }]);
  const restored = withAnswer(edited, answer, 3, 'Answer\n\nIt is sunny.', true);
  assert.notEqual(restored, edited);
  assert.equal(restored[3], answer[3]);
  assert.deepEqual(restored, answer);
});

test('only answer text is restored', () => {
  assert.throws(() => withAnswer(answer, answer, 1, 'changed', true), /is not answer text/);
});

test('tool arguments split into keys, strings and literals and join back to the same text', () => {
  const text = '{\n  "query": "roses \\"red\\"",\n  "limit": 5,\n  "exact": true,\n  "tags": null\n}';
  const tokens = jsonTokens(text);
  assert.equal(tokens.map(token => token.text).join(''), text);
  assert.deepEqual(tokens.filter(token => token.kind !== 'plain'), [
    { kind: 'key', text: '"query"' },
    { kind: 'string', text: '"roses \\"red\\""' },
    { kind: 'key', text: '"limit"' },
    { kind: 'literal', text: '5' },
    { kind: 'key', text: '"exact"' },
    { kind: 'literal', text: 'true' },
    { kind: 'key', text: '"tags"' },
    { kind: 'literal', text: 'null' }
  ]);
});

test('unknown items are left out, and a thought shown as summary keeps its summary text', () => {
  const rows = outputRows([
    { type: 'open_webui:context_compaction' },
    { type: 'reasoning', summary: [{ type: 'summary_text', text: 'Short summary' }], content: [{ type: 'output_text', text: 'Long' }] }
  ]);
  assert.deepEqual(rows, [{ kind: 'reasoning', index: 1, label: 'Thought', text: 'Short summary' }]);
});
