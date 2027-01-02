// Exercise real sessions and saved records over the same isolated pipe as energy planning.
"use strict";
const {checkNavigation, workspace, chromium, options, base, shots, errors, guest} = require("./energy.cjs");
const path = require("node:path");
const fs = require("node:fs");
const assert = require("node:assert/strict");

async function exercise(makeContext) {
  const context=await makeContext(0,{width:1536,height:1184});
  const p=await context.newPage();
  p.setDefaultTimeout(guest?20000:6500);
  const invalid=[];
  p.on("pageerror",e=>errors.push(e.message));
  p.on("response",r=>{if (r.status()>=400) invalid.push(r.status());});
  p.on("console",msg=>{
    if (msg.type()==="error" && !/Failed to load resource.*422/.test(msg.text())) errors.push(msg.text());
  });
  const button=name=>p.getByRole("button",{name,exact:true});
  const label=name=>p.getByLabel(name,{exact:true});
  const click=name=>button(name).click();
  const ready=()=>p.waitForFunction(()=>!document.querySelector("#workspace").inert &&
    !document.querySelector("#workspace").hidden);
  const has=async text=>p.getByText(text,{exact:false}).first().waitFor();
  async function capture(file,width=1536,height=1024) {
    await p.setViewportSize({width,height:height+160});
    await p.evaluate(async()=>{
      window.scrollTo(0,0);
      await document.fonts.ready;
      await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
    });
    if(file.startsWith("inventory")) await checkNavigation(p);
    const extents=await p.evaluate(()=>({
      overflow:document.documentElement.scrollWidth-innerWidth,
      height:document.documentElement.scrollHeight,
      panels:[...document.querySelectorAll(".side,.detail")].map(x=>{
        const {x:left,y,width,height}=x.getBoundingClientRect();
        return [left,y,width,height].map(Math.round);
      })
    }));
    console.log(file,JSON.stringify(extents));
    assert(extents.overflow<=1,file+" viewport overflow");
    if (shots) await p.screenshot({path:path.join(shots,file+".png"),clip:{x:0,y:0,width,height}});
  }
  async function save(name) {
    const wait=p.waitForEvent("download");
    await click(name);
    const file=await wait;
    const data=fs.readFileSync(await file.path());
    await file.delete();
    return data;
  }
  async function openFile(raw,fmt="record") {
    await click("Import site");
    await label("Source").selectOption(fmt);
    await label("Local file").setInputFiles({name:"study.json",mimeType:"application/json",buffer:raw});
    await click("Open site");
  }
  async function station() {
    await click("Import site");
    await label("Source").selectOption("example");
    await click("Open site");
    await p.locator("#dialog").waitFor({state:"hidden"});
    await ready();
  }
  async function inspect(id,fault="none") {
    await click("Inspect options");
    await label("Inspection robot").selectOption(id);
    await label("Simulated fault").selectOption(fault);
    assert(await button("Run simulation").isDisabled());
    await p.getByRole("checkbox").check();
    await click("Run simulation");
    await ready();
  }
  try {
    await p.goto(base+"/hardware",{timeout:30000});
    await ready();
    await has("86 °C");
    assert.equal(await p.locator(".sample,.exceeded").count(),8);
    await capture("inventory");
    await capture("inventory-mobile",390,940);
    await capture("inventory-small",320,1080);
    await capture("inventory-wide-phone",521,790);
    await capture("inventory-tablet",920,1190);
    await capture("inventory-compact",961,900);
    await p.setViewportSize({width:1536,height:1184});
    await label("Find an asset").fill("meter");
    assert.equal(await p.locator(".roster button").count(),1);
    await p.locator(".roster button").press("Enter");
    await has("100,000 Wh");
    await label("Find an asset").fill("");
    await p.locator(".roster button").first().click();
    await click("Signals");
    await has("current-loop");
    assert.equal(await p.locator("table").first().locator("tbody tr").count(),8);
    await capture("signals");
    await click("Edit thresholds");
    await label("Reset at or below").fill("90");
    await click("Check new baseline");
    await has("reset value must be lower");
    await click("Cancel");
    await click("Inventory");
    await click("Inspect options");
    await has("Suggested for simulation");
    await capture("orders");
    await capture("orders-mobile",375,1340);
    await p.setViewportSize({width:1536,height:1184});
    await click("Acknowledge alarm");
    await has("The alarm remains active");
    await click("Signals");
    await has("Decisions are recorded");
    assert.equal(await button("Simulate event").count(),0);
    assert.equal(await button("Edit thresholds").count(),0);
    await click("Inventory");
    await inspect("DR-07");
    await has("Automatic takeoff");
    await capture("fleet");
    await capture("fleet-mobile",390,1280);
    const pixels=await p.locator("canvas").evaluate(c=>new Set(c.getContext("2d").getImageData(0,0,32,20).data).size);
    assert(pixels>32);
    const photo=await save("Download frame");
    assert.deepEqual([photo.readUInt32BE(16),photo.readUInt32BE(20)],[32,20]);
    await click("Review finding");
    await label("Review outcome").selectOption("model-cooling");
    await label("Assumed reduction in °C").fill("12");
    await p.getByRole("checkbox").check();
    await click("Record review");
    await has("Escalate");
    await has("74 °C");
    await click("Audit");
    await capture("audit");
    const raw=await save("Export record"), doc=JSON.parse(raw);
    assert.equal(doc.steps.length,3);
    const result=JSON.parse(await save("Download report"));
    assert.deepEqual(result.record,doc);
    assert(!result.report.operational_authority && !result.report.conformance);
    await click("Compare configuration");
    const original=structuredClone(doc.site);
    original.assets[1].firmware="other";
    await label("Baseline record").setInputFiles({name:"baseline.json",mimeType:"application/json",
      buffer:Buffer.from(JSON.stringify(original))});
    await click("Compare records");
    await has("Configuration comparison");
    const comparison=JSON.parse(await save("Download comparison"));
    assert.equal(comparison.summary.changes[0].id,"RY-02");
    assert.equal(comparison.summary.candidate,doc.head);
    await station();
    await openFile(raw);
    await p.locator("#dialog").waitFor({state:"hidden"});
    await click("Fleet");
    await has("Escalate");
    assert.deepEqual(await save("Export record"),raw);
    await openFile(Buffer.from('{"revision":1,"revision":2}'));
    await has("Invalid JSON");
    await click("Cancel");
    await station();
    await inspect("DR-07");
    await click("Review finding");
    await label("Review outcome").selectOption("automatic");
    await p.getByRole("checkbox").check();
    await click("Record review");
    await has("Independent verification");
    await has("20 Wh auxiliary energy");
    await capture("recovery",1480,1536);
    await save("Export record");
    await station();
    await inspect("QD-08","link-loss");
    await has("Walk out");
    await has("Outcome uncertain.");
    assert.equal(await p.locator("canvas").count(),0);
    await capture("held");
    await click("New rehearsal");
    await has("Do not retry.");
    assert.equal(await button("Run simulation").count(),0);
    await save("Export record");
    await station();
    await click("Inspect options");
    await click("Plan lifecycle change");
    await label("Next stage").selectOption("retired");
    await label("SHA-256 of supporting evidence").fill("0".repeat(64));
    await p.locator("#dialog").getByRole("checkbox").check();
    await click("Record decision");
    await p.locator("#notice", {hasText:"Held"}).waitFor();
    await click("Audit");
    const blocked=JSON.parse(await save("Download report"));
    assert.equal(blocked.report.audit.at(-1).outcome,"dependent-components");
    await save("Export record");
    await station();
    await label("Find an asset").fill("Cooling loop");
    await p.locator(".roster button").first().click();
    await click("Manage asset");
    for (const plan of [false,true]) {
      await click("Plan lifecycle change");
      if (plan) {
        await label("Decision").selectOption("patch-plan");
        await label("Proposed firmware label").fill("training-v2");
        await label("Package SHA-256").fill("1".repeat(64));
      } else await label("Next stage").selectOption("maintenance");
      await label("SHA-256 of supporting evidence").fill("0".repeat(64));
      await p.locator("#dialog").getByRole("checkbox").check();
      await click("Record decision");
      await p.locator("#dialog").waitFor({state:"hidden"});
      await ready();
    }
    await has("Patch proposed");
    await click("Audit");
    const patched=JSON.parse(await save("Download report"));
    assert.equal(patched.report.plans["CL-06"].installed,false);
    await save("Export record");
    await station();
    await click("Add asset");
    await label("Asset ID").fill("Probe");
    await label("Display name").fill("Cabinet <sensor>");
    for (const code of ["transformer","firmware","software-service"]) {
      await label("Family").selectOption(code);
      assert(await label("Interface").isDisabled());
    }
    await label("Family").selectOption("temperature-sensor");
    await label("Part of").selectOption("TX-01");
    await label("Interface").selectOption("loop");
    await label("Microamps").fill("8000");
    const form=p.locator("#dialog");
    for (const width of [360,1360]) {
      await p.setViewportSize({width,height:1100});
      assert(await form.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
      if (shots && width===1360) await form.screenshot({path:path.join(shots,"add-probe.png")});
    }
    await click("Check and add");
    await has("25 °C");
    assert.equal(await p.locator("sensor").count(),0);
    const added=JSON.parse(await save("Export record"));
    assert.equal(added.site.assets.at(-1).name,"Cabinet <sensor>");
    assert.equal(added.site.assets.at(-1).ports[0].uncertainty_ms,0);
    await click("Signals");
    await has("Error bound 0 ms · Lifetime 60 s · Fresh");
    await click("Set thresholds");
    await label("Raise at or above").fill("80");
    await label("Reset at or below").fill("70");
    await click("Check new baseline");
    await has("Reset at 70 °C");
    async function event(kind,state,reading,delay=1,quality="good") {
      await click("Simulate event");
      await label("Simulated event").selectOption(kind);
      await label("Advance by seconds").fill(String(delay));
      if (kind==="sample") {
        await label("Microamps").fill(String(reading));
        await label("Sample quality").selectOption(quality);
      }
      if (shots && reading===17600) await form.screenshot({path:path.join(shots,"advance.png")});
      await click("Replay change");
      await p.locator("#dialog").waitFor({state:"hidden"});
      await ready();
      await has("Lifetime 60 s · "+state);
    }
    await event("sample","Fresh",17600);
    await has("85 °C");
    await event("down","Disconnected");
    await event("up","Awaiting sample");
    await event("sample","Uncertain",12000,1,"uncertain");
    await event("sample","Fresh",12000);
    await event("wait","Stale",null,60);
    await p.setViewportSize({width:1536,height:1184});
    await click("Audit");
    const sequence=JSON.parse(await save("Download report"));
    const signal=sequence.report.signals.find(s=>s.id==="Probe");
    assert.equal(signal.usable,false);
    assert.deepEqual(signal.transitions.map(t=>[t.seq,t.state]),[[2,"raised"],[6,"cleared"]]);
    assert.equal(sequence.record.site.now,added.site.now+65000);
    assert.equal(sequence.record.site.samples.length,added.site.samples.length+5);
    assert(!sequence.report.operational_authority);
    await save("Export record");
    await click("Import site");
    await label("Source").selectOption("new");
    await label("Site name").fill("New station");
    await label("Source label").fill("Offline training");
    await label("First asset").fill("Primary");
    await label("Family").selectOption("transformer");
    await click("Open site");
    await has("Inventory only.");
    await click("Add asset");
    await label("Asset ID").fill("Aux");
    await label("Display name").fill("Auxiliary switch");
    await label("Family").selectOption("contact");
    await label("Part of").selectOption("Asset1");
    await label("Interface").selectOption("contact");
    await label("Contact state").selectOption("open");
    await label("Polarity").selectOption("open");
    await label("Clock error bound in ms").fill("");
    await label("Observation target").selectOption("parent");
    await click("Check and add");
    await has("Clock unverified");
    await click("Signals");
    await has("No error bound");
    await click("Simulate event");
    await label("Contact state").selectOption("closed");
    await click("Replay change");
    await has("Closed-state boolean");
    await form.waitFor({state:"hidden"});
    await click("Audit");
    const aux=JSON.parse(await save("Download report"));
    assert.deepEqual(aux.report.signals[0].history.map(r=>r.milli),[1000,0]);
    assert(!aux.report.signals[0].usable);
    assert.equal(aux.record.site.points[0].asset,"Asset1");
    await save("Export record");
    for (const filename of ["history","scl","cim","pubsub","components","disturbance"]) {
      const raw=fs.readFileSync(path.join(__dirname,"../../examples/hardware-"+filename+".json"));
      await openFile(raw,"import");
      await p.locator("#dialog").waitFor({state:"hidden"});
      const current=JSON.parse(await save("Export record"));
      assert(current.site.source_sha256);
      if (filename==="components") {
        await has("Review advisory sources");
        await click("Scale library");
        await has("LAB-01");
        await has("Required by · Board, CPU, Image, Monitor");
        await capture("components",1420,1160);
        await click("View details");
        await has("Series digest");
        assert.equal(await button("Manage asset").count(),0);
        assert.equal(await button("Add asset").count(),0);
      }
      if (filename==="disturbance") {
        await has("Disturbance recording");
        await has("Sample 27 of 65");
        const point=label("Recorded sample");
        await point.press("ArrowRight");
        await has("625 µs after trigger");
        await click("Nearest trigger");
        await has("2027-01-15T08:00:00.016375Z");
        await capture("disturbance",1460,1280);
        for (let i=0;i<5;i++) await click("Next sample");
        await has("Missing");
        await capture("disturbance-mobile",360,1640);
        assert.equal(await point.inputValue(),"32");
        await p.getByRole("button",{name:/Contact changed to 0/}).click();
        await has("Sample 49 of 65");
        await p.getByRole("button",{name:/Voltage gap/}).click();
        assert.equal(await point.inputValue(),"32");
        await p.getByText("Samples and conversion",{exact:true}).click();
        assert.equal(await p.getByRole("table",{name:"Recorder samples"}).locator("tbody tr").count(),65);
        await p.setViewportSize({width:1536,height:1184});
        await has("Sample 32 of 65");
        assert.equal(await p.locator(".recording details[open]").count(),1);
        await click("Audit");
        await click("Compare configuration");
        await label("Baseline record").setInputFiles({name:"other.json",mimeType:"application/json",
          buffer:Buffer.from(JSON.stringify(current))});
        await click("Compare records");
        await has("Trigger order unresolved.");
        const diff=JSON.parse(await save("Download comparison"));
        assert.equal(diff.summary.trigger_comparison.combined_error_us,500);
        assert.deepEqual(current, JSON.parse(await save("Export record")));
        const pair=JSON.parse(raw).data;
        const file=(name,value)=>({name,mimeType:"text/plain",buffer:Buffer.from(value)});
        await click("Import site");
        await label("Source").selectOption("comtrade-1999/v1");
        await label("Configuration (.cfg)").setInputFiles(file("Redacted.CFG",pair.cfg));
        await label("Samples (.dat)").setInputFiles(file("Other.DAT",pair.dat));
        await label("Recorder UTC offset").fill(pair.utc_offset);
        await label("Source label").fill("Test recording");
        await label("Evaluate at UTC").fill("2027-01-15T08:05");
        await click("Open site");
        await has("Choose matching CFG and DAT");
        await label("Samples (.dat)").setInputFiles(file("Redacted.dat",pair.dat));
        await click("Open site");
        await has("Unknown clock error");
        const attached=await save("Export record");
        assert(!attached.includes("Redacted.CFG"));
        assert.deepEqual(JSON.parse(attached).site.disturbance,{...pair,clock_error_us:null});
      }
      if (filename==="history") {
        await click("Signals");
        assert.equal(await button("Simulate event").count(),0);
        assert.equal(await button("Edit thresholds").count(),0);
        await p.getByText("Replay events",{exact:true}).click();
        const cursor=label("Event in receipt order");
        const snapshot=p.getByRole("table",{name:"State at event"});
        await cursor.selectOption("1");
        assert((await snapshot.innerText()).includes("82 °C"));
        await click("Next event");
        assert((await snapshot.innerText()).includes("Disconnected"));
        await click("Next event");
        assert.match(await snapshot.innerText(),/Awaiting.sample/i);
        await click("Next event");
        assert(await button("Next event").isDisabled());
        assert.match(await snapshot.innerText(),/Uncertain.*Active/s);
        assert(!(await snapshot.innerText()).includes("72 °C"));
        await capture("timeline",1330,1390);
        await capture("timeline-mobile",375,1350);
        await p.setViewportSize({width:1536,height:1184});
        await click("Previous event");
        assert.equal(await cursor.inputValue(),"3");
        assert.deepEqual(current, JSON.parse(await save("Export record")));
      }
      assert.equal(current.site.lane,filename==="cim"?"modeled":"observed-export");
    }
    const source=JSON.parse(fs.readFileSync(path.join(__dirname,"../../examples/hardware-history.json")));
    const [header,...samples]=source.data.split("\n");
    const choose=async bound=>{
      await click("Import site");
      await label("Source").selectOption("history-csv/v1");
      await label("Local file").setInputFiles({name:"private.csv",mimeType:"text/csv",
        buffer:Buffer.from([header,...samples.slice(0,2)].join("\n"))});
      await label("Source label").fill("Invented clock");
      await label("Evaluate at UTC").fill("2027-01-15T07:59");
      const clock=label("Clock error bound in ms (blank if unknown)");
      assert.equal(await clock.inputValue(),"");
      if (bound) {
        await clock.fill("999");
        await label("Local file").setInputFiles({name:"replacement.csv",mimeType:"text/csv",
          buffer:Buffer.from([header,...samples.slice(0,2)].join("\n"))});
        assert.equal(await clock.inputValue(),"");
        await clock.fill(bound);
      }
      await click("Open site");
      await p.locator("#dialog").waitFor({state:"hidden"});
      await click("Signals");
    };
    await choose("100");
    await has("Error bound 100 ms · Lifetime 120 s · Fresh");
    await has("Alarm history");
    await choose("");
    await has("Missing clock evidence");
    assert.equal(await p.getByRole("table",{name:"Alarm history"}).count(),0);
    const unbounded=JSON.parse(await save("Export record"));
    assert(!Object.hasOwn(unbounded.site.assets[0].ports[0],"uncertainty_ms"));
    const envelopeFile=(name,rows,now)=>({name,mimeType:"application/json",buffer:Buffer.from(
      JSON.stringify({...source,now,data:[header,...rows].join("\n")}))});
    const early=envelopeFile("private-early.json",samples.slice(0,3),source.now-88000);
    const late=envelopeFile("private-late.json",samples.slice(3),source.now);
    await click("Import site");
    await label("Source").selectOption("series");
    const files=label("Export envelopes");
    await files.setInputFiles([late,early]);
    await click("Open site");
    await has("strictly increasing evaluation order");
    await click("Move file 2 earlier");
    await has("File moved to position 1");
    await click("Open site");
    await p.locator("#dialog").waitFor({state:"hidden"});
    await click("Signals");
    await has("2 consecutive exports");
    await has("Uncertain");
    await has("Alarm history");
    await click("Audit");
    const windows=p.getByRole("table",{name:"Export windows"});
    assert.equal(await windows.locator("tbody tr").count(),2);
    assert.match(await windows.innerText(),/07:58:32Z/);
    const report=await save("Download report");
    assert(!report.includes("private-early") && !report.includes("private-late"));
    const joined=JSON.parse(report);
    assert.equal(joined.report.signals[0].alarm_seq,2);
    assert.deepEqual(joined.record.site.series.windows.map(w=>w.events),[3,2]);
    await capture("windows",1480,1190);
    await capture("windows-mobile",360,1380);
    await p.setViewportSize({width:1536,height:1184});
    await openFile(Buffer.from(JSON.stringify(joined.record)));
    await p.locator("#dialog").waitFor({state:"hidden"});
    await click("Audit");
    assert.deepEqual(JSON.parse(await save("Download report")),joined);
    await click("Import site");
    await label("Source").selectOption("lesson-water");
    await has("Check the selected depth");
    await click("Open site");
    await has("4.125 m");
    await click("Signals");
    await has("Selected register 35");
    await p.getByRole("button",{name:/Outlet pressure/}).click();
    await has("Selected object 8");
    await has("123.4 kPa");
    await has("Measurement quality");
    assert.equal(await button("Simulate event").count(),0);
    await capture("water",1420,1090);
    await click("Audit");
    const water=JSON.parse(await save("Download report"));
    assert.equal(water.report.signals[0].latest.milli,4125);
    assert.equal(water.report.signals[1].state,"bad");
    await openFile(Buffer.from(JSON.stringify(water.record)));
    await p.locator("#dialog").waitFor({state:"hidden"});
    await click("Audit");
    assert.deepEqual(JSON.parse(await save("Download report")),water);
    await click("Import site");
    await label("Source").selectOption("lesson-exchange");
    await has("See a held tie reading");
    await click("Open site");
    await has("49.875 Hz");
    await click("Audit");
    await has("4 of 5 ports have point maps");
    await has("Tie power · Bad");
    const handoff=JSON.parse(await save("Download review"));
    assert.deepEqual(handoff,JSON.parse(await save("Download report")).report.review);
    await label("Review reason").selectOption("unmapped-port");
    await has("Request the exact profile");
    await capture("exchange-review",1450,1190);
    await click("Review Remote RTU");
    await click("View signal");
    await has("Mapped spontaneous ASDU");
    await click("Inventory");
    await p.getByText("Asset details and interface coverage",{exact:true}).click();
    await has("Inventory only · No matching reader");
    await p.goto(base+"/energy");
    await p.locator("#run").waitFor();
    await p.locator("#run").click();
    await p.locator("#dispatch .metrics").first().waitFor();
    await p.getByRole("link",{name:"Hardware"}).click();
    await ready();
    await click("Import site");
    await label("Source").selectOption("energy");
    await p.locator("#dialog select").nth(1).locator("option").first().waitFor({state:"attached"});
    await click("Open site");
    await has("Modeled study");
    await capture("modeled");
    assert.equal(await p.locator(".connections .spread").first().locator(":scope > *").count(),3);
    assert.equal(await button("Manage asset").count(),0);
    await click("View signal");
    await has("Unserved load");
    await click("End session");
    await p.locator("#login").waitFor();
    assert.equal(await p.locator("#board").textContent(),"");
    assert.deepEqual(invalid,[422,422,422]);
    assert.deepEqual(errors,[]);
    console.log("hardware inventory, keyboard, guards, inspection, frame, review, replay, held dog, onboarding, clock evidence, consecutive history, saved study and logout verified");
  } catch(e) {
    const info=await p.evaluate(()=>({notice:document.querySelector("#notice")?.textContent,
      error:document.querySelector("#dialog-message")?.textContent, fragment:document.body.innerText.slice(-320)})).catch(()=>({}));
    console.error("diagnostics",errors,invalid,info);
    if(shots) await p.screenshot({path:path.join(shots,"error.png")}).catch(()=>{});
    throw e;
  } finally {
    await context.close();
  }
  const other=await makeContext(2,{width:375,height:820});
  const reader=await other.newPage();
  await reader.goto(base+"/hardware");
  await reader.getByText("This workspace is limited to analysts.").waitFor({timeout:5000});
  assert.equal(await reader.locator("#board").textContent(),"");
  await other.close();
}

async function test() {
  const browser=await chromium.launch({...options,args:[...options.args,"--disable-gpu"]});
  try { await workspace(browser,exercise); }
  finally { await browser.close(); }
}
test().catch(e=>{console.error(e); process.exitCode=1;});
