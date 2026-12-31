# LF Energy operations

Each row is one selectable operation with one Linux OCI image per architecture. The [LF Energy directory](https://lfenergy.org/projects/) lists software, research initiatives and specifications. The 42 entries here follow the directory as of 30 December 2026. A row covers only the listed synthetic operation. Upstream distributions, continuous services, hardware, training workflows and unlisted features remain outside that scope.

Use the exact identifier with the [study commands](lfe.md). The identifier opens the MOG adapter. The project link opens its upstream source at a fixed revision. The [input locks](../lfe/locks) identify the exact distribution files, independent of what an upstream branch contains today. Each reader, schema, library, reference algorithm or finite service runs in its own worker filesystem. The [Kubernetes handoff](lfe-kubernetes.md) keeps all 42 choices separate.

| Project source | Identifier | Operation | What runs |
| --- | --- | --- | --- |
| [AINETUS](https://github.com/ainetus/T4.2_Domain_Shift_KPIs/tree/a1a6fe64fcbd01d8258d0b212f29d42a327793ce) | [`ainetus`](../lfe/checks/ainetus.py) | metric | Evaluate domain shift from synthetic episode scores |
| [Arras](https://github.com/arras-energy/arras-powerflow/tree/ad6f1502a0771f83f25bcd04153bacac07524f04) | [`arras`](../lfe/checks/arras.py) | solver | Three-phase AC power flow with the Arras network solver |
| [AssetLife](https://github.com/assetlife-project/assetlife/tree/8ae40f0266ce8e5ece11e04640f71dae134f1f66) | [`assetlife`](../lfe/checks/assetlife.py) | model | Weibull survival and conditional failure probabilities |
| [Battery Data Alliance](https://github.com/battery-data-alliance/battery-data-format/tree/354d2e5695530c806bd02801c5c179ea39a4fa70) | [`battery-data-alliance`](../lfe/checks/battery_data_alliance.py) | validator | Validate a battery cycling trace and reject a missing current column |
| [CDS Customer Data](https://github.com/lfe-cds/CDS-Customer-Data/tree/c004a5f0b7ad38fc7aa8c48b127e80ec243f986e) | [`cds-customer-data`](../lfe/checks/cds_customer_data.py) | specification | Read CDS electricity usage intervals and reconcile energy |
| [CDS Power Systems Data](https://github.com/lfe-cds/CDS-Power-Systems-Data/tree/e6c2c5c58b799888ab624614da1e05e89437cf3f) | [`cds-power-systems-data`](../lfe/checks/cds_power_systems_data.py) | specification | Normalize PSR demand intervals and reject missing time zones |
| [CDS Registration](https://github.com/lfe-cds/CDS-Registration/tree/b1994642c8165e81fa55672f14bff77c6d826cd7) | [`cds-registration`](../lfe/checks/cds_registration.py) | specification | Check CDS metadata fields and the coverage dependency |
| [CitrineOS](https://github.com/citrineos/citrineos-core/tree/4fd7599b91c2fb6e6065e7c9b94be69880cced27) | [`citrineos`](../lfe/checks/citrineos.py) | validator | Validate and map OCPP 2.0.1 measurements and total a synthetic one-hour charge |
| [CityLearn](https://github.com/citylearn-project/CityLearn/tree/bbfdea837ee63d15f924c1790f43b1388c0002b2) | [`citylearn`](../lfe/checks/citylearn.py) | simulation | Replay battery energy transitions and efficiency losses |
| [CoMPAS](https://github.com/com-pas/compas-scl-xsd/tree/f41cc23ed058e4a89c752488c705ac5a8d8918af) | [`compas`](../lfe/checks/compas.py) | validator | Check a synthetic substation with the SCL schema and CoMPAS XPath validation service |
| [covXtreme](https://github.com/covXtreme/covXtreme/tree/13e3a6544f1394a64ad7bbacd4e71294034685ef) | [`covxtreme`](../lfe/checks/covxtreme.py) | metric | Evaluate the empirical distribution of synthetic feeder peaks in GNU Octave |
| [CUPID](https://github.com/cupid-project/interoperability-common/tree/b639069a2f271dcb5e31c3335bfcfce5006ae557) | [`cupid`](../lfe/checks/cupid.py) | codec | Round-trip IEEE 2030.5 active and reactive power through CUPID Java types |
| [Dynawo](https://github.com/dynawo/dynawo/tree/ee3e8412b7461501acd8d2d937f81eedb29e917b) | [`dynawo`](../lfe/checks/dynawo.py) | codec | Validate HDF5 and XML curves and the ENTSO-E test trace. Run Dynawo IDA on AMD64 |
| [EnerGNN](https://github.com/energnn/energnn/tree/b6bfd1b851fbb5bfd7809ea10569e7c4c0a2d8d3) | [`energnn`](../lfe/checks/energnn.py) | model | Build and batch grid hypergraphs using the NumPy backend |
| [EVerest](https://github.com/EVerest/EVerest/tree/2e51a3fea400d441b2f2ab600f0e2932252d8f8d) | [`everest`](../lfe/checks/everest.py) | codec | Decode and re-encode OCPP MeterValues with the EVerest C++ library |
| [FIDOpower](https://github.com/fidopower/optimal_sizing_placement/tree/757be555bba9546109b2f0d0e0bd38e0eefe6f57) | [`fidopower`](../lfe/checks/fidopower.py) | solver | Calculate the network Laplacian and power flow of a four-bus test case |
| [FlexMeasures](https://github.com/FlexMeasures/flexmeasures/tree/268d21136829c870c2e8ec84c1f892fe069abdf3) | [`flexmeasures`](../lfe/checks/flexmeasures.py) | solver | Optimize a six-hour storage schedule with a private PostgreSQL instance |
| [GEISA](https://github.com/geisa/specification/tree/38d4a80700d12e489fca8bab2298c8e8deb370dc) | [`geisa`](../lfe/checks/geisa.py) | validator | Validate instantaneous metered quantities and convert engineering units |
| [GridVantage](https://github.com/grid-vantage/omf/tree/2a6348afa27edb8c2b9092f236e2b29101aabfd6) | [`grid-vantage`](../lfe/checks/grid_vantage.py) | model | Write a synthetic OMF feeder and compare directed and undirected connectivity before and after a gap |
| [Grid2Op](https://github.com/Grid2op/grid2op/tree/f086acf07672329624c0e1e89f67c3263d7302e8) | [`grid2op`](../lfe/checks/grid2op.py) | simulation | Run finite no-action steps on a local training grid |
| [Hyphae](https://github.com/hyphae/apis-emulator/tree/1d1c3991cc9a82eda6b15dd70f2294553ca7b7e0) | [`hyphae`](../lfe/checks/hyphae.py) | simulation | Replay APIS microgrid emulator intervals and validate energy balance |
| [NODE Collective](https://github.com/NODE-Collective/specification/tree/04ebf33346bb7edb8504be1cbad206f98979f703) | [`node-collective`](../lfe/checks/node_collective.py) | specification | Read five linked incentive tables and validate authority, program, geography and amount references |
| [OpenDSM](https://github.com/opendsm/opendsm/tree/55c4da5f5f8ce664c0d365d5834017b53cd68574) | [`opendsm`](../lfe/checks/opendsm.py) | metric | Score synthetic hourly CalTRACK baseline errors |
| [OpenGridFM](https://github.com/gridfm/gridfm-datakit/tree/558e962e551267b57b141a5c8063742e3edc41e0) | [`opengridfm`](../lfe/checks/opengridfm.py) | model | Reconstruct branch admittances and AC power from synthetic bus phasors |
| [openLEADR](https://github.com/OpenLEADR/openleadr-python/tree/3276fd5c46c5626044c77493c3406a7fd938c84c) | [`openleadr`](../lfe/checks/openleadr.py) | codec | Round-trip an OpenADR 2.0b cancellation and reject a stale event response |
| [OpenSTEF](https://github.com/OpenSTEF/openstef/tree/e0286c7b4853acf8ab31dd41859d09568de4a6fc) | [`openstef`](../lfe/checks/openstef.py) | model | Generate a deterministic short-term electricity baseline forecast |
| [OpenSynth](https://github.com/OpenSynth-energy/OpenSynth/tree/cd930d9904c20c7a2b2bc8d1d5e29bca2a06b8fe) | [`opensynth`](../lfe/checks/opensynth.py) | metric | Compare temporal fidelity of synthetic meter traces by autocorrelation |
| [OperatorFabric](https://github.com/opfab/operatorfabric-core/tree/b72f7dd058ba79bb18286ea2d5695efff74c7691) | [`operatorfabric`](../lfe/checks/operatorfabric.py) | model | Schedule, update and cancel synthetic cards with the TypeScript reminder service |
| [ORES – Open Renewable Energy Systems](https://github.com/open-renewable-energy-systems/ores/tree/4c47569139a594052c3e17e16af6c27f47ac6d8b) | [`ores`](../lfe/checks/ores.py) | model | Compare pass and rejection bands of the C reference filter on synthetic samples |
| [p-SWAMP](https://github.com/p-swamp/p-SWAMP/tree/01265d90099854fc06d51d64e518dc3ca87f7bea) | [`p-swamp`](../lfe/checks/p_swamp.py) | codec | Round-trip phasor frames and reject misaligned measurements |
| [Power Grid Model](https://github.com/PowerGridModel/power-grid-model/tree/889ed216b32b4372e2effd56237cfd710a8bb951) | [`power-grid-model`](../lfe/checks/power_grid_model.py) | solver | Symmetric AC power flow on two synthetic buses |
| [PowSyBl](https://github.com/powsybl/pypowsybl/tree/beb47405491e83520904d080b5bff539c517c15b) | [`powsybl`](../lfe/checks/powsybl.py) | solver | AC load flow on two synthetic buses |
| [RTC-Tools](https://github.com/rtc-tools/rtc-tools/tree/258e88306b7782e0075c4c5756c6ddf488250e76) | [`rtc-tools`](../lfe/checks/rtc_tools.py) | solver | Optimize an energy buffer with fixed end inventory |
| [Real Time Data Ingestion Platform (RTDIP)](https://github.com/rtdip/core/tree/43f14e97a6a2329ce2f62bea449091b2d790afcd) | [`rtdip`](../lfe/checks/rtdip.py) | codec | Encode quarter-hour energy samples with RTDIP AMI meter models |
| [SEAPATH](https://github.com/seapath/sv-timestamp-analysis/tree/3fe12712055677d740946731764ebde45f1ab271) | [`seapath`](../lfe/checks/seapath.py) | host-tool | Calculate sample pacing, latency and drop counts on synthetic timestamps |
| [Semantic Energy Framework (SEF)](https://github.com/lfe-sef/knowledge-engine/tree/4ea4eaadd9f28ff04e178d607ed680882eb7888c) | [`sef`](../lfe/checks/sef.py) | model | Validate a local SPARQL answer with the Knowledge Engine graph pattern and binding API |
| [Shapeshifter](https://github.com/shapeshifter/shapeshifter-library-python/tree/9709fa44d897be6b18b45e6d85fa36b0c1acced0) | [`shapeshifter`](../lfe/checks/shapeshifter.py) | codec | Validate a UFTP flexibility request and its matching response against the AGR and DSO schemas |
| [Smart HEMS Benchmark](https://github.com/SMART-HEMS-Benchmark/smart-hems-benchmark/tree/1f847f6d24a527565d2d954c702b43885fa0eed6) | [`smart-hems-benchmark`](../lfe/checks/smart_hems_benchmark.py) | metric | Compare synthetic household forecasts to quarter-hour readings |
| [SOGNO](https://github.com/sogno-platform/cimpy/tree/1376f9a9cd893480265f49b0e6877aad9625bdb8) | [`sogno`](../lfe/checks/sogno.py) | solver | Import a CIM voltage, line and load with CIMpy and solve the feeder with PyVolt |
| [TROLIE](https://github.com/trolie/spec/tree/05a0599ae37f333eb51368d178e87277762781d4) | [`trolie`](../lfe/checks/trolie.py) | validator | Validate limits with TROLIE OpenAPI and round-trip an ampere rating through its Java SDK |
| [Utility Rate Plan Exchange (URPX)](https://github.com/urpx-org/urpx/tree/2a81b2a19052a21cff6f10e881c74aa5cd900bf7) | [`urpx`](../lfe/checks/urpx.py) | validator | Validate an electricity rate plan, price, ledger and billing cycle against URPX SHACL constraints |
| [VAREN](https://github.com/varen-project/varen/tree/b28ee8f3e83bb5d7048a8a7af95d947b1090123c) | [`varen`](../lfe/checks/varen.py) | model | Fit a conductor profile to synthetic points with an outlier |

## Which projects can supply one another?

Use the table to pick a source and a consumer of the same quantity. It covers the configurable study mode. The coordinator checks the source result against the study before passing that value on. For example, `geisa` can supply `citrineos` directly. Add `everest` to have it read the GEISA value, round-trip an OCPP message and supply the checked value to CitrineOS.

| Study quantity | Sources in study order | Possible consumers |
| --- | --- | --- |
| Four quarter-hour readings in kWh | `cds-customer-data`, `rtdip` | `rtdip`, `opensynth`, `smart-hems-benchmark` |
| One hour of energy in kWh | `cds-customer-data`, `rtdip`, `cds-power-systems-data`, `cupid`, `sogno` | `cds-power-systems-data`, `sef`, `cupid`, `sogno`, `arras`, `power-grid-model`, `powsybl`, `opengridfm` |
| Four forecast intervals in Wh | `openstef` | `smart-hems-benchmark` |
| Meter power in W | `geisa`, `everest` | `everest`, `citrineos` |
| Six hourly storage setpoints in kW | `flexmeasures`, `rtc-tools` | `citylearn` |
| Nominal voltage in kV | `compas`, `sogno` | `sogno`, `arras`, `power-grid-model`, `powsybl`, `opengridfm`, `dynawo`, `p-swamp` |
| Reactive power in kvar | `cupid`, `sogno` | `sogno`, `arras`, `power-grid-model`, `powsybl`, `opengridfm` |
| Line resistance in mΩ | `sogno` | `arras`, `power-grid-model`, `powsybl`, `opengridfm`, `energnn` |
| Line reactance in mΩ | `sogno` | `arras`, `power-grid-model`, `powsybl`, `opengridfm` |

Only earlier sources can supply a project. For the hourly total the order is CDS Customer Data, RTDIP, CDS Power Systems Data, SEF, CUPID, SOGNO, then the four remaining consumers. SEF only reads the total. For any field the last available earlier source supplies the value. All publishers of that field must agree. With no earlier source the consumer gets the value derived from the study. Removing a project therefore preserves the other projects’ inputs when the shared assumptions stay the same.

Two projects can also work together through the comparison step alone. Combine `rtdip` with `urpx` to price an hour of energy, or `arras` with `trolie` to calculate current margin. Projects without a shared field or calculation can still run side by side. Each retains its own result. Kubernetes Jobs receive their inputs in advance and the coordinator reconciles the returned values offline.

Preview the exact order, routes and comparisons before building images.

~~~sh
python3 -B -S -m lfe connections geisa citrineos
python3 -B -S -m lfe connections geisa everest citrineos
~~~

## Interpreting coverage

- **Specifications.** The three CDS workers read the pinned normative tables. The NODE Collective worker checks five linked CSV tables for illustrative storage rebates using its field dictionary. For these projects MOG supplies the executable reader and examples. Schema and unit tests cover the stated subset of each standard.
- **Substations and metering.** CoMPAS combines SCL XSD validation with two synthetic rules evaluated by the upstream [XPath service](https://github.com/com-pas/compas-validation-service/tree/7d7717ca48fb7feacc68a7322849e253f6ca47e2). GEISA, EVerest and CitrineOS use a common charging sample. The latter two compare the OCPP request fields. CitrineOS also maps meter values and computes a one-hour register difference. The [charging study](lfe.md#add-charging-to-the-metered-hour) can add this energy to a verified feeder scenario. No charging station, CSMS or utility endpoint is connected.
- **Rates and limits.** URPX checks a linked rate plan and price. TROLIE checks its OpenAPI limit types and round-trips a current rating through the [Java client SDK](https://github.com/trolie/java-client-sdk/tree/4ca0e94301cbd7c66205df83981f63dd7747e8c1). The [interval example](lfe.md#check-what-the-hourly-mean-misses) uses that limit with verified readings, AC results and an optional covXtreme distribution.
- **Network calculations.** SOGNO imports separate synthetic equipment and steady-state documents through CIMpy and solves the feeder with [PyVolt](https://github.com/sogno-platform/pyvolt/tree/5568202ea387b584506fde92f09ad0b354a0077e). Arras, Power Grid Model, PowSyBl and SOGNO solve the same balanced loaded feeder. OpenGridFM independently reconstructs branch power using supplied phasors. FIDOpower and Grid2Op run separate upstream examples. They do not share this feeder.
- **Feeder precision.** The configurable feeder has a constant-power load, a balanced series line and no shunts. Power Grid Model, PowSyBl and SOGNO use the unrounded receiving voltage and the specified load to calculate line loss as `R × (P² + Q²) / V²`. They check this against both `3 × I² × R` and the difference between the two terminal powers. For the loss calculation alone, SOGNO refines PyVolt’s receiving phasor with the constant-power voltage drop across both series impedances. It rejects a correction exceeding one billionth of the source voltage or a residual step above `1e-10` V after eight iterations. The reported bus voltages, current and terminal demand come directly from PyVolt. Arras sums the three phase losses. OpenGridFM uses the complex voltage drop and the upstream series admittance, then checks the vectorized terminal powers. This avoids rounding a small difference of large values. The coordinator independently checks the reported values against the closed-form feeder solution.
- **Grid2Op.** Both workers run a local training scenario. The AMD64 worker sets `NPY_DISABLE_CPU_FEATURES=AVX2` before importing NumPy to avoid an observed sorting failure under x86 emulation. This [NumPy setting](https://numpy.org/doc/2.3/user/troubleshooting-importerror.html#segfaults-or-crashes) applies only to that worker process.
- **Topology.** The GridVantage worker uses Open Modeling Framework to write a synthetic feeder and convert it to directed and undirected graphs. It keeps the complete upstream file and notices in the image. The loader skips the final Python 2 test driver in its temporary copy. It compares connected components before and after removing one invented line. No GridLAB-D process or field system is involved.
- **Dynamics.** Both architectures check Dynawo’s HDF5 reader and XML schema, plus a published generator trace. The AMD64 worker additionally runs [Dynawo 1.8.0](https://github.com/dynawo/dynawo/releases/tag/v1.8.0) with its IDA solver on the two-second ENTSO-E TestCase1. The trace comparison collapses the repeated identical sample at 0.1 seconds. The voltage dip in the editable study controls the curve exchange example only.
- **Forecasts and metrics.** OpenSTEF uses its deterministic flat baseline. CityLearn replays storage transitions. EnerGNN and OpenGridFM perform numerical preprocessing or power calculations. None of these operations trains a model or grants an agent decision authority.
- **Service boundaries.** Shapeshifter validates both sides of a synthetic UFTP exchange. OpenLEADR checks an empty queue, a cancelled test event, a stale response and the matching opt-out in memory. OperatorFabric uses a fixed clock and an in-memory reminder repository. SEF validates a local graph query and answer. Hyphae uses the APIS emulator. SEAPATH checks timestamp analysis only. A containerized timing utility cannot qualify a hypervisor, a real-time scheduler or a field network.

## Optional isolated service labs

Use an exact lab identifier with the local build and execution commands. These images have a fixed check and require a guest with loopback only. They are excluded from the directory selection, the study editor and Kubernetes plans.

| Lab | What runs |
| --- | --- |
| [`hyphae-apis`](../lfe/checks/hyphae_apis.py) | Compile pinned Java services and replay the synthetic inventory, a cached value, rejected inputs and recovery. A complete inventory can be stale. See [APIS](native-exchange.md#java-apis-inventory-services). |
| [`data-services`](../lfe/checks/data_services.py) | Check the PostgreSQL study API, run CDS and RTDIP adapters, write comparisons into SQLite and PostgreSQL, replay messages through one Apache Kafka broker and verify deduplication after reopening the stores. The [replay command](lfe.md#record-and-replay-a-comparison) also accepts a verified event for any directory selection. The broker is disposable. |
