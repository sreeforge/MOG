// Optional offline browser check. Use an existing Playwright and a local Chromium-family browser.
"use strict";
const { chromium } = require("playwright");
const { spawn, spawnSync } = require("node:child_process");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const readline = require("node:readline");

const base = "https://workspace.example.invalid";
const shots = process.env.MOG_SHOTS;
const options = {
  headless:true, chromiumSandbox:true, executablePath:process.env.MOG_TEST_BROWSER,
  args:["--disable-background-networking", "--disable-component-update", "--disable-sync",
        "--no-first-run", "--host-resolver-rules=MAP * ~NOTFOUND"]
};
const reports = [];
const packets = [];
const errors = [];

async function run() {
  const browser = await chromium.launch(options);
  const python = spawn(process.env.MOG_TEST_PYTHON || "python3",
    ["-I", "-B", "-S", path.join(__dirname, "energy_wsgi.py")],
    {stdio:["pipe", "pipe", "inherit"]});
  const pending = [];
  readline.createInterface({input:python.stdout}).on("line", line => pending.shift()(JSON.parse(line)));
  python.on("exit", code => {
    if (code) errors.push("WSGI pipe ended");
    for (const fn of pending) fn({status:503,headers:{},body:""});
  });
  const origin = async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== base || url.search) {
      errors.push("unexpected request");
      return route.abort();
    }
    const payload = JSON.stringify({path:url.pathname, headers:await request.allHeaders(),
      method:request.method(), body:request.postDataBuffer()?.toString("base64") ?? ""});
    const answer = await new Promise(resolve => {
      pending.push(resolve);
      python.stdin.write(payload + "\n");
    });
    const body = Buffer.from(answer.body, "base64");
    if (request.method() === "POST" && url.pathname === "/v1/energy/cases" && answer.status < 300) {
      reports.push(JSON.parse(body));
    }
    if (url.pathname.endsWith("/packet") && answer.status === 200) packets.push(body);
    await route.fulfill({...answer, body});
  };
  try {
    const context = await browser.newContext({viewport:{width:1440,height:1080}, serviceWorkers:"block"});
    await context.route("**/*", origin);
    await exercise(context, browser);
    await context.close();
  } finally {
    python.stdin.end();
    await browser.close();
  }
}

async function exercise(context, browser) {
  const page = await context.newPage();
  page.setDefaultTimeout(5000);
  const selector = value => page.locator(value);
  const button = name => page.getByRole("button", {name,exact:true});
  const click = async value => selector(value).click();
  async function shot(file) {
    await page.evaluate(() => window.scrollTo(0,0));
    const width = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    assert(width <= 1, file + " page overflow " + width);
    if (shots) await page.screenshot({path:path.join(shots, file + ".png"), animations:"disabled"});
  }
  async function linked(original, files) {
    await click("#tab-evidence");
    const [download] = await Promise.all([page.waitForEvent("download"),button("Save linked case").click()]);
    const raw = fs.readFileSync(await download.path());
    assert.deepEqual(raw, packets.at(-1));
    const packet = JSON.parse(raw);
    assert.deepEqual(packet.artifact.original, original.package);
    assert.equal(packet.artifact.original_head, original.brief.head);
    assert.deepEqual(Object.keys(packet.artifact.checks).sort(), Object.keys(files).sort());
    for (const [key,receipt] of Object.entries(files)) {
      assert.equal(packet.artifact.checks[key].receipt, receipt);
    }
    const [file] = await Promise.all([page.waitForEvent("download"),button("Save linked head").click()]);
    assert.equal(file.suggestedFilename(),download.suggestedFilename().replace(/\.json$/, ".head"));
    const head = fs.readFileSync(await file.path(),"utf8").trim();
    assert.equal(head,packet.case.head);
    const replay = spawnSync(process.env.MOG_TEST_PYTHON || "python3",
      ["-B","-S","-m","review","read","--head",head,"--at",String(original.brief.as_of)],
      {cwd:path.resolve(__dirname,"../.."), input:raw, timeout:10000});
    assert.equal(replay.status,0,replay.stderr?.toString());
    const read = JSON.parse(replay.stdout);
    assert.equal(read.kind,"energy-evidence");
    assert.equal(read.operational_authority,false);
    assert.equal(read.facts.find(f => f.label === "original-head").value,original.brief.head);
    if (files.ac) assert.equal(read.facts.find(f => f.label === "original-ac-flagged").value,3);
    if (files.ac && files.economic && shots) {
      await button("Save linked case").scrollIntoViewIfNeeded();
      await page.screenshot({path:path.join(shots,"linked.png")});
    }
    await click("#tab-compare");
    console.log("linked case replayed", Object.keys(files).join("+"));
  }
  page.on("pageerror", e => errors.push(e.message));
  page.on("console", msg => {
    if (msg.type() === "error" && !msg.text().includes("422")) errors.push(msg.text());
  });
  try {
    await page.goto(base + "/");
    await click("#planning");
    await button("Edit Essentials").waitFor();
    await shot("desktop");
    assert.equal(await selector("#inventory tbody tr").count(), 4);
    console.log("browser", browser.version(), "landing, session, inventory");
    await button("Edit Home battery").click();
    await selector("#editor").getByLabel("Backup reserve (Wh)").fill("4100");
    await click("#apply");
    await selector("#editor").waitFor({state:"hidden"});
    await click("#add");
    await page.getByLabel("Resource type").selectOption("solar");
    await page.getByLabel("Name", {exact:true}).fill("Annex PV");
    await click("#apply");
    await button("Remove Annex PV").waitFor();
    await click("#run");
    await selector("#dispatch .metrics").first().waitFor();
    const result = reports.at(-1).package.artifact;
    assert.equal(result.request.assets[3].reserve_wh, 4100);
    assert.equal(result.request.assets.length, 5);
    assert.equal(result.request.assets[4].rated_w, 6000);
    assert.equal(result.status,"modeled");
    assert((await selector("#dispatch").innerText()).includes(
      (result.selected.summary.cost_micro.net / 1e6).toLocaleString("en-US",{maximumFractionDigits:6})));
    await shot("dispatch");
    await page.getByLabel("Interval to inspect").selectOption("2");
    assert((await selector("#dispatch").innerText()).includes(result.calendar[2].local_start));
    await click("#tab-compare");
    await selector("#compare").getByText("One-step forecasts").waitFor();
    await shot("compare");
    await click("#tab-evidence");
    await button("Record review").click();
    await selector("#evidence").getByRole("table",{name:"Review history"}).waitFor();
    await shot("evidence");
    const [download] = await Promise.all([page.waitForEvent("download"),
      button("Case JSON").click()]);
    const saved = JSON.parse(fs.readFileSync(await download.path(), "utf8"));
    assert.equal(saved.case.notes.length,1);
    assert.deepEqual(saved.artifact, result);
    const [csvDownload] = await Promise.all([page.waitForEvent("download"),button("Interval CSV").click()]);
    const rows = fs.readFileSync(await csvDownload.path(),"utf8").trim().split("\n");
    assert.equal(rows.length,result.calendar.length+1);
    assert.equal(rows[1].split(",")[0],result.calendar[0].utc_start);
    const [eventsFile] = await Promise.all([page.waitForEvent("download"),button("Review events").click()]);
    const journal = JSON.parse(fs.readFileSync(await eventsFile.path(),"utf8"));
    assert.equal(journal.at(-1).id,saved.case.head);
    const [lineageFile] = await Promise.all([page.waitForEvent("download"),button("OpenLineage").click()]);
    const lineage = JSON.parse(fs.readFileSync(await lineageFile.path(),"utf8"));
    assert.equal(lineage.length,4);
    assert.equal(lineage.at(-1).outputs[0].name,"revision/" + saved.case.head);
    const [inputs] = await Promise.all([page.waitForEvent("download"), button("Input JSON").click()]);
    const bytes = fs.readFileSync(await inputs.path());
    assert.deepEqual(JSON.parse(bytes), result.request);
    await click("#tab-compare");
    await button("Use as reference").click();
    await button("Clear reference").waitFor();
    await selector("#mode").selectOption("islanded");
    await click("#run");
    await selector("#dispatch .metrics").first().waitFor();
    await click("#tab-compare");
    await button("Compare saved studies").click();
    await page.getByRole("table",{name:"Saved study differences"}).waitFor();
    await shot("alternatives");
    const [difference] = await Promise.all([page.waitForEvent("download"),button("Save differences JSON").click()]);
    const pair = JSON.parse(fs.readFileSync(await difference.path()));
    assert.equal(pair.reference.head,saved.case.head);
    assert.equal(pair.candidate.head,reports.at(-1).brief.head);
    assert.equal(pair.delta.cost_micro.net, reports.at(-1).package.artifact.selected.summary.cost_micro.net -
      result.selected.summary.cost_micro.net);
    assert.equal(pair.same_load_service,true);
    assert.equal(pair.operational_authority,false);
    await button("Clear reference").click();
    assert.equal(await page.getByRole("table",{name:"Saved study differences"}).count(),0);
    console.log("edit, run, detail, saved comparison, note, download and cost checks");
    await selector("#file").setInputFiles({name:"input.json",mimeType:"application/json",buffer:bytes});
    await page.getByText(/Imported draft/).waitFor();
    assert.equal(await selector("#inventory tbody tr").count(), 5);
    await button("Remove Annex PV").click();
    await click("#apply");
    await selector("#editor").waitFor({state:"hidden"});
    await selector("#minutes").selectOption("15");
    await button("Change interval").click();
    await selector("#editor").waitFor({state:"hidden"});
    await click("#limits > summary");
    await button("Add site").click();
    await page.getByLabel("Site name",{exact:true}).fill("Alternative");
    await click("#apply");
    await selector("#editor").waitFor({state:"hidden"});
    await selector("#mode").selectOption("islanded");
    await click("#run");
    await selector("#dispatch .metrics").first().waitFor();
    assert.equal(reports.at(-1).package.artifact.request.time.interval_minutes, 15);
    assert.equal(reports.at(-1).package.artifact.sites[1].name, "Alternative");
    assert.equal(reports.at(-1).package.artifact.selected.summary.energy_w_min.import, 0);
    await selector("#template").selectOption("compute");
    await button("Edit Gas turbine").waitFor();
    await click("#run");
    await selector("#dispatch .warning").first().waitFor();
    assert.equal(reports.at(-1).package.artifact.request.name,"Superpower-inspired compute site");
    const station = reports.at(-1);
    assert.equal(station.package.artifact.feeder.flagged,3);
    await click("#tab-compare");
    await page.getByText("Inspect voltage and loading").click();
    const circuits = page.getByRole("table",{name:"Circuit omissions"});
    assert.equal(await circuits.locator("tbody tr").count(),20);
    assert.match(await circuits.innerText(), /over current 32/);
    await circuits.scrollIntoViewIfNeeded();
    if (shots) await page.screenshot({path:path.join(shots,"feeder.png")});
    if (process.env.MOG_AC_FILE) {
      const native = JSON.parse(fs.readFileSync(process.env.MOG_AC_FILE));
      const receipt = fs.readFileSync(process.env.MOG_AC_RECEIPT,"utf8").trim();
      assert.equal(native.original_sha256, station.package.case.base.binding.result_sha256);
      await page.getByText("Check detached AC observations").click();
      await page.getByLabel("AC JSON").setInputFiles({
        name:"observations.json",mimeType:"application/json",buffer:fs.readFileSync(process.env.MOG_AC_FILE)});
      await page.getByLabel("Separate AC SHA-256").fill(receipt);
      await button("Check AC file").click();
      await page.getByRole("heading",{name:"AC observations replayed"}).waitFor();
      const [file] = await Promise.all([page.waitForEvent("download"),button("Save AC comparison").click()]);
      const checked = JSON.parse(fs.readFileSync(await file.path()));
      assert.equal(checked.ac_sha256,receipt);
      assert.equal(checked.checked,native.checked);
      assert.equal(checked.execution_attested,false);
      console.log("detached AC replay and download", checked.checked);
      await linked(station,{ac:receipt});
      if (process.env.MOG_COMPUTE_FILE) {
        const economic = fs.readFileSync(process.env.MOG_COMPUTE_FILE);
        const proof = fs.readFileSync(process.env.MOG_COMPUTE_RECEIPT,"utf8").trim();
        await page.getByText("Compare a detached economic schedule").click();
        await page.getByLabel("Economic JSON").setInputFiles({
          name:"economic.json",mimeType:"application/json",buffer:economic});
        await page.getByLabel("Separate report SHA-256").fill(proof);
        await button("Check schedule").click();
        await page.getByRole("heading",{name:"Replayed schedule"}).waitFor();
        await linked(station,{ac:receipt,economic:proof});
        await page.getByLabel("Separate report SHA-256").fill("");
        await linked(station,{ac:receipt});
      }
      await page.getByLabel("Separate AC SHA-256").fill("");
      await click("#tab-evidence");
      assert.equal(await button("Save linked case").count(),0);
    }
    await click("#tab-site");
    await button("Edit feeder").click();
    await page.getByLabel("Independent pairs").fill("14");
    await page.getByLabel("Reactive var 1", {exact:true}).fill("");
    await click("#apply");
    await selector("#editor").waitFor({state:"hidden"});
    await click("#run");
    await selector("#dispatch .metrics").first().waitFor();
    assert.equal(reports.at(-1).package.artifact.feeder.rows[0].status,"missing-reactive");
    await click("#tab-site");
    await click("#series > summary");
    await page.getByLabel("Import price 1", {exact:true}).fill("");
    await click("#run");
    await page.getByText(/Calculation held/).first().waitFor();
    assert.equal(reports.at(-1).package.artifact.status,"missing-data");
    await selector("#template").selectOption("home");
    await click("#series > summary");
    await page.setViewportSize({width:390,height:844});
    await shot("mobile");
    await click("#tab-site");
    await page.keyboard.press("ArrowRight");
    await selector("#dispatch").waitFor();
    await page.keyboard.press("End");
    await selector("#evidence").waitFor();
    await click("#tab-site");
    await click("#run");
    await selector("#dispatch .metrics").first().waitFor();
    await shot("mobile-dispatch");
    await selector("#dispatch figure").scrollIntoViewIfNeeded();
    if (shots) await page.screenshot({path:path.join(shots,"mobile-chart.png")});
    await click("#tab-compare");
    await shot("mobile-compare");
    const economicFile = process.env.MOG_ECONOMIC_FILE;
    if (economicFile) {
      const economic = JSON.parse(fs.readFileSync(economicFile, "utf8"));
      const receipt = fs.readFileSync(process.env.MOG_ECONOMIC_RECEIPT, "utf8").trim();
      const primary = reports.at(-1);
      assert.equal(primary.package.case.base.binding.result_sha256, economic.original_sha256);
      await page.getByText("Compare a detached economic schedule").click();
      const [input] = await Promise.all([page.waitForEvent("download"),button("Save worker input").click()]);
      assert.deepEqual(JSON.parse(fs.readFileSync(await input.path())), economic.request);
      await page.getByLabel("Economic JSON").setInputFiles({
        name:"candidate.json",mimeType:"application/json",buffer:fs.readFileSync(economicFile)});
      await page.getByLabel("Separate report SHA-256").fill(receipt);
      await button("Check schedule").click();
      await page.getByRole("heading",{name:"Replayed schedule"}).waitFor();
      await page.getByRole("heading",{name:"Replayed schedule"}).scrollIntoViewIfNeeded();
      if (shots) await page.screenshot({path:path.join(shots,"economic.png")});
      const [compared] = await Promise.all([page.waitForEvent("download"),button("Save comparison JSON").click()]);
      const comparison = JSON.parse(fs.readFileSync(await compared.path()));
      assert.equal(comparison.head, primary.package.case.head);
      assert.equal(comparison.economic_sha256, receipt);
      assert.deepEqual(comparison.intervals, economic.intervals);
      assert.equal(comparison.delta_cost_micro,economic.delta_cost_micro);
      assert.equal(comparison.optimality_verified, false);
      console.log("detached economic replay and download",economic.delta_cost_micro);
      await linked(primary,{economic:receipt});
    }
    await click("#tab-evidence");
    await shot("mobile-evidence");
    await selector("#recent button").last().click();
    await selector("#dispatch .metrics").first().waitFor();
    await click("#tab-evidence");
    assert.equal(await button("Save linked case").count(),0);
    await click("#leave");
    await selector("#login").waitFor();
    assert.equal(await selector("#dispatch").textContent(), "");
    assert.deepEqual(errors, []);
    console.log("import, remove, island, calendar, compute, missing data, keyboard, mobile, reopen, logout",
      reports.length, "runs, console clean");
  } catch (e) {
    console.error("At", page.url(), "notice", await selector("#notice").textContent({timeout:400}),
      "errors",errors, "last report", reports.at(-1)?.package.artifact.status);
    if (shots) await page.screenshot({path:path.join(shots,"error.png")});
    throw e;
  }
}
run().catch(error => { console.error(error); process.exitCode=1; });
