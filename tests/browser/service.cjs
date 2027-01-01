// Optional offline comparison view. No HTTP server, credential bundle or browser profile needed.
"use strict";
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

function advisor(args, input) {
  const result = spawnSync(process.env.MOG_TEST_PYTHON || "python3",
    ["-B", "-S", "-m", "gridcore.advisor", ...args],
    {cwd:path.resolve(__dirname, "../.."), encoding:"utf8", input, timeout:10000});
  assert.equal(result.status, 0, result.stderr);
  return result.stdout;
}

async function run() {
  const browser = await chromium.launch({
    chromiumSandbox:true, executablePath:process.env.MOG_TEST_BROWSER,
    args:["--disable-gpu", "--disable-background-networking", "--disable-component-update", "--disable-sync",
          "--no-first-run", "--host-resolver-rules=MAP * ~NOTFOUND"]
  });
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "mog-review-"));
  const issues = [];
  try {
    const page = await browser.newPage({offline:true, serviceWorkers:"block"});
    page.on("pageerror", error => issues.push(error.message));
    page.on("console", msg => {
      if (["warning", "error"].includes(msg.type())) issues.push(msg.text());
    });
    page.on("request", request => {
      if (!request.url().startsWith("file:")) issues.push("External resource requested");
    });
    async function fit() {
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    }
    async function shot(label) {
      if (!process.env.MOG_SHOTS) return;
      const out = path.join(process.env.MOG_SHOTS, label + ".png");
      // Capture the document in one viewport. Stitched mobile tiles can repeat
      // the header after a print preview in some Chromium builds.
      const original = page.viewportSize();
      const width = original.width;
      const height = await page.evaluate(() => document.documentElement.scrollHeight);
      // Leave room below the clip for window decorations.
      await page.setViewportSize({width, height:height+160});
      await page.evaluate(() => {
        window.scrollTo(0, 0);
        return new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
      });
      assert(await page.locator("footer").evaluate((el, h) => el.getBoundingClientRect().bottom <= h, height));
      fs.writeFileSync(out, await page.screenshot({clip:{x:0, y:0, width, height}}), {flag:"wx", mode:0o600});
      await page.setViewportSize(original);
    }
    for (const scenario of ["slower", "capacity", "plan", "restart", "storage", "steady", "fragmented"]) {
      const record = advisor(["example", "--case", scenario]);
      const report = JSON.parse(advisor(["review"], record));
      const file = path.join(directory, scenario + ".html");
      const html = advisor(["review", "--html", "--expect", report.report_sha256], record);
      fs.writeFileSync(file, html, {flag:"wx", mode:0o600});
      const url = pathToFileURL(file).href;
      await page.setViewportSize({width:1220, height:930});
      await page.emulateMedia({colorScheme:"light", media:"screen"});
      await page.goto(url);
      assert.equal(page.url(), url);
      assert.equal(await page.title(), "MOG | Service change review");
      assert.equal(await page.locator("h1").innerText(), "Service change review");
      assert.equal(await page.locator("script,iframe,form,img,link,button").count(), 0);
      const body = await page.locator("body").innerText();
      assert(!/unhandled|vite-error|webpack|runtime error|\bNaN\b|\bundefined\b/i.test(body));
      assert(body.includes(report.input_sha256));
      assert(body.includes(report.report_sha256));
      if (scenario === "fragmented") {
        assert(body.includes("Room for 3 of 5 planned Pods"));
        assert(body.includes("3 of 3 (3 required)"));
      }
      assert(body.includes(report.outcome === "hold" ? "Hold for investigation" : "More evidence needed"));
      const trials = page.getByRole("table", {name:"Trial measurements"});
      for (const [label, field] of [["Requests","requests"], ["2xx and 3xx","successes"],
                                    ["p95 bound (ms)","p95_upper_ms"]]) {
        const row = trials.getByRole("rowheader", {name:label, exact:true}).locator("..");
        const expected = ["baseline", "candidate"].map(
          side => String(report.windows[side].totals?.[field] ?? "Unknown"));
        assert.deepEqual(await row.locator("td").allTextContents(), expected);
      }
      const issuesShown = await page.locator("[data-issue]").evaluateAll(rows =>
        rows.map(el => el.innerText.trim() ? el.dataset.issue : null));
      assert.deepEqual(issuesShown, [...report.holds, ...report.missing]);
      await fit();
      await shot(scenario);
      const disclosure = page.getByText("Response time counts", {exact:true});
      const counts = page.getByRole("table", {name:"Response time bins"});
      if (scenario === "plan") {
        assert.equal(await disclosure.count(), 0);
        assert(body.includes("Unknown"));
      } else {
        assert(!await counts.isVisible());
        await page.keyboard.press("Tab");
        assert(await disclosure.evaluate(el => el === document.activeElement));
        await page.keyboard.press("Enter");
        assert(await counts.isVisible());
        const bins = await counts.locator("tbody tr").evaluateAll(rows =>
          rows.map(row => [...row.querySelectorAll("td")].map(el => el.innerText)));
        for (const [i, key] of ["baseline","candidate"].entries()) {
          const t = report.windows[key].totals;
          assert.deepEqual(bins.map(row => row[i]),
            t ? t.success_bins.map(String) : Array(10).fill("Unknown"));
        }
        await fit();
        await page.keyboard.press("Space");
        assert(!await counts.isVisible());
      }
      await page.emulateMedia({media:"print"});
      await fit();
      await page.emulateMedia({media:"screen", colorScheme:"dark"});
      await page.setViewportSize({width:375, height:812});
      await fit();
      await shot(scenario + "-mobile");
      const receipt = page.locator("footer code").last();
      await receipt.scrollIntoViewIfNeeded();
      assert.equal(await receipt.innerText(), report.report_sha256);
      assert(await receipt.evaluate(el => {
        const box = el.getBoundingClientRect();
        return box.top >= 0 && box.bottom <= innerHeight;
      }));
      await page.setViewportSize({width:320, height:680});
      if (scenario !== "plan") {
        await disclosure.click();
        assert(await counts.isVisible());
      }
      await fit();
      console.log(scenario, report.outcome, "matched");
      fs.unlinkSync(file);
    }
    assert.deepEqual(issues, []);
    console.log("Static reports, keyboard, mobile, print CSS and offline resource checks passed");
  } finally {
    await browser.close();
    if (!fs.readdirSync(directory).length) fs.rmdirSync(directory);
  }
}

run().catch(error => {console.error(error); process.exitCode = 1;});
