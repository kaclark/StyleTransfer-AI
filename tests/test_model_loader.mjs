import { test } from 'node:test';
import assert from 'node:assert/strict';
import { loadModel } from '../model-loader.js';

test('local models avoid external requests', async () => {
  const urls = [];
  const model = {};
  const tf = { loadGraphModel: async url => { urls.push(url); return model; } };
  assert.equal(await loadModel(tf, 'style', ['http://localhost/models/', 'https://fallback/']), model);
  assert.deepEqual(urls, ['http://localhost/models/style/model.json']);
});

test('failed model host falls back to next origin', async () => {
  const urls = [];
  const model = {};
  const tf = { loadGraphModel: async url => {
    urls.push(url);
    if (urls.length === 1) throw new Error('Load failed');
    return model;
  } };
  assert.equal(await loadModel(tf, 'style', ['http://localhost/models/', 'https://fallback/']), model);
  assert.equal(urls.length, 2);
  assert.equal(urls[1], 'https://fallback/style/model.json');
});

test('all failed hosts produce URLs and recovery instructions', async () => {
  const tf = { loadGraphModel: async () => { throw new Error('Load failed'); } };
  await assert.rejects(loadModel(tf, 'style', ['https://one/', 'https://two/']), error => {
    assert.match(error.message, /uv run serve.py/);
    assert.match(error.message, /https:\/\/one\/style\/model.json/);
    assert.match(error.message, /https:\/\/two\/style\/model.json/);
    return true;
  });
});
