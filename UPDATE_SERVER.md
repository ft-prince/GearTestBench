# Server commands (Windows, Command Prompt)

Every block below is ready to copy: GitHub shows a copy button at the top right of each grey box.
Paste into **Command Prompt** (Start → type `cmd`) and press Enter.

The commands use Bench 1's laptop `INGUR01LMCVBX`. For another laptop, replace `INGUR01LMCVBX` with its name.

The server PC (where the app runs) is **INMAN02DMSXX2**. Laptops, TV and PDI PCs open `http://INMAN02DMSXX2:8000/`.

## 0. The bench laptops

Copy each path into its bench's folder box in **Admin → Benches**, then **Save**.
(Bench numbers here follow the order the names were sent; rename them in Admin to match the real benches.)

| Bench | Folder |
|---|---|
| Bench 1 | `\\INGUR01LMCVBX\D$\Gear Box Test Bench\Target` |
| Bench 2 | `\\INGUR01LM8Z3R\D$\Gear Box Test Bench\Target` |
| Bench 3 | `\\INGUR01LM3RDR\D$\Gear Box Test Bench\Target` |
| Bench 4 | `\\INGUR01LM8Z3V\D$\Gear Box Test Bench\Target` |
| Bench 5 | `\\INGUR01LM3RDN\D$\Gear Box Test Bench\Target` |
| Bench 6 | `\\INGUR01LM8Z3W\D$\Gear Box Test Bench\Target` |
| Bench 7 | `\\INGUR01LM3RDL\D$\Gear Box Test Bench\Target` |
| Bench 8 | `\\INGUR01LM3RDK\D$\Gear Box Test Bench\Target` |

Check all 8 at once (each name, then its number of kit folders; `0` with an error = not reachable):

```bat
for %p in (INGUR01LMCVBX INGUR01LM8Z3R INGUR01LM3RDR INGUR01LM8Z3V INGUR01LM3RDN INGUR01LM8Z3W INGUR01LM3RDL INGUR01LM3RDK) do @(echo. & echo %p & dir "\\%p\D$\Gear Box Test Bench\Target" /ad /b | find /c /v "")
```

Save the share login once per laptop (type the share user instead of `DOMAIN\username`; the password is asked and not shown):

```bat
for %p in (INGUR01LMCVBX INGUR01LM8Z3R INGUR01LM3RDR INGUR01LM8Z3V INGUR01LM3RDN INGUR01LM8Z3W INGUR01LM3RDL INGUR01LM3RDK) do cmdkey /add:%p /user:DOMAIN\username /pass
```

## 1. Get the latest version and restart

1. In the window where the app runs, press **Ctrl+C** (answer `Y` if asked) to stop it.
2. In the VS Code terminal (PowerShell) in `C:\Renata\GearTestBench`:

```powershell
git pull
```

3. In Command Prompt:

```bat
cd /d C:\Renata\GearTestBench && start_bench.bat
```

Your benches, passwords and test history are kept (`bench.db` and `bench_config.bat` are not touched by `git pull`).

If `git pull` says *dubious ownership*, run this once, then `git pull` again:

```bat
git config --global --add safe.directory C:/Renata/GearTestBench
```

If `requirements.txt` changed in the update:

```bat
cd /d C:\Renata\GearTestBench && .venv\Scripts\python.exe -m pip install -q -r requirements.txt
```

## 2. Start automatically when Windows logs in (once)

```bat
cd /d C:\Renata\GearTestBench && start_bench.bat --autostart
```

Remove the autostart again:

```bat
schtasks /delete /tn "Renata Gear Test Monitoring" /f
```

## 3. Bench shows *Offline* but the folder opens in Explorer

**a) Save the share login for the user that runs the app** (the Marelli person types the password; it is not shown):

```bat
cmdkey /add:INGUR01LMCVBX /user:DOMAIN\username /pass
```

Check what is saved:

```bat
cmdkey /list
```

**b) Two copies of the app are running.** See who holds port 8000:

```bat
netstat -ano | findstr LISTENING | findstr :8000
```

Stop every copy (old service, old window), then start one again:

```bat
C:\Renata\GearTestBench\nssm.exe stop GearTestBench
for /f "tokens=5" %p in ('netstat -ano ^| findstr LISTENING ^| findstr :8000') do taskkill /PID %p /F
cd /d C:\Renata\GearTestBench && start_bench.bat
```

The `nssm` line says *service not installed* if the service was already removed; that is fine.

## 4. Check a laptop's folder before adding it

```bat
ping INGUR01LMCVBX
dir "\\INGUR01LMCVBX\D$\Gear Box Test Bench\Target"
```

If it lists the kit-serial folders, put the `\\...` path in the bench's folder box in **Admin → Benches**, then **Save**.
The row shows *Connected · N kits in folder* or *Offline · reason*.
Use the `\\...` path, not a mapped drive letter (`Z:`).

## 5. Count kit folders

All kit folders:

```bat
dir "\\INGUR01LMCVBX\D$\Gear Box Test Bench\Target" /ad /b | find /c /v ""
```

Kit folders per day in December 2026:

```bat
for %d in (01 02 03 04 05 06 07 08 09 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31) do @(echo 12/%d & dir "\\INGUR01LMCVBX\D$\Gear Box Test Bench\Target" /ad | find /c "12/%d/2026")
```

For another month, change `12/` and `/2026` in the line (e.g. `11/` for November).

Newest kit folders first (Space = next page, Q = quit):

```bat
dir "\\INGUR01LMCVBX\D$\Gear Box Test Bench\Target" /ad /o-d | more
```

## 6. Let the TV and the laptops open the dashboard (once)

```bat
cd /d C:\Renata\GearTestBench
powershell -NoProfile -Command "(Get-Content bench_config.bat) -replace 'HOST=127.0.0.1','HOST=0.0.0.0' | Set-Content bench_config.bat"
netsh advfirewall firewall add rule name="Gear Test Monitoring" dir=in action=allow protocol=TCP localport=8000
```

Then restart the app (section 1). On the TV: `http://<server IP>:8000/`. The server's IP:

```bat
ipconfig | findstr IPv4
```

Press **Full screen** on the wall.

### Show each bench's result on its own laptop (once per laptop)

Run this same command on **each bench laptop**. It opens that laptop's bench by the laptop's own Windows name and
adds it to Windows startup. Paste it as it is, nothing to change:

```bat
(echo start "" msedge --app="http://INMAN02DMSXX2:8000/#/bench/%COMPUTERNAME%")> "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\bench_screen.bat" && "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\bench_screen.bat"
```

**Check from the server PC first** (in CMD, not PowerShell). Each laptop name should show **200**; **404** means that
laptop's folder in Admin does not start with `\\<laptop name>\`, so its screen would say *Bench not found*:

```bat
for %n in (INGUR01LMCVBX INGUR01LM8Z3R INGUR01LM3RDR INGUR01LM8Z3V INGUR01LM3RDN INGUR01LM8Z3W INGUR01LM3RDL INGUR01LM3RDK) do @curl -s -o nul -w "%n %{http_code}\n" "http://INMAN02DMSXX2:8000/api/summary?bench=%n"
```

To see what one laptop will show, open this in the server's browser (change the name at the end):

```
http://INMAN02DMSXX2:8000/#/bench/INGUR01LM3RDL
```

The server cannot test the laptop's own network connection; run the `curl .../api/session` check below on one laptop.

The screen shows a big **Testing…**, then **OK** or **NOK** when the test ends. No sign-in needed. Place the window
beside MMARTE so the operator sees both. If the page does not open, check from the laptop:

```bat
curl http://INMAN02DMSXX2:8000/api/session
```

To stop it opening at logon:

```bat
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\bench_screen.bat"
```

### PDI station

On each PDI PC open `http://INMAN02DMSXX2:8000/#/pdi` (or press **PDI check** in the top bar). Scan the kit serial
number. The scanner must send Enter after the code, else press **Check**.

- **ALLOWED**: the kit's newest bench test is OK.
- **NOT ALLOWED**: the newest test is NOK, still running, or no test is found for that serial.

To open it at every logon, run this once on the PDI PC:

```bat
(echo start "" msedge --app="http://INMAN02DMSXX2:8000/#/pdi")> "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\pdi_screen.bat" && "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\pdi_screen.bat"
```

### Who sees what

- **Without sign-in:** the wall (Running / Pass / Fail / Waiting), each bench's big OK / NOK, and the PDI check.
- **Supervisor sign-in** (top right, `SUPERVISOR_PASSWORD` in `bench_config.bat`): reasons, failed steps, charts, graphs,
  test register, Excel export, overrides.
- Press **Sign out** on a shared screen when finished.

## 7. Set each laptop's name in Admin

The first start with no benches saved creates **Bench 1 … Bench 8**, each watching
`\\LAPTOP-n\D$\Gear Box Test Bench\Target`. In **Admin → Benches** replace `LAPTOP-1` … `LAPTOP-8` with the real
laptop names, then **Save**. Remove rows you don't need. Do section 3a once per laptop.

Older tests are imported in the background (the bench page shows *importing history N / total*); new tests
show on the wall straight away.

## 8. Errors

The app prints its messages in the window where `start_bench.bat` runs; scroll up there.
(Only the old Windows service wrote `logs\server.log`.)

## 9. How many tests are saved in the database

Every test is judged once and saved in `C:\Renata\GearTestBench\bench.db`; the pages read from there.
Tests saved per bench (bench number, count):

```bat
cd /d C:\Renata\GearTestBench && .venv\Scripts\python.exe -c "import sqlite3; c=sqlite3.connect('bench.db'); print(c.execute('select bench, count(*) from runs group by bench').fetchall())"
```

Back up the database (copy it while the app runs is fine for a spare copy):

```bat
copy C:\Renata\GearTestBench\bench.db C:\Renata\bench_backup.db
```

---

*New commands are added to this file. Get them with `git pull`, or open this page on GitHub.*
