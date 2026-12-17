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

## 4. Check a laptop's share and add it

Test from the server first (use the real laptop name or IP and share name):

```bat
dir "\\LAPTOP-NAME\MMARTE logs"
```

If it lists folders, open **Admin → Benches → Add bench**, paste `\\LAPTOP-NAME\MMARTE logs` into the folder box and **Save**. The row shows *Connected · N tests* or *Offline · reason* right away.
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
