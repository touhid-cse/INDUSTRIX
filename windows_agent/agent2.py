import getpass
import json
import logging
import os
import platform
import re
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager

try:
    import winreg
except ImportError:
    winreg = None

from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID
import psutil
import requests

# =====================================================

# INDUSTRIX AGENT CONFIGURATION

# =====================================================

SERVER_IP = "192.168.130.32"

SERVER_PORT = 8000

SERVER_BASE_URL = f"http://{SERVER_IP}:{SERVER_PORT}"

REGISTER_URL = f"{SERVER_BASE_URL}/api/agents/register/"

REQUEST_TIMEOUT = 15

REGISTRATION_RETRY_INTERVAL = 30

HARDWARE_INTERVAL = 5

DRIVE_INTERVAL = 60

DISK_IO_INTERVAL = 5

PROCESS_INTERVAL = 10

NETWORK_INTERVAL = 5

EVENT_INTERVAL = 30
SOFTWARE_INTERVAL = 24 * 60 * 60
SOFTWARE_RETRY_INTERVAL = 300
HARDWARE_INVENTORY_INTERVAL = 24 * 60 * 60
HARDWARE_INVENTORY_RETRY_INTERVAL = 300

MAX_PROCESSES = 20

EVENT_BATCH_SIZE = 100

EVENT_MAX_PER_CHANNEL = 250

EVENT_INITIAL_LOOKBACK_DAYS = 30

EVENT_UPLOAD_MAX_BATCHES_PER_CYCLE = 20

EVENT_MESSAGE_MAX_LENGTH = 8000

EVENT_DATA_MAX_ITEMS = 50

EVENT_DATA_VALUE_MAX_LENGTH = 1024

EVENT_RAW_XML_ENABLED = os.environ.get("INDUSTRIX_EVENT_RAW_XML_ENABLED", "0").strip() == "1"
try:
    EVENT_RAW_XML_MAX_LENGTH = min(
        16 * 1024, max(0, int(os.environ.get("INDUSTRIX_EVENT_RAW_XML_MAX_LENGTH", str(16 * 1024))))
    )
except ValueError:
    EVENT_RAW_XML_MAX_LENGTH = 16 * 1024
SERVICE_NAME = "INDUSTRIXAgent"

SERVICE_DISPLAY_NAME = "INDUSTRIX Windows Agent"

SERVICE_DESCRIPTION = (
    "Collects and submits Windows endpoint monitoring data " "to the INDUSTRIX server."
)

HTTP = requests.Session()

SERVICE_MODE = False

_previous_disk_counters = {}

_previous_disk_time = None

_process_cache = {}

# Only selected Event IDs are collected. Hardware/Disk events share

# the System channel with the general System events.

EVENT_CHANNELS = {
    "System": {
        "ids": [
            7,
            11,
            15,
            41,
            51,
            55,
            1074,
            129,
            153,
            157,
            1001,
            6005,
            6006,
            6008,
            7000,
            7001,
            7031,
            7034,
        ],
    },
    "Application": {
        "ids": [1000, 1001, 1026, 11707, 11708],
    },
    "Security": {
        "ids": [
            4624,
            4625,
            4634,
            4647,
            4648,
            4672,
            4720,
            4722,
            4725,
            4726,
            4740,
            1102,
        ],
    },
    "Microsoft-Windows-Windows Defender/Operational": {
        "ids": [1116, 1117, 1118, 1119, 5001, 5007],
    },
    "Microsoft-Windows-WindowsUpdateClient/Operational": {
        "ids": [19, 20, 21, 31],
    },
}

# Event ID 1001 can mean different things in different providers.

# Apply provider checks only to this ambiguous ID; do not over-filter

# disk/controller providers whose names vary by hardware vendor.

AMBIGUOUS_EVENT_PROVIDERS = {
    ("System", 1001): {
        "Microsoft-Windows-WER-SystemErrorReporting",
    },
    ("Application", 1001): {
        "Windows Error Reporting",
        "Microsoft-Windows-WER",
    },
}

SAFE_USERNAME_KEYS = {
    "TargetUserName",
    "SubjectUserName",
    "AccountName",
    "UserName",
    "TargetAccountName",
    "SubjectAccountName",
    "param1",
}

SENSITIVE_KEY_PARTS = (
    "password",
    "credential",
    "token",
    "secret",
    "passphrase",
)

# =====================================================

# WINDOWS SERVICE SUPPORT

# =====================================================

try:

    import servicemanager

    import win32event

    import win32service

    import win32serviceutil

    PYWIN32_AVAILABLE = True

except ImportError:

    servicemanager = None

    win32event = None

    win32service = None

    win32serviceutil = None

    PYWIN32_AVAILABLE = False

# =====================================================

# STORAGE AND LOGGING

# =====================================================

def get_app_folder():

    if SERVICE_MODE:

        base_folder = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))

    else:

        base_folder = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))

    folder = base_folder / "INDUSTRIX"

    folder.mkdir(parents=True, exist_ok=True)

    return folder

def get_agent_id_file():

    return get_app_folder() / "agent_id.txt"

def get_event_database_file():

    return get_app_folder() / "agent_events.db"

def setup_logging():

    log_file = get_app_folder() / "agent.log"

    logging.basicConfig(
        filename=str(log_file),
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        encoding="utf-8",
        force=True,
    )

def log(message, level="info"):

    if level == "error":

        logging.error(message)

    elif level == "warning":

        logging.warning(message)

    else:

        logging.info(message)

    print(message, flush=True)

# =====================================================

# BASIC SYSTEM INFORMATION

# =====================================================

def get_local_ip():

    try:

        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:

            sock.connect((SERVER_IP, SERVER_PORT))

            return sock.getsockname()[0]

    except OSError:

        return None

def get_mac_address():

    local_ip = get_local_ip()

    if not local_ip:

        return None

    for addresses in psutil.net_if_addrs().values():

        if not any(
            item.family == socket.AF_INET and item.address == local_ip
            for item in addresses
        ):

            continue

        for item in addresses:

            if item.family == psutil.AF_LINK:

                mac = item.address.replace("-", ":").lower()

                if mac and mac != "00:00:00:00:00:00":

                    return mac

    return None

def get_logged_in_username():
    """Return the interactive Windows user when running as a service."""
    if not SERVICE_MODE:
        return getpass.getuser()

    command = "(Get-CimInstance Win32_ComputerSystem).UserName"
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            return result.stdout.strip()[:150]
        log("Interactive Windows username query failed.", "warning")
    except (subprocess.SubprocessError, OSError) as error:
        log(f"Interactive Windows username query failed: {error}", "warning")
    return ""

def get_system_information():

    ram = psutil.virtual_memory()

    try:

        disk = psutil.disk_usage("C:\\\\")

    except (OSError, PermissionError):

        disk = None

    return {
        "hostname": socket.gethostname(),
        "username": getpass.getuser(),
        "os_version": platform.platform(),
        "ip_address": get_local_ip(),
        "cpu_usage": psutil.cpu_percent(interval=None),
        "ram_total": round(ram.total / (1024**3), 2),
        "ram_used": round(ram.used / (1024**3), 2),
        "ram_percent": ram.percent,
        "disk_total": round(disk.total / (1024**3), 2) if disk else 0,
        "disk_used": round(disk.used / (1024**3), 2) if disk else 0,
        "disk_free": round(disk.free / (1024**3), 2) if disk else 0,
        "disk_percent": disk.percent if disk else 0,
        "uptime": int(time.time() - psutil.boot_time()),
    }

# =====================================================

# SMBIOS HARDWARE UUID

# =====================================================

def get_hardware_uuid():

    command = "(Get-CimInstance Win32_ComputerSystemProduct).UUID"

    try:

        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=15,
        )

        if result.returncode != 0:

            log("SMBIOS UUID collection failed: " + result.stderr, "error")

            return None

        value = result.stdout.strip().strip("{}").lower()

        parsed = UUID(value)

        if parsed.int == 0:

            log("Invalid SMBIOS UUID: all-zero UUID", "error")

            return None

        return str(parsed)

    except (subprocess.SubprocessError, OSError, ValueError) as error:

        log(f"SMBIOS UUID error: {error}", "error")

        return None

# =====================================================

# NETWORK INFORMATION

# =====================================================

def get_network_information():

    local_ip = get_local_ip()

    mac_address = get_mac_address()

    latency = None

    try:

        result = subprocess.run(
            ["ping", "-n", "1", "-w", "2000", SERVER_IP],
            capture_output=True,
            text=True,
            timeout=5,
        )

        if result.returncode == 0:

            match = re.search(
                r"time[=<]\s*([\d.]+)\s*ms",
                result.stdout,
                re.IGNORECASE,
            )

            if match:

                latency = float(match.group(1))

    except (subprocess.SubprocessError, OSError):

        pass

    return {
        "local_ip": local_ip,
        "mac_address": mac_address,
        "server_latency": latency,
    }

# =====================================================

# AGENT REGISTRATION / ID RECOVERY

# =====================================================

def get_saved_agent_id():

    path = get_agent_id_file()

    if not path.exists():

        return None

    try:

        return path.read_text(encoding="utf-8").strip() or None

    except OSError as error:

        log(f"Could not read Agent ID: {error}", "error")

        return None

def save_agent_id(agent_id):

    try:

        get_agent_id_file().write_text(str(agent_id), encoding="utf-8")

        return True

    except OSError as error:

        log(f"Could not save Agent ID: {error}", "error")

        return False

def get_or_register_agent():

    hardware_uuid = get_hardware_uuid()

    if not hardware_uuid:

        log("Registration stopped: SMBIOS UUID unavailable.", "error")

        return None

    system = get_system_information()
    system["username"] = get_logged_in_username()

    network = get_network_information()

    payload = {
        "hardware_uuid": hardware_uuid,
        "hostname": system["hostname"],
        "username": system["username"],
        "os_version": system["os_version"],
        "ip_address": system["ip_address"],
        "mac_address": network["mac_address"],
    }

    saved_id = get_saved_agent_id()

    if saved_id:

        payload["agent_id"] = saved_id

    log("Connecting to INDUSTRIX Server...")

    log(f"Hardware UUID: {hardware_uuid}")

    try:

        response = HTTP.post(REGISTER_URL, json=payload, timeout=REQUEST_TIMEOUT)

        if response.status_code in (200, 201):

            data = response.json()

            agent_id = data.get("agent_id")

            if not agent_id:

                log("Registration response did not contain Agent ID.", "error")

                return None

            save_agent_id(agent_id)

            log(data.get("message", "Agent registration successful."))

            log(f"Agent ID: {agent_id}")

            log(
                "Existing Agent reused: "
                + str(data.get("reused_existing_agent", False))
            )

            return agent_id

        log(f"Registration failed: {response.status_code}", "error")

        log(response.text, "error")

    except requests.RequestException as error:

        log(f"Registration connection error: {error}", "error")

    except ValueError as error:

        log(f"Invalid registration response: {error}", "error")

    return None

# =====================================================

# HARDWARE CONFIGURATION COLLECTION

# =====================================================

def get_hardware_configuration():

    command = r"""

$ErrorActionPreference = "Stop"
$collectionComplete = $true

$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1

$ram_type_names = @{20="DDR";21="DDR2";24="DDR3";26="DDR4";34="DDR5"}

$ram = @(Get-CimInstance Win32_PhysicalMemory | ForEach-Object {

    $type_code = [int]$_.SMBIOSMemoryType

    $ram_type = $ram_type_names[$type_code]

    if (-not $ram_type) { $ram_type = "Unknown" }

    [PSCustomObject]@{

        manufacturer = ([string]$_.Manufacturer).Trim()

        capacity_gb = [math]::Round($_.Capacity / 1GB, 2)

        ram_type = $ram_type

        speed_mhz = $_.Speed

        configured_speed_mhz = $_.ConfiguredClockSpeed

        serial_number = ([string]$_.SerialNumber).Trim()

        part_number = ([string]$_.PartNumber).Trim()

        slot_locator = ([string]$_.DeviceLocator).Trim()

    }

})
if ($ram.Count -eq 0) { $collectionComplete = $false }

$physical_disks = @()

try {

    $physical_disks = @(Get-PhysicalDisk | ForEach-Object {

        [PSCustomObject]@{

            model = $_.FriendlyName

            media_type = [string]$_.MediaType

            health_status = [string]$_.HealthStatus

            operational_status = [string]$_.OperationalStatus

            size_gb = [math]::Round($_.Size / 1GB, 2)

            manufacturer = ([string]$_.Manufacturer).Trim()

            serial_number = ([string]$_.SerialNumber).Trim()

            unique_id = ([string]$_.UniqueId).Trim()

            firmware_version = ([string]$_.FirmwareVersion).Trim()

            bus_type = [string]$_.BusType

        }

    })

} catch {
    $physical_disks = @()
    $collectionComplete = $false
}
if ($physical_disks.Count -eq 0) { $collectionComplete = $false }

$motherboard = $null
try {
    $motherboard = Get-CimInstance Win32_BaseBoard | Select-Object -First 1
} catch { $collectionComplete = $false }

$bios = $null
try {
    $bios = Get-CimInstance Win32_BIOS | Select-Object -First 1
} catch { $collectionComplete = $false }

$gpus = @()
try {
    $gpus = @(Get-CimInstance Win32_VideoController | ForEach-Object {
        [PSCustomObject]@{
            name = [string]$_.Name
            manufacturer = [string]$_.AdapterCompatibility
            video_processor = [string]$_.VideoProcessor
            memory_gb = if ($_.AdapterRAM) { [math]::Round($_.AdapterRAM / 1GB, 2) } else { $null }
            driver_version = [string]$_.DriverVersion
            driver_date = if ($_.DriverDate) { ([datetime]$_.DriverDate).ToString("yyyy-MM-dd") } else { "" }
            pnp_device_id = [string]$_.PNPDeviceID
        }
    })
} catch { $collectionComplete = $false }

$networkAdapters = @()
try {
    $networkAdapters = @(Get-CimInstance Win32_NetworkAdapter -Filter "PhysicalAdapter = True" | ForEach-Object {
        [PSCustomObject]@{
            name = [string]$_.Name
            manufacturer = [string]$_.Manufacturer
            mac_address = [string]$_.MACAddress
            adapter_type = [string]$_.AdapterType
            speed_mbps = if ($_.Speed) { [long]($_.Speed / 1000000) } else { $null }
            pnp_device_id = [string]$_.PNPDeviceID
        }
    })
} catch { $collectionComplete = $false }

if (-not $cpu) { $collectionComplete = $false }
if (-not $motherboard) { $collectionComplete = $false }
if (-not $bios) { $collectionComplete = $false }

$operatingSystem = $null
try {
    $operatingSystem = Get-CimInstance Win32_OperatingSystem
} catch { $collectionComplete = $false }
if (-not $operatingSystem) { $collectionComplete = $false }

[PSCustomObject]@{

    inventory_complete = [bool]$collectionComplete

    processor_brand = $cpu.Manufacturer

    processor_name = $cpu.Name

    cpu_cores = $cpu.NumberOfCores

    cpu_threads = $cpu.NumberOfLogicalProcessors

    cpu_architecture = $env:PROCESSOR_ARCHITECTURE

    cpu_max_frequency_ghz = [math]::Round($cpu.MaxClockSpeed / 1000, 2)

    total_ram_gb = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 2)

    os_architecture = [string]$operatingSystem.OSArchitecture

    last_boot_time = if ($operatingSystem.LastBootUpTime) { ([datetime]$operatingSystem.LastBootUpTime).ToUniversalTime().ToString("o") } else { $null }

    ram_modules = @($ram)

    physical_disks = @($physical_disks)

    motherboard_manufacturer = [string]$motherboard.Manufacturer
    motherboard_model = [string]$motherboard.Model
    motherboard_product = [string]$motherboard.Product
    motherboard_serial_number = [string]$motherboard.SerialNumber

    bios_manufacturer = [string]$bios.Manufacturer
    bios_version = (@($bios.SMBIOSBIOSVersion) -join " ").Trim()
    bios_release_date = if ($bios.ReleaseDate) { ([datetime]$bios.ReleaseDate).ToString("yyyy-MM-dd") } else { "" }

    gpus = @($gpus)

    network_adapters = @($networkAdapters)

} | ConvertTo-Json -Depth 6 -Compress

"""

    try:

        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=30,
        )

        if result.returncode == 0 and result.stdout.strip():

            return json.loads(result.stdout)

        log("Hardware collection error: " + result.stderr, "error")

    except (subprocess.SubprocessError, json.JSONDecodeError, OSError) as error:

        log(f"Hardware collection error: {error}", "error")

    return None

def send_hardware_configuration(agent_id):

    hardware = get_hardware_configuration()

    if not hardware:

        log("Hardware configuration collection failed.", "error")

        return False

    payload = {
        "processor_brand": hardware.get("processor_brand") or "",
        "processor_name": hardware.get("processor_name") or "",
        "cpu_cores": hardware.get("cpu_cores"),
        "cpu_threads": hardware.get("cpu_threads"),
        "cpu_architecture": hardware.get("cpu_architecture") or "",
        "cpu_max_frequency_ghz": hardware.get("cpu_max_frequency_ghz"),
        "total_ram_gb": hardware.get("total_ram_gb"),
        "os_architecture": hardware.get("os_architecture") or "",
        "last_boot_time": hardware.get("last_boot_time"),
        "ram_modules": [
            {
                "manufacturer": item.get("manufacturer") or "",
                "capacity_gb": item.get("capacity_gb"),
                "ram_type": item.get("ram_type") or "",
                "speed_mhz": item.get("speed_mhz"),
                "configured_speed_mhz": item.get("configured_speed_mhz"),
                "serial_number": item.get("serial_number") or "",
                "part_number": item.get("part_number") or "",
                "slot_locator": item.get("slot_locator") or "",
            }
            for item in hardware.get("ram_modules", [])
        ],
        "physical_disks": [
            {
                "model": item.get("model") or "",
                "manufacturer": item.get("manufacturer") or "",
                "size_gb": item.get("size_gb"),
                "media_type": item.get("media_type") or "",
                "health_status": item.get("health_status") or "",
                "operational_status": item.get("operational_status") or "",
                "serial_number": item.get("serial_number") or "",
                "unique_id": item.get("unique_id") or "",
                "firmware_version": item.get("firmware_version") or "",
                "bus_type": item.get("bus_type") or "",
            }
            for item in hardware.get("physical_disks", [])
        ],
        "motherboard_manufacturer": hardware.get("motherboard_manufacturer") or "",
        "motherboard_model": hardware.get("motherboard_model") or "",
        "motherboard_product": hardware.get("motherboard_product") or "",
        "motherboard_serial_number": hardware.get("motherboard_serial_number") or "",
        "bios_manufacturer": hardware.get("bios_manufacturer") or "",
        "bios_version": hardware.get("bios_version") or "",
        "bios_release_date": hardware.get("bios_release_date") or "",
        "gpus": hardware.get("gpus", []),
        "network_adapters": hardware.get("network_adapters", []),
        "inventory_complete": hardware.get("inventory_complete") is True,
    }

    url = f"{SERVER_BASE_URL}/api/agents/{agent_id}/hardware/"

    if not payload["inventory_complete"]:
        log(
            "Hardware inventory scan was incomplete; sending partial fields "
            "without replacing current component inventory.",
            "warning",
        )

    try:

        response = HTTP.post(url, json=payload, timeout=REQUEST_TIMEOUT)

        if response.status_code in (200, 201):

            log("Hardware configuration sent successfully.")
            return payload["inventory_complete"]

        else:

            log(f"Hardware API failed: {response.status_code}", "error")

            log(response.text, "error")

    except requests.RequestException as error:

        log(f"Hardware connection error: {error}", "error")

    return False

# =====================================================

# =====================================================
# SOFTWARE INVENTORY (WINDOWS REGISTRY)
# =====================================================

def collect_installed_software():
    """
    Collect installed desktop applications from uninstall registry keys.
    Returns (software_items, is_complete). Never report an incomplete scan
    as a complete snapshot because the server would mark unseen apps removed.
    """
    if winreg is None:
        log("Software inventory unavailable: winreg is not supported.", "warning")
        return [], False

    locations = [
        (
            "HKLM64",
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
            getattr(winreg, "KEY_WOW64_64KEY", 0),
            "64-bit",
        ),
        (
            "HKLM32",
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
            getattr(winreg, "KEY_WOW64_32KEY", 0),
            "32-bit",
        ),
        (
            "HKCU",
            winreg.HKEY_CURRENT_USER,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
            0,
            platform.machine() or "Unknown",
        ),
    ]

    items_by_key = {}
    complete = True

    for label, hive, subkey_path, view_flag, architecture in locations:
        try:
            root = winreg.OpenKey(hive, subkey_path, 0, winreg.KEY_READ | view_flag)
        except FileNotFoundError:
            # An absent uninstall key is a valid empty result.
            continue
        except OSError as error:
            log(f"Software inventory cannot open {label}: {error}", "warning")
            complete = False
            continue

        try:
            with root:
                index = 0
                while True:
                    try:
                        subkey_name = winreg.EnumKey(root, index)
                    except OSError as error:
                        if getattr(error, "winerror", None) == 259:
                            break
                        # EnumKey raises OSError at end on some Python builds.
                        if isinstance(error, FileNotFoundError):
                            break
                        log(
                            f"Software inventory enumeration failed ({label}): {error}",
                            "warning",
                        )
                        complete = False
                        break

                    index += 1
                    try:
                        app_key = winreg.OpenKey(root, subkey_name, 0, winreg.KEY_READ)
                        with app_key:
                            values = {}
                            for value_name in (
                                "DisplayName",
                                "DisplayVersion",
                                "Publisher",
                                "InstallDate",
                                "InstallLocation",
                                "SystemComponent",
                                "ParentKeyName",
                            ):
                                try:
                                    values[value_name] = winreg.QueryValueEx(
                                        app_key, value_name
                                    )[0]
                                except FileNotFoundError:
                                    values[value_name] = ""
                    except FileNotFoundError:
                        # Entry disappeared during scan; retry next daily scan.
                        complete = False
                        continue
                    except OSError as error:
                        log(
                            f"Software inventory entry read failed ({label}\\{subkey_name}): {error}",
                            "warning",
                        )
                        complete = False
                        continue

                    display_name = str(values.get("DisplayName") or "").strip()
                    if (
                        not display_name
                        or values.get("SystemComponent") in (1, "1", True)
                        or values.get("ParentKeyName")
                    ):
                        continue

                    software_key = f"{label}\\{subkey_path}\\{subkey_name}"
                    item = {
                        "software_key": software_key[:500],
                        "name": display_name[:255],
                        "version": str(values.get("DisplayVersion") or "")[:100],
                        "publisher": str(values.get("Publisher") or "")[:255],
                        "install_date": str(values.get("InstallDate") or "")[:20],
                        "install_location": str(values.get("InstallLocation") or "")[
                            :500
                        ],
                        "architecture": architecture[:50],
                    }
                    items_by_key[item["software_key"]] = item
        finally:
            pass

    return list(items_by_key.values()), complete

def send_software_inventory(agent_id):
    software, is_complete = collect_installed_software()
    if not is_complete:
        log(
            "Software inventory scan incomplete; snapshot not uploaded to avoid false uninstalls.",
            "warning",
        )
        return False

    payload = {"is_complete": True, "software": software}
    url = f"{SERVER_BASE_URL}/api/agents/{agent_id}/software/"
    try:
        response = HTTP.post(url, json=payload, timeout=REQUEST_TIMEOUT)
        if response.status_code in (200, 201):
            result = {}
            try:
                result = response.json()
            except ValueError:
                pass
            log(
                "SUCCESS: Software inventory sent "
                f"(total={len(software)}, added={result.get('added', 'n/a')}, "
                f"updated={result.get('updated', 'n/a')}, "
                f"removed={result.get('removed', 'n/a')})"
            )
            return True

        log(f"Software inventory API failed: {response.status_code}", "error")
        log(response.text, "error")
    except requests.RequestException as error:
        log(f"Software inventory connection error: {error}", "error")
    return False

# HARDWARE METRICS

# =====================================================

def send_hardware_metrics(agent_id):

    data = get_system_information()

    payload = {
        "cpu_usage": data["cpu_usage"],
        "ram_total": data["ram_total"],
        "ram_used": data["ram_used"],
        "ram_percent": data["ram_percent"],
        "disk_total": data["disk_total"],
        "disk_used": data["disk_used"],
        "disk_free": data["disk_free"],
        "disk_percent": data["disk_percent"],
        "uptime": data["uptime"],
    }

    url = f"{SERVER_BASE_URL}/api/monitoring/{agent_id}/metrics/"

    try:

        response = HTTP.post(url, json=payload, timeout=REQUEST_TIMEOUT)

        if response.status_code == 201:

            log("SUCCESS: Hardware metrics sent")

        else:

            log(f"Hardware metrics failed: {response.status_code}", "error")

            log(response.text, "error")

    except requests.RequestException as error:

        log(f"Hardware metrics connection error: {error}", "error")

# =====================================================

# LOGICAL DRIVE MONITORING

# =====================================================

def collect_logical_drive_metrics():

    results = []

    try:

        seen = set()

        for partition in psutil.disk_partitions(all=False):

            drive = partition.mountpoint

            if not drive:

                continue

            drive_letter = drive.rstrip("\\\\").upper()

            if drive_letter in seen:

                continue

            seen.add(drive_letter)

            try:

                usage = psutil.disk_usage(drive)

            except (OSError, PermissionError):

                continue

            results.append(
                {
                    "drive_letter": drive_letter,
                    "filesystem": partition.fstype or "",
                    "total_bytes": usage.total,
                    "used_bytes": usage.used,
                    "free_bytes": usage.free,
                    "usage_percent": usage.percent,
                }
            )

    except Exception as error:

        log(f"Logical drive collection error: {error}", "error")

    return results

def send_drive_metrics(agent_id):

    metrics = collect_logical_drive_metrics()

    if not metrics:

        log("No logical drive metrics available.", "warning")

        return

    url = f"{SERVER_BASE_URL}/api/monitoring/{agent_id}/drives/"

    try:

        response = HTTP.post(url, json=metrics, timeout=REQUEST_TIMEOUT)

        if response.status_code == 201:

            log(f"SUCCESS: Logical drive metrics sent ({len(metrics)} drives)")

        else:

            log(f"Drive metrics failed: {response.status_code}", "error")

            log(response.text, "error")

    except requests.RequestException as error:

        log(f"Drive metrics connection error: {error}", "error")

# =====================================================

# PHYSICAL DISK I/O MONITORING

# =====================================================

def collect_disk_io_metrics():

    global _previous_disk_counters, _previous_disk_time

    now = time.monotonic()

    try:

        current = psutil.disk_io_counters(perdisk=True)

    except (OSError, RuntimeError) as error:

        log(f"Disk I/O collection error: {error}", "error")

        return []

    if not current:

        return []

    if _previous_disk_time is None:

        _previous_disk_counters = current

        _previous_disk_time = now

        return []

    elapsed = now - _previous_disk_time

    if elapsed <= 0:

        return []

    results = []

    for name, counters in current.items():

        previous = _previous_disk_counters.get(name)

        if previous is None:

            continue

        results.append(
            {
                "disk_name": name,
                "read_bytes_per_sec": round(
                    max(0, counters.read_bytes - previous.read_bytes) / elapsed, 2
                ),
                "write_bytes_per_sec": round(
                    max(0, counters.write_bytes - previous.write_bytes) / elapsed, 2
                ),
                "read_iops": round(
                    max(0, counters.read_count - previous.read_count) / elapsed, 2
                ),
                "write_iops": round(
                    max(0, counters.write_count - previous.write_count) / elapsed, 2
                ),
            }
        )

    _previous_disk_counters = current

    _previous_disk_time = now

    return results

def send_disk_io_metrics(agent_id):

    metrics = collect_disk_io_metrics()

    if not metrics:

        return

    url = f"{SERVER_BASE_URL}/api/monitoring/{agent_id}/disk-io/"

    try:

        response = HTTP.post(url, json=metrics, timeout=REQUEST_TIMEOUT)

        if response.status_code == 201:

            log(f"SUCCESS: Disk I/O metrics sent ({len(metrics)} devices)")

        else:

            log(f"Disk I/O API failed: {response.status_code}", "error")

            log(response.text, "error")

    except requests.RequestException as error:

        log(f"Disk I/O connection error: {error}", "error")

# =====================================================

# TOP 20 PROCESS MONITORING

# =====================================================

def collect_top_processes():

    global _process_cache

    results = []

    active_cache = {}

    try:

        for process in psutil.process_iter(
            attrs=["pid", "name", "memory_info", "memory_percent"]
        ):

            try:

                pid = process.info["pid"]

                name = process.info.get("name") or "Unknown"

                # Retain Process objects between scans so cpu_percent(None)

                # has a previous sample for the same PID.

                previous_object = _process_cache.get(pid)

                process_object = previous_object or process

                cpu = process_object.cpu_percent(interval=None)

                memory_info = process.info.get("memory_info")

                memory_bytes = memory_info.rss if memory_info else 0

                memory_percent = process.info.get("memory_percent") or 0

                try:

                    io = process_object.io_counters()

                    read_bytes, write_bytes = io.read_bytes, io.write_bytes

                except (psutil.AccessDenied, psutil.NoSuchProcess, AttributeError):

                    read_bytes, write_bytes = 0, 0

                results.append(
                    {
                        "pid": pid,
                        "process_name": name[:255],
                        "cpu_percent": round(cpu, 2),
                        "memory_percent": round(memory_percent, 2),
                        "memory_bytes": memory_bytes,
                        "read_bytes": read_bytes,
                        "write_bytes": write_bytes,
                    }
                )

                active_cache[pid] = process_object

            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):

                continue

    except Exception as error:

        log(f"Process collection error: {error}", "error")

    _process_cache = active_cache

    results.sort(
        key=lambda item: (
            item["cpu_percent"],
            item["memory_percent"],
            item["memory_bytes"],
        ),
        reverse=True,
    )

    return results[:MAX_PROCESSES]

def send_process_metrics(agent_id):

    metrics = collect_top_processes()

    if not metrics:

        log("No process metrics available.", "warning")

        return

    url = f"{SERVER_BASE_URL}/api/monitoring/{agent_id}/processes/"

    try:

        response = HTTP.post(url, json=metrics, timeout=REQUEST_TIMEOUT)

        if response.status_code == 201:

            log(f"SUCCESS: Top process metrics sent ({len(metrics)} processes)")

        else:

            log(f"Process metrics failed: {response.status_code}", "error")

            log(response.text, "error")

    except requests.RequestException as error:

        log(f"Process metrics connection error: {error}", "error")

# =====================================================

# NETWORK METRICS + HEARTBEAT

# =====================================================

def send_network_metrics(agent_id):

    data = get_network_information()

    payload = {
        "local_ip": data["local_ip"],
        "mac_address": data["mac_address"],
        "server_latency": data["server_latency"],
    }

    url = f"{SERVER_BASE_URL}/api/network/{agent_id}/metrics/"

    try:

        response = HTTP.post(url, json=payload, timeout=REQUEST_TIMEOUT)

        if response.status_code == 201:

            log("SUCCESS: Network metrics + Heartbeat sent")

        else:

            log(f"Network metrics failed: {response.status_code}", "error")

            log(response.text, "error")

    except requests.RequestException as error:

        log(f"Network metrics connection error: {error}", "error")

# =====================================================

# WINDOWS EVENT LOG: SQLITE QUEUE AND BOOKMARKS

# =====================================================

@contextmanager
def get_event_db():

    connection = sqlite3.connect(str(get_event_database_file()), timeout=30)

    connection.row_factory = sqlite3.Row

    connection.execute("PRAGMA journal_mode=WAL")

    connection.execute("PRAGMA busy_timeout=30000")

    try:

        yield connection

        connection.commit()

    except Exception:

        connection.rollback()

        raise

    finally:

        connection.close()

def initialize_event_database():

    with get_event_db() as db:

        db.execute("""

            CREATE TABLE IF NOT EXISTS event_queue (

                id INTEGER PRIMARY KEY AUTOINCREMENT,

                channel TEXT NOT NULL,

                record_id INTEGER NOT NULL,

                event_timestamp TEXT NOT NULL,

                payload TEXT NOT NULL,

                created_at TEXT NOT NULL,

                UNIQUE(channel, record_id, event_timestamp)

            )

        """)

        db.execute("""

            CREATE TABLE IF NOT EXISTS event_bookmarks (

                channel TEXT PRIMARY KEY,

                record_id INTEGER NOT NULL DEFAULT 0,

                updated_at TEXT NOT NULL

            )

        """)

        bookmark_columns = {
            row["name"]
            for row in db.execute("PRAGMA table_info(event_bookmarks)").fetchall()
        }

        if "initial_cutoff_utc" not in bookmark_columns:

            db.execute("ALTER TABLE event_bookmarks ADD COLUMN initial_cutoff_utc TEXT")

        if "initial_scan_complete" not in bookmark_columns:

            db.execute(
                "ALTER TABLE event_bookmarks ADD COLUMN initial_scan_complete INTEGER NOT NULL DEFAULT 0"
            )

        db.execute("""

            CREATE INDEX IF NOT EXISTS idx_event_queue_id

            ON event_queue(id)

        """)

def get_event_bookmark_state(channel):
    """Return persistent per-channel progress, creating a fixed 30-day cutoff once."""

    now = datetime.now(timezone.utc)

    cutoff = (now - timedelta(days=EVENT_INITIAL_LOOKBACK_DAYS)).isoformat()

    with get_event_db() as db:

        row = db.execute(
            "SELECT record_id, initial_cutoff_utc, initial_scan_complete "
            "FROM event_bookmarks WHERE channel = ?",
            (channel,),
        ).fetchone()

        if row is None:

            db.execute(
                """INSERT INTO event_bookmarks

                   (channel, record_id, initial_cutoff_utc, initial_scan_complete, updated_at)

                   VALUES (?, 0, ?, 0, ?)""",
                (channel, cutoff, now.isoformat()),
            )

            return {
                "record_id": 0,
                "initial_cutoff_utc": cutoff,
                "initial_scan_complete": False,
            }

        # Existing pre-30-day bookmarks have no cutoff. Reset only the

        # collection cursor (not the queue) to perform the one-time backfill.

        if not row["initial_cutoff_utc"]:

            db.execute(
                """UPDATE event_bookmarks

                   SET record_id = 0, initial_cutoff_utc = ?,

                       initial_scan_complete = 0, updated_at = ?

                   WHERE channel = ?""",
                (cutoff, now.isoformat(), channel),
            )

            return {
                "record_id": 0,
                "initial_cutoff_utc": cutoff,
                "initial_scan_complete": False,
            }

        return {
            "record_id": int(row["record_id"]),
            "initial_cutoff_utc": row["initial_cutoff_utc"],
            "initial_scan_complete": bool(row["initial_scan_complete"]),
        }

def store_collected_events(
    channel, events, safe_bookmark_record_id, initial_scan_complete=False
):
    """Persist a page first, then advance only to its safe bookmark atomically."""

    now = datetime.now(timezone.utc).isoformat()

    inserted = 0

    with get_event_db() as db:

        for event in events:

            payload = json.dumps(event, ensure_ascii=False)

            cursor = db.execute(
                """

                INSERT OR IGNORE INTO event_queue

                (channel, record_id, event_timestamp, payload, created_at)

                VALUES (?, ?, ?, ?, ?)

                """,
                (
                    channel,
                    int(event["record_id"]),
                    event["event_timestamp"],
                    payload,
                    now,
                ),
            )

            inserted += cursor.rowcount

        if safe_bookmark_record_id is not None:

            db.execute(
                """

                INSERT INTO event_bookmarks

                    (channel, record_id, initial_scan_complete, updated_at)

                VALUES (?, ?, ?, ?)

                ON CONFLICT(channel) DO UPDATE SET

                    record_id = excluded.record_id,

                    initial_scan_complete = excluded.initial_scan_complete,

                    updated_at = excluded.updated_at

                """,
                (
                    channel,
                    int(safe_bookmark_record_id),
                    int(initial_scan_complete),
                    now,
                ),
            )

    return inserted

def get_pending_event_batch(limit=EVENT_BATCH_SIZE):

    with get_event_db() as db:

        rows = db.execute(
            """

            SELECT id, payload FROM event_queue

            ORDER BY id ASC LIMIT ?

            """,
            (limit,),
        ).fetchall()

    return [(int(row["id"]), json.loads(row["payload"])) for row in rows]

def delete_uploaded_events(queue_ids):

    if not queue_ids:

        return

    placeholders = ",".join("?" for _ in queue_ids)

    with get_event_db() as db:

        db.execute(
            f"DELETE FROM event_queue WHERE id IN ({placeholders})",
            list(queue_ids),
        )

def get_pending_event_count():

    with get_event_db() as db:

        row = db.execute("SELECT COUNT(*) AS total FROM event_queue").fetchone()

    return int(row["total"])

# =====================================================

# WINDOWS EVENT LOG: POWERSHELL COLLECTION

# =====================================================

def build_event_collection_script(bookmarks, channels=None):
    """Build one PowerShell query for all configured channels."""

    channels = channels or EVENT_CHANNELS

    config_json = json.dumps(
        {
            channel: {
                "ids": config["ids"],
                "providers": config.get("providers", []),
                "last": int(bookmarks[channel]["record_id"]),
                "cutoff": bookmarks[channel]["initial_cutoff_utc"],
                "complete": bool(bookmarks[channel]["initial_scan_complete"]),
            }
            for channel, config in channels.items()
        }
    )

    # JSON is generated locally from fixed channel names and integer bookmarks.

    # It is passed through a PowerShell here-string, not interpolated as code.

    return (
        r"""

$ErrorActionPreference = "Stop"

$configJson = @'

"""
        + config_json
        + r"""

'@

$config = ConvertFrom-Json -InputObject $configJson

$allEvents = @()

$channelStates = @()

$errors = @()



foreach ($property in $config.PSObject.Properties) {

    $channel = [string]$property.Name

    $lastRecordId = [long]$property.Value.last

    $initialCutoff = [string]$property.Value.cutoff

    $initialComplete = [bool]$property.Value.complete

    $ids = @($property.Value.ids | ForEach-Object { [int]$_ })

    $allowedProviders = @($property.Value.providers | ForEach-Object { [string]$_ })

    try {

        $logInfo = Get-WinEvent -ListLog $channel -ErrorAction Stop

        if (-not $logInfo.IsEnabled) {

            $errors += ($channel + ": channel is disabled")

            continue

        }

    }

    catch {

        $errors += ($channel + ": unavailable or inaccessible: " + [string]$_.Exception.Message)

        continue

    }



    try {

        $latest = Get-WinEvent -LogName $channel -MaxEvents 1 -ErrorAction Stop

        $highWater = [long]$latest.RecordId

    }

    catch {

        $message = [string]$_.Exception.Message

        if ($message -match "No events were found") {

            $highWater = $lastRecordId

        }

        else {

            $errors += ($channel + ": " + $message)

            continue

        }

    }



    # A cleared/recreated log can restart its record numbering.

    # Re-scan from zero in that case. IMPORTANT: server-side uniqueness

    # currently uses agent+channel+record_id, so reused IDs after a log clear

    # still require a backend schema/constraint change to be stored distinctly.

    if ($highWater -lt $lastRecordId) {

        $lastRecordId = 0

    }



    # Reset for every channel so a previous channel's value cannot leak.

    $safeBookmark = $highWater

    $initialScanComplete = $initialComplete

    $idExpression = (($ids | ForEach-Object { "EventID=" + $_ }) -join " or ")

    if (-not $initialComplete) {

        $cutoffDate = ([DateTime]::Parse($initialCutoff)).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ss.fffZ")

        $xpath = "*[System[(EventRecordID > $lastRecordId) and TimeCreated[@SystemTime >= '$cutoffDate'] and ($idExpression)]]"

    }

    else {

        $xpath = "*[System[(EventRecordID > $lastRecordId) and ($idExpression)]]"

    }



    try {

        # -Oldest is essential: without it, Get-WinEvent returns the newest

        # matching records and an event burst larger than the page limit can

        # permanently skip older records.

        $found = @(Get-WinEvent -LogName $channel -FilterXPath $xpath -Oldest -MaxEvents """
        + str(EVENT_MAX_PER_CHANNEL)
        + r""" -ErrorAction Stop)



        $pageFull = ($found.Count -ge """
        + str(EVENT_MAX_PER_CHANNEL)
        + r""")

        $safeBookmark = $highWater

        $initialScanComplete = $initialComplete -or (-not $pageFull)

        if ($pageFull -and $found.Count -gt 0) {

            # Advance only through the last record returned in this page.

            # The next poll continues from this record ID.

            $safeBookmark = [long](($found | Select-Object -Last 1).RecordId)

        }



        foreach ($event in $found) {

            $eventId = [int]$event.Id

            $provider = [string]$event.ProviderName

            if ($allowedProviders.Count -gt 0 -and $provider -notin $allowedProviders) { continue }



            if ($eventId -eq 1001 -and $channel -eq "Application") {

                if ($provider -notin @("Windows Error Reporting", "Microsoft-Windows-WER")) {

                    continue

                }

            }

            if ($eventId -eq 1001 -and $channel -eq "System") {

                if ($provider -ne "Microsoft-Windows-WER-SystemErrorReporting") {

                    continue

                }

            }



            $level = switch ([int]$event.Level) {

                1 { "critical" }

                2 { "error" }

                3 { "warning" }

                4 { "information" }

                default { "unknown" }

            }



            $eventData = @{}
            $sensitiveEventValues = @()

            $username = ""

            $providerGuid = $null

            $sourceMetadata = @{}

            $rawXml = $null

            $rawXmlStatus = "unavailable"

            try {

                $xml = [xml]$event.ToXml()

                $providerGuid = [string]$xml.Event.System.Provider.Guid

                $sourceMetadata = @{
                    version = [string]$xml.Event.System.Version
                    task = [string]$xml.Event.System.Task
                    opcode = [string]$xml.Event.System.Opcode
                    keywords = [string]$xml.Event.System.Keywords
                }

                $index = 0

                foreach ($item in $xml.Event.EventData.Data) {

                    $index++

                    $key = [string]$item.Name

                    if ([string]::IsNullOrWhiteSpace($key)) {

                        $key = "Data" + $index

                    }

                    $lowerKey = $key.ToLowerInvariant()

                    $sensitive = $false

                    foreach ($part in @("password", "credential", "token", "secret", "passphrase")) {

                        if ($lowerKey.Contains($part)) { $sensitive = $true }

                    }

                    if ($sensitive) {
                        $sensitiveValue = [string]$item.'#text'
                        if (-not [string]::IsNullOrEmpty($sensitiveValue)) { $sensitiveEventValues += $sensitiveValue }
                        continue
                    }

                    if ($eventData.Count -ge """
        + str(EVENT_DATA_MAX_ITEMS)
        + r""") { break }



                    $value = [string]$item.'#text'

                    if ($value.Length -gt """
        + str(EVENT_DATA_VALUE_MAX_LENGTH)
        + r""") {

                        $value = $value.Substring(0, """
        + str(EVENT_DATA_VALUE_MAX_LENGTH)
        + r""")

                    }

                    $eventData[$key] = $value



                    if ([string]::IsNullOrWhiteSpace($username) -and

                        @("TargetUserName", "SubjectUserName", "AccountName",

                          "UserName", "TargetAccountName", "SubjectAccountName",

                          "param1") -contains $key) {

                        $username = $value

                    }

                }

                $rawXmlEnabled = """ + str(EVENT_RAW_XML_ENABLED).lower() + r"""

                $xmlByteCount = 0

                if ($rawXmlEnabled) {

                    $xmlByteCount = [System.Text.Encoding]::UTF8.GetByteCount([string]$xml.OuterXml)

                }

                if ($rawXmlEnabled -and ($xmlByteCount -le """ + str(EVENT_RAW_XML_MAX_LENGTH) + r""")) {

                    $hasSensitiveKey = $false

                    foreach ($dataNode in @($xml.SelectNodes("//*[local-name()='Data']"))) {

                        $dataKey = [string]$dataNode.Name

                        foreach ($part in @("password", "credential", "token", "secret", "passphrase")) {

                            if ($dataKey.ToLowerInvariant().Contains($part)) { $hasSensitiveKey = $true }

                        }

                    }

                    if (-not $hasSensitiveKey) {

                        $rawXml = $xml.OuterXml

                        $rawXmlStatus = "stored"

                    }

                    else { $rawXmlStatus = "omitted_sensitive" }

                }

                elseif ($rawXmlEnabled) {

                    $rawXmlStatus = "omitted_size"

                }

            } catch {}



            $message = ""

            try { $message = [string]$event.Message } catch {}

            foreach ($sensitiveValue in $sensitiveEventValues) {
                $message = $message.Replace([string]$sensitiveValue, "[REDACTED]")
            }

            if ($message.Length -gt """
        + str(EVENT_MESSAGE_MAX_LENGTH)
        + r""") {

                $message = $message.Substring(0, """
        + str(EVENT_MESSAGE_MAX_LENGTH)
        + r""")

            }



            $allEvents += [PSCustomObject]@{

                channel = $channel

                provider = $provider

                provider_guid = $providerGuid

                event_id = $eventId

                level = $level

                source_level = [int]$event.Level

                source_metadata = $sourceMetadata

                raw_event_xml = $rawXml

                raw_xml_status = $rawXmlStatus

                message = $message

                event_timestamp = $event.TimeCreated.ToUniversalTime().ToString("o")

                username = $username

                computer_name = [string]$event.MachineName

                record_id = [long]$event.RecordId

                event_data = $eventData

            }

        }

    }

    catch {

        $message = [string]$_.Exception.Message

        if ($message -match "No events were found") {

            if (-not $initialComplete) { $initialScanComplete = $true }

        }

        else {

            $errors += ($channel + ": " + $message)

            continue

        }

    }



    $channelStates += [PSCustomObject]@{

        channel = $channel

        high_water_record_id = $highWater

        bookmark_record_id = [long]$safeBookmark

        initial_scan_complete = [bool]$initialScanComplete

    }

}



$result = [PSCustomObject]@{

    events = @($allEvents)

    channel_states = @($channelStates)

    errors = @($errors)

}

ConvertTo-Json -InputObject $result -Depth 8 -Compress

"""
    )

def collect_windows_events():

    channels = EVENT_CHANNELS

    bookmarks = {
        channel: get_event_bookmark_state(channel) for channel in channels
    }

    script = build_event_collection_script(bookmarks, channels)

    try:

        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=90,
        )

        if result.returncode != 0:

            detail = result.stderr.strip() or result.stdout.strip()

            log(f"Windows Event collection command failed: {detail}", "warning")

            return

        output = result.stdout.strip()

        if not output:

            log("Windows Event collector returned empty output.", "warning")

            return

        data = json.loads(output)

        events = data.get("events") or []

        states = data.get("channel_states") or []

        errors = data.get("errors") or []

        grouped = {channel: [] for channel in channels}

        for event in events:

            channel = event.get("channel")

            if channel in grouped:

                grouped[channel].append(event)

        state_map = {
            item["channel"]: (
                int(item.get("bookmark_record_id", item["high_water_record_id"])),
                bool(item.get("initial_scan_complete", False)),
            )
            for item in states
            if item.get("channel") in channels
        }

        for channel, (safe_bookmark, initial_scan_complete) in state_map.items():

            saved = store_collected_events(
                channel,
                grouped.get(channel, []),
                safe_bookmark,
                initial_scan_complete,
            )

            if saved:

                log(f"Queued {saved} Windows Events from {channel}.")

        for error in errors:

            log(f"Windows Event channel warning: {error}", "warning")

    except subprocess.TimeoutExpired:

        log("Windows Event collection timed out; bookmarks unchanged.", "warning")

    except (
        subprocess.SubprocessError,
        OSError,
        json.JSONDecodeError,
        KeyError,
        TypeError,
    ) as error:

        log(f"Windows Event collection error: {error}", "error")

# =====================================================

# WINDOWS EVENT LOG: SERVER UPLOAD / RETRY

# =====================================================

def send_pending_windows_events(agent_id):
    """Drain queued events in bounded 100-event batches; retain failed batches."""

    url = f"{SERVER_BASE_URL}/api/alerts/{agent_id}/windows-events/"

    uploaded_batches = 0

    total_sent = 0

    while uploaded_batches < EVENT_UPLOAD_MAX_BATCHES_PER_CYCLE:

        batch = get_pending_event_batch(EVENT_BATCH_SIZE)

        if not batch:

            break

        queue_ids = [item[0] for item in batch]

        payload = [item[1] for item in batch]

        try:

            response = HTTP.post(url, json=payload, timeout=REQUEST_TIMEOUT)

            if response.status_code not in (200, 201):

                log(
                    f"Windows Event API failed: {response.status_code}; queued for retry.",
                    "warning",
                )

                log(response.text, "warning")

                break

            try:

                result = response.json()

            except ValueError:

                result = {}

            delete_uploaded_events(queue_ids)

            uploaded_batches += 1

            total_sent += len(payload)

            log(
                "SUCCESS: Windows Events batch uploaded "
                f"(sent={len(payload)}, saved={result.get('saved', 'unknown')}, "
                f"duplicates={result.get('duplicates', 'unknown')}, "
                f"queue_remaining={get_pending_event_count()})"
            )

        except requests.RequestException as error:

            log(f"Windows Event upload failed; queued for retry: {error}", "warning")

            break

    if uploaded_batches:

        log(
            f"Windows Event queue drain completed (batches={uploaded_batches}, "
            f"sent={total_sent}, remaining={get_pending_event_count()})."
        )

def process_windows_events(agent_id):

    initialize_event_database()

    collect_windows_events()

    send_pending_windows_events(agent_id)

# =====================================================

# STOP EVENT

# =====================================================

def stop_requested(stop_event=None):

    return stop_event.is_set() if stop_event is not None else False

def wait_for_stop(stop_event=None, seconds=1):

    if stop_event is not None:

        return stop_event.wait(seconds)

    time.sleep(seconds)

    return False

# =====================================================

# AGENT WORKER

# =====================================================

def run_agent(stop_event=None):

    setup_logging()

    log("======================================")

    log("       INDUSTRIX WINDOWS AGENT")

    log("======================================")

    try:

        initialize_event_database()

    except Exception as error:

        log(f"Event queue database initialization failed: {error}", "error")

    agent_id = None

    while not stop_requested(stop_event):

        agent_id = get_or_register_agent()

        if agent_id:

            break

        log(
            f"Registration retry in {REGISTRATION_RETRY_INTERVAL} seconds.",
            "warning",
        )

        if wait_for_stop(stop_event, REGISTRATION_RETRY_INTERVAL):

            return

    if not agent_id:

        return

    log(f"Agent ID: {agent_id}")

    log("Sending hardware configuration...")

    hardware_sync_ok = send_hardware_configuration(agent_id)

    # Send the first software inventory immediately after agent startup.
    # A successful upload is repeated after 24 hours; failures retry in 5 minutes.
    log("Sending software inventory...")
    software_sync_ok = send_software_inventory(agent_id)

    log("Agent monitoring started.")

    log(
        "Intervals: Hardware=5s, Drive=60s, DiskIO=5s, "
        "Process=10s, Network=5s, WindowsEvents=30s, "
        "HardwareInventory=24h, Software=24h"
    )

    now = time.monotonic()

    next_hardware = now

    next_drive = now

    next_disk_io = now

    next_process = now

    next_network = now

    next_events = now
    next_hardware_inventory = (
        now + HARDWARE_INVENTORY_INTERVAL
        if hardware_sync_ok
        else now + HARDWARE_INVENTORY_RETRY_INTERVAL
    )
    next_software = (
        now + SOFTWARE_INTERVAL if software_sync_ok else now + SOFTWARE_RETRY_INTERVAL
    )

    try:

        while not stop_requested(stop_event):

            now = time.monotonic()

            if now >= next_hardware:

                send_hardware_metrics(agent_id)

                next_hardware = now + HARDWARE_INTERVAL

            if now >= next_drive:

                send_drive_metrics(agent_id)

                next_drive = now + DRIVE_INTERVAL

            if now >= next_disk_io:

                send_disk_io_metrics(agent_id)

                next_disk_io = now + DISK_IO_INTERVAL

            if now >= next_process:

                send_process_metrics(agent_id)

                next_process = now + PROCESS_INTERVAL

            if now >= next_network:

                send_network_metrics(agent_id)

                next_network = now + NETWORK_INTERVAL

            if now >= next_events:

                try:

                    process_windows_events(agent_id)

                except Exception as error:

                    log(f"Windows Event worker error: {error}", "error")

                next_events = now + EVENT_INTERVAL

            if now >= next_hardware_inventory:

                hardware_sync_ok = send_hardware_configuration(agent_id)

                next_hardware_inventory = (
                    now + HARDWARE_INVENTORY_INTERVAL
                    if hardware_sync_ok
                    else now + HARDWARE_INVENTORY_RETRY_INTERVAL
                )

            if now >= next_software:

                software_sync_ok = send_software_inventory(agent_id)

                next_software = (
                    now + SOFTWARE_INTERVAL
                    if software_sync_ok
                    else now + SOFTWARE_RETRY_INTERVAL
                )

            if wait_for_stop(stop_event, 1):

                break

    except Exception as error:

        log(f"Agent worker error: {error}", "error")

        raise

    finally:

        HTTP.close()

        log("INDUSTRIX Agent worker stopped.")

# =====================================================

# WINDOWS SERVICE CLASS

# =====================================================

if PYWIN32_AVAILABLE:

    class INDUSTRIXAgentService(win32serviceutil.ServiceFramework):

        _svc_name_ = SERVICE_NAME

        _svc_display_name_ = SERVICE_DISPLAY_NAME

        _svc_description_ = SERVICE_DESCRIPTION

        def __init__(self, args):

            win32serviceutil.ServiceFramework.__init__(self, args)

            self.stop_event = win32event.CreateEvent(None, 0, 0, None)

        def SvcStop(self):

            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)

            servicemanager.LogInfoMsg("INDUSTRIX Agent stop requested.")

            win32event.SetEvent(self.stop_event)

        def SvcDoRun(self):

            global SERVICE_MODE

            SERVICE_MODE = True

            servicemanager.LogInfoMsg("INDUSTRIX Agent service starting.")

            try:

                run_agent(stop_event=ServiceStopEvent(self.stop_event))

            except Exception as error:

                servicemanager.LogErrorMsg(f"INDUSTRIX Agent service error: {error}")

                raise

            finally:

                servicemanager.LogInfoMsg("INDUSTRIX Agent service stopped.")

class ServiceStopEvent:

    def __init__(self, event_handle):

        self.event_handle = event_handle

    def is_set(self):

        return (
            win32event.WaitForSingleObject(self.event_handle, 0)
            == win32event.WAIT_OBJECT_0
        )

    def wait(self, timeout):

        milliseconds = int(timeout * 1000)

        return (
            win32event.WaitForSingleObject(self.event_handle, milliseconds)
            == win32event.WAIT_OBJECT_0
        )

# =====================================================

# CONSOLE MODE

# =====================================================

def main():

    global SERVICE_MODE

    SERVICE_MODE = False

    setup_logging()

    try:

        run_agent()

    except KeyboardInterrupt:

        log("INDUSTRIX Agent stopped by user.")

    except Exception as error:

        log(f"Agent stopped due to error: {error}", "error")

        raise

# =====================================================

# ENTRY POINT

# =====================================================

if __name__ == "__main__":

    service_commands = {
        "install",
        "update",
        "remove",
        "start",
        "stop",
        "restart",
        "debug",
        "console",
    }

    requested_service_command = any(
        argument.lower() in service_commands for argument in sys.argv[1:]
    )

    if requested_service_command:

        if not PYWIN32_AVAILABLE:

            print(
                "ERROR: pywin32 is not installed.\n"
                "Install it using: pip install pywin32"
            )

            sys.exit(1)

        win32serviceutil.HandleCommandLine(INDUSTRIXAgentService)

    else:

        main()
