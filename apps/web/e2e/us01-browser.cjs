/* US-01 browser E2E: real UI + real preprod API + persisted reply. */
const { chromium } = require(
  process.env.JEWELAI_PLAYWRIGHT_MODULE || "playwright",
);
const assert = require("node:assert/strict"),
  nodeCrypto = require("node:crypto");
const WEB = "https://preprod.jewellai.online",
  API = "https://api.preprod.jewellai.online";
const PROFESSIONAL_REQUEST =
  "Design an elegant pair of 18K white gold earrings featuring oval-cut, deep cornflower-blue sapphires complemented by round brilliant-cut and pear-shaped diamonds. A contemporary interpretation of classic fine jewelry, with balanced proportions, refined composition, delicate prong settings and minimal visible metal. Ensure a structurally sound, manufacturable design. Photorealistic jewelry rendering, realistic gemstone optics, three-quarter view, clean white background.";
const cases = [
  [
    "ru",
    "Хочу элегантные серьги из белого золота с двумя сапфирами",
    true,
    "RR-C25",
  ],
  [
    "en",
    "I want elegant white gold earrings with two sapphires",
    true,
    "RR-C25",
  ],
  [
    "ru",
    "Подойдут ли серьги из белого золота с двумя сапфирами?",
    false,
    "RR-C25",
  ],
  ["en", "Would white gold earrings with two sapphires work?", false, "RR-C25"],
  ["en", PROFESSIONAL_REQUEST, true, "RR-C25"],
  ["en", PROFESSIONAL_REQUEST, true, "RR-C18"],
  ["en", PROFESSIONAL_REQUEST, true, "RR-C09"],
];
const report = (x) => console.log("US01_BROWSER " + JSON.stringify(x));
async function run() {
  let browser, token, key, ctx;
  const email =
    "us01-ui-" + nodeCrypto.randomBytes(8).toString("hex") + "@example.com";
  const password = nodeCrypto.randomBytes(20).toString("hex") + "Aa9!";
  const results = [];
  try {
    browser = await chromium.launch({
      headless: true,
      channel: process.env.JEWELAI_CHROME_PATH ? undefined : "chrome",
      ...(process.env.JEWELAI_CHROME_PATH
        ? { executablePath: process.env.JEWELAI_CHROME_PATH }
        : {}),
    });
    ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await ctx.newPage();
    const config = await (
      await ctx.request.get(WEB + "/runtime-config.js")
    ).text();
    const m = config.match(
      /window\.__JEWELAI_RUNTIME_CONFIG__\s*=\s*(\{.*?\});/,
    );
    assert(m, "Runtime config missing");
    const data = JSON.parse(m[1]);
    key = data.identityPlatformApiKey;
    assert.equal(data.apiBaseUrl, API);
    const signup = await ctx.request.post(
      "https://identitytoolkit.googleapis.com/v1/accounts:signUp?key=" +
        encodeURIComponent(key),
      { data: { email, password, returnSecureToken: true } },
    );
    assert.equal(signup.status(), 200, "Disposable identity signup");
    token = (await signup.json()).idToken;
    await page.goto(WEB + "/login");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Sign in securely" }).click();
    await page
      .getByRole("heading", { name: "Your organizations" })
      .waitFor({ timeout: 30000 });
    await page.getByLabel("Organization name").fill("US01 QA " + Date.now());
    await page.getByRole("button", { name: "Create organization" }).click();
    await page
      .getByRole("heading", { name: "Projects", exact: true })
      .waitFor({ timeout: 30000 });
    await page.getByLabel("Project name").fill("US01 only browser E2E");
    const projectCreated = page.waitForResponse(
      (r) => r.request().method() === "POST" && r.url().includes("/projects"),
      { timeout: 30000 },
    );
    await page.getByRole("button", { name: "Create project" }).click();
    const projectResponse = await projectCreated;
    assert(
      [200, 201].includes(projectResponse.status()),
      "Project creation failed HTTP " + projectResponse.status(),
    );
    const sessionsHeading = page.getByRole("heading", {
      name: "Design sessions",
    });
    const projectLink = page
      .getByRole("link", { name: /View design sessions/ })
      .first();
    await Promise.race([
      sessionsHeading
        .waitFor({ timeout: 30000 })
        .then(() => true)
        .catch(() => false),
      projectLink
        .waitFor({ timeout: 30000 })
        .then(() => true)
        .catch(() => false),
    ]);
    if (!(await sessionsHeading.isVisible())) await projectLink.click();
    for (let i = 0; i < cases.length; i++) {
      const [locale, source, positive, roleId] = cases[i],
        start = Date.now();
      try {
        await page
          .getByRole("heading", { name: "Design sessions" })
          .waitFor({ timeout: 30000 });
        await page.getByLabel("Conversation role").selectOption(roleId);
        await page.getByLabel("Language").selectOption(locale);
        await page.getByRole("button", { name: "Start session" }).click();
        const ru = locale === "ru";
        await page
          .getByRole("heading", {
            name: ru ? "Опишите украшение" : "Describe your jewelry",
          })
          .waitFor({ timeout: 30000 });
        await page
          .getByLabel(ru ? "Исходное описание" : "Your original description")
          .fill(source);
        const serverReply = page.waitForResponse(
          (r) =>
            r.url().includes("/prompt-enrichment/first-turn") &&
            r.request().method() === "POST",
          { timeout: 90000 },
        );
        await page
          .getByRole("button", {
            name: ru ? "Отправить описание" : "Send description",
          })
          .click();
        const wire = await serverReply;
        assert(
          [200, 201].includes(wire.status()),
          "Real server first-turn request did not succeed: " + wire.status(),
        );
        const data = await wire.json();
        assert.equal(data.evidence?.meaning_origin, "model");
        assert.equal(data.delivered_reply?.origin, "model");
        assert.equal(data.delivery_status, "delivered");
        assert.equal(data.evidence?.request?.original_text, source);
        const design = data.current_revision?.design || {};
        const facts = {
          type: design.jewelry_type?.value,
          metal: design.metal?.material?.value,
          color: design.metal?.color?.value,
        };
        assert.deepEqual(
          facts,
          positive
            ? { type: "earrings", metal: "gold", color: "white" }
            : { type: undefined, metal: undefined, color: undefined },
        );
        assert(
          !design.side_stones || Object.keys(design.side_stones).length === 0,
          "Invented side-stone allocation",
        );
        if (source === PROFESSIONAL_REQUEST) {
          assert.notEqual(
            data.current_brief,
            "No design facts accepted yet.",
            "Professional request lost every explicit fact",
          );
          assert(
            !/\b(two|2|два|две|двумя)\b/i.test(data.delivered_reply.text),
            "Model invented sapphire count not in original request",
          );
          assert(
            !data.evidence.observations.some((o) => o.kind === "count"),
            "Original professional request was assigned a fabricated count",
          );
        }
        const receipt = page.getByRole("region", {
          name: ru ? "Проверенное первое сообщение" : "Verified first turn",
        });
        await receipt.waitFor({ timeout: 90000 });
        await receipt
          .getByRole("heading", {
            name: ru ? "Сохранённый ответ модели" : "Saved model reply",
          })
          .waitFor();
        const before = await receipt.innerText();
        assert(before.includes(source), "Original input is missing from UI");
        await page.reload();
        const savedRegion = page.getByRole("region", {
          name: ru ? "Проверенное первое сообщение" : "Verified first turn",
        });
        const view = page.getByRole("button", {
          name: ru
            ? "Открыть сохранённый ответ первого сообщения"
            : "View saved first-turn reply",
        });
        await page
          .getByText(
            ru
              ? "Загружаем контракт первого сообщения…"
              : "Loading first-turn contract…",
          )
          .waitFor({ state: "hidden", timeout: 30000 });
        await page
          .getByRole("heading", {
            name: ru ? "Создайте своё украшение" : "Design your piece",
          })
          .or(savedRegion)
          .first()
          .waitFor({ timeout: 30000 });
        if (!(await savedRegion.isVisible())) {
          if (await view.isVisible()) await view.click();
          else
            throw new Error(
              "Reload did not restore US-01 first turn; visible screen: " +
                (await page.locator("body").innerText()).slice(0, 460),
            );
        }
        const after = await savedRegion.innerText();
        assert.equal(
          after,
          before,
          "Saved user input, model reply or design changed after reload",
        );
        results.push({ case: i + 1, locale, positive, status: "PASS" });
        report({
          case: i + 1,
          locale,
          positive,
          status: "PASS",
          elapsed_seconds: (Date.now() - start) / 1000,
        });
        await page
          .getByRole("link", { name: ru ? "Сессии" : "Sessions" })
          .first()
          .click();
      } catch (e) {
        const error = e.message.slice(0, 420);
        results.push({ case: i + 1, locale, positive, status: "FAIL", error });
        report({ case: i + 1, locale, status: "FAIL", error, url: page.url() });
        await page
          .screenshot({
            path: "/private/tmp/us01-browser-failure-" + (i + 1) + ".png",
            fullPage: true,
          })
          .catch(() => {});
        break;
      }
    }
  } finally {
    if (ctx && token && key) {
      const r = await ctx.request
        .post(
          "https://identitytoolkit.googleapis.com/v1/accounts:delete?key=" +
            encodeURIComponent(key),
          { data: { idToken: token } },
        )
        .catch(() => null);
      report({
        stage: "identity_cleanup",
        status: r?.status() === 200 ? "PASS" : "NOT_VERIFIED",
      });
    }
    if (browser) await browser.close();
    report({
      stage: "summary",
      passed: results.filter((x) => x.status === "PASS").length,
      failed: results.filter((x) => x.status === "FAIL").length,
      unrun: cases.length - results.length,
    });
  }
  if (
    results.length !== cases.length ||
    results.some((x) => x.status !== "PASS")
  )
    process.exitCode = 1;
}
run().catch((e) => {
  report({ stage: "setup", status: "FAIL", error: e.message.slice(0, 600) });
  process.exitCode = 1;
});
