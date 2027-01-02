# Facility digital twin

Use **Digital twin** to answer three questions about a site. What does this asset
depend on? What evidence justifies an inspection? Would loss of supply affect the
exercise or the workspace itself?

Run the [local planning workspace](energy.md#browser-walkthrough) on an isolated
machine and open [/twin](http://127.0.0.1:8741/twin). Choose the site name for
other examples, local files and exports. The demo shares one identity across
local clients. For a private host use the [service and operator guide](twin-operations.md).
The browser needs JavaScript and a secure context such as loopback or trusted HTTPS.
**Plan** and **Assets** work without WebGL. The command line works without a browser.

This is offline analysis. No equipment connection, dispatch, navigation,
airworthiness decision, regulatory clearance, protective action or automatic repair
exists in this workspace. The examples are invented. Viewing a device family,
reading a sample and qualifying a real installation are separate activities.

## Follow one finding

1. Open **North Ridge**. Read the 74 to 86 °C synthetic trend at TX-01.
   Check **Evidence and time** for the source, clock and quality. The last sample
   is at 11:45 UTC on the example clock. Compare **Dependencies** with the
   physical links. A signal can be unavailable even when its target is in service.
   For this point a fresh reading of at least 80 °C raises the alarm. It
   remains active until a fresh reading reaches 73 °C or lower. Check the
   configured limits under **Evidence and time** for other inputs. A crowded
   trend lists the limits below the plot. Samples with one shared timestamp
   appear in the evidence list without an invented time scale.
2. Select **Plan inspection**. Clear the weather assumption under **Review
   prerequisites** and apply. The exercise is held. Restore the assumption,
   read the steps, choose **Review simulation** and confirm. Review applies
   only to this proposal on this version of the record. Check the exact
   target, reading, equipment and part. A different assignment starts from
   **All missions**.
3. Inspect the timeline and synthetic image. The 256 × 154 intensity frame is
   uncalibrated. It illustrates a scenario chosen in the profile. It cannot
   diagnose a defect. Choose **Review finding**, optionally mark a pixel and
   record a referral or an inconclusive finding. Only referral creates an
   eligible service request. Neither choice clears the sensor alarm.
4. Follow **Plan service visit** to rehearse travel, bench isolation, an
   accessory filter change and return. Review the result and optionally
   **Flag for maintenance**. This changes just the simulated accessory's
   lifecycle. The order still requires independent attention. There is no
   return to service or change to the actual cooling loop.
5. **Export record** and reopen it to reproduce the exercise. **Export analysis**
   includes the report and current receipt for review. **Export for Hardware**
   carries the underlying [hardware history](hardware.md) including a recorded
   maintenance flag. Keep the complete facility record separately for the
   mission and review evidence. Confirm downloads before leaving the page.
6. Start again with a lost link or an uncertain outcome. The job holds its
   resources, consumes the modeled budget and stops. Add a local handover
   reference to record the need for independent review. Handover cannot
   release a resource, retry an action or send a message.

## Compare facilities

| Site | Try this | Boundary |
| --- | --- | --- |
| North Ridge | Compare drone, quadruped patrol and UGV on separate fresh records. Inspect the data hall and service truck. | One finding per monitored point. Shared assets can block follow-up. |
| West Works | Inspect and refer, then review a spare delivery by AMR or AGV to the truck bay. Check service eligibility before and after delivery. | Try a grid outage. The material transfer and storage loads can interrupt handoff while the host stays up. The same part cannot be allocated twice. |
| Lake Point | Rehearse a piloted helicopter or fixed-wing flight between compatible facilities. Compare failed standby start, lost lighting and an uncertain landing. | No implied runway, heliport or drone pad at other sites. |
| East Fork | Inspect the host, rack, switch, cooling, fuel and UPS. Compare panel cases and move the minute slider. | Modeled host impact is separate from the running application check. |
| Pine Creek | Start with a station without an exercise fleet or a panel model. Add a file monitor. | A missing profile remains unavailable. |

An **uncrewed ground vehicle** (UGV) describes a platform. A quadruped
describes its form. A patrol is a task. The robotic service truck is an
illustrative work vehicle with a specified manipulator and spare. Neither a
model label nor a battery reading confers capability to travel on a road or
service equipment. The **autonomous mobile robot** (AMR) example uses an
aisle-transit step. The **automated guided vehicle** (AGV) uses a guide-path
step. Neither computes trajectories or arbitrates real traffic.

For aircraft the modeled operator, pilot, preflight, airspace, separation,
weather, records, landing and other checks are assumptions. The drone has
a simulated automatic takeoff, photograph and return with landing. Both
crewed profiles require a pilot release. The plotted links show associations,
never flight paths. In the US have qualified personnel determine the
applicable FAA rules, airspace approvals, exceptions and local restrictions.
Review pilot and operator authority, aircraft registration and condition,
remote identification where applicable, visual contact, lighting, operations
near people or moving vehicles, right of way, site approvals and contingency
procedures independently. Separate rules may apply to public operations,
crewed operations and facilities. The checkboxes cannot decide applicability,
validate a permit or authorize takeoff. Use the applicable jurisdiction
outside the US. Keep local protection, pilot and site authority independent.

## Bring an asset or evidence

Open **Settings → Companies**. Choose a category or search by company,
product, asset name, asset ID or photo reference. Press Enter for a single
match. **At this site** narrows the list to companies with matching asset
labels or attributed photos in the open record. Counts describe records,
including any withheld evidence. They cannot indicate connectivity or health.
If the list is empty, **Clear filters** resets the search, category and site
filter. Opening a different record clears these choices.

Select **View** for products and matching inventory. Check **Input**,
**Inventory** and **Device access** before selecting a product. Select an
asset to open its inspector. The **Manufacturer** link returns to the company.
**All companies** returns to the directory. **View product** on a featured
item opens the same product directly. On a phone swipe between items or use
the two buttons below them. With a keyboard use the left and right arrows
on a featured item, then press Enter. These shortcuts only open pages.

- **Map file** sets the product name and equipment family. For example,
  **Tesla → Powerwall** fills in a home battery. Choose the reader for the
  file you actually have. **Stark Industries → Arc Reactor** uses the same
  form in a separate inventory. Both pages also open directly after sign-in
  at `/twin#companies/tesla/powerwall` and
  `/twin#companies/stark-industries/arc-reactor`.
- **Review photos** opens a [local inspection](#review-a-still-image).
  The capture source and the manufacturer of the inspected asset are
  different roles.
- Manufacturers supplied only in a site file have local inventory pages.
  Grouping uses exact labels. Imported names cannot create a listed product.
  For an unlisted product use **Settings → Connectors**, select the file
  reader and choose the equipment family yourself.

Check the protocol, version, units and exact fragment. **Save template**
creates a `mog.reader-file/v1` JSON example. **Use sample** uses synthetic
values. Assign a stable asset ID, display name and short evidence reference.
Confirm permission to review the file. Keep credentials, URLs, personal data
and unrelated device fields out of all inputs.

**Validate mapping** reuses the [Hardware decoders](hardware.md) for a
single point. It returns a digest of the UTF-8 input, the mapped asset,
lane, quality and usability **at the file clock**. A successful mapping may
still be stale, in conflict or unusable. Protocol names refer only to the
listed fragments. The file never initiates discovery or a session.
A company name records your attribution. It cannot establish device
compatibility, verify the origin of a reading or commission equipment.

- **Open mapped asset** creates a separate, unverified inventory. Save the
  receipt and original file under appropriate access controls.
- Where available, **Review site addition** adds a new asset or an observation
  to an exact ID, name and family match. For a named product the existing
  manufacturer and product must also match. Save the original first. Reconfirm
  the association. The server revalidates the file, analyst, receipt and
  current record, creates a separate monitor and recalculates freshness at
  the site clock. A formerly usable observation can expire. Existing points,
  lifecycle gates, control authority and panel results cannot be replaced.
  Save the addition receipt with the new record.
- Keep different lanes, newer files, Arc Reactor inventories, prior action
  histories and compound studies separate. For multi-point imports start
  with [Hardware](hardware.md#bring-an-inventory-or-study) and reopen
  its site or record. Sensor IDs alone cannot establish a trusted identity.

### Review a still image

For an `observed-export` asset, open **Index local photo** in its inspector.
To attribute a photo to DroneDeploy Aerial or Ground, open that product
under **Companies → DroneDeploy**, select **Inspected asset** and choose
**Index local photo**. The inventory must contain the asset. If needed,
**Sites and files** lets you open a local observed record first.

Select an authorized local JPEG or PNG, enter
capture time, uncertainty and an evidence reference. The browser reads the
file and derives a fingerprint and preview. It sends the index fields and
analyst assertions to the workspace. No image bytes, path or filename are
part of the request. Protect the original separately. Capture plus uncertainty
must be no later than the site reference time. The inspection note retains
any capture attribution. Select the source in the inspector to revisit its
inspection list.

To assess, reselect the original. The browser checks its SHA-256 digest.
An optional marker records a cue and pixel coordinates relative to the
displayed preview, starting at the upper left. Redisplay requires a matching
frame digest. Decoder, orientation or color handling differences can prevent
a match. Keep the original evidence and compare independently. The server
cannot verify what the file depicts or authenticate its source. A request for
assessment remains a local note. It cannot enable a synthetic service job.

## Place a model and exchange 3D GIS

- Turn the scene with a drag or arrow keys. Hold Shift to pan. Use +, −
  and Home for zoom and fit. **Layers** controls detail, links and labels.
  Select **Plan** for a flat view. If a graphics context is lost, keep
  working in Plan and select **3D** to try again. Use **Assets** to reach
  unplaced objects and items that overlap.
- Open the coordinate control at the foot of the view. Enter local east,
  north and up positions, survey reference and stated point uncertainty.
  Internally positions are integer millimetres within ±2 km horizontally
  per axis and ±300 m vertically. Straight distances use point offsets,
  without routing, terrain or a clearance calculation. Resolution provides
  no assurance of survey accuracy.
- Geographic export requires a supplied WGS 84 origin and at least one
  position. Coordinate order is longitude, latitude in degrees, then
  ellipsoidal height in metres. The [conversion](../hardware/twin/spatial.py)
  uses a local tangent plane and Earth-centered Cartesian coordinates.
  Keep latitude within ±85°, height between −1,000 and 12,000 m and each
  site clear of the antimeridian.
- **Export GeoJSON** writes the `mog.site-map/v1` FeatureCollection. Import
  the same site digest, lane and asset kinds. Provide the complete replacement
  point set. Omitted assets become unplaced. Remove derived lines after
  editing points or include the exact regenerated lines. Import rounds to
  integer millimetres. Export and verify again before sharing.
- For a dense graph choose **Export positions only**. This GeoJSON carries the
  same site binding, uncertainty and points. Reopening it regenerates links
  from the inventory. The browser accepts a 96,000-byte map file within a
  144,000-byte request including the record and escaped text. A full export
  with many links can exceed either limit. Save the original record as well.
  For CLI export pipe a georeferenced study into `python3 -B -S -m hardware.twin points`.
- **Save 3D GIS package** writes a ZIP with `tileset.json` (3D Tiles 1.1),
  `site.glb` (glTF 2.0), `site.geojson` and `receipt.json`. Verify the
  three SHA-256 values against the receipt and keep it with the study.
  This is a small single-tile export with symbolic geometry, no external
  resources and logical links only. The archive is for exchange. Reopen
  the original facility record in MOG.

Detailed example scenes are illustrations. Changing positions or using an
independent inventory can switch to a general view with simpler symbols.
Only supplied positions enter the survey. Decorative trees, towers, wires,
roads and buildings are never a source of inventory, measurements or authority.

## Check the power dependencies

Open **Power** before recording an action. Review the assumptions, vary ratings,
compare cases, inspect a minute and save the comparison or the power trace.
For a different assumption after recording, retain the record and start a new
exercise. The [panel model](../hardware/twin/supply.py) uses one to 120 one-minute
AC averages with up to 12 constant loads. All inputs are explicit. A diagram
alone cannot establish a feed, rating or service dependency.

1. Require declared feeds from grid and optional standby generation through
   transfer and optional UPS to the panel. Rank loads by ascending priority
   then asset ID. Each eligible load can receive part of its request. Loss of
   service or an unavailable dependency can exclude a load.
2. Use the grid up to its rating. In a grid outage debit startup fuel once,
   wait the specified delay, then limit standby output by demand, fuel,
   rating and upward ramp from the last minute. Efficiency is in thousandths.
   A minute at `P` W consumes `P × 1000 / (60 × eta_out)` Wh of fuel energy.
   The model allows instantaneous downward ramp. Failed start assumes zero
   output and zero startup fuel. There is no parallel generation.
3. Cover the remainder from UPS discharge above reserve, subject to power,
   stored energy and efficiency. Battery loss assumes grid loss and working
   pass-through with zero stored support. There is no recharge. The model
   reuses [Energy's integer battery accounting](../energy/physics.py).
4. Every row satisfies `grid + standby + UPS + unserved = requested` in W.
   Accumulate unserved W-minutes and divide by 60 once for rounded Wh.
   Check the exact total for sub-Wh interruptions. A partially served load
   flags its dependents even if service later recovers. Dependencies
   propagate impact, without redispatching freed power.
5. A declared workspace host needs a modeled supply dependency. Any modeled
   interruption to a required asset in the entire study holds the exercise.
   So does finishing past the horizon. A favorable result cannot prove
   transfer behavior, thermal margins, protection, flight safety or uptime.

## Reproduce locally

Use Python 3.10+ with SQLite and a private directory outside the checkout.
The following uses no server, network, compiler or third-party Python package.

~~~sh
umask 077
work=$(mktemp -d)
work=$(cd "$work" && pwd -P)
python3 -B -S -m hardware.twin example ridge > "$work/ridge.json"
python3 -B -S -m hardware.twin replay < "$work/ridge.json" > "$work/review.json"
python3 -B -S -m hardware.twin trace < "$work/ridge.json" > "$work/panel.txt"
python3 -B -S -m hardware.twin readers > "$work/readers.json"
python3 -B -S -m unittest discover -s tests -p 'test_hardware_twin_*.py'
~~~

The [operator guide](twin-operations.md) covers the file and API contracts,
controlled release checks, optional C++20 cross-check and isolated browser tests.
