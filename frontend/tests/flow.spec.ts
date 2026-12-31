import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

const EMAIL = process.env.E2E_EMAIL ?? 'admin@example.com';
const PASSWORD = process.env.E2E_PASSWORD ?? 'correct horse battery';
const SHOTS = process.env.E2E_SHOTS;

async function signIn(page: Page, email = EMAIL, password = PASSWORD) {
  await page.goto('/login');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill(password);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', { name: 'Projects' })).toBeVisible();
}

/** Every screen must be usable with assistive technology. */
async function check(page: Page, name: string) {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` });
  const { violations } = await new AxeBuilder({ page: page as never })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .analyze();
  expect(
    violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.html).join('\n')}`),
    name,
  ).toEqual([]);
}

/** Draws a square and a triangle in the browser and returns the picture as a file. */
async function picture(page: Page, seed: number) {
  const url = await page.evaluate((n) => {
    const canvas = document.createElement('canvas');
    canvas.width = 320;
    canvas.height = 240;
    const c = canvas.getContext('2d')!;
    c.fillStyle = `hsl(${n * 37} 30% 75%)`;
    c.fillRect(0, 0, 320, 240);
    c.fillStyle = '#c81e1e';
    c.fillRect(20 + (n % 5) * 10, 40 + (n % 7) * 10, 80, 80);
    return canvas.toDataURL('image/png');
  }, seed);
  return {
    name: `picture-${String(seed).padStart(2, '0')}.png`,
    mimeType: 'image/png',
    buffer: Buffer.from(url.split(',')[1], 'base64'),
  };
}
const square = (seed: number) => ({
  x: 20 + (seed % 5) * 10,
  y: 40 + (seed % 7) * 10,
  w: 80,
  h: 80,
});

/** Drag on the picture, given in image pixels. */
async function drag(page: Page, from: [number, number], to: [number, number]) {
  const canvas = page.getByTestId('canvas');
  const box = (await canvas.boundingBox())!;
  const [scale, x, y] = (await canvas.getAttribute('data-view'))!.split(',').map(Number);
  const at = (p: [number, number]) => [box.x + x + p[0] * scale, box.y + y + p[1] * scale] as const;
  await page.mouse.move(...at(from));
  await page.mouse.down();
  await page.mouse.move(...at([(from[0] + to[0]) / 2, (from[1] + to[1]) / 2]));
  await page.mouse.move(...at(to));
  await page.mouse.up();
}

/** Records a red square that moves to the right. Such a file does not even say how long it is. */
async function recording(page: Page) {
  const data = await page.evaluate(async () => {
    const canvas = document.createElement('canvas');
    canvas.width = 320;
    canvas.height = 240;
    const c = canvas.getContext('2d')!;
    const recorder = new MediaRecorder(canvas.captureStream(20), { mimeType: 'video/webm' });
    const pieces: Blob[] = [];
    recorder.ondataavailable = (e) => pieces.push(e.data);
    const start = performance.now();
    const timer = setInterval(() => {
      c.fillStyle = 'hsl(37 30% 75%)';
      c.fillRect(0, 0, 320, 240);
      c.fillStyle = '#c81e1e';
      c.fillRect(20 + ((performance.now() - start) / 1000) * 40, 80, 80, 80);
    }, 40);
    recorder.start();
    await new Promise((r) => setTimeout(r, 5000));
    const stopped = new Promise((r) => (recorder.onstop = r));
    recorder.stop();
    await stopped;
    clearInterval(timer);
    const bytes = new Uint8Array(await new Blob(pieces).arrayBuffer());
    return btoa(bytes.reduce((s, b) => s + String.fromCharCode(b), ''));
  });
  return { name: 'gate.webm', mimeType: 'video/webm', buffer: Buffer.from(data, 'base64') };
}

/** Add a video, track an object in it, use the frames, and run the model on it. */
async function video(page: Page, projectId: string) {
  await page.getByRole('link', { name: 'Videos' }).click();
  await expect(page.getByText('No videos yet')).toBeVisible();
  await check(page, 'videos-empty');
  await page.getByLabel('Choose videos').setInputFiles(await recording(page));
  const card = page.getByRole('link', { name: /gate\.webm/ });
  await expect(card).toBeVisible({ timeout: 90_000 });
  await check(page, 'videos');
  await card.click();
  await expect(page.getByRole('heading', { name: 'Find the part you need' })).toBeVisible();
  await page.getByLabel('End', { exact: true }).fill('nonsense');
  await expect(page.getByText('Write times like 1:30')).toBeVisible();
  await page.getByLabel('End', { exact: true }).fill('0:04');
  await expect(page.getByText('This makes 20 frames.')).toBeVisible();
  await check(page, 'video');
  await page.getByRole('button', { name: 'Cut this section' }).click();
  await page.getByRole('link', { name: 'Track objects, 0:00 to 0:04' }).click({ timeout: 90_000 });

  // Draw a box, go on, move it. The square moves 40 pixels a second, 8 per frame.
  await expect(page.getByText('Frame 1 of 20')).toBeVisible();
  await page.keyboard.press('1'); // it remembers the class that was used last
  await drag(page, [20, 80], [100, 160]);
  await expect(page.getByRole('heading', { name: 'square 1' })).toBeVisible();
  await page.keyboard.press('Shift+ArrowRight');
  await expect(page.getByText('Frame 11 of 20')).toBeVisible();
  await expect(page.getByText('The box is filled in.')).toBeVisible();
  await drag(page, [60, 120], [140, 120]);
  await expect(page.getByText('The box was set in this frame.')).toBeVisible();
  await page.keyboard.press('ArrowLeft');
  await expect(page.getByText('Frame 10 of 20')).toBeVisible();
  await check(page, 'track');
  await expect(page.getByText('Saved', { exact: true })).toBeVisible();
  const clipId = page.url().split('/').at(-1)!;
  const saved = await (await page.request.get(`/api/clips/${clipId}`)).json();
  expect(saved.tracks).toHaveLength(1);
  const [first, second] = saved.tracks[0].keyframes;
  expect([first.frame, second.frame]).toEqual([0, 10]);
  expect(Math.abs(second.box.x - first.box.x - 80)).toBeLessThan(3);

  // Playing goes to the end by itself.
  await page.getByRole('button', { name: 'Play (P)' }).click();
  await expect(page.getByText('Frame 20 of 20')).toBeVisible();

  // The model does it too, and does not add the same object again.
  await page.getByRole('button', { name: 'Track with your model' }).click();
  await expect(page.getByText(/^The model (followed|found nothing)/)).toBeVisible({
    timeout: 90_000,
  });
  await check(page, 'track-automatic');

  await page.getByLabel('How many').selectOption('2');
  await page.getByRole('button', { name: 'Add 10 labeled images' }).click();
  await page.getByRole('link', { name: 'Go to images' }).click({ timeout: 60_000 });
  await page.getByLabel('File name').fill('gate');
  const images = await (
    await page.request.get(`/api/projects/${projectId}/images?search=gate`)
  ).json();
  expect(images.total).toBe(10);

  await page.getByRole('link', { name: 'Videos' }).click();
  await page.getByRole('link', { name: /gate\.webm/ }).click();
  await expect(page.getByText('Frames in use')).toBeVisible();
  await page.getByRole('button', { name: 'Run', exact: true }).click();
  const player = page.locator('video');
  await expect(player).toBeVisible({ timeout: 90_000 });
  // The browser can really play it.
  await expect
    .poll(() => player.evaluate((v: HTMLVideoElement) => v.readyState > 0 && v.videoWidth))
    .toBe(320);
  await player.scrollIntoViewIfNeeded();
  await check(page, 'video-result');
}

test('from an empty project to an improved model', async ({ page }) => {
  await signIn(page);
  const name = `Squares ${Date.now()}`;
  await page.getByRole('button', { name: 'New project' }).first().click();
  await page.getByLabel('Name').fill(name);
  await page.getByLabel('Classes').fill('square, circle');
  await check(page, 'new-project');
  await page.getByRole('button', { name: 'Create project' }).click();
  await expect(page.getByText('No images yet')).toBeVisible();
  const projectId = page.url().split('/').at(-1)!;

  // Add images, one of them twice.
  await page.getByRole('button', { name: 'Add images' }).first().click();
  const files = await Promise.all(Array.from({ length: 16 }, (_, n) => picture(page, n)));
  await page.getByLabel('Choose files').setInputFiles([...files, files[0]]);
  await expect(page.getByText('Added 16 images. Skipped 1 duplicate.')).toBeVisible();
  await check(page, 'add-images');
  await page.getByRole('button', { name: 'Close' }).last().click();
  await expect(page.getByText('Label 10 more to train your first model.')).toBeVisible();
  await check(page, 'images');

  // Label the first image by hand.
  await page.getByRole('link', { name: 'Start labeling' }).click();
  await expect(page.getByTestId('canvas')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Labels on this image (0)' })).toBeVisible();
  const title = await page.getByText(/^picture-\d+\.png$/).textContent();
  const first = square(Number(title!.match(/\d+/)![0]));
  await drag(page, [first.x, first.y], [first.x + first.w, first.y + first.h]);
  await expect(page.getByRole('heading', { name: 'Labels on this image (1)' })).toBeVisible();
  await page.keyboard.press('2'); // change it to the second class, and back
  await expect(page.getByRole('button', { name: /^Delete label 1, circle/ })).toBeVisible();
  await page.keyboard.press('Control+z');
  await expect(page.getByRole('button', { name: /^Delete label 1, square/ })).toBeVisible();
  await page.keyboard.press('Control+z');
  await expect(page.getByRole('heading', { name: 'Labels on this image (0)' })).toBeVisible();
  await page.keyboard.press('Control+Shift+z');
  await expect(page.getByText('Saved', { exact: true })).toBeVisible();
  await check(page, 'label');

  // It survives a reload, and is exactly where it was drawn.
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Labels on this image (1)' })).toBeVisible();
  const imageId = page.url().split('/').at(-1)!;
  const saved = await (await page.request.get(`/api/images/${imageId}`)).json();
  for (const side of ['x', 'y', 'w', 'h'] as const) {
    expect(Math.abs(saved.labels[0].geometry[side] - first[side])).toBeLessThan(2);
  }
  await page.keyboard.press('Enter');
  await expect(page).not.toHaveURL(new RegExp(imageId));
  const after = await (await page.request.get(`/api/images/${imageId}`)).json();
  expect(after.status).toBe('labeled');

  // Changing a finished image and leaving at once must not lose the change.
  await page.goto(`/projects/${projectId}/label/${imageId}`);
  await page.getByRole('button', { name: 'Select (V)' }).click();
  await page
    .getByRole('button', { name: /^square$/ })
    .last()
    .click();
  await page.keyboard.press('Delete');
  await page.keyboard.press('ArrowRight');
  await expect(page).not.toHaveURL(new RegExp(imageId));
  await expect
    .poll(async () => (await (await page.request.get(`/api/images/${imageId}`)).json()).labels)
    .toHaveLength(0);

  // The rest goes through the API, to save time.
  const project = await (await page.request.get(`/api/projects/${projectId}`)).json();
  const list = await (await page.request.get(`/api/projects/${projectId}/images`)).json();
  for (const image of list.items.slice(0, 12)) {
    const { revision } = await (await page.request.get(`/api/images/${image.id}`)).json();
    const seed = Number(image.filename.match(/\d+/)[0]);
    const label = {
      type: 'box',
      class_id: project.classes[0].id,
      geometry: square(seed),
    };
    const response = await page.request.put(`/api/images/${image.id}/labels`, {
      headers: { 'X-Requested-With': 'e2e' },
      data: { labels: [label], revision, done: true },
    });
    expect(response.ok()).toBe(true);
  }

  // Train.
  await page.goto(`/projects/${projectId}/train`);
  await page.getByText('Fast', { exact: true }).click();
  await page.getByText('More options').click();
  await page.getByLabel('Passes over the images').fill('8');
  await page.getByLabel('Images at a time (batch size)').fill('4');
  await page.getByLabel('Learning rate').fill('0.0003');
  await page.getByLabel('Image size in pixels').fill('192');
  await check(page, 'train');
  await page.getByRole('button', { name: 'Start training' }).click();
  await expect(page.getByRole('progressbar', { name: 'Training progress' })).toBeVisible();
  await expect(page.getByText(/pass [2-9] of up to 8/)).toBeVisible({ timeout: 200_000 });
  await check(page, 'training');
  await page.getByText('Technical log').click();
  await expect(page.locator('pre')).toContainText('Training RFDETRNano on');
  const results = page.getByRole('link', { name: 'See results' });
  await expect(results).toBeVisible({ timeout: 400_000 });
  await results.click();
  await expect(page.getByText(/^It finds \d+ of \d+ object/)).toBeVisible();
  await check(page, 'results');

  // Try it on a new picture.
  await page.getByRole('button', { name: 'Try it on an image' }).click();
  await page.getByLabel('Image to try').setInputFiles(await picture(page, 33));
  await expect(page.getByText(/square \d+%|It found nothing/).first()).toBeVisible({
    timeout: 60_000,
  });
  await check(page, 'try');
  await page.getByRole('button', { name: 'Close' }).click();

  await video(page, projectId);
  await page.getByRole('link', { name: 'Results', exact: true }).click();

  // Let it choose what to label next.
  await page.getByRole('button', { name: 'Choose images' }).click();
  await page.getByLabel('How many images?').fill('2');
  await check(page, 'choose-images');
  await page.getByRole('dialog').getByRole('button', { name: 'Choose images' }).click();
  await page.getByRole('link', { name: 'Label these images' }).click({ timeout: 90_000 });
  await expect(page.getByTestId('canvas')).toBeVisible();
  await check(page, 'label-suggestions');

  // Export.
  await page.goto(`/projects/${projectId}/settings`);
  await expect(page.getByLabel('Name of square')).toBeVisible();
  await check(page, 'project-settings');
  await page.getByRole('button', { name: 'Prepare export' }).click();
  const download = page.waitForEvent('download');
  await page.getByRole('link', { name: 'Download zip' }).click({ timeout: 60_000 });
  expect((await download).suggestedFilename()).toBe(`${name.replace(' ', '_')}-coco.zip`);

  await page.getByRole('button', { name: 'Delete this project' }).click();
  await page.getByLabel(/^Type/).fill(name);
  await page.getByRole('button', { name: 'Delete for good' }).click();
  await expect(page.getByRole('heading', { name: 'Projects' })).toBeVisible();
  await expect(page.getByText(name)).toHaveCount(0);
});

test('invite a colleague who can only label', async ({ page, browser }) => {
  await signIn(page);
  await check(page, 'projects');
  await page.getByRole('link', { name: 'Settings' }).click();
  await check(page, 'people');
  await page.getByRole('button', { name: 'Invite someone' }).click();
  const email = `annotator-${Date.now()}@example.com`;
  await page.getByLabel('Email').fill(email);
  await page.getByRole('button', { name: 'Create link' }).click();
  const link = new URL(await page.getByLabel('Link', { exact: true }).inputValue());

  const other = await (await browser.newContext({ ignoreHTTPSErrors: true })).newPage();
  await other.goto(new URL(link.pathname, page.url()).href);
  await expect(other.getByText(`For ${email}`)).toBeVisible();
  await check(other, 'join');
  await other.getByLabel('Your name').fill('Ann');
  await other.getByLabel('Password').fill('a long enough password');
  await other.getByRole('button', { name: 'Create account' }).click();
  await expect(other.getByRole('heading', { name: 'Projects' })).toBeVisible();
  await expect(other.getByRole('button', { name: 'New project' })).toHaveCount(0);
  await expect(other.getByRole('link', { name: 'Settings' })).toHaveCount(0);
  await other.goto('/settings');
  await expect(other.getByText('You do not have access to this page')).toBeVisible();
  await other.getByRole('button', { name: 'Sign out' }).click();
  await expect(other.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  await check(other, 'login');
});

test('workers, system and the other pages', async ({ page }) => {
  await signIn(page);
  await page.getByRole('link', { name: 'Workers' }).click();
  await expect(page.getByRole('heading', { name: 'This server' })).toBeVisible();
  await check(page, 'workers');
  await page.getByRole('button', { name: 'Add worker' }).click();
  const name = `gpu-${Date.now()}`;
  await page.getByLabel('Name').fill(name);
  await page.getByRole('button', { name: 'Continue' }).click();
  await expect(page.getByLabel('Install command')).toHaveValue(/install\.sh \| VF_URL=/);
  await check(page, 'add-worker');
  await page.getByRole('button', { name: 'Done' }).click();
  const card = page.getByRole('listitem').filter({ hasText: name });
  await card.getByRole('button', { name: 'Remove' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Remove' }).click();
  await expect(card).toHaveCount(0);

  for (const [path, heading] of [
    ['/settings/system', 'Recent jobs'],
    ['/settings/activity', 'Settings'],
    ['/models', 'Models'],
    ['/account', 'Your account'],
  ]) {
    await page.goto(path);
    await expect(page.getByRole('heading', { name: heading }).first()).toBeVisible();
    await page.waitForLoadState('networkidle');
    await check(page, path.split('/').at(-1)!);
  }
  await page.goto('/nowhere');
  await expect(page.getByText('This page does not exist')).toBeVisible();

  // It still works on a phone.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/projects');
  await page.getByRole('button', { name: 'Menu' }).click();
  await page.getByRole('link', { name: 'Models' }).click();
  await expect(page.getByRole('heading', { name: 'Models' })).toBeVisible();
  await check(page, 'phone');
});
