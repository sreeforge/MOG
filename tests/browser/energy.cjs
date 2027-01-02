// Optional offline browser check. Use an existing Playwright and a local Chromium-family browser.
"use strict";
const { chromium } = require("playwright");
const { spawn, spawnSync } = require("node:child_process");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const readline = require("node:readline");

const base = "https://workspace.example.invalid";
const backend = process.argv.slice(2);
const guest = backend[0] === "--guest";
assert(backend.length === 0 || (backend.length === 1 && (guest || backend[0] === "--gridcore")));
if (guest) {
  assert(path.isAbsolute(process.env.MOG_TEST_GUEST));
  assert(["sqlite","postgres"].includes(process.env.MOG_TEST_BACKEND));
}
const shots = process.env.MOG_SHOTS;
const options = {
  headless:true, chromiumSandbox:true, executablePath:process.env.MOG_TEST_BROWSER,
  args:["--disable-background-networking", "--disable-component-update", "--disable-sync",
        "--no-first-run", "--host-resolver-rules=MAP * ~NOTFOUND"]
};
const reports = [];
const packets = [];
const errors = [];

// All four destinations must remain readable and reachable without sideways scrolling.
async function checkNavigation(page) {
  const links = page.getByRole("navigation", {name:"Workspace"}).getByRole("link");
  await page.evaluate(() => document.fonts.ready);
  const boxes = await links.evaluateAll(nodes => nodes.map(a => {
    const {left,top,width,height,right,bottom} = a.getBoundingClientRect();
    const hit = document.elementFromPoint(left + width / 2, top + height / 2);
    return {path:a.pathname, current:a.getAttribute("aria-current"), top, width, height,
      inside:left >= 0 && right <= innerWidth + 1 && top >= 0 && bottom <= innerHeight,
      complete:a.scrollWidth <= a.clientWidth + 1 && a.scrollHeight <= a.clientHeight + 1,
      reachable:a.contains(hit) && width >= 44 && height >= 44};
  }));
  assert.deepEqual(boxes.map(a => a.path), ["/", "/energy", "/hardware", "/twin"]);
  assert.deepEqual(boxes.filter(a => a.current === "page").map(a => a.path), [new URL(page.url()).pathname]);
  assert(boxes.every(a => a.inside && a.complete && a.reachable), JSON.stringify(boxes));
  if (page.viewportSize().width <= 520) {
    assert.equal(boxes[0].top, boxes[1].top);
    assert.equal(boxes[2].top, boxes[3].top);
    assert(boxes[2].top >= boxes[0].top + 44);
  }
}

async function run() {
  const browser = await chromium.launch(options);
  try {
    await workspace(browser, async makeContext => {
      const context = await makeContext(0,{width:1440,height:1080});
      await exercise(context, browser);
      await context.close();
    });
    await workspace(browser, reviewRoles);
  } finally {
    await browser.close();
  }
}

async function workspace(browser, flow) {
  // A guest launcher owns one isolated, finite lab per flow. It must forward only stdio.
  const program = guest ? process.env.MOG_TEST_GUEST : process.env.MOG_TEST_PYTHON || "python3";
  const args = guest ? [] : ["-I", "-B", "-S", path.join(__dirname, "energy_wsgi.py"), ...backend];
  const python = spawn(program, args, {stdio:["pipe", "pipe", "inherit"]});
  const pending = [];
  let exitCode;
  let receipt;
  let requests = 0;
  let closed = false;
  let failed = false;
  python.stdin.on("error", () => { failed = true; });
  python.on("error", () => { failed = true; });
  readline.createInterface({input:python.stdout}).on("line", line => {
    const reply = JSON.parse(line);
    if (guest && reply.revision === "mog.private-lab/v1") {
      assert.equal(receipt, undefined);
      receipt = reply;
    } else {
      assert(pending.length && !receipt);
      pending.shift()(reply);
    }
  });
  const done = new Promise(resolve => python.once("close", code => {
    closed = true;
    if (code !== 0 || pending.length) {
      failed = true;
      console.error("Workspace transport stopped", {exitCode:code, outstanding:pending.length});
    }
    for (const fn of pending) fn({status:503,headers:{},body:""});
    resolve(code);
  }));
  const origin = slot => async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== base || url.search) {
      errors.push("unexpected request");
      return route.abort();
    }
    const payload = JSON.stringify([slot, {path:url.pathname, headers:await request.allHeaders(),
      method:request.method(), body:request.postDataBuffer()?.toString("base64") ?? ""}]);
    if (closed || failed || python.stdin.writableEnded) return route.abort();
    const answer = await new Promise(resolve => {
      requests++;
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
    await flow(async (slot, viewport) => {
      const context = await browser.newContext({viewport, serviceWorkers:"block"});
      await context.route("**/*", origin(slot));
      return context;
    });
  } finally {
    if (!closed) python.stdin.end(guest ? '{"finish":true}\n' : undefined);
    exitCode = await done;
  }
  assert.equal(exitCode,0);
  assert(!failed);
  if (guest) {
    assert(receipt?.result, "Guest ended without a receipt");
    assert.equal(receipt.test, "browser-" + process.env.MOG_TEST_BACKEND);
    assert.equal(receipt.result.status, "matched");
    assert.equal(receipt.result.requests,requests);
    assert.equal(receipt.result.mutual_tls,true);
    assert.equal(receipt.result.tenants,2);
    assert.equal(receipt.result.browser_tls,false);
    console.log("guest",receipt.test,requests,"relayed requests via mutual TLS");
  }
}

// Separate, disposable workspace. Context slots are assigned by the harness, outside HTTP.
async function reviewRoles(makeContext) {
  const invalid = [];
  const ready = p => p.waitForFunction(() => !document.querySelector("#run").hasAttribute("aria-busy"));
  const button = (p, name) => p.getByRole("button", {name, exact:true});
  async function open(slot) {
    const viewport = slot === 2 ? {width:390,height:844} : {width:1320,height:990};
    const context = await makeContext(slot, viewport);
    const p = await context.newPage();
    p.setDefaultTimeout(5000);
    p.on("pageerror", e => errors.push(e.message));
    p.on("response", r => { if (r.status() >= 400) invalid.push(r.status()); });
    p.on("console", msg => {
      if (msg.type() === "error" && !/Failed to load resource.*(401|409|422)/.test(msg.text())) {
        errors.push(msg.text());
      }
    });
    await p.goto(base + "/energy", guest ? {timeout:30000} : {});
    await p.locator("#history").waitFor();
    await ready(p);
    return p;
  }
  async function logout(p) {
    await p.locator("#leave").click();
    await p.locator("#login").waitFor();
    for (const id of ["#evidence","#reader","#recent","#dispatch"]) {
      assert.equal(await p.locator(id).textContent(), "");
    }
    await p.context().close();
  }
  async function capture(p, file) {
    assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    if (shots) await p.screenshot({path:path.join(shots, file + ".png")});
  }
  async function review(p, action, reason, expected) {
    await p.locator("#evidence").getByRole("combobox", {name:"Action",exact:true}).selectOption(action);
    await p.getByLabel("Reason or response").selectOption(reason);
    if (action === "withdraw") p.once("dialog", d => d.accept());
    const [r] = await Promise.all([p.waitForResponse(r => r.url().endsWith("/reviews")),
      button(p,"Record review").click()]);
    await ready(p);
    const value = await r.json();
    assert.equal(r.status(),expected);
    return value;
  }
  const analyst = await open(0);
  await analyst.locator("#run").click();
  await ready(analyst);
  await analyst.locator("#tab-evidence").click();
  const original = reports.at(-1);
  const peer = await open(1);
  await peer.locator("#recent button").click();
  await ready(peer);
  await peer.locator("#tab-evidence").click();
  const proposed = await review(analyst, "propose", "request-evidence", 201);
  assert.equal(proposed.package.case.notes[0].previous,original.brief.head);
  assert.match(await analyst.locator("#notice").innerText(), /response pending/);
  assert.equal((await review(analyst, "respond", "agree", 422)).error,"different-reviewer-required");
  assert.match(await analyst.locator("#notice").innerText(), /different analyst/);
  assert.equal((await review(peer, "note", "assumptions", 409)).error,"stale-head");
  assert.match(await peer.locator("#notice").innerText(), /Another reviewer/);
  const reader = await open(2);
  assert(!(await reader.locator("#workspace").isVisible()));
  assert.equal(await reader.locator("#usage").textContent(),"");
  async function briefFrom(control, saved) {
    const [r] = await Promise.all([reader.waitForResponse(r => r.url().endsWith("/brief")), control.click()]);
    await ready(reader);
    await reader.locator("#reader h2:focus").waitFor();
    const data = await r.json();
    assert.deepEqual(data,saved.brief);
    for (const k of ["actor","sources","package","history","request"]) assert(!Object.hasOwn(data,k));
    assert.equal(await button(reader,"Case JSON").count(),0);
    assert.equal(await reader.getByRole("table",{name:"Historical facts"}).count(),1);
    assert((await reader.locator("#reader").innerText()).includes(data.head));
    assert(await reader.locator("#reader .scroll").evaluate(e => e.scrollWidth <= e.clientWidth + 1));
  }
  await briefFrom(reader.locator("#recent button"), proposed);
  assert.match(await reader.locator("#reader").innerText(), /1 review entry · Response pending/);
  await capture(reader,"reader");
  await button(peer,"Recheck saved case").click();
  await ready(peer);
  const challenged = await review(peer, "respond", "challenge", 201);
  assert(!challenged.brief.response_pending);
  const notes = challenged.package.case.notes;
  assert.equal(notes[1].previous,proposed.brief.head);
  assert.notEqual(notes[0].actor,notes[1].actor);
  assert.deepEqual(challenged.package.artifact,original.package.artifact);
  assert.match(await peer.locator("#notice").innerText(), /challenge in review history/);
  await peer.getByRole("heading",{name:"Human review"}).evaluate(e => e.scrollIntoView({block:"start"}));
  await capture(peer,"challenge");
  await logout(peer);
  await briefFrom(button(reader,"Recheck brief"), challenged);
  assert.match(await reader.locator("#reader").innerText(), /2 review entries · No pending response/);
  await button(analyst,"Recheck saved case").click();
  await ready(analyst);
  const withdrawn = await review(analyst, "withdraw", "profiles", 201);
  assert.deepEqual(withdrawn.brief.current_holds,[["profiles","withdrawn"]]);
  assert.equal(withdrawn.package.case.notes[2].previous,challenged.brief.head);
  await briefFrom(button(reader,"Recheck brief"), withdrawn);
  assert.deepEqual(withdrawn.brief.facts,challenged.brief.facts);
  const panel = await reader.locator("#reader").innerText();
  assert(panel.includes("profiles withdrawn") && panel.indexOf("profiles withdrawn") < panel.indexOf("Fact"));
  await capture(reader,"withdrawn");
  assert.equal((await review(analyst,"propose","retain-for-study",422)).error,"evidence-held");
  // A lost session must clear the last brief, including the retained head.
  await reader.context().clearCookies();
  await button(reader,"Recheck brief").click();
  await reader.locator("#login").waitFor();
  assert.equal(await reader.locator("#reader").textContent(),"");
  assert.equal(await reader.locator("#recent").textContent(),"");
  assert(!(await reader.locator("body").textContent()).includes(withdrawn.brief.head));
  await reader.locator("#login").click();
  await reader.locator("#history").waitFor();
  await briefFrom(reader.locator("#recent button"), withdrawn);
  await logout(reader);
  await logout(analyst);
  const other = await open(3);
  assert.equal(await other.locator("#recent button").count(),0);
  assert.match(await other.locator("#recent").innerText(), /No studies/);
  await logout(other);
  assert.deepEqual(invalid,[422,409,422,401]);
  assert.deepEqual(errors,[]);
  console.log("four contexts, pending review, challenge, reader recheck, withdrawal, session loss and tenant isolation");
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
  const invalid = [];
  page.on("pageerror", e => errors.push(e.message));
  page.on("response", r => { if (r.status() >= 400) invalid.push(r.status()); });
  page.on("console", msg => {
    if (msg.type() === "error" && !/Failed to load resource.*422/.test(msg.text())) errors.push(msg.text());
  });
  try {
    // A fresh guest may need to initialize a disposable database before the first page.
    await page.goto(base + "/", guest ? {timeout:30000} : {});
    await click("#planning");
    await button("Edit Essentials").waitFor();
    assert.equal(await page.title(),"MOG · Energy planning");
    assert.equal(page.url(),base + "/energy");
    assert.equal(await page.getByRole("heading",{level:1}).innerText(),"Energy planning");
    assert.equal(await page.getByRole("tab").count(),4);
    assert.equal(await page.locator("vite-error-overlay, nextjs-portal, #webpack-dev-server-client-overlay").count(),0);
    await shot("desktop");
    const initial = page.viewportSize();
    for (const [width,height] of [[1024,768],[801,810],[768,1024],[521,780],[520,780],[390,844],[320,640]]) {
      await page.setViewportSize({width,height});
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      assert(await button("Run study").isVisible());
      await checkNavigation(page);
    }
    await shot("energy-small");
    await page.setViewportSize(initial);
    assert.equal(await selector("#inventory tbody tr").count(), 4);
    console.log("browser", browser.version(), "landing, session, inventory");
    await button("Edit Home battery").click();
    await selector("#editor").getByLabel("Backup reserve (Wh)").fill("7000");
    await click("#apply");
    await page.getByText(/Check minimum, reserve/).waitFor();
    assert(await selector("#editor").isVisible());
    assert.equal(reports.length,0);
    await shot("invalid-reserve");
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
    await shot("held");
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
    assert.deepEqual(invalid,[422]);
    assert.equal(reports.length,7);
    console.log("calculation digests", reports.map(r => r.package.case.base.binding.result_sha256).join(" "));
    console.log("import, remove, island, calendar, compute, missing data, keyboard, mobile, reopen, logout",
      reports.length, "runs, only expected reserve rejection");
  } catch (e) {
    // Navigation or the guest itself may have failed before the page existed.
    // Best-effort diagnostics must preserve that failure for the caller.
    const notice = await selector("#notice").textContent({timeout:400}).catch(() => "unavailable");
    console.error("At", page.url(), "notice", notice, "errors", errors,
      "last report", reports.at(-1)?.package?.artifact?.status);
    if (shots) await page.screenshot({path:path.join(shots,"error.png"), timeout:2000})
      .catch(() => console.error("Screenshot unavailable"));
    throw e;
  }
}
if (require.main === module) run().catch(error => { console.error(error); process.exitCode=1; });
else module.exports = {checkNavigation, workspace, chromium, options, base, shots, errors, guest};
