# Gear Test Bench Automation: Full Project Guide

*Written 2 Dec 2026. Sources: Marelli RFQ deck (12 Aug 2026), Marelli's sample logs (10 Aug 2026), Renata proposal PDF.*

---

## 1. Who is involved

| Who | Role |
|---|---|
| **Marelli**, Manesar plant | The customer. Builds **AMT kits** (Automated Manual Transmission: the hydraulic unit and electronics that shift a manual gearbox automatically). |
| **Renata IoT** (Anil Sagar, Gurgaon) | The vendor answering Marelli's RFQ (request for quotation). |
| **Us** | Building the software for Renata's solution. |

## 2. Where it happens

- **Place:** Marelli's plant in Manesar, in the **bench test area**, which comes after the EOL (End-of-Line) test.
- **Benches:** **8 test benches**. Each has a gearbox fixture, a laptop and a power supply.
- **Software on each laptop:** Marelli's own tool **MMARTE**. It talks to the kit's controller (ECU type `CFC400S`) and runs the test sequence.
- **Output:** each test saves 7 Excel files to `D:\Gear Box Test Bench\SOP_Recordings\` on the laptop.
- **Later in the plant:** **PDI** (Pre-Delivery Inspection), the last check before parts ship to the customer.

## 3. The problem (why Marelli wants this)

Today:
1. The operator mounts the AMT kit on a gearbox at the bench and switches on power.
2. The operator starts the sequence in MMARTE. It runs for about 10 minutes and creates 7 log files.
3. The operator scans the kit number, and an existing small tool saves the files under that number.

What goes wrong:
- **Nobody checks the logs.** Marelli cannot confirm that 100% of kits passed.
- **The operator can skip** or bypass the test.
- **Bad kits can reach the customer.**

## 4. The requirement (what Marelli asked for)

From the RFQ deck:
1. The operator scans the kit, and the **new software starts**.
2. The operator runs the MMARTE sequence, which creates **7 files, one by one**.
3. The software **reads each file and judges it with Marelli's rules** (called "check on check"):
   - **OK:** continue to the next step.
   - **NOK:** a **red screen** appears and the kit goes to the **red/yellow bin**.
4. All 7 steps OK gives a **green screen**, and a **label prints** and goes on the kit.
5. Log files are stored on a **central server / master PC**, in a **folder named by the kit's unique number**.
6. A **result file** lists OK/NOK against every serial number.
7. The **PDI station** connects to the server, so PDI can confirm that the kit passed the bench test.
8. Logs are kept whether the kit passed or failed.

## 5. What happens inside the test (the 7 steps)

MMARTE moves the gearbox using solenoid valves and records sensor values every 10–25 ms.

| # | File created | What the gearbox does | Rule (from Marelli) |
|---|---|---|---|
| 1 | `_GRID SELFLEARNING LOG_<time>.xls` | Learns its gear positions ("grid") | Gear-select position `XGbGearRawV` stays within **135–884**; shift position `XGbShiftRawV` within **212–816**. Uses sheet **DAQlist 2**. |
| 2 | `5_1 CYCLE OF THE 400 GS CYCLE_<time>.xls` | Shifts through all gears repeatedly (about 55 s) | Oil pressure `PHydFilV` stays within **36–52 bar**; actual gear `GearActV` follows target gear `GearRefV`, with about **4–5 misses allowed** |
| 3 | `6_2 CYCLE OF THE 400 GS CYCLE_<time>.xls` | Same, a different pattern | Same as step 2 |
| 4 | `Clutch Sequence_<time>.xls` | Opens and closes the clutch about 100 times (about 110 s) | Clutch position `XCltFilV` stays within **50–1200** |
| 5 | `Shift Sequence_<time>.xls` | Moves the shift actuator about 100 times | `XGbShiftRawV` stays within **212–816** |
| 6 | `8_4 CYCLE OF THE 400 GS CYCLE_<time>.xls` | Gear cycle again | Same as step 2 |
| 7 | `15_PRESSURE DISCHARGE_<time>.xls` | Releases hydraulic pressure (about 35 s) | `PHydFilV` must be **below 2 bar at the end** |

`<time>` is the run timestamp, e.g. `20260810_160925`. **All 7 files of one run share it**, which is how we group them.

### Inside each Excel file

- `Seq Header` sheet: tool, date, time, PC name, user, ECU type.
- `Loop 1` sheet: the command script MMARTE ran, with its own "Ok" replies.
- `Loop 1 DAQlist 1` (and `2` in step 1): the **measurements**. The first column is `Time` in seconds; each other column is one signal.
- **Columns differ between files**, so we always find signals **by name**, never by position.
- **The kit serial number is NOT in the files.** It must come from a scan.

## 6. Renata's proposed solution (their PDF, page 20)

1. One app on each bench laptop checks all the rules.
2. 9 stations. *(Marelli says 8.)*
3. Customer-provided QR scanner at each station; the QR is scanned before the test.
4. OK/NG is stored against the QR code.
5. Data goes to one searchable database on a customer PC (Win 11, i5 14th gen, 16 GB RAM, 2 TB storage) over the Marelli LAN.
6. 4 or more PDI stations scan parts and check their status in the central database.

**Issues in that PDF to fix before sending:**
- "graph for step" placeholders are still on 7 slides.
- "2TB RAM" should be 2 TB storage.
- 8 vs 9 stations.
- Item 6 says the QR is "picked from the Excel file". It isn't in there.
- It misses label printing, the red/green screen, the anti-bypass logic, offline handling, and scope/price/timeline.

## 7. Our solution: how to build it

```
 BENCH LAPTOP (x8)                                   CENTRAL PC (Marelli LAN)       PDI STATIONS (x4+)
 ┌──────────────────────────────────────────┐      ┌─────────────────────────┐     ┌──────────────────┐
 │ 1. Operator scans kit QR  ──► our app    │      │ Database: serial,       │     │ Scan kit QR      │
 │ 2. MMARTE runs test, writes 7 .xls files │ ───► │ result, time, bench,    │ ◄── │ → OK / NOK /     │
 │ 3. Our app watches folder, judges each   │ sync │ step details            │     │   NOT TESTED     │
 │    file as it arrives (check on check)   │      │ Log folders per serial  │     └──────────────────┘
 │ 4. Big GREEN / RED screen                │      │ Dashboard + reports     │
 │ 5. OK → print label                      │      └─────────────────────────┘
 │ 6. Keep result locally until synced      │
 └──────────────────────────────────────────┘
```

### Phases

| Phase | What | Status |
|---|---|---|
| **1. Judge engine** | Read the 7 files, apply the rules, OK/NOK, charts, results file | ✅ **Built and tested** (`bench_check.py`, `report.py`, `app.py`) |
| **2. Bench station app** | QR scan first, then live watch of the MMARTE folder, full-screen green/red, label print, **anti-bypass** | Next, after the rules are confirmed |
| **3. Central server** | Laptops send results and log files to one database and to folders named by serial; works offline and syncs later | After phase 2 |
| **4. PDI lookup** | Scan at PDI and show pass/fail/not tested from the central database | Small, after phase 3 |

### Anti-bypass (Marelli's main worry): how we make skipping impossible

- A kit is **OK only if** all 7 files exist **and** share one run timestamp **and** were created **after** that kit's scan **and** every check passes.
- A missing, unreadable or incomplete file is **never OK**.
- The next kit can't be scanned until the current one has a verdict.
- PDI will block any kit without an OK in the central database, so even a kit that skipped the bench gets caught.

## 8. What is built now (phase 1)

| File | Purpose |
|---|---|
| `bench_check.py` | Rule engine. **All limits sit in one block at the top**, so changing a limit is a one-line edit. |
| `report.py` | Makes an HTML page with charts: limit lines, red dots where readings broke a limit, red bands where a gear was missed. |
| `app.py` | Mini Flask server at http://127.0.0.1:8000. Watches the log folder, shows OK / NOK / INCOMPLETE per run, auto-refreshes, and writes each finished run once to `results.csv`. |
| `test_bench_check.py` | Tests for the rule logic. |
| `sample_logs/` | Marelli's one sample run. |

**Run:** `pip install -r requirements.txt`, then `python app.py`, then open http://127.0.0.1:8000 and choose the MMARTE folder under Admin

**Verified:**
- The numbers match an independent check of the raw files.
- The charts match Marelli's own charts.
- A missing file makes the run NOK.
- A half-finished run shows INCOMPLETE and turns into a verdict automatically when complete.

**Sample result: NOK.** Steps 1–5 and 7 pass. Step 6's pressure dips to **35.6 bar** (7 readings, at about 3.5 s and 19 s), below the 36 minimum.

## 9. Questions for Anil Sagar / Marelli

### A. Rules (they decide OK/NOK, so these matter most)
1. **Was the sample kit good?** If yes, step 6 must pass. How long or how many readings may pressure stay below 36 bar before it is a failure?
2. **Maximum pressure: 52 or 53 bar?** The slide text says 53; their Excel sheets and charts say 52.
3. **Gear misses: is the limit 4 or 5?** Is a "miss" a target gear the gearbox never reached (our definition), or a slow change? Is there a time limit per shift?
4. **Step 7 "end of cycle":** the very last reading, or the last N seconds?
5. **Shift-position labels:** their sheet labels 212 as "Maximum" and 816 as "Minimum". Can they confirm min 212 / max 816?
6. **Extra checks?** The logs also contain error counters (`NErrShiftV`, `NErrEngageV`, `SystemEolErrV`) and MMARTE's own "Ok" replies. Should we use them?
7. **Same limits for every kit variant?** Or do limits change by model or ECU type?

### B. Data
8. Are there **always 7 files, with the same names**, and one shared timestamp per run?
9. **More sample runs, please:** 10 or more good kits and some known-bad kits, so we can prove the limits are right.
10. Can MMARTE put the **kit serial into the log**? If not, the scan is the only link.

### C. Process on the shop floor
11. **8 or 9 benches?** How many PDI stations?
12. What happens on **NOK**: can the kit be **retested**? Does a retest replace the old result, or are both kept?
13. Who may **override** a result (supervisor login)?
14. Should the operator see **which step failed and why**, or only red/green?

### D. Hardware and IT
15. **QR scanner model** (USB keyboard-type is simplest) and the **QR content format**.
16. **Label printer** model (e.g. Zebra) and the label layout and contents.
17. **Central PC:** who provides it, and where it sits. Are the **laptops on the Marelli LAN**? Any firewall or IT security approvals needed?
18. Laptop OS (Windows version), and whether we may **install software** on them (admin rights).
19. **How long to keep logs?** Each run is about 8 MB, so 8 benches give a few GB per day.
20. Does the **PDI station** already run software we must plug into, or do we provide the lookup screen?

### E. Commercial
21. Timeline, go-live date and pilot bench.
22. Acceptance criteria: how they will sign off (e.g. 100 kits judged the same as manual review).
23. Support and warranty after go-live.

## 10. Risks

| Risk | How we handle it |
|---|---|
| Wrong limits mean good kits rejected or bad kits passed | Get answers to section A, then test on many real runs before go-live |
| MMARTE changes file names or columns | Signals are found by name; a missing file or column is NOK, never OK |
| Network down | The bench keeps results locally and syncs later |
| Half-written file read too early | The app waits until files stop changing (5 s) |
| Operator bypass | The rules in section 7, plus the PDI block |

## 11. Glossary

| Term | Meaning |
|---|---|
| AMT | Automated Manual Transmission: a manual gearbox shifted automatically by hydraulics |
| MMARTE | Marelli's tool that runs the bench test and writes the logs |
| EOL | End-of-Line test, done before the bench test |
| PDI | Pre-Delivery Inspection, the last check before shipping |
| RFQ | Request for Quotation |
| DAQ list | The sheet of recorded measurements (data acquisition) |
| PHydFilV | Hydraulic (oil) pressure, filtered, in bar |
| GearRefV / GearActV | Target gear / actual gear (10 = neutral, judging by the data) |
| XGbGearRawV / XGbShiftRawV | Raw position sensors of the gear-select and shift actuators |
| XCltFilV | Clutch actuator position, filtered |
| OK / NOK (NG) | Pass / fail |
