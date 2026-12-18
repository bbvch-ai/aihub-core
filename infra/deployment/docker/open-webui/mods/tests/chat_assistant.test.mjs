import assert from 'node:assert/strict';
import test from 'node:test';
import { ChatAssistant, maxAssistantDescriptionLength, maxAssistantNameLength } from '../chat_assistant.mjs';

const alpha = { id: 'a', name: 'Alpha' };
const beta = { id: 'b', name: 'Beta', info: { meta: { description: 'Knows B' } } };
const hidden = { id: 'h', name: 'Hidden', info: { meta: { hidden: true } } };

test('takes the user\'s own default first', () => {
  const assistant = ChatAssistant.of({ models: [alpha, beta], settings: { models: ['b'] }, config: { default_models: 'a' } });
  assert.equal(assistant.name, 'Beta');
});

test('takes the configured default when the user set none', () => {
  const assistant = ChatAssistant.of({ models: [alpha, beta], settings: {}, config: { default_models: 'x,b' } });
  assert.equal(assistant.name, 'Beta');
});

test('falls back to the first visible model', () => {
  const assistant = ChatAssistant.of({ models: [hidden, alpha], settings: { models: ['h'] }, config: {} });
  assert.deepEqual(assistant, { id: 'a', name: 'Alpha', description: null });
});

test('prefers the localized name and description, by region then language', () => {
  const model = {
    id: 'a', name: 'Alpha',
    info: { meta: { description: 'English', i18n: { de: { name: 'Alfa', description: 'Deutsch' }, 'de-CH': { name: 'Älfa' } } } }
  };
  assert.deepEqual(ChatAssistant.of({ models: [model] }, 'de-CH'), { id: 'a', name: 'Älfa', description: 'Deutsch' });
});

test('shows the deployment\'s placeholder description over the model\'s', () => {
  const config = { license_metadata: { chat_placeholder_description: 'Ask us anything' } };
  assert.equal(ChatAssistant.of({ models: [beta], config }).description, 'Ask us anything');
});

test('falls back to the id when a model has no name', () => {
  assert.equal(ChatAssistant.of({ models: [{ id: 'plain' }] }).name, 'plain');
});

test('names none without a visible model', () => {
  assert.equal(ChatAssistant.of({ models: [hidden] }), null);
  assert.equal(ChatAssistant.of({ models: undefined }), null);
});

test('cuts long texts to what the chat page accepts', () => {
  const long = { id: 'l', name: 'n'.repeat(500), info: { meta: { description: 'd'.repeat(1000) } } };
  const assistant = ChatAssistant.of({ models: [long] });
  assert.equal(assistant.name.length, maxAssistantNameLength);
  assert.equal(assistant.description.length, maxAssistantDescriptionLength);
});
