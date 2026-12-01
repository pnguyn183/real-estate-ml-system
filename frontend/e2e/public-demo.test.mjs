import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import path from 'node:path';
import test from 'node:test';

import { chromium } from 'playwright-core';
import { preview } from 'vite';


function browserPath() {
  const configured = process.env.PLAYWRIGHT_BROWSER_PATH;
  const candidates = configured ? [configured] : process.platform === 'win32' ? [
    'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
    'C:\\Program Files\\Microsoft Edge\\Application\\msedge.exe',
    path.join(process.env.LOCALAPPDATA || '', 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
  ] : process.platform === 'darwin' ? [
    '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  ] : [
    '/usr/bin/microsoft-edge',
    '/usr/bin/google-chrome',
    '/usr/bin/chromium',
  ];
  const selected = candidates.find((candidate) => candidate && existsSync(candidate));
  assert.ok(selected, 'Set PLAYWRIGHT_BROWSER_PATH to an installed Chromium/Edge executable.');
  return selected;
}


test('public evidence demo renders and opens the protected workspace', { timeout: 60_000 }, async (context) => {
  const server = await preview({
    preview: { host: '127.0.0.1', port: 4173, strictPort: false },
  });
  context.after(() => new Promise((resolve, reject) => {
    server.httpServer.close((error) => error ? reject(error) : resolve());
  }));
  const url = server.resolvedUrls?.local[0] || 'http://127.0.0.1:4173/';

  const browser = await chromium.launch({
    executablePath: browserPath(),
    headless: true,
  });
  context.after(() => browser.close());
  const page = await browser.newPage();
  context.after(() => page.close());
  const pageErrors = [];
  page.on('pageerror', (error) => pageErrors.push(error.message));

  await page.goto(url, { waitUntil: 'networkidle' });
  await page.getByRole('heading', { name: /Bi\u1ebfn lu\u1ed3ng tin \u0111\u0103ng/ }).waitFor();

  const body = await page.locator('body').innerText();
  assert.match(body, /S\u01a1 \u0111\u1ed3 ki\u1ebfn tr\u00fac t\u01b0\u01a1ng t\u00e1c/i);
  assert.match(body, /30 th\u00e0nh ph\u1ea7n \u00b7 8 kh\u1ed1i ch\u1ee9c n\u0103ng \u00b7 8 lu\u1ed3ng ch\u00ednh/i);
  assert.match(body, /N\u0103ng l\u1ef1c v\u1eadn h\u00e0nh/i);
  assert.match(body, /docs\/evidence\/container-lifecycle-recovery-20261114\.json/);
  assert.match(body, /N\u0103ng l\u1ef1c \u0111\u00e3 x\u00e1c nh\u1eadn v\u00e0 l\u1ed9 tr\u00ecnh ph\u00e1t tri\u1ec3n/i);
  assert.equal(await page.getByRole('button', { name: /Ch\u1ecdn lu\u1ed3ng/ }).count(), 8);
  assert.doesNotMatch(body, /Guland/i);
  assert.equal(await page.locator('[data-edge-id]').count(), 0);
  assert.equal(await page.getByRole('button', { name: 'Ch\u1ea1y lu\u1ed3ng minh h\u1ecda' }).isDisabled(), true);

  await page.getByRole('button', { name: /Xem chi ti\u1ebft C\u1ee5m Kafka \u00b7 3 broker/ }).click();
  await page.getByRole('heading', { name: 'C\u1ee5m Kafka \u00b7 3 broker' }).waitFor();
  await page.getByRole('button', { name: 'real_estate_raw', exact: true }).waitFor();
  await page.getByText(/\u0110ang xem c\u00e1c k\u1ebft n\u1ed1i tr\u1ef1c ti\u1ebfp/).waitFor();
  assert.equal(await page.locator('[data-edge-id]').count(), 2);

  await page.getByRole('button', { name: 'Ch\u1ecdn lu\u1ed3ng D\u1eef li\u1ec7u t\u1eeb ngu\u1ed3n \u0111\u1ebfn m\u00f4 h\u00ecnh' }).click();
  assert.equal(await page.locator('[data-edge-id]').count(), 6);
  assert.deepEqual(await page.locator('[data-edge-id] text').allTextContents(), ['1', '2', '3', '4', '5', '6']);

  await page.getByRole('button', { name: 'Ch\u1ea1y lu\u1ed3ng minh h\u1ecda' }).click();
  await page.getByText(/\u0110ang m\u00f4 ph\u1ecfng t\u1ea1i Alonhadat \/ Homedy/).waitFor();
  await page.waitForTimeout(1_700);
  assert.ok(await page.locator('[data-edge-state="complete"]').count() >= 1);
  assert.equal(await page.locator('[data-edge-state="active"]').count(), 1);
  await page.getByText(/Lu\u1ed3ng .*D\u1eef li\u1ec7u t\u1eeb ngu\u1ed3n \u0111\u1ebfn m\u00f4 h\u00ecnh.* \u0111\u00e3 ho\u00e0n t\u1ea5t/).waitFor({ timeout: 15_000 });
  assert.equal(await page.locator('[data-edge-state="complete"]').count(), 6);
  assert.equal(await page.locator('[data-edge-state="active"]').count(), 0);

  await page.getByRole('button', { name: 'Ch\u1ecdn lu\u1ed3ng Ho\u1ea1t \u0111\u1ed9ng c\u1ee7a Agent tr\u00edch xu\u1ea5t' }).click();
  await page.getByRole('button', { name: /Xem chi ti\u1ebft Agent tr\u00edch xu\u1ea5t/ }).click();
  await page.getByRole('heading', { name: 'Agent tr\u00edch xu\u1ea5t' }).waitFor();
  await page.getByText(/Agent ch\u1ec9 d\u00f9ng LLM \u0111\u1ec3 b\u1ed5 sung tr\u01b0\u1eddng c\u00f2n thi\u1ebfu/).waitFor();

  await page.getByRole('button', { name: 'Ch\u1ecdn lu\u1ed3ng Theo d\u00f5i v\u1eadn h\u00e0nh' }).click();
  await page.getByRole('button', { name: 'Ch\u1ea1y lu\u1ed3ng minh h\u1ecda' }).click();
  await page.getByText(/N\u0103m nh\u00f3m d\u1ecbch v\u1ee5 ph\u00e1t ch\u1ec9 s\u1ed1/).waitFor();
  await page.getByText(/Lu\u1ed3ng .*Theo d\u00f5i v\u1eadn h\u00e0nh.* \u0111\u00e3 ho\u00e0n t\u1ea5t/).waitFor({ timeout: 6_000 });

  await page.getByRole('button', { name: 'Ch\u1ecdn lu\u1ed3ng Ho\u1ea1t \u0111\u1ed9ng c\u1ee7a Agent \u0111i\u1ec1u ti\u1ebft t\u1ea3i' }).click();
  assert.equal(await page.locator('[data-edge-id]').count(), 10);

  await page.getByRole('button', { name: 'Ch\u1ecdn lu\u1ed3ng \u0110\u00e1nh gi\u00e1 d\u1ef1 b\u00e1o t\u1ea3i' }).click();
  await page.getByRole('button', { name: /Xem chi ti\u1ebft D\u1ef1 b\u00e1o t\u1ea3i tr\u01b0\u1edbc 5 \/ 10 ph\u00fat/ }).click();
  const forecastHeading = page.getByRole('heading', { name: 'D\u1ef1 b\u00e1o t\u1ea3i tr\u01b0\u1edbc 5 / 10 ph\u00fat' });
  await forecastHeading.waitFor();
  await forecastHeading.locator('..').getByText(/ch\u01b0a n\u1ed1i v\u00e0o b\u1ed9 \u0111i\u1ec1u khi\u1ec3n v\u1eadn h\u00e0nh/).waitFor();

  await page.getByRole('button', { name: /M\u1edf khu v\u1ef1c d\u1ef1 \u0111o\u00e1n/ }).click();
  await page.getByRole('heading', { name: 'Sign in' }).waitFor();
  await page.getByRole('button', { name: /Quay l\u1ea1i demo h\u1ec7 th\u1ed1ng/ }).click();
  await page.getByRole('heading', { name: /Bi\u1ebfn lu\u1ed3ng tin \u0111\u0103ng/ }).waitFor();

  assert.deepEqual(pageErrors, []);
});
