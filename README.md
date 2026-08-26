# Windows System Agent

A transparent Windows telemetry agent for managed devices. Every configured interval it sends a JSON snapshot to a FastAPI endpoint with host, OS, CPU, memory, selected drive, logged-in-user, and foreground-application metadata.

> **Important:** tell users what is collected and obtain the authorization required by your organization. Run it only on devices you administer. Use HTTPS and keep the API token out of source control.

## What it sends

`POST` body example:

```json
{
  "schema_version": 1,
  "observed_at": "2026-08-26T12:00:00+00:00",
  "agent": {"name": "windows-system-agent", "version": "1.0.0"},
  "host": {"device_id": "...", "hostname": "PC-01", "os": "Windows-11-..."},
  "logged_in_users": ["CONTOSO\\alice"],
  "cpu": {"usage_percent": 14.2, "logical_cores": 8},
  "memory": {"total_bytes": 17179869184, "available_bytes": 9000000000, "usage_percent": 47.6},
  "drives": {"C:": {"present": true, "total_bytes": 500000000000, "free_bytes": 200000000000, "usage_percent": 60.0}, "D:": {"present": false}},
  "active_application": {"title": "Document - Word", "process_name": "WINWORD.EXE", "pid": 1234}
}
```

The agent deliberately does **not** collect keystrokes, screen contents, browser history, or files.

## Quick start (one PC)

Open PowerShell **as Administrator** and run:

```powershell
cd C:\path\to\windows-system-agent
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item config.ini.example config.ini
notepad config.ini
python -m system_agent --once
```

Set `endpoint_url` to your FastAPI ingestion URL and replace `api_token`. A successful response is any HTTP `2xx`. It is sent as `Authorization: Bearer <api_token>`.

## Build a Windows application (.exe)

On a Windows build PC, complete the setup above, then run:

```powershell
.\build_windows_app.ps1
```

The desktop application will be at `dist\WindowsSystemAgent\WindowsSystemAgent.exe`. Copy the entire `WindowsSystemAgent` folder to the destination computer and double-click the `.exe`.

On first launch it creates `%ProgramData%\WindowsSystemAgent\config.ini`. Edit that file to set `endpoint_url` and `api_token`, then click **Start**. The desktop app collects the foreground application while it is running in the signed-in user's session.

## Configuration

Copy `config.ini.example` to `config.ini` (or pass `--config PATH`). The defaults use HTTPS verification, a 5-second interval, 10-second HTTP timeout, and a SQLite spool under `%ProgramData%\WindowsSystemAgent` so unsent snapshots survive reboot. `config.ini` contains a credential: protect its ACL and never commit it.

## Run automatically

### Recommended when foreground app data is required

The Windows foreground window belongs to an interactive user session; a Windows service runs in Session 0 and cannot reliably read it. Use this task to run the agent at each user's logon:

```powershell
$root = 'C:\Program Files\WindowsSystemAgent'
$python = "$root\.venv\Scripts\python.exe"
$action = New-ScheduledTaskAction -Execute $python -Argument '-m system_agent --config "C:\ProgramData\WindowsSystemAgent\config.ini"'
$trigger = New-ScheduledTaskTrigger -AtLogOn
Register-ScheduledTask -TaskName 'Windows System Agent' -Action $action -Trigger $trigger -Description 'Authorized system telemetry agent' -RunLevel Highest -Force
```

To remove it:

```powershell
Unregister-ScheduledTask -TaskName 'Windows System Agent' -Confirm:$false
```

### Windows service (system telemetry)

The supplied service starts automatically with Windows and submits CPU, memory, drives, system information, and logged-in users. Its `active_application` field will be `null` because of Windows session isolation. Install from an elevated PowerShell:

```powershell
cd 'C:\Program Files\WindowsSystemAgent'
.\.venv\Scripts\python.exe service.py install --startup auto
.\.venv\Scripts\python.exe service.py start
Get-Service WindowsSystemAgent
```

Stop/remove it with:

```powershell
.\.venv\Scripts\python.exe service.py stop
.\.venv\Scripts\python.exe service.py remove
```

Use either the service (host health) or the logon task (includes foreground app), not both, unless your server is designed to deduplicate events.

## Deployment notes

1. Copy the folder to `C:\Program Files\WindowsSystemAgent`.
2. Create the service config, then edit its endpoint and token:

   ```powershell
   New-Item -ItemType Directory -Force 'C:\ProgramData\WindowsSystemAgent'
   Copy-Item 'C:\Program Files\WindowsSystemAgent\config.ini.example' 'C:\ProgramData\WindowsSystemAgent\config.ini'
   notepad 'C:\ProgramData\WindowsSystemAgent\config.ini'
   ```

   Grant read access only to Administrators and the installed service account.
3. Test `--once`, then install the chosen startup option.
4. Roll out with your approved endpoint-management tool after confirming your FastAPI endpoint accepts this schema.

## FastAPI endpoint contract

Accept `POST application/json` with `Authorization: Bearer ...`, return `200`, `201`, or `202` after persisting/queueing the event. The client retries failed deliveries with exponential backoff and retains up to `spool_max_events` in local SQLite.
