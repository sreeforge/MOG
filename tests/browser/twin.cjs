// Real browser, existing private WSGI or isolated guest harness. No equipment or public network.
"use strict";
const {workspace, chromium, options, base, shots, errors, guest}=require("./energy.cjs");
const path=require("node:path");
const fs=require("node:fs");
const assert=require("node:assert/strict");
const {createHash}=require("node:crypto");
const {spawnSync}=require("node:child_process");

const suite=process.env.MOG_TWIN_FLOW || "exercise";
const cpu=suite==="fallback";
const timeout=guest?30000:12500;
async function exercise(mk) {
  const context=await mk(0,{width:1586,height:992});
  const page=await context.newPage();
  page.setDefaultTimeout(timeout);
  const refused=[], requests=[];
  page.on("pageerror",e=>errors.push(e.stack || e.message));
  page.on("response",r=>{
    const pathname=new URL(r.url()).pathname;
    requests.push([pathname,r.status()]);
    if (r.status()>=400) refused.push(r.status());
  });
  page.on("console",msg=>{
    if (msg.type()==="error" && !/Failed to load resource.*(422|403|503)/.test(msg.text()))
      errors.push(msg.text().slice(0,800));
  });
  page.on("dialog",d=>{if(d.type()==="confirm" || d.type()==="beforeunload") d.accept();else d.dismiss();});
  const by=name=>page.getByRole("button",{name,exact:true});
  const click=name=>by(name).click();
  const input=name=>page.getByLabel(name,{exact:true});
  const locator=name=>page.locator(name);
  const exact=copy=>page.getByText(copy,{exact:true}).first().waitFor();
  const done=()=>page.waitForFunction(()=>!document.body.classList.contains("busy") && !document.querySelector("#workspace").hidden);
  const frames=()=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))));
  async function save(name,format="json") {
    const area=await locator("#dialog").isVisible()?locator("#dialog"):page;
    const [file]=await Promise.all([page.waitForEvent("download"),
      area.getByRole("button",{name,exact:true}).click()]);
    const raw=fs.readFileSync(await file.path());
    await file.delete();
    return format==="binary"?raw:format==="text"?raw.toString("ascii"):JSON.parse(raw);
  }
  async function upload(field,obj) {
    await field.setInputFiles({name:"review.json",mimeType:"application/json",
      buffer:Buffer.from(typeof obj==="string"?obj:JSON.stringify(obj))});
  }
  async function shot(name,width=1586,height=992) {
    await page.setViewportSize({width,height});
    await page.evaluate(()=>document.fonts.ready);
    await frames();
    const view=await page.evaluate(()=>{
      const regions=["workspace","settings","inspector","dialog"].map(id=>document.getElementById(id));
      const active=regions.filter(r=>r.clientWidth>0);
      const plot=document.getElementById("plot");
      const computed=plot.querySelector("canvas");
      const rects=selector=>Array.from(document.querySelectorAll(selector),b=>b.getBoundingClientRect())
        .filter(b=>b.width && b.height);
      const visible=rects("#tags button");
      const reserved=rects("#map-title,#map-tools,#map-foot,#zoom,#campus,#unplaced,#fallback,#leaders [data-anchor]");
      const overlap=visible.some((a,i)=>visible.slice(i+1).concat(reserved)
        .some(b=>a.left<b.right&&b.left<a.right&&a.top<b.bottom&&b.top<a.bottom));
      return {overflow:Math.max(document.documentElement.scrollWidth-innerWidth,...active.map(r=>r.scrollWidth-r.clientWidth)),
        overlap,mode:plot.dataset.mode,calls:computed?.dataset.calls,triangles:computed?.dataset.triangles};
    });
    console.log(name,JSON.stringify(view));
    if(shots) await page.screenshot({path:path.join(shots,name+".png")});
    assert(view.overflow<=1,name+" horizontal overflow");
    assert(!view.overlap,name+" label overlap");
  }
  async function choose(name) {
    await locator("#site-name").click();
    await locator("#dialog").getByRole("button",{name:new RegExp("^"+name)}).click();
    await locator("#dialog").waitFor({state:"hidden"});
    await done();
  }
  async function approve(action) {
    const confirm=by(action);
    await confirm.waitFor();
    assert(await confirm.isDisabled());
    await input("I authorize this simulation only.").check();
    await confirm.click();
    await locator("#dialog").waitFor({state:"hidden"});
    await done();
  }
  async function visit(name) {
    await click("Missions");
    await locator("#inspector").getByRole("button",{name:new RegExp("^"+name)}).click();
  }
  async function run(fault="none") {
    await input("Test condition").selectOption(fault);
    await click("Review simulation");
    await approve("Run simulation");
  }
  async function review() {
    await click("Review exercise");
    await approve("Record review");
  }
  async function record() {
    await locator("#site-name").click();
    const r=await save("Export record");
    await click("Close");
    return r;
  }
  try {
    const time=Date.now();
    if(suite==="resilience") {
      await page.setViewportSize({width:390,height:844});
      await page.goto(base+"/");
      const entry=page.getByRole("link",{name:"Digital twin"});
      await entry.waitFor();
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      await entry.click();
    } else await page.goto(base+"/twin");
    await locator("#plot[data-mode]").waitFor();
    await done();
    console.log("first mode in ms",Date.now()-time);
    assert.equal(new URL(page.url()).pathname,"/twin");
    assert.equal(await page.title(),"MOG · Digital twin");
    assert.equal(await locator("#rail button").count(),6);
    assert(await locator("#site-name").isVisible());
    assert.equal(await locator("#site-name").innerText(),"North Ridge");
    assert(await locator("#inspector").isVisible());
    assert(!await locator("#dialog").isVisible());
    assert(!await locator("#signed-out").isVisible());
    assert(!await locator("#notice").isVisible());
    if (suite==="companies") {
      await require("./companies.cjs")({page,click,by,input,locator,done,frames,upload,save,shot,record,base,requests});
    } else if (suite==="exercise") {
      assert.equal(await locator("#plot").getAttribute("data-mode"),"3d");
      await shot("site");
      await shot("laptop",1366,768);
      await shot("tablet",900,850);
      await shot("phone",390,844);
      await shot("narrow",320,640);
      await page.setViewportSize({width:1586,height:992});
      await locator("#plot").focus();await page.keyboard.press("ArrowLeft");
      await page.keyboard.press("+");await frames();
      await click("Zoom out");await click("Fit site");
      await click("Layers");await input("All mapped positions").check();await click("Done");
      await click("Plan");
      await page.waitForSelector('#plot[data-mode="plan"]');
      await shot("plan");
      await click("Inspect Data hall");await exact("HALL");
      await click("Assets");await input("Find an asset").fill("tx-01");
      await locator("#inspector .item").first().click();
      await click("Dependencies");await exact("Direct links");
      await shot("dependencies");
      await click("Overview");
      await click("Layers");await input("All mapped positions").uncheck();await click("Done");
      await click("3D");await page.waitForSelector('#plot[data-mode="3d"]');
      await click("Plan inspection");
      assert.deepEqual(await input("Vehicle").locator("option").evaluateAll(os=>os.map(o=>o.value)),
        ["aerial","patrol","use-UGV"]);
      await exact("Oil temperature · oil");
      await shot("plan-inspection");
      await click("Review prerequisites");await input("Weather reviewed").uncheck();
      await click("Apply to exercise");await done();
      await page.getByText(/Condition weather/i).waitFor();
      assert.equal(await by("Review simulation").count(),0);
      await click("Review prerequisites");await input("Weather reviewed").check();
      await click("Apply to exercise");await done();
      await run();
      await locator(".thermal").waitFor();
      await shot("mission");
      const picture=await save("Save");
      assert.equal(picture.synthetic,true);
      assert.equal(picture.pixels_sha256,createHash("sha256").update(Buffer.from(picture.pixels,"base64")).digest("hex"));
      await click("Review finding");
      await locator("#dialog summary").filter({hasText:"Mark image"}).click();
      await input("Visual cue").selectOption("intensity-change");
      assert(await input("I authorize this simulation only.").isDisabled());
      await input("Pixel X").fill("116");await input("Pixel Y").fill("53");
      await input("I authorize this simulation only.").check();
      await input("Pixel Y").fill("54");
      assert(await by("Record review").isDisabled());
      await shot("synthetic-mark");
      await approve("Record review");
      await locator("figure .crosshair").waitFor();
      await exact("Intensity change · pixel 116, 54 · 256 × 154");
      await click("Plan service visit");
      await shot("truck");
      await run();await review();
      await click("Flag for maintenance");await approve("Flag accessory");
      await exact("Maintenance flagged");
      await shot("service");
      const r=await record();
      assert.equal(r.steps.length,5);
      await choose("Pine Creek");
      await locator("#site-name").click();
      await upload(input("Choose a site"),r);
      await click("Open local file");await done();await click("Missions");
      await exact("Records");
      assert.deepEqual(await record(),r);
      await locator("#site-name").click();
      const prior=await save("Export for Hardware");
      assert.equal(prior.revision,"mog.hardware-record/v1");
      assert.equal(prior.steps[0].action.stage,"maintenance");
      await click("Close");
    } else if(suite==="fleet") {
      await choose("West Works");await shot("warehouse");
      await click("Power");await input("Supply case").selectOption("grid-loss");await done();
      await visit("Mobile robot");await exact("Supply interrupted");
      assert.equal(await by("Review simulation").count(),0);
      await click("Inspect supply");await input("Supply case").selectOption("normal");await done();
      await visit("Mobile robot");
      assert.equal(await input("Vehicle").locator("option").count(),1);
      await exact("Replacement filter · SPARE");
      await click("Review simulation");
      const scope=await locator("#dialog").innerText();
      assert(scope.includes("Replacement filter · SPARE") && scope.includes("Service bay · BAY"));
      assert(!scope.includes("Spare housing"));
      await approve("Run simulation");await exact("Aisle transit");await review();
      await click("All missions");await visit("Guided vehicle");
      await run("handoff-uncertain");await exact("Held");
      assert.equal(await by("Review exercise").count(),0);
      await choose("Lake Point");
      await shot("aviation");
      await click("Power");await input("Supply case").selectOption("start-failed");await done();
      await frames();assert(await locator("[data-affected]").count()>0);
      await shot("lighting-loss");
      await input("Study minute").focus();await page.keyboard.press("Home");await frames();
      assert.equal(await locator("[data-affected]").count(),0);
      await visit("Helicopter");
      await exact("Supply interrupted");
      assert.equal(await by("Review simulation").count(),0);
      await click("Inspect supply");await input("Supply case").selectOption("normal");await done();
      await visit("Helicopter");
      assert.equal(await input("Vehicle").locator("option").count(),1);
      await exact("Destination heliport · HELI1");
      await run("landing-uncertain");
      await exact("Landing uncertain");
      await frames();
      assert.equal(await locator(".timeline .halt").count(),2);
      assert.equal(await locator('[data-held="HELI"]').count(),1);
      assert.equal(await locator('[data-held="HELI1"]').count(),1);
      assert.equal(await locator('#tags button[data-key="TX-01"]').count(),0);
      await shot("held");
      await click("Record a handover");
      assert(await by("Record handover").isDisabled());
      await input("I confirm this local handover record.").check();
      await input("Local review reference").fill("invalid value");
      await click("Record handover");assert(await locator("#dialog").isVisible());
      await input("Local review reference").fill("Review-1");await click("Record handover");await done();
      await exact("Handover recorded");await exact("Held");
      assert.equal(await by("Review exercise").count(),0);
      assert.equal(await by("Record a handover").count(),0);
      await click("All missions");await visit("Fixed-wing");await run();await exact("Landing");await review();
      await choose("East Fork");await click("Power");await click("Compare cases");await done();
      await shot("power");
      const comparison=await save("Save comparison");
      assert.equal(comparison.comparisons.length,6);
      assert.equal(comparison.comparisons[2].unserved_wh,3360);
      const trace=await save("Save power trace","text");
      assert(trace.startsWith("mog.panel-trace/v1 "+comparison.basis+" "));
      assert(trace.endsWith("total 0 0 0\n"));
      assert.equal(trace.split("\n").filter(s=>s.startsWith("minute ")).length,15);
      await input("Supply case").selectOption("cooling-loss");await done();await frames();
      assert(await locator("[data-affected]").count()>0);await shot("cooling-loss");
      await click("Edit assumptions");
      await input("Study length (min)").fill("3");
      await input("Reference").fill("Short case");
      await click("Recalculate");await done();await exact("3 min");
      await click("Platform");await click("Check workspace");await done();
      const check=await save("Save receipt");
      assert.deepEqual(check.holds,[]);
      assert.equal(check.physical_host_verified,false);
      await input("Reviewed release digest").fill("b".repeat(64));await click("Check again");await done();
      await exact("Baseline mismatch");await shot("platform-drift");
      await input("Reviewed release digest").fill(check.code_sha256);await click("Check again");await done();
      await exact("Matches supplied baseline");await shot("platform");
      const bin=process.env.MOG_TEST_PYTHON || "python3";
      const index=spawnSync(bin,["-B","-S","-m","gridcore","self-check","--expect",check.code_sha256,
        "--file-index"],{cwd:path.resolve(__dirname,"../.."),encoding:"utf8",timeout:20000});
      assert.equal(index.status,0,index.stderr);
      const indexData=JSON.parse(index.stdout);
      await locator("summary").filter({hasText:"Compare file groups"}).click();
      await upload(input("Offline file index"),indexData);
      await click("Check again");await done();await exact("Release differences");
      const reviewed=await save("Save receipt");
      assert.equal(reviewed.comparison.authenticated,false);
      const groups=Object.values(reviewed.comparison.groups);
      assert.equal(groups.reduce((sum,v)=>sum+v.matched,0),Object.keys(indexData.files).length);
      assert(groups.every(v=>v.added+v.changed+v.missing===0));
      await shot("file-groups",1366,768);
      await click("Site");await locator("#coordinates").click();
      for (const field of ["Longitude (°)","Latitude (°)","Ellipsoid height (m)"]) await input(field).fill("0");
      await input("Survey reference").fill("Invented geometry");
      await click("Set survey origin");await done();await locator("#coordinates").click();
      const map=await save("Export GeoJSON");
      assert(map.features.some(f=>f.geometry.type==="LineString"));
      await upload(input("Import point features"),map);
      await click("Import positions");await done();await exact("WGS 84");
      assert((await record()).facility.survey.positions["TX-01"]);
    } else if (suite==="photos") {
      assert.equal(await by("Index local photo").count(),0);
      await click("Settings");await click("Connectors");
      await locator(".connector-list button").first().click();await click("Use sample");
      const template=await save("Save template");
      // Synthetic vectors exercise the observed-file branch, never a device.
      const at=template.as_of-1000;
      const samples=[125,675].map((offset,i)=>({...template.samples[0],seq:i+1,
        at:at+offset,received:at+offset+50}));
      await upload(input("Local record"),{...template,lane:"observed-export",samples});
      await input("I am authorized to review this file.").check();
      await click("Validate mapping");await done();await click("Open mapped asset");
      await exact("Read only");
      const stamp=t=>new Date(t).toISOString().slice(0,-1).replace("T"," ")+" UTC";
      const details=locator("#inspector summary").filter({hasText:"Evidence and time"});
      await details.click();
      await locator("#inspector summary").filter({hasText:stamp(at+675)}).click();
      await exact("Received "+stamp(at+725));
      assert.deepEqual(await locator(".trend .tick").allTextContents(),[125,675].map(i=>stamp(at+i).slice(11,-4)));
      await shot("timestamps",390,844);
      await details.click();await page.setViewportSize({width:1586,height:992});
      const raw=await page.evaluate(()=>{
        const canvas=document.createElement("canvas");canvas.width=48;canvas.height=28;
        const ctx=canvas.getContext("2d");
        ctx.fillStyle="#204965";ctx.fillRect(0,0,48,28);ctx.fillStyle="#fac145";ctx.fillRect(16,8,16,12);
        return ["image/png","image/jpeg"].map(type=>canvas.toDataURL(type).split(",")[1]);
      });
      const uploads=[];
      page.on("request",request=>{if(request.postData())uploads.push(request.postData());});
      async function still(bytes,type="image/png") {
        await input("Inspection still").setInputFiles({name:"Private-image-99",mimeType:type,buffer:bytes});
      }
      const png=Buffer.from(raw[0],"base64"), jpg=Buffer.from(raw[1],"base64");
      const fake=Buffer.from(png);fake.writeUInt32BE(20000,16);
      // Return from the file chooser directly to the selected capture source.
      const observed=await record();
      await choose("Pine Creek");
      await click("Settings");
      const provider=()=>locator(".company-row").filter({hasText:"DroneDeploy"}).click();
      await provider();
      await locator(".product-row").filter({hasText:"DroneDeploy Aerial"}).click();
      await click("Sites and files");
      await upload(input("Choose a site"),observed);await click("Open local file");await done();
      assert.equal(await page.title(),"DroneDeploy Aerial · MOG");
      assert(await by("Index local photo").isDisabled());
      await input("Inspected asset").selectOption("Lab-01");
      await click("Index local photo");
      await exact("Capture source · DroneDeploy Aerial");
      await still(fake);
      await page.getByText(/Up to 6 MiB,|Use up to 6 MiB,/).waitFor();
      assert(await by("Index fingerprint").isDisabled());
      await still(Buffer.from("<invalid>"));await page.getByText(/Cannot read this still/).waitFor();
      await still(png);await locator("canvas.still").waitFor();
      await input("Inspection reference").fill("Report-01");
      const captured=template.as_of-60000+456;
      await input("Capture time (UTC)").fill(new Date(captured).toISOString().slice(0,-1));
      await input("Clock uncertainty (ms)").fill("1000");
      await input("I am authorized to index this image for this asset.").check();
      await click("Index fingerprint");await done();await exact("Review required");
      await exact(stamp(captured)+" · ±1000 ms");
      const note=await save("Save inspection note");
      assert.equal(note.note.captured_at,captured);
      assert.equal(note.note.provider,"DroneDeploy");
      assert.equal(note.note.product,"DroneDeploy Aerial");
      assert.equal(note.note.verified_integration,false);
      assert.deepEqual(note.note.capture,{revision:"mog.product/v1",company:"dronedeploy",product:"aerial"});
      assert.equal(note.note.sha256,createHash("sha256").update(png).digest("hex"));
      assert(!note.note.content_verified_by_server);
      const retained=await record();
      await choose("Pine Creek");
      await locator("#site-name").click();
      await upload(input("Choose a site"),retained);await click("Open local file");await done();
      await click("Assess local image");
      await still(jpg,"image/jpeg");await page.getByText(/does not match/).waitFor();
      assert(await by("Record assessment").isDisabled());
      await still(png);await exact("Matches the indexed fingerprint.");
      await input("Assessment").selectOption("refer");
      await input("Visual cue").selectOption("possible-damage");
      await locator("canvas.still").click();
      await input("I reviewed this local image and authorize this note.").check();
      await input("Pixel X").fill("49");
      assert(await by("Record assessment").isDisabled());
      await input("Pixel X").fill("24");await input("Pixel Y").fill("12");
      await input("I reviewed this local image and authorize this note.").check();
      await shot("still-assessment");
      await click("Record assessment");await done();await exact("Assessment requested");
      const reviewed=await save("Save inspection note");
      assert.equal(reviewed.note.dispatched,false);
      assert.equal(reviewed.note.physical_change,false);
      assert.equal(reviewed.note.state,"assessment-requested");
      assert.equal(reviewed.note.marker.x,24);assert.equal(reviewed.note.marker.y,12);
      assert.equal(reviewed.note.marker.cue,"possible-damage");
      await click("View marked image");await still(png);await locator(".crosshair").waitFor();
      assert.equal(await by("Record assessment").count(),0);
      await click("Close");
      // Simulate a different decoding of the same local file. Suppress the overlay.
      await page.evaluate(()=>{
        const get=CanvasRenderingContext2D.prototype.getImageData;
        CanvasRenderingContext2D.prototype.getImageData=function(...args) {
          const data=get.call(this,...args);data.data[0]^=1;return data;
        };
        window.restoreProbe=()=>{CanvasRenderingContext2D.prototype.getImageData=get;};
      });
      await click("View marked image");await still(png);await page.getByText(/rendering differs/).waitFor();
      assert.equal(await locator(".crosshair").count(),0);
      await click("Close");await page.evaluate(()=>window.restoreProbe());
      await click("Index local photo");await still(jpg,"image/jpeg");
      await locator("canvas.still").waitFor();await click("Close");
      await click("DroneDeploy Aerial");
      await click("All companies");
      await click("At this site");
      await input("Search companies or products").fill("Report-01");
      assert.deepEqual(await locator(".listing strong").allTextContents(),["DroneDeploy"]);
      assert.equal(await locator(".listing small").textContent(),"1 photo");
      assert.equal(new URL(page.url()).hash,"#companies");
      await provider();
      await locator(".company-inventory .item").filter({hasText:"Report-01"}).click();
      await exact("Assessment requested");
      await click("Settings");await provider();
      await locator(".product-row").filter({hasText:"DroneDeploy Ground"}).click();
      await input("Inspected asset").selectOption("Reader");
      await click("Index local photo");await still(jpg,"image/jpeg");await locator("canvas.still").waitFor();
      await input("Inspection reference").fill("Report-02");
      await input("Capture time (UTC)").fill(new Date(captured).toISOString().slice(0,-1));
      await input("Clock uncertainty (ms)").fill("50");
      await input("I am authorized to index this image for this asset.").check();
      await click("Index fingerprint");await done();
      await exact("Review required");
      const ground=await save("Save inspection note");
      assert.equal(ground.note.product,"DroneDeploy Ground");
      assert.equal(ground.note.asset,"Reader");
      assert.equal(ground.note.sha256,createHash("sha256").update(jpg).digest("hex"));
      assert.equal(await locator("#inspector .maker-link").count(),1);
      assert(!uploads.some(req=>req.includes("Private-image-99") || raw.some(b=>req.includes(b))));
      const actions=uploads.map(body=>JSON.parse(body).action?.kind).filter(Boolean);
      assert.deepEqual(actions,["index-image","assess-image","index-image"]);
      assert.equal((await record()).steps.length,3);
    } else if (suite==="survey") {
      await click("Inspect Data hall");await click("Explore data hall");await shot("hall");
      await click("Inspect MOG workspace");
      await shot("self");await click("Show campus");
      await click("Layers");await input("Show interiors").uncheck();await click("Done");
      await frames();
      assert.equal(await locator("#plot").getAttribute("data-inside"),"false");
      await choose("West Works");await click("Inspect Robotic warehouse");await click("Explore warehouse");
      await shot("cutaway");await shot("cutaway-small",320,640);
      assert.equal(await locator("#tags button").count(),3);
      await shot("cutaway-phone",390,844);
      assert.equal(await locator("#tags button").count(),3);
      await click("Inspect Mobile robot");
      await page.setViewportSize({width:1586,height:992});
      await click("Plan");
      await frames();
      await choose("Pine Creek");
      await locator("#coordinates").click();
      await click("Position");
      await input("East (m)").fill("2500");
      await input("North (m)").fill("-4");
      await input("Up (m)").fill("12");
      await input("Survey reference").fill("Training 2");
      await click("Save position");assert(await locator("#dialog").isVisible());
      await input("East (m)").fill("3");await click("Save position");await done();
      await locator("#coordinates").click();await click("Measure");
      await input("Measure to").selectOption("BUS");
      await click("Measure separation");await done();
      await shot("measure");
      const measurement=await save("Save measurement");
      assert.deepEqual(measurement.delta_mm,[-31000,18000,-12000]);
      assert.equal(measurement.clearance,false);
      await click("GeoJSON");
      for (const f of ["Longitude (°)","Latitude (°)","Ellipsoid height (m)"]) await input(f).fill("0");
      await input("Survey reference").fill("Local exercise");
      await click("Set survey origin");await done();await locator("#coordinates").click();
      const exchanged=await save("Export GeoJSON");
      assert.equal(exchanged.revision,"mog.site-map/v1");
      const scene=await save("Save 3D GIS package","binary");
      assert.equal(scene.readUInt32LE(0),0x04034b50);
      assert(scene.includes(Buffer.from("site.glb")) && scene.includes(Buffer.from("tileset.json")));
      assert(scene.includes(Buffer.from(exchanged.site_sha256)));
      await click("Remove geographic origin");await done();await exact("Local grid");
      const after=await record();
      assert.deepEqual(after.facility.survey.positions["TX-01"],[3000,-4000,12000]);
      assert.equal(after.facility.survey.origin,null);

      // A dense file can cross the file limit or only exceed the combined request limit.
      for (const length of [18,32]) {
        const keys=Array.from({length:100},(_,i)=>"Equipment"+String(i).padStart(length-9,"0"));
        const assets=keys.map((id,i)=>({id,name:"Equipment "+i,kind:"transformer",zone:"station",
          owner:"station",parent:null,source:"Bench inventory v1",stage:"in-service"}));
        const links=keys.slice(0,3).flatMap((from,i)=>keys.slice(i+1).map(to=>({from,to,relation:"depends-on"}))).slice(0,240);
        const positions=Object.fromEntries(keys.map((id,i)=>[id,[i*1502-52000,i*811-8940,231793]]));
        const dense={...after.facility,site:{...after.facility.site,name:"Dense survey",assets,links,points:[],samples:[]},
          survey:{...after.facility.survey,origin:[127.775505,-37.5655,3754.1234],positions}};
        await locator("#site-name").click();
        await upload(input("Choose a site"),dense);await click("Open local file");await done();
        await exact("Dense survey");
        const bound=await record();
        await locator("#coordinates").click();
        const full=await save("Export GeoJSON");
        assert.equal(full.features.length,340);
        assert.equal(Buffer.byteLength(JSON.stringify(full))>96000,length===32);
        const compact=await save("Export positions only");
        assert.deepEqual(compact,{...full,features:full.features.slice(0,100)});
        const beforeImport=requests.length;
        await upload(input("Import point features"),full);await click("Import positions");
        await page.getByText(/The survey exceeds/).waitFor();
        assert.equal(requests.length,beforeImport);
        await upload(input("Import point features"),compact);await click("Import positions");await done();
        assert.deepEqual(await record(),bound);
        assert.equal(requests.filter(r=>r[0].endsWith("/place") && r[1]===200).length,length===18?1:2);
      }
    } else if (suite==="resilience") {
      const before=await record();
      const lose=canvas=>canvas.getContext("webgl2").getExtension("WEBGL_lose_context").loseContext();
      await locator("#plot canvas").evaluate(lose);
      await exact("3D unavailable · Plan view");
      await page.waitForSelector('#plot[data-mode="plan"]');
      await shot("lost",390,844);
      await click("3D");await page.waitForSelector('#plot[data-mode="3d"]');
      assert.deepEqual(await record(),before);
      await page.setViewportSize({width:1366,height:820});
      await click("Settings");await click("Connectors");
      await locator(".connector-list").getByRole("button",{name:/Arc Reactor/}).click();
      await locator(".connector-art canvas").evaluate(lose);
      await page.waitForSelector(".connector-art.illustration");
      assert.equal(await locator(".connector-art canvas").count(),0);
      await locator(".arc-art .company-portrait canvas").waitFor();
      await input("File reader").selectOption("register/v1");
      await click("Use sample");await input("I am authorized to review this file.").check();
      await click("Validate mapping");await done();await exact("File mapped. No device connected.");
      await click("Site");
      assert.deepEqual(await record(),before);
      await page.emulateMedia({forcedColors:"active"});
      await click("Plan");await page.waitForSelector('#plot[data-mode="plan"]');
      await shot("contrast",900,850);
      assert(await page.evaluate(()=>getComputedStyle(document.querySelector(".trend text")).fill===
        getComputedStyle(document.querySelector(".reading")).color));
      await page.emulateMedia({forcedColors:"active",colorScheme:"dark"});
      await shot("contrast-dark",900,850);
      assert(await page.evaluate(()=>getComputedStyle(document.querySelector(".trend text")).fill===
        getComputedStyle(document.querySelector(".reading")).color));
      await click("Assets");await input("Find an asset").fill("TX-01");
      await locator("#inspector .item").first().focus();await page.keyboard.press("Enter");
      await exact("Plan inspection");
      // Cross and then leave the threshold. A raised alarm persists to the
      // separate reset level. No data point may overwrite the threshold.
      await page.emulateMedia({forcedColors:"none",colorScheme:"dark"});
      const chart=locator(".trend"), alarm=locator(".insight .alert");
      assert.equal(await chart.locator(".limit").textContent(),"80 °C");
      assert((await chart.getAttribute("aria-label")).includes("at or below 73 °C"));
      async function temperatures(values,oneTime=false) {
        const doc=structuredClone(before.facility);
        const samples=doc.site.samples.filter(r=>r.point==="oil");
        assert.equal(samples.length,values.length);
        samples.forEach((r,i)=>{
          r.raw=4000+160*values[i];
          if (oneTime) r.at=r.received=doc.site.now;
        });
        await locator("#site-name").click();
        await upload(input("Choose a site"),doc);
        await click("Open local file");await done();
        await locator("#dialog").waitFor({state:"hidden"});
      }
      await temperatures([74,75,76,78,80,80,80,80]);
      assert.equal(await alarm.textContent(),"High temperature");
      assert.equal(await chart.locator(".limit").count(),0);
      assert.equal(await chart.locator("circle").count(),8);
      await exact("Alarm ≥ 80 °C · Reset ≤ 73 °C");
      await shot("threshold",1366,768);
      await page.setViewportSize({width:320,height:640});await frames();
      await temperatures([80,81,82,83,84,82,80,79]);
      await exact("Alarm remains active until a fresh reading reaches 73 °C or below.");
      assert.equal(await alarm.textContent(),"Active alarm");
      const limits=locator(".alarm-limits");
      await limits.evaluate(el=>el.scrollIntoView({block:"center",behavior:"instant"}));
      await frames();
      const clear=await page.evaluate(()=>{
        const rect=selector=>document.querySelector(selector).getBoundingClientRect();
        const scope=rect("#scope");
        return scope.width>0 && scope.bottom<=rect(".mast").bottom &&
          scope.left>=rect(".wordmark").right && scope.right<=rect("#logout").left &&
          scope.top>=rect(".mast [aria-current]").bottom &&
          rect(".alarm-limits").bottom<=rect("#rail").top;
      });
      assert(clear,"Keep alarm details visible between the scope and navigation");
      await shot("alarm-reset",320,640);
      await temperatures([80,81,82,83,84,82,80,73]);
      assert.equal(await alarm.count(),0);
      assert.equal(await by("Plan inspection").count(),0);
      await frames();
      assert(await page.evaluate(()=>document.getElementById("workspace").scrollTop===0 &&
        !document.querySelector(".mast").classList.contains("condensed")));
      await temperatures(Array(8).fill(80));
      assert.equal(await chart.locator(".limit").count(),0);
      assert.equal(await chart.locator("circle").count(),8);
      await temperatures(Array(8).fill(80),true);
      await exact("These samples share a timestamp. Check their sequence in Evidence and time.");
      assert.equal(await chart.count(),0);
    } else if (suite==="addition") {
      await locator("#site-name").click();
      const baseSite=await save("Export analysis");
      await click("Close");
      await click("Settings");await click("Connectors");
      await click("Use sample");
      await input("Asset ID").fill("Lab-21");
      await input("Display name").fill("Battery meter");
      await input("Equipment family").selectOption("power-meter");
      await input("I am authorized to review this file.").check();
      await click("Validate mapping");await done();
      const reviewed=await save("Save receipt");
      await click("Review site addition");
      assert(await by("Add asset").isDisabled());
      await shot("confirm");
      await input("I confirm this file and inventory association.").check();
      await click("Add asset");await done();
      await exact("Battery meter");
      await locator("summary").filter({hasText:"Site addition"}).click();
      const added=await save("Save source receipt");
      assert.equal(added.before,baseSite.record.head);
      assert.equal(added.mapping,reviewed.sha256);
      assert.equal(added.connected,false);
      assert.equal(added.usable_at_site_time,true);
      await click("Settings");await click("Connectors");
      await input("Search connectors").fill("SunSpec");
      await locator(".connector-list button").first().click();await click("Use sample");
      await input("Asset ID").fill("Lab-21");
      await input("Display name").fill("Battery meter");
      await input("Equipment family").selectOption("power-meter");
      await input("Evidence reference").fill("Sample-02");
      await input("I am authorized to review this file.").check();
      await click("Validate mapping");await done();
      await click("Review site addition");
      assert(await by("Add reading").isDisabled());
      await input("I confirm this file and inventory association.").check();
      await click("Add reading");await done();
      assert.equal(await input("Reading").locator("option").count(),2);
      await exact("Reading Sample-02");
      await input("Reading").selectOption(added.point);
      await exact("Reading Sample-01");
      assert.equal(await locator(".reading .delta").count(),0);
      await shot("multiple",390,844);
      await locator("#site-name").click();
      const analysis=await save("Export analysis");
      assert.equal(analysis.receipt.before,added.basis);
      assert.equal(analysis.receipt.mode,"additional-point");
      assert.equal(analysis.report.illustration,"ridge");
      assert.deepEqual(analysis.report.power,baseSite.report.power);
      assert.equal(analysis.report.signals.length,baseSite.report.signals.length+2);
      assert.equal(analysis.report.inventory.length,baseSite.report.inventory.length+3);
      await upload(input("Choose a site"),analysis.record);
      await click("Open local file");await done();
      await locator("#site-name").click();
      assert.equal((await save("Export analysis")).report_sha256,analysis.report_sha256);
      await click("Close");
    } else if (suite==="mapping") {
      await click("Settings");await click("Connectors");
      await locator(".connector-list").getByRole("button",{name:/Arc Reactor/}).click();
      await exact("Manufacturer");await exact("Stark Industries");
      await exact("Separate inventory · File access only");
      assert(!(await locator(".binding").innerText()).includes("compatible site addition"));
      await shot("connectors");
      await shot("settings-laptop",1366,768);
      await shot("connector-phone",390,844);
      await shot("connector-small",320,640);
      await page.setViewportSize({width:1586,height:992});
      assert(await by("Validate mapping").isDisabled());
      await input("File reader").selectOption("register/v1");await click("Use sample");
      await input("I am authorized to review this file.").check();
      await input("Asset ID").fill("Lab-3");
      assert(await by("Validate mapping").isDisabled());
      const template=await save("Save template");
      assert.equal(template.protocol,"Modbus");
      await upload(input("Local record"),{...template,version:"other"});
      await input("I am authorized to review this file.").check();
      await click("Validate mapping");await done();
      await page.getByText(/reader versions differ/).waitFor();
      await upload(input("Local record"),template);
      await input("I am authorized to review this file.").check();
      await click("Validate mapping");await done();
      await exact("File mapped. No device connected.");
      const receipt=await save("Save receipt");
      assert.equal(receipt.fictional,true);
      assert.equal(receipt.manufacturer,"Stark Industries");
      assert.equal(receipt.product,"Arc Reactor");
      assert.equal(receipt.verified_integration,false);
      assert.equal(await by("Review site addition").count(),0);
      assert.equal(receipt.reader,"register/v1");
      assert.equal(receipt.connected,false);
      await shot("receipt");
      await click("Open mapped asset");await exact("Lab-3");
      await click("Assets");
      await exact("2 of 2 assets · 0 placed");
      await click("Place the first asset");
      for (const f of ["East (m)","North (m)","Up (m)"]) await input(f).fill("0");
      await input("Uncertainty (mm)").fill("140");
      await input("Survey reference").fill("Synthetic");
      await click("Save position");await done();
      await locator("#site-name").click();
      const placed=await save("Export analysis");
      assert.equal(placed.record.facility.facility,"Separate inventory");
      assert.equal(placed.report.illustration,null);
      assert.equal(placed.receipt.sha256,receipt.sha256);
      assert.equal(placed.report.spatial.placed,1);
      await click("Close");
      await click("Settings");await click("Connectors");await input("Filter connectors").selectOption("Energy");
      await input("Search connectors").fill("SunSpec");
      await locator(".connector-list button").first().click();await click("Use sample");
      await input("I am authorized to review this file.").check();
      await click("Validate mapping");await done();
      assert.equal((await save("Save receipt")).fictional,false);
      assert.equal(await by("Review site addition").count(),0);
      await exact("Separate inventory · File access only");
    } else if (cpu) {
      await page.emulateMedia({reducedMotion:"reduce"});
      await exact("3D unavailable · Plan view");
      await shot("no-gpu");
      await page.setViewportSize({width:390,height:844});
      await by("Plan inspection").focus();await page.keyboard.press("Enter");
      await input("Vehicle").selectOption("patrol");
      await run("link-loss");await exact("Held");
      await shot("held-mobile",390,844);
      await click("Settings");await click("Connectors");await input("Search connectors").fill("arc reactor");
      await locator(".connector-list button").first().click();
      await locator(".arc-art .company-portrait canvas").waitFor();
      await input("File reader").selectOption("register/v1");await click("Use sample");
      await input("I am authorized to review this file.").check();await click("Validate mapping");
      await exact("File mapped. No device connected.");
      await click("All connectors");await exact("Connectors");
    } else throw Error("unknown suite");
    await click("End session");await exact("Session ended in this browser.");
    assert.equal(await locator("#workspace canvas").count(),0);
    assert.equal(await locator("#inspector").innerText(),"");
    assert.deepEqual(refused,suite==="mapping"?[422]:[]);
    if (suite==="exercise") {
      const viewer=await mk(2,{width:1280,height:820});
      const r=await viewer.newPage();
      await r.goto(base+"/twin");
      await r.getByText(/direct analyst session is required/).waitFor({timeout});
      assert.equal(await r.locator("#workspace").isVisible(),false);
      await viewer.close();
    }
    assert.deepEqual(errors,[]);
    console.log("verified",suite,"requests",requests.length,"expected denials",refused);
  } catch(e) {
    console.error("At",suite,requests.slice(-4),errors.slice(-2),(await locator("body").innerText()).slice(-640));
    if (shots) await page.screenshot({path:path.join(shots,"error.png"),timeout:5000}).catch(()=>{});
    throw e;
  } finally {await context.close();}
}
(async()=>{
  if(cpu) options.args.push("--disable-webgl");
  const browser=await chromium.launch(options);
  try {await workspace(browser,exercise);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
