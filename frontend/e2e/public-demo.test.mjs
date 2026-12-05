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
  const overviewTitle = 'Xử lý tin đăng và dự đoán giá bất động sản';
  await page.getByRole('heading', { name: overviewTitle }).waitFor();

  const root = page.locator('html');
  const themeButton = page.getByRole('button', { name: 'Chuyển sang giao diện sáng' });
  const diagram = page.locator('#system-flow div.overflow-auto[aria-label]').first();
  const darkBackground = await diagram.evaluate((element) => getComputedStyle(element).backgroundColor);
  assert.equal(await root.getAttribute('data-theme'), 'dark');
  await themeButton.click();
  assert.equal(await root.getAttribute('data-theme'), 'light');
  const lightBackground = await diagram.evaluate((element) => getComputedStyle(element).backgroundColor);
  assert.notEqual(lightBackground, darkBackground);
  await page.reload();
  await page.getByRole('heading', { name: overviewTitle }).waitFor();
  assert.equal(await root.getAttribute('data-theme'), 'light');
  assert.equal(await diagram.evaluate((element) => getComputedStyle(element).backgroundColor), lightBackground);

  const body = await page.locator('body').innerText();
  assert.match(body, /docs\/evidence\/container-lifecycle-recovery-20261114\.json/);
  assert.doesNotMatch(body, /Stress Agent · tạo tải thử|MongoDB · dữ liệu vận hành|Giao diện React/i);
  assert.equal(await page.getByRole('button', { name: /Ch\u1ecdn lu\u1ed3ng/ }).count(), 8);
  assert.doesNotMatch(body, /Guland/i);
  assert.equal(await page.locator('[data-edge-id]').count(), 0);
  assert.equal(await page.getByRole('button', { name: 'Ch\u1ea1y lu\u1ed3ng minh h\u1ecda' }).isDisabled(), true);

  const navigation = page.getByRole('navigation', { name: 'Điều hướng các mục' });
  await navigation.getByRole('link', { name: 'Agent cân bằng tải' }).click();
  await page.waitForURL('**/#feedback-control');
  await page.getByRole('heading', { name: 'Agent điều phối cân bằng tải' }).waitFor();
  assert.deepEqual(await page.locator('#feedback-control ol h4').allTextContents(), [
    'RAM khả dụng 9,73%', 'Dừng mongo-express', 'Khởi động lại container', 'Kafka Lag = 0',
  ]);
  await navigation.getByRole('link', { name: 'Luồng kiến trúc' }).click();
  await page.waitForURL('**/#system-flow');
  await page.getByRole('heading', { name: 'Luồng kiến trúc hoạt động của hệ thống' }).waitFor();

  const kafkaCluster = page.getByRole('button', { name: 'Xem chi tiết Kafka Cluster', exact: true });
  const processorCluster = page.getByRole('button', { name: 'Xem chi tiết Processor Cluster', exact: true });
  for (const member of [1, 2, 3]) {
    await kafkaCluster.getByText(`Broker ${member}`, { exact: true }).waitFor();
    await processorCluster.getByText(`Processor ${member}`, { exact: true }).waitFor();
  }
  await page.getByRole('button', { name: 'Xem chi tiết Source Adapters', exact: true }).waitFor();
  await kafkaCluster.click();
  await page.getByRole('heading', { name: 'Kafka Cluster', exact: true }).waitFor();
  const details = page.locator('#pipeline-stage-detail');
  for (const label of ['Input', 'Processing', 'Output']) {
    await details.getByRole('heading', { name: label, exact: true }).waitFor();
  }
  await page.getByRole('button', { name: 'real_estate_raw', exact: true }).waitFor();
  await page.getByText(/\u0110ang xem c\u00e1c k\u1ebft n\u1ed1i tr\u1ef1c ti\u1ebfp/).waitFor();
  assert.equal(await page.locator('[data-edge-id]').count(), 2);

  assert.equal(await page.getByRole('button', { name: 'Xem chi tiết Người dùng', exact: true }).count(), 0);
  await page.getByRole('button', { name: 'Chọn luồng Dự đoán giá cho người dùng' }).click();
  assert.equal(await page.locator('[data-edge-id]').count(), 2);
  await page.locator('[data-edge-id="api-ui"]').waitFor();
  await page.locator('[data-edge-id="model-api"]').waitFor();
  await page.getByRole('button', { name: 'Chạy luồng minh họa' }).click();
  await page.getByText('Đang mô phỏng tại Giao diện.', { exact: true }).waitFor();
  await page.getByText('Luồng “Dự đoán giá cho người dùng” đã hoàn tất.', { exact: true }).waitFor();
  await details.getByRole('heading', { name: 'Giao diện', exact: true }).waitFor();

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

  await page.getByRole('button', { name: 'Chọn luồng Hoạt động của Extraction Agent' }).click();
  await page.getByRole('button', { name: 'Xem chi tiết Extraction Agent', exact: true }).click();
  await page.getByRole('heading', { name: 'Extraction Agent', exact: true }).waitFor();
  await page.getByText(/Agent ch\u1ec9 d\u00f9ng LLM \u0111\u1ec3 b\u1ed5 sung tr\u01b0\u1eddng c\u00f2n thi\u1ebfu/).waitFor();

  await page.getByRole('button', { name: 'Ch\u1ecdn lu\u1ed3ng Theo d\u00f5i v\u1eadn h\u00e0nh' }).click();
  await page.getByRole('button', { name: 'Ch\u1ea1y lu\u1ed3ng minh h\u1ecda' }).click();
  await page.getByText(/N\u0103m nh\u00f3m d\u1ecbch v\u1ee5 ph\u00e1t ch\u1ec9 s\u1ed1/).waitFor();
  await page.getByText(/Lu\u1ed3ng .*Theo d\u00f5i v\u1eadn h\u00e0nh.* \u0111\u00e3 ho\u00e0n t\u1ea5t/).waitFor({ timeout: 6_000 });

  await page.getByRole('button', { name: 'Chọn luồng Hoạt động của LLM Feedback Control Agent' }).click();
  assert.equal(await page.locator('[data-edge-id]').count(), 10);

  await page.getByRole('button', { name: 'Ch\u1ecdn lu\u1ed3ng \u0110\u00e1nh gi\u00e1 d\u1ef1 b\u00e1o t\u1ea3i' }).click();
  await page.getByRole('button', { name: 'Xem chi tiết Load Forecast', exact: true }).click();
  const forecastHeading = page.getByRole('heading', { name: 'Load Forecast', exact: true });
  await forecastHeading.waitFor();
  await forecastHeading.locator('..').getByText(/ch\u01b0a n\u1ed1i v\u00e0o b\u1ed9 \u0111i\u1ec1u khi\u1ec3n v\u1eadn h\u00e0nh/).waitFor();

  await page.getByRole('button', { name: /M\u1edf khu v\u1ef1c d\u1ef1 \u0111o\u00e1n/ }).click();
  await page.getByRole('heading', { name: 'Sign in' }).waitFor();
  const email = page.getByRole('textbox', { name: 'Email' });
  const lightInput = await email.evaluate((element) => getComputedStyle(element).backgroundColor);
  await page.getByRole('button', { name: 'Chuyển sang giao diện tối' }).click();
  assert.equal(await root.getAttribute('data-theme'), 'dark');
  await page.waitForFunction((previous) => {
    const input = document.querySelector('input[type="email"]');
    return input && getComputedStyle(input).backgroundColor !== previous;
  }, lightInput);
  await page.getByRole('button', { name: /Quay l\u1ea1i demo h\u1ec7 th\u1ed1ng/ }).click();
  await page.getByRole('heading', { name: overviewTitle }).waitFor();

  assert.deepEqual(pageErrors, []);

  const mobile = await browser.newPage({ viewport: { width: 390, height: 844 } });
  context.after(() => mobile.close());
  await mobile.goto(url);
  await mobile.getByRole('heading', { name: overviewTitle }).waitFor();
  const mobileNavigation = mobile.getByRole('navigation', { name: 'Điều hướng các mục' });
  assert.equal(await mobileNavigation.isVisible(), false);
  await mobile.getByText('Mục lục', { exact: true }).click();
  await mobileNavigation.getByRole('link', { name: 'Luồng kiến trúc' }).click();
  await mobile.waitForURL('**/#system-flow');
  assert.equal(await mobileNavigation.isVisible(), false);
  assert.equal(await mobile.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
});
