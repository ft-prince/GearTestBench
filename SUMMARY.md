# Gear Test Monitoring – Status (10 Dec 2026)

**Goal:** read the 7 Excel logs MMARTE writes for each gearbox test and decide **OK / NOK** automatically, live, with the reason.

## Requirement (Sagar, 3 Dec 2026)
1. Each test makes 7 Excel files. The screen shows one verdict per test: OK / NOK.
2. Click a test to see every file, the sheet and column checked, the number of readings, min/max against limits, and charts.
3. NOK always comes with a reason: step, Excel file, sheet, and what failed. A missing file is NOK and is named.
4. Export the results (CSV for Excel, plus an HTML report per run).
5. Central database keyed by the gearbox QR code, searchable.
6. Admin: choose the log folder (it is then scanned again and again automatically) and edit every limit.
7. Renata theme (renataiot.com), professional dashboard. Demo videos per module for Anil Sagar.

## Marelli's answers (Marelli manufacturing technology, Dec 2026) and what changed
| Question | Answer | Done |
|---|---|---|
| Same 7 files every run? | Yes | No change needed |
| More sample runs? | 10 OK kits + 1 NG kit sent | All 11 kits are in `samples_dec2026/` and tested one by one |
| Where does the kit serial / QR come from? | Oil tank sticker | MMARTE saves each kit as `<serial>/AA/*.xls`. The folder name now fills the QR field automatically. A typed or scanned code is never overwritten. |
| Who can override a result? | Separate supervisor login | `SUPERVISOR_PASSWORD`; supervisor sets OK/NOK with name + reason; judged result kept beside it (DB, CSV, report) |
| Operator sees what? | Verdict only (Marelli's email, 22 Dec 2026) | Without sign-in: the wall, each bench's big OK / NOK and the PDI check (`#/pdi`: scan a kit serial, allowed only if its newest test is OK). Supervisor sign-in: reasons, steps, charts, graphs, register, report, CSV, overrides. Enforced by the server |

## How to run (bench PC)
**Windows bench PC (normal way):** copy the folder, double-click `start_bench.bat`. The first run sets up Python packages and opens `bench_config.bat` for the two passwords. After that it starts the server and opens the dashboard. Then go to Admin and pick the MMARTE folder once. `start_bench.bat --autostart` makes it start by itself at every Windows logon.

**Start automatically at boot (recommended for the bench): NSSM service.** Run `start_bench.bat` once, so the passwords are set. Then download NSSM from nssm.cc, copy `win64\nssm.exe` into this folder, right-click `install_service.bat` and choose *Run as administrator*. The app then runs as a Windows service. It starts at boot without anyone logging in, restarts by itself if it stops, and writes its log to `logs\server.log`. The dashboard also opens in the browser at logon. `install_service.bat --remove` uninstalls it. If MMARTE's folder is on a network drive, pick it in Admin by its `\\server\share` path, not by a drive letter, because services can't see mapped drives.

Manual / other OS:
```
python -m venv .venv && .venv/bin/pip install -r requirements.txt      # Windows: .venv\Scripts\pip
.venv/bin/python app.py            # open http://127.0.0.1:8000  ->  Admin  ->  pick the MMARTE folder
```
- **Set `SUPERVISOR_PASSWORD`** (supervisor: test details and overrides) and `ADMIN_PASSWORD` (admin: settings, also supervisor). Without sign-in only the wall and the big verdict are visible.
- `HOST=0.0.0.0` to open the dashboard from other PCs on the LAN; then set `ADMIN_PASSWORD` (without it, Admin only works on the bench PC itself) and `SECRET_KEY`.
- Served by `waitress` (production server). Data: `bench.db` (SQLite: runs + settings).
- Demo without the bench: `.venv/bin/python simulate_bench.py <folder> --gap 4 [--ok] [--skip "Clutch Sequence"]`.
- Demo videos (captions only): `sh demo/make_videos.sh` (videos 1–2, made on 3 Dec, before the dip rule and the supervisor login) and `sh demo/make_marelli_video.sh` (video 3, made from Marelli's real kits) → `demo_videos/`. Needs Chrome, ffmpeg and Node.

## Several benches (8 laptops), Dec 2026

One server watches every bench laptop. Each laptop runs MMARTE and writes the same log format to its own folder.

- **Admin → Benches**: one row per laptop, with a name and the folder its MMARTE saves to. At Marelli MMARTE writes to `D:\Gear Box Test Bench\Target` on each laptop (`<serial>/AA/*.xls`), so the folder is `\\LAPTOP-NAME\D$\Gear Box Test Bench\Target`; the first start creates 8 benches with that path and `LAPTOP-1…8` to rename. A laptop that is off can still be added; it shows as *Offline*.
- **Hundreds of kit folders per laptop**: each poll lists the folder once and re-reads only kit folders changed in the last 2 days; older kits are imported/re-checked in 3-second slices per poll, so live results never wait behind the import. A re-test into an old kit folder shows within ~10 minutes.
- **Home page = the wall** for the 60" screen. Each bench is a tile that turns green (Pass), red (Fail), amber (Running) or grey (Offline); an idle bench says *Waiting*. It also shows the kit serial and the time. *Full screen* hides the browser frame.
- **Click a tile**:
  - without sign-in: that bench's big OK / NOK. Supervisors: its dashboard (counts, trend, NOK by step, recent tests) and register.
  - An operator at a laptop can bookmark `http://SERVER:8000/#/bench/3`, or use the laptop's name: `#/bench/<laptop name>`.
- **Today's counts** appear on every tile, signed in or not.
- **Run ids** are `<MMARTE timestamp>-<bench id>`, so two benches starting in the same second stay two tests. Runs from the single-bench version move to bench 1 automatically.
- **Server setup**:
  - The service must run as a domain user that can read the shares: services.msc → GearTestBench → Log On → *This account*. SYSTEM can't open other PCs' shares.
  - Set `HOST=0.0.0.0` in `bench_config.bat` and open port 8000 in the firewall, so the TV and the laptops can reach it.

## What is built
| File | What it does |
|---|---|
| `live.py` | Watcher thread: polls the folder, judges each step as soon as its file is written (locked files wait), NOK "file missing" after the timeout, stores to DB, pushes live events |
| `app.py` | JSON API + live event stream + admin API (login, settings, folder browser, scan now) + CSV/HTML exports |
| `settings.py` | Admin-editable folder, limits and scan timing; validated; stored in the DB. Changing limits re-checks the tests still in the folder |
| `db.py` | Central SQLite DB: runs (result, reasons, steps, QR, limits version) + settings |
| `bench_check.py` / `report.py` | Rules and judging, per-step results and SVG charts; still usable as CLI (`python bench_check.py <folder>`) |
| `static/` | Dashboard, test register, test detail, admin (Renata theme, Open Sans bundled, works offline) |
| `simulate_bench.py`, `demo/` | Bench simulator and the demo-video pipeline |
| `test_app.py`, `test_bench_check.py` | 42 tests, including every Dec 2026 sample kit |
| `samples_dec2026/`, `sample_logs/` | Marelli's sample logs: the Dec 2026 kits (10 OK + 1 NG, `<serial>/AA/` layout) and the first Aug 2026 run |
| `start_bench.bat`, `install_service.bat` | Windows: one-click start, and install as an auto-starting NSSM service |

**Open:** real gap between files during a test (to set "missing file makes test NOK after", default 15 min), and whether the QR code can come from MMARTE/PLC instead of a scan.

## Rules applied (from Marelli's deck)
| Step | File | Check | Sample result |
|---|---|---|---|
| 1 | `_GRID SELFLEARNING LOG` (sheet DAQlist **2**) | XGbGearRawV 135–884, XGbShiftRawV 212–816 | ✅ 252–787 / 319–699 |
| 2 | `5_1 CYCLE OF THE 400 GS CYCLE` | PHydFilV 36–52 bar (dips under 36 up to 300 ms allowed, never under 35) + gear errors ≤ 5 | ✅ 36.5–51.7, 1 error |
| 3 | `6_2 CYCLE …` | same as step 2 | ✅ 36.4–51.7, 3 errors |
| 4 | `Clutch Sequence` | XCltFilV 50–1200 | ✅ 107–1064 |
| 5 | `Shift Sequence` | XGbShiftRawV 212–816 | ✅ 316–703 |
| 6 | `8_4 CYCLE …` | same as step 2 | ✅ dips to 35.6 for at most 100 ms (tolerated) |
| 7 | `15_PRESSURE DISCHARGE` | last PHydFilV value < 2 bar | ✅ 0.0 |

**Pressure dips (from the Dec 2026 samples):** every one of Marelli's 10 good kits dips briefly below 36 bar in steps 2, 3 or 6. The longest dip is 160 ms (8 readings at 20 ms) and the lowest reading is 35.1 bar. With a strict 36-bar limit all 10 good kits came out NOK. Now a dip below the minimum is allowed for up to 300 ms, but any reading below 35 bar, or above the maximum, is NOK. Both values can be changed in Admin.

**Results on the Dec 2026 samples:** all 10 OK kits → OK. The NG kit → NOK at step 7, where pressure at the end of discharge is 2.4 bar (limit: below 2). A failed step now shows red immediately, without waiting for the remaining files.

## How it was verified
- The rule numbers match a separate script that read the raw files independently.
- The report charts match Marelli's own Excel charts: the same shapes, and the same gear-error spot at about 47 s in step 2.
- If a file is missing, unreadable or lacks a column, the run is NOK. Tested by deleting the Clutch file, which turned step 4 NOK.
- A "gear error" is a period where the target gear (GearRefV) was set but the actual gear (GearActV) never reached it before the next command.

## Still to confirm with Marelli (after the Dec 2026 answers)
1. **Dip allowance:** 300 ms and a 35-bar floor are set from 10 good kits. Are these acceptable? More good and bad kits would let us tighten them.
2. **NG sample:** only the discharge file was sent. Does the bench stop after a failure, or were the other 6 files simply not included?
3. **Serial = folder name:** confirm that MMARTE's folder name (e.g. `94G3370DEM2ASY0069587`) is the oil-tank sticker serial.
4. Still open from the first list: max pressure 52 vs 53, gear errors 4 vs 5, "end of cycle" definition, and 8 vs 9 stations.

## Questions to clear with Anil Sagar / Marelli (first list, 3 Dec)
1. **Is the sample a good part?** If it is, step 6 must not fail. Should short dips below 36 bar be ignored, and if so, how long or how many samples are allowed?
2. **Maximum pressure: 52 or 53 bar?** The slide text says 53; their Excel sheets and charts say 52. We use 52.
3. **Gear errors allowed: 4 or 5?** And do they define an error the same way we do (above)? We use 5.
4. **"End of cycle" for step 7:** the last sample, or the last N seconds?
5. **XGbShiftRawV labels:** their sheet labels 212 as "Maximum" and 816 as "Minimum". We assume min 212 / max 816.
6. **Are 7 files always produced, always with the same names?** Is the run timestamp the same on all 7, as in the sample?
7. **Should other signals be checked too?** The logs also contain error counters (`NErrShiftV`, `NErrEngageV`, `SystemEolErrV`) and MMARTE's own "Ok" results.
8. **Where does the kit serial come from later?** It is not in the Excel files.
9. **Stations: 8 (Marelli's RFQ) or 9 (Renata's proposal)?**

## Pending (after answers)
- Apply the answers in Admin → Pass / fail limits (defaults live in `DEFAULT_LIMITS` in `bench_check.py`).
- Test on more real runs, both known-good and known-bad parts. One sample is not enough to trust the limits.
- Label print on OK, PDI lookup (Renata proposal page 20). QR link and central database are done.
- Fix the Renata proposal PDF: "graph for step" placeholders, "2TB RAM" (should be storage), 8 vs 9 stations, and item 6 saying the QR code comes from the Excel file (it isn't in there).
