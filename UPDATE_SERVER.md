# Updating the bench server (Windows)

Open **Command Prompt as administrator**: Start → type `cmd` → right-click → *Run as administrator*.
Copy each block, paste it into the window and press Enter.

## 1. Get the latest version and restart

```bat
cd /d C:\Renata\GearTestBench
git pull
.venv\Scripts\python.exe -m pip install -q -r requirements.txt
C:\Renata\GearTestBench\nssm.exe restart GearTestBench
```

Open http://127.0.0.1:8000/ to check it. Your benches, passwords and test history are kept (`bench.db` and `bench_config.bat` are not touched by `git pull`).

If the Command Prompt says `'git' is not recognized`, run `git pull` in the VS Code terminal (PowerShell) in
`C:\Renata\GearTestBench` instead, then the `nssm.exe restart` line above.

If `git pull` says *dubious ownership*, run this once, then `git pull` again:

```bat
git config --global --add safe.directory C:/Renata/GearTestBench
```

## 2. Let the TV and the laptops open the dashboard (once)

```bat
cd /d C:\Renata\GearTestBench
powershell -NoProfile -Command "(Get-Content bench_config.bat) -replace 'HOST=127.0.0.1','HOST=0.0.0.0' | Set-Content bench_config.bat"
netsh advfirewall firewall add rule name="Gear Test Monitoring" dir=in action=allow protocol=TCP localport=8000
install_service.bat
```

Then on the TV: `http://<server IP>:8000/` (the server's IP comes from `ipconfig`). Press **Full screen** on the wall.

`install_service.bat` re-creates the service, so **do step 3 after it** every time you run it.

## 3. Let the service read the laptops' shared folders (once, and after every `install_service.bat`)

The service runs as SYSTEM by default, and SYSTEM cannot open other PCs' shares.

1. Start → `services.msc` → **Renata Gear Test Monitoring** → right-click → *Properties*.
2. **Log On** tab → *This account* → `DOMAIN\username` of a Windows account that can open the shares → type its password twice → OK.
3. Right-click the service → **Restart**.

## 4. Set each laptop's name in Admin

The first start of this version (with no benches saved yet) creates **Bench 1 … Bench 8**, each watching
`\\LAPTOP-n\D$\Gear Box Test Bench\Target`. In **Admin → Benches** replace `LAPTOP-1` … `LAPTOP-8` with the real
laptop names (e.g. the one `ping` finds), then **Save**. Remove rows you don't need.

The first time a laptop connects, its older tests are imported in the background a few at a time; new tests
show on the wall straight away.

## 5. Check a laptop's folder before adding it

Test from the server first (use the real laptop name):

```bat
dir "\\LAPTOP-NAME\D$\Gear Box Test Bench\Target"
```

If it lists the kit-serial folders, that path goes in the bench's folder box in **Admin → Benches**. After **Save** the row shows *Connected · N kits in folder* or *Offline · reason*.
Use the `\\...` path, not a mapped drive letter (`Z:`): the service cannot see mapped drives.

## Service commands

```bat
C:\Renata\GearTestBench\nssm.exe restart GearTestBench
```

```bat
C:\Renata\GearTestBench\nssm.exe status GearTestBench
```

```bat
type C:\Renata\GearTestBench\logs\server.log
```
