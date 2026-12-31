# Reconcile a synthetic meter hour

A market account maps four quarter-hour readings onto one continuous hour of a chosen trading day. The coordinator checks every record in the original [LF Energy study](lfe.md), including the solver results. It counts the meter profile once, even if both CDS Customer Data and RTDIP read it. It uses integer arithmetic and a pinned, offline clock. No exchange, network connection, database service or live customer input is required.

The account is an illustration for an importing participant. It cannot submit bids, clear a market, authorize equipment, issue an invoice or certify compliance.

## Try the clock

Run these commands from a trusted checkout with Python 3.10 or newer and SQLite. The examples use the standard library.

~~~sh
python3 -B -S -m markets examples
python3 -B -S -m markets zones --area IN
python3 -B -S -m markets calendar --example great-britain --day 2026-10-25
python3 -B -S -m markets calendar --area US --zone America/New_York --day 2026-03-08 --minutes 5
python3 -B -S -m markets review --area GB-NIR
~~~

The first calendar has 50 half-hour periods. Period 4 starts at 01:30 with offset +01:00. Period 5 starts at 01:00 with offset +00:00. The UTC start of period 5 equals the UTC end of period 4. The second calendar has 276 five-minute periods. Period numbers are one-based within each trading day.

## Use an existing study

Use the private work directory from [the study guide](lfe.md#start-offline). The example needs a complete `study.json` and `records.jsonl` with at least one of the two meter readers. Keep the files outside the checkout.

~~~sh
umask 077
python3 -B -S -m markets template --example great-britain --day 2026-10-25 \
  --first-period 4 > "$work/book.json"
python3 -B -S -m markets reconcile --book "$work/book.json" --study "$work/study.json" \
  < "$work/records.jsonl" > "$work/account.json"
python3 -B -S -m markets verify --book "$work/book.json" --study "$work/study.json" \
  --report "$work/account.json" < "$work/records.jsonl"
~~~

With the standard study the half-hour quantities are 870 and 930 kWh. Against two 900 kWh purchases, the imbalances are −30 and +30 kWh. Equal balancing prices cancel their costs. The account totals 1,800 kWh at a synthetic net cost of 90,000,000 micro-units, or 90 units of the one currency label in the book.

If the study is already in a [private SQLite journal](lfe.md#record-and-replay-a-comparison), use the stored event instead of reading receipts from standard input.

~~~sh
python3 -B -S -m markets reconcile --book "$work/book.json" --database "$db" --event "$event"
python3 -B -S -m markets verify --book "$work/book.json" --database "$db" --event "$event" \
  --report "$work/account.json"
~~~

The reader checks the envelope and the observation set. It leaves delivery state unchanged. Fixed worker samples without a study are ineligible. Verification recomputes the complete account, including the comparison identity, the book, the clock snapshot and the review prompts. Equality alone cannot authenticate an author. Keep the [original approvals and execution evidence](lfe-controls.md).

## Choose a clock and price layout

These examples are test inputs. A clock or currency label does not establish a market's legal boundary, trading currency or applicable rules. Choose the actual time basis explicitly when designing a synthetic study.

| Example | Clock | Minutes | Price layout |
| --- | --- | ---: | --- |
| us-east | America/New_York | 5 | Nodal |
| continental-europe | Europe/Berlin | 15 | Zonal |
| great-britain | Europe/London | 30 | Single price |
| northern-ireland | Europe/London | 30 | Zonal |
| india | Asia/Kolkata | 15 | Zonal |
| southern-africa | Africa/Johannesburg | 60 | Zonal |
| oman | Asia/Muscat | 30 | Single price |
| brazil | America/Sao_Paulo | 60 | Zonal |
| eastern-australia | UTC+10:00 | 5 | Zonal |

For other cases give an area, zone and interval explicitly. The three uppercase letters are an account label. MOG does no currency conversion. `XTS` is the default test label. Use `--start-local` to move the trading day boundary. The entire hour must fit in the selected day.

~~~sh
python3 -B -S -m markets template --area NP --zone Asia/Kathmandu --day 2026-10-25 \
  --minutes 15 --start-local 06:00 --first-period 5 --currency NPR --layout zonal
~~~

Each clock comes from the [IANA 2026f time zone database](https://www.iana.org/time-zones/releases/2026f) or an explicit fixed offset. The snapshot covers 2024 through 2035. A future date uses the rules recorded in that release. Check for government changes before relying on a future date. The [territory table](https://data.iana.org/time-zones/tzdb-2026f/iso3166.tab) contains 249 codes. The [country-specific zone table](https://data.iana.org/time-zones/tzdb-2026f/zone.tab) supplies 418 local names for 247 of them. BV and HM have no listed local clock. Use `UTC` or an explicit fixed offset in quarter-hour increments between `UTC-12:00` and `UTC+14:00` for a fixed-clock scenario. Great Britain and Northern Ireland can select separate review prompts using `GB-GBN` and `GB-NIR`.

A repeated boundary uses the first occurrence. A boundary inside a clock gap uses the transition instant. Periods advance by elapsed minutes. A day that cannot hold a whole number of the requested periods is refused. For example, use 30-minute periods on a 23½-hour day. The account uses the UTC starts from the generated book in their exact order. A change of delivery date, clock or resolution requires a new period grid.

The [snapshot](../markets/clock.json) derives from [public-domain tzdb data](https://data.iana.org/time-zones/tzdb-2026f/LICENSE). To reproduce it from a local compiled 2026f installation including `tzdata.zi`, `iso3166.tab` and `zone.tab`, write to a fresh file and compare.

~~~sh
python3 -B -S -m markets.build_clock /usr/share/zoneinfo > "$work/clock.json"
cmp markets/clock.json "$work/clock.json"
~~~

A clock update requires checking the release, all transitions against an independent reader, the snapshot digest, boundary tests and any affected studies. The runtime never reads the host clock database.

## Change the quantities

The study supplies a synthetic shape, with its original RTDIP timestamp retained when available. A new delivery day explicitly relabels that shape. It does not assert that a meter recorded anything at the chosen time. Fifteen-minute periods use the readings directly. Longer periods sum consecutive readings. Five-minute periods require the twelve integers in `five_minute_kwh`. Each consecutive group of three must equal the corresponding quarter. The sample split fits only the standard readings. Replace it when the source changes. These finer quantities are scenario assumptions.

Each order names an immutable UTC period start. Change only the bounded numeric values. Use integer kWh for day-ahead purchases, signed intraday changes and the optional source-to-sink right. A negative intraday change reduces the contracted import. Net scheduled import must be nonnegative. Prices are signed integers in thousandths of the currency unit per MWh. Capacity and reserve availability are separate illustrative credits in kW at thousandths per MW for this period. They do not represent a measurement of delivered flexibility.

For each period the calculations are

~~~text
scheduled kWh = day-ahead kWh + intraday change kWh
imbalance kWh = meter kWh - scheduled kWh
energy cost = day-ahead quantity × day-ahead price
            + intraday change × intraday price
            + imbalance × balancing price
right credit = right quantity × (day-ahead price - source price)
net import cost = energy cost - right credit - capacity credit - reserve credit
~~~

Every product is an exact integer in millionths of the currency unit. Negative prices and negative spreads retain their sign. A single-price book refuses a source price or right. In nodal and zonal examples the day-ahead price is the sink price. Both use the same two-location arithmetic. The book has no network constraints, market clearing, loss allocation, actual rights allocation, taxes, collateral, bid validation, tariff rounding or operator-specific exceptions. Never combine amounts across different labels.

## Review before a new jurisdiction

Every report keeps `operational_authority` false and review status `not-assessed`. A person must identify the actual entity and jurisdiction, market operator, effective rules, meter quality, access controls, data-handling duties and incident and recovery responsibilities. The selected area only suggests where to start.

- For the US, review [NERC CIP applicability and categorization](https://www.nerc.com/standards/reliability-standards/cip/cip-002-5.1a) and relevant federal, state and market rules. The [lab controls](lfe-controls.md) identify evidence still required.
- For an EU member, check national implementation of [NIS2](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX%3A32022L2555) and whether the [electricity cybersecurity network code](https://energy.ec.europa.eu/topics/energy-security/critical-infrastructure-and-cybersecurity_en) applies to cross-border flows. Other European jurisdictions need their own review.
- For the UK, distinguish [Ofgem's guidance for Great Britain](https://www.ofgem.gov.uk/guidance/nis-directive-and-nis-regulations-2018-ofgem-guidance-operators-essential-services) and [Northern Ireland's NIS authority](https://www.finance-ni.gov.uk/articles/nis-competent-authority-about-us). The general GB code raises both prompts.
- For India, check current CEA instruments, [CERT-In directions](https://cert-in.org.in/Directions70B.jsp), [CERC regulations](https://cercind.gov.in/Current_reg.html) and the state rules. The [2026 CEA notification](https://www.cea.nic.in/api/regulation-report/view/en/aec09764-5d3b-4467-8fa5-cfe6cc9badf3#page=23) specifies 1 April 2027 for general commencement. Check separate orders for 5(9), 5(24), 5(33), 5(39), 6(2) and 6(7).
- For all other areas, start with the local authority and market rules. A missing jurisdiction-specific prompt carries no implication of exemption.
