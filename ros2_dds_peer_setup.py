#!/usr/bin/env python3
"""
ros2_dds_peer_setup.py — Interactive TUI for ROS2 FastDDS unicast peer configuration.

Configures FastDDS unicast peer discovery on two ROS2 machines over any network
where multicast is unavailable: WiFi mesh, enterprise WiFi, VPN tunnels, VLANs,
or machines with multiple interfaces (Docker, WiFi, VPN) causing wrong-interface traffic.
"""

import os
import sys
import re
import time
import select
import signal
import shutil
import getpass
import subprocess
from pathlib import Path

# ── ANSI colours ──────────────────────────────────────────────────────────────
R   = "\033[0m"
B   = "\033[1m"
CY  = "\033[1;36m"
GR  = "\033[1;32m"
YL  = "\033[1;33m"
RD  = "\033[1;31m"
DIM = "\033[2m"


# ── UI helpers ─────────────────────────────────────────────────────────────────
def clear():
    os.system("clear")


def banner():
    clear()
    print(f"{CY}{B}")
    print(f"{CY}=================================================================={B}\n")
    print(r"  ██████╗ ██████╗ ███████╗    ██████╗ ███████╗███████╗██████╗ ")
    print(r"  ██╔══██╗██╔══██╗██╔════╝    ██╔══██╗██╔════╝██╔════╝██╔══██╗")
    print(r"  ██║  ██║██║  ██║███████╗    ██████╔╝█████╗  █████╗  ██████╔╝")
    print(r"  ██║  ██║██║  ██║╚════██║    ██╔═══╝ ██╔══╝  ██╔══╝  ██╔══██╗")
    print(r"  ██████╔╝██████╔╝███████║    ██║     ███████╗███████╗██║  ██║")
    print(r"  ╚═════╝ ╚═════╝ ╚══════╝    ╚═╝     ╚══════╝╚══════╝╚═╝  ╚═╝")
    print(f"{R}  {DIM}ROS2 FastDDS Unicast Peer Setup{R}")
    print(f"{R}  {DIM}Developed by WM Nipun Dhananjaya (nipun.dhananjaya@gmail.com){R}")
    print(f"{CY}=================================================================={B}")


def prompt(msg, default=None):
    hint = f" [{default}]" if default else ""
    val = input(f"  {YL}?{R} {msg}{hint}: ").strip()
    return val if val else default


def confirm(msg):
    return input(f"  {YL}?{R} {msg} [y/N]: ").strip().lower() == "y"


def info(msg):
    print(f"  {GR}✔{R}  {msg}")


def warn(msg):
    print(f"  {YL}!{R}  {msg}")


def err(msg):
    print(f"  {RD}✘{R}  {msg}")


def step(n, total, msg):
    print(f"\n  {CY}[{n}/{total}]{R} {B}{msg}{R}")


def pause():
    input(f"\n  {DIM}Press Enter to continue …{R}")


# ── network helpers ────────────────────────────────────────────────────────────
def get_interfaces():
    """Return list of (iface, ip) for non-loopback IPv4 interfaces."""
    ifaces = []
    try:
        out = subprocess.check_output(["ip", "-4", "addr", "show"], text=True)
        cur = None
        for line in out.splitlines():
            m = re.match(r"^\d+:\s+(\S+):", line)
            if m:
                cur = m.group(1)
            m2 = re.search(r"inet\s+([\d.]+)", line)
            if m2 and cur and cur != "lo":
                ip = m2.group(1)
                if not ip.startswith("127."):
                    ifaces.append((cur, ip))
    except Exception:
        pass
    return ifaces


def pick_interface(ifaces, label="this machine"):
    print(f"\n  {B}Available interfaces on {label}:{R}")
    for i, (name, ip) in enumerate(ifaces, 1):
        print(f"    {CY}{i}{R}) {name:<20s}  {ip}")
    while True:
        raw = prompt(f"Choose interface (1–{len(ifaces)})")
        if raw and raw.isdigit() and 1 <= int(raw) <= len(ifaces):
            return ifaces[int(raw) - 1]
        err("Invalid choice, try again.")


def _sshpass_base(host, user, password):
    if not shutil.which("sshpass"):
        err("sshpass not found — install it:  sudo apt install sshpass")
        return None
    return ["sshpass", "-p", password,
            "ssh", "-o", "StrictHostKeyChecking=no",
            "-o", "ConnectTimeout=10",
            f"{user}@{host}"]


def ssh_run(host, user, password, cmd):
    """Run a shell command on a remote host. Returns (output, returncode)."""
    base = _sshpass_base(host, user, password)
    if base is None:
        return "", 1
    result = subprocess.run(base + [cmd], capture_output=True, text=True)
    return result.stdout + result.stderr, result.returncode


def ssh_copy(host, user, password, local_path, remote_path):
    """SCP a file to a remote host. Returns returncode."""
    if not shutil.which("sshpass"):
        err("sshpass not found — install it:  sudo apt install sshpass")
        return 1
    cmd = ["sshpass", "-p", password,
           "scp", "-o", "StrictHostKeyChecking=no",
           "-o", "ConnectTimeout=10",
           local_path, f"{user}@{host}:{remote_path}"]
    result = subprocess.run(cmd, capture_output=True, text=True)
    return result.returncode


# ── FastDDS XML generation ─────────────────────────────────────────────────────
def _locators(ip):
    return "\n".join(
        f"                    <locator>"
        f"<udpv4><address>{ip}</address><port>{p}</port></udpv4>"
        f"</locator>"
        for p in [7410, 7412, 7414, 7416]
    )


def gen_xml(local_ip, peer_ip):
    return f"""<?xml version="1.0" encoding="UTF-8" ?>
<profiles xmlns="http://www.eprosima.com/XMLSchemas/fastRTPS_Profiles">

    <transport_descriptors>
        <transport_descriptor>
            <transport_id>udp_eth</transport_id>
            <type>UDPv4</type>
            <interfaceWhiteList>
                <address>{local_ip}</address>
            </interfaceWhiteList>
        </transport_descriptor>
    </transport_descriptors>

    <participant profile_name="default_participant" is_default_profile="true">
        <rtps>
            <userTransports>
                <transport_id>udp_eth</transport_id>
            </userTransports>
            <useBuiltinTransports>false</useBuiltinTransports>
            <builtin>
                <discovery_config>
                    <discoveryProtocol>SIMPLE</discoveryProtocol>
                    <EDP>SIMPLE</EDP>
                </discovery_config>
                <initialPeersList>
{_locators(peer_ip)}
{_locators(local_ip)}
                </initialPeersList>
            </builtin>
        </rtps>
    </participant>

</profiles>
"""


# ── .bashrc helpers ────────────────────────────────────────────────────────────
_MARKER     = "# === ROS2 Mesh Network Fix ==="
_MARKER_END = "# === END ROS2 Mesh Network Fix ==="


def _bashrc_block(distro):
    return (
        f"\n{_MARKER}\n"
        f"source /opt/ros/{distro}/setup.bash\n"
        f"export ROS_DOMAIN_ID=0\n"
        f"export FASTRTPS_DEFAULT_PROFILES_FILE=$HOME/ros2_fastdds_profile.xml\n"
        f"export RMW_IMPLEMENTATION=rmw_fastrtps_cpp\n"
        f"{_MARKER_END}\n"
    )


def update_local_bashrc(distro):
    rc = Path.home() / ".bashrc"
    content = rc.read_text() if rc.exists() else ""
    if _MARKER in content:
        warn("~/.bashrc already contains ROS2 mesh config — skipping.")
        return
    with open(rc, "a") as f:
        f.write(_bashrc_block(distro))
    info("~/.bashrc updated.")


def update_remote_bashrc(host, user, password, distro):
    # Use a heredoc-safe approach: write the block via printf on the remote
    block = _bashrc_block(distro)
    # Escape single quotes for shell embedding
    escaped = block.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$")
    cmd = (
        f'grep -q "{_MARKER}" ~/.bashrc && echo SKIP || '
        f'{{ printf "{escaped}" >> ~/.bashrc && echo DONE; }}'
    )
    out, code = ssh_run(host, user, password, cmd)
    if "SKIP" in out:
        warn("Remote ~/.bashrc already configured — skipping.")
    elif "DONE" in out:
        info("Remote ~/.bashrc updated.")
    else:
        warn(f"bashrc update result unclear (rc={code}): {out.strip()}")


# ── TEARDOWN helpers ──────────────────────────────────────────────────────────
def _strip_bashrc_block(text):
    """Remove the ROS2 mesh block from bashrc text. Returns cleaned text."""
    lines = text.splitlines(keepends=True)
    out = []
    inside = False
    for line in lines:
        if _MARKER in line:
            inside = True
            continue
        if _MARKER_END in line:
            inside = False
            continue
        if not inside:
            out.append(line)
    return "".join(out)


def teardown_host():
    banner()
    print(f"  {B}{CY}── Remove Host Setup ──{R}\n")
    print(f"  {DIM}This will remove ~/ros2_fastdds_profile.xml and the\n"
          f"  ROS2 mesh block from ~/.bashrc on this machine.{R}\n")

    if not confirm("Proceed with removal on this machine?"):
        return

    removed_any = False

    # Remove XML profile
    xml_path = Path.home() / "ros2_fastdds_profile.xml"
    if xml_path.exists():
        xml_path.unlink()
        info(f"Removed {xml_path}")
        removed_any = True
    else:
        warn(f"{xml_path} not found — skipping.")

    # Strip bashrc block
    rc = Path.home() / ".bashrc"
    if rc.exists():
        original = rc.read_text()
        if _MARKER in original:
            rc.write_text(_strip_bashrc_block(original))
            info("Removed ROS2 mesh block from ~/.bashrc")
            removed_any = True
        else:
            warn("No ROS2 mesh block found in ~/.bashrc — skipping.")

    if removed_any:
        print(f"\n  {GR}{B}Host teardown complete.{R}")
        print(f"  Run {DIM}source ~/.bashrc{R} to apply changes.")
    else:
        print(f"\n  {YL}Nothing was removed.{R}")
    pause()


def teardown_remote():
    banner()
    print(f"  {B}{CY}── Remove Remote Setup ──{R}\n")
    print(f"  {DIM}Remove ~/ros2_fastdds_profile.xml and the bashrc block\n"
          f"  from the remote machine over SSH.{R}\n")

    remote_ip   = prompt("Remote device IP")
    if not remote_ip:
        err("IP is required.")
        pause()
        return
    remote_user = prompt("Remote username", "ubuntu")
    remote_pass = getpass.getpass(f"  {YL}?{R} SSH password for {remote_user}@{remote_ip}: ")

    # Test connectivity
    print(f"\n  Testing SSH to {remote_user}@{remote_ip} …")
    out, code = ssh_run(remote_ip, remote_user, remote_pass, "echo OK")
    if code != 0 or "OK" not in out:
        err(f"SSH failed: {out.strip()}")
        pause()
        return
    info("SSH connection OK.")

    if not confirm(f"Proceed with removal on {remote_ip}?"):
        return

    # Remove XML profile
    out, code = ssh_run(
        remote_ip, remote_user, remote_pass,
        '[ -f ~/ros2_fastdds_profile.xml ] && rm ~/ros2_fastdds_profile.xml && echo REMOVED || echo MISSING'
    )
    if "REMOVED" in out:
        info("Removed ~/ros2_fastdds_profile.xml on remote.")
    else:
        warn("~/ros2_fastdds_profile.xml not found on remote — skipping.")

    # Strip bashrc block remotely using Python (avoids complex shell quoting)
    py_script = (
        "import re, pathlib; "
        "rc = pathlib.Path.home() / '.bashrc'; "
        "txt = rc.read_text() if rc.exists() else ''; "
        "marker = '# === ROS2 Mesh Network Fix ==='; "
        "end_marker = '# === END ROS2 Mesh Network Fix ==='; "
        "lines = txt.splitlines(keepends=True); "
        "out = []; inside = False; "
        "[out.append(l) if not inside and marker not in l and end_marker not in l "
        " else None "
        " for l in lines "
        " if not (inside := (marker in l) or (inside and end_marker not in l)) "
        " or end_marker in l]; "
        "print('SKIP' if marker not in txt else (rc.write_text(''.join("
        "[l for l in lines "
        " if not any(m in l for m in [marker, end_marker])])) or 'DONE'))"
    )
    # Simpler: use sed on the remote
    sed_cmd = (
        f"python3 - <<'PYEOF'\n"
        f"import pathlib\n"
        f"rc = pathlib.Path.home() / '.bashrc'\n"
        f"if not rc.exists():\n"
        f"    print('SKIP')\n"
        f"else:\n"
        f"    txt = rc.read_text()\n"
        f"    marker = '# === ROS2 Mesh Network Fix ==='\n"
        f"    end_marker = '# === END ROS2 Mesh Network Fix ==='\n"
        f"    if marker not in txt:\n"
        f"        print('SKIP')\n"
        f"    else:\n"
        f"        lines = txt.splitlines(keepends=True)\n"
        f"        out = []\n"
        f"        inside = False\n"
        f"        for line in lines:\n"
        f"            if marker in line:\n"
        f"                inside = True\n"
        f"                continue\n"
        f"            if end_marker in line:\n"
        f"                inside = False\n"
        f"                continue\n"
        f"            if not inside:\n"
        f"                out.append(line)\n"
        f"        rc.write_text(''.join(out))\n"
        f"        print('DONE')\n"
        f"PYEOF"
    )
    out, code = ssh_run(remote_ip, remote_user, remote_pass, sed_cmd)
    if "DONE" in out:
        info("Removed ROS2 mesh block from remote ~/.bashrc")
    elif "SKIP" in out:
        warn("No ROS2 mesh block found in remote ~/.bashrc — skipping.")
    else:
        warn(f"bashrc cleanup result unclear (rc={code}): {out.strip()}")

    print(f"\n  {GR}{B}Remote teardown complete.{R}")
    pause()


def remove_setup():
    banner()
    print(f"  {B}{CY}── Remove Setup ──{R}\n")
    print(f"    {CY}1{R})  Remove from this machine (host)")
    print(f"    {CY}2{R})  Remove from remote device")
    print(f"    {CY}3{R})  Remove from both")
    print(f"    {CY}4{R})  Back\n")
    choice = prompt("Select option", "4")
    if choice == "1":
        teardown_host()
    elif choice == "2":
        teardown_remote()
    elif choice == "3":
        teardown_host()
        teardown_remote()


# ── HOST SETUP ─────────────────────────────────────────────────────────────────
def setup_host():
    banner()
    print(f"  {B}{CY}── Host Setup ──{R}\n")
    print(f"  {DIM}Configure FastDDS unicast on this machine.{R}\n")

    ifaces = get_interfaces()
    if not ifaces:
        err("No network interfaces detected.")
        pause()
        return

    iface, local_ip = pick_interface(ifaces)
    info(f"Selected: {iface}  →  {local_ip}")

    peer_ip = prompt("Peer (remote device) IP address")
    if not peer_ip:
        err("Peer IP is required.")
        pause()
        return

    distro = prompt("ROS2 distro on this machine", "jazzy")

    # 1 — Generate XML profile
    step(1, 3, "Generating FastDDS XML profile")
    xml = gen_xml(local_ip, peer_ip)
    dest = Path.home() / "ros2_fastdds_profile.xml"
    dest.write_text(xml)
    info(f"Profile written: {dest}")

    # 2 — Update .bashrc
    step(2, 3, "Updating ~/.bashrc")
    update_local_bashrc(distro)

    # 3 — Restart daemon
    step(3, 3, "Restarting ROS2 daemon")
    ret = os.system(
        "bash -c 'source ~/.bashrc 2>/dev/null; "
        "ros2 daemon stop 2>/dev/null; ros2 daemon start 2>/dev/null'"
    )
    if ret == 0:
        info("ROS2 daemon restarted.")
    else:
        warn("Daemon restart returned non-zero — you may need to run it manually.")

    print(f"\n  {GR}{B}Host setup complete!{R}")
    print(f"  Next: {DIM}source ~/.bashrc{R}")
    pause()


# ── REMOTE SETUP ───────────────────────────────────────────────────────────────
def setup_remote():
    banner()
    print(f"  {B}{CY}── Remote Device Setup ──{R}\n")
    print(f"  {DIM}Deploy FastDDS config to a remote machine over SSH.{R}\n")

    remote_ip   = prompt("Remote device IP")
    if not remote_ip:
        err("IP is required.")
        pause()
        return
    remote_user = prompt("Remote username", "ubuntu")
    remote_pass = getpass.getpass(f"  {YL}?{R} SSH password for {remote_user}@{remote_ip}: ")
    remote_distro = prompt("ROS2 distro on remote device", "humble")

    # Test connectivity
    print(f"\n  Testing SSH to {remote_user}@{remote_ip} …")
    out, code = ssh_run(remote_ip, remote_user, remote_pass, "echo OK")
    if code != 0 or "OK" not in out:
        err(f"SSH failed: {out.strip()}")
        pause()
        return
    info("SSH connection OK.")

    # Fetch remote interfaces
    print(f"\n  Fetching remote network interfaces …")
    out, code = ssh_run(
        remote_ip, remote_user, remote_pass,
        "ip -4 addr show"
    )
    if code != 0:
        err(f"Could not list remote interfaces: {out.strip()}")
        pause()
        return

    remote_ifaces = []
    cur = None
    for line in out.splitlines():
        m = re.match(r"^\d+:\s+(\S+):", line)
        if m:
            cur = m.group(1)
        m2 = re.search(r"inet\s+([\d.]+)", line)
        if m2 and cur and cur != "lo":
            ip = m2.group(1)
            if not ip.startswith("127."):
                remote_ifaces.append((cur, ip))

    if not remote_ifaces:
        err("No usable interfaces found on remote machine.")
        pause()
        return

    _, remote_local_ip = pick_interface(remote_ifaces, label=f"remote ({remote_ip})")
    info(f"Remote interface IP: {remote_local_ip}")

    # Local interface facing the remote
    local_ifaces = get_interfaces()
    if not local_ifaces:
        err("No local interfaces found.")
        pause()
        return
    print(f"\n  {B}Select interface on THIS machine that faces the remote:{R}")
    _, local_ip = pick_interface(local_ifaces)
    info(f"Local interface IP:  {local_ip}")

    # 1 — Deploy XML to remote
    step(1, 4, "Generating and deploying XML profile to remote")
    xml_remote = gen_xml(remote_local_ip, local_ip)
    tmp = Path("/tmp/ros2_fastdds_remote.xml")
    tmp.write_text(xml_remote)
    rc = ssh_copy(remote_ip, remote_user, remote_pass,
                  str(tmp), "~/ros2_fastdds_profile.xml")
    if rc != 0:
        err("SCP upload failed.")
        pause()
        return
    info("Remote XML profile deployed.")

    # 2 — Update remote .bashrc
    step(2, 4, "Updating remote ~/.bashrc")
    update_remote_bashrc(remote_ip, remote_user, remote_pass, remote_distro)

    # 3 — Generate local XML
    step(3, 4, "Generating local XML profile")
    xml_local = gen_xml(local_ip, remote_local_ip)
    (Path.home() / "ros2_fastdds_profile.xml").write_text(xml_local)
    info("Local XML profile written.")

    # 4 — Update local .bashrc
    step(4, 4, "Updating local ~/.bashrc")
    local_distro = prompt("ROS2 distro on THIS machine", "jazzy")
    update_local_bashrc(local_distro)

    print(f"\n  {GR}{B}Remote setup complete!{R}")
    print(f"  On this machine:   {DIM}source ~/.bashrc && ros2 daemon stop && ros2 daemon start{R}")
    print(f"  On remote machine: {DIM}source ~/.bashrc && ros2 daemon stop && ros2 daemon start{R}")
    pause()


# ── TESTING ────────────────────────────────────────────────────────────────────
def _ros_env_prefix(distro):
    return (
        f"source /opt/ros/{distro}/setup.bash && "
        f"export ROS_DOMAIN_ID=0 && "
        f"export RMW_IMPLEMENTATION=rmw_fastrtps_cpp && "
        f"export FASTRTPS_DEFAULT_PROFILES_FILE=$HOME/ros2_fastdds_profile.xml"
    )


def local_ros_cmd(distro, cmd):
    # `exec` replaces the inner bash with the ros2 process so the chain is
    # sh -> ros2 run (instead of sh -> bash -c -> ros2 run). With
    # start_new_session=True + killpg, this guarantees clean shutdown.
    return f"bash -c '{_ros_env_prefix(distro)} && exec {cmd}'"


def _remote_cmd(host, user, password, inner, capture_stderr=False):
    """Build an SSH shell command. Escape $ so the remote shell expands $HOME etc."""
    redirect = "2>&1" if capture_stderr else "2>/dev/null"
    full = f"{inner} {redirect}"
    esc = full.replace('"', '\\"').replace('$', '\\$')
    return (
        f"sshpass -p '{password}' "
        f"ssh -T -o StrictHostKeyChecking=no -o ConnectTimeout=10 "
        f"{user}@{host} \"{esc}\""
    )


def remote_talker_cmd(host, user, password, distro, cmd):
    """Talker: stderr suppressed — we don't need its output."""
    inner = f"{_ros_env_prefix(distro)} && exec {cmd}"
    return _remote_cmd(host, user, password, inner, capture_stderr=False)


def remote_listener_cmd(host, user, password, distro, cmd):
    """Listener: stderr merged into stdout so ROS2 log lines travel over SSH."""
    inner = f"{_ros_env_prefix(distro)} && exec {cmd}"
    return _remote_cmd(host, user, password, inner, capture_stderr=True)


# Lines to silently skip in listener output (FastDDS / ROS2 boilerplate noise)
_NOISE = (
    "[XMLPARSER",
    "realpath failed",
    "[INFO] [ros2",
    "[ERROR]",
    "[WARN]",
)


def kill_remote_nodes(host, user, password, pattern):
    """pkill matching processes on the remote machine (best-effort)."""
    ssh_run(host, user, password,
            f"pkill -f '{pattern}' 2>/dev/null; sleep 1; true")


def _kill(proc):
    """Terminate a process AND its children (process group), escalating to SIGKILL."""
    if proc is None:
        return
    try:
        # We started the process with start_new_session=True so it has its own
        # process group. Kill the whole group, otherwise nested shells
        # (sh -> bash -c -> ros2 run) leave orphaned ROS2 nodes behind.
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            proc.terminate()
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                proc.kill()
            proc.wait()
    except Exception:
        pass


def _run_test(talker_label, talker_shell_cmd,
              listener_label, listener_shell_cmd,
              timeout=20):
    print(f"\n  {B}Talker  :{R} {talker_label}")
    print(f"  {B}Listener:{R} {listener_label}\n")

    talker_proc   = None
    listener_proc = None
    received      = []

    try:
        talker_proc = subprocess.Popen(
            talker_shell_cmd, shell=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        info("Talker starting — waiting 5s for discovery …")
        time.sleep(5)

        listener_proc = subprocess.Popen(
            listener_shell_cmd, shell=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )

        # Non-blocking read loop — select() gives us a real wall-clock timeout
        # instead of blocking forever on readline().
        deadline = time.time() + timeout
        while time.time() < deadline:
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            ready, _, _ = select.select(
                [listener_proc.stdout], [], [], min(remaining, 1.0)
            )
            if ready:
                line = listener_proc.stdout.readline()
                if line:
                    msg = line.strip()
                    # Skip FastDDS / ROS2 boilerplate noise lines
                    if msg and not any(n in msg for n in _NOISE):
                        received.append(msg)
                        print(f"    {GR}rx{R}  {msg}")
                        if len(received) >= 3:
                            break
            # bail early if the listener process died
            if listener_proc.poll() is not None:
                break
    finally:
        _kill(talker_proc)
        _kill(listener_proc)

    if received:
        info(f"SUCCESS — received {len(received)} message(s).")
        return True
    else:
        err(f"FAIL — no messages received within {timeout}s.")
        return False


def test_ros2():
    banner()
    print(f"  {B}{CY}── ROS2 Communication Test ──{R}\n")

    remote_ip   = prompt("Remote device IP")
    if not remote_ip:
        err("IP is required.")
        pause()
        return
    remote_user   = prompt("Remote username", "ubuntu")
    remote_pass   = getpass.getpass(f"  {YL}?{R} SSH password for {remote_user}@{remote_ip}: ")
    local_distro  = prompt("ROS2 distro on THIS machine", "jazzy")
    remote_distro = prompt("ROS2 distro on remote device", "humble")

    if not shutil.which("sshpass"):
        err("sshpass is required for remote tests — sudo apt install sshpass")
        pause()
        return

    # Pre-flight: both profiles must exist or discovery will fail
    local_profile = Path.home() / "ros2_fastdds_profile.xml"
    if not local_profile.exists():
        err("~/ros2_fastdds_profile.xml not found on THIS machine.")
        print(f"  {YL}→ Run option 1 (Setup Host) or option 2 (Setup Remote Device) first.{R}")
        pause()
        return

    print(f"\n  Checking remote profile …")
    out, code = ssh_run(remote_ip, remote_user, remote_pass,
                        '[ -f ~/ros2_fastdds_profile.xml ] && echo EXISTS || echo MISSING')
    if "MISSING" in out:
        err(f"~/ros2_fastdds_profile.xml not found on {remote_ip}.")
        print(f"  {YL}→ Run option 2 (Setup Remote Device) first.{R}")
        pause()
        return
    info("Remote profile found.")

    print(f"\n  {B}Select test direction:{R}")
    print(f"    {CY}1{R}) Host → Remote  {DIM}(talker here, listener on remote){R}")
    print(f"    {CY}2{R}) Remote → Host  {DIM}(talker on remote, listener here){R}")
    print(f"    {CY}3{R}) Both directions")
    choice = prompt("Choose test", "3")

    talker_node   = "ros2 run demo_nodes_cpp talker"
    # stdbuf -oL forces line-buffered stdout so readline() gets data immediately
    listener_node = "stdbuf -oL ros2 run demo_nodes_cpp listener"

    local_talker    = local_ros_cmd(local_distro,  talker_node)
    local_listener  = local_ros_cmd(local_distro,  listener_node)
    remote_talker   = remote_talker_cmd(remote_ip, remote_user, remote_pass, remote_distro, talker_node)
    remote_listener = remote_listener_cmd(remote_ip, remote_user, remote_pass, remote_distro, listener_node)

    def cleanup_remote(pattern="demo_nodes_cpp"):
        print(f"  {DIM}Cleaning up remote nodes …{R}")
        kill_remote_nodes(remote_ip, remote_user, remote_pass, pattern)

    def cleanup_local(pattern="demo_nodes_cpp"):
        # Belt-and-braces: nuke any local orphans that escaped the process group
        subprocess.run(["pkill", "-f", pattern],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    results = []

    if choice in ("1", "3"):
        print(f"\n  {CY}{B}── Test 1: Host → Remote ──{R}")
        ok = _run_test(
            "Host (this machine)", local_talker,
            f"Remote ({remote_ip})", remote_listener
        )
        results.append(("Host → Remote", ok))
        cleanup_remote()
        cleanup_local()
        if choice == "3":
            print(f"  {DIM}Waiting 5s before next test …{R}")
            time.sleep(5)

    if choice in ("2", "3"):
        print(f"\n  {CY}{B}── Test 2: Remote → Host ──{R}")
        ok = _run_test(
            f"Remote ({remote_ip})", remote_talker,
            "Host (this machine)", local_listener
        )
        results.append(("Remote → Host", ok))
        cleanup_remote()
        cleanup_local()

    print(f"\n  {B}── Summary ──{R}")
    for label, ok in results:
        status = f"{GR}PASS{R}" if ok else f"{RD}FAIL{R}"
        print(f"    {label}: {status}")

    if results and all(ok for _, ok in results):
        print(f"\n  {GR}{B}All tests passed!{R}")
    else:
        print(f"\n  {YL}Some tests failed. Check FastDDS profiles, firewall, and distro sourcing.{R}")

    pause()


# ── MAIN MENU ──────────────────────────────────────────────────────────────────
def main():
    while True:
        banner()
        print(f"  {B}Main Menu{R}\n")
        print(f"    {CY}1{R})  Setup Host         {DIM}configure this machine{R}")
        print(f"    {CY}2{R})  Setup Remote Device {DIM}deploy over SSH{R}")
        print(f"    {CY}3{R})  Test ROS2           {DIM}talker ↔ listener{R}")
        print(f"    {CY}4{R})  Remove Setup        {DIM}uninstall profile & bashrc{R}")
        print(f"    {CY}5{R})  Exit\n")
        choice = prompt("Select option", "1")

        if choice == "1":
            setup_host()
        elif choice == "2":
            setup_remote()
        elif choice == "3":
            test_ros2()
        elif choice == "4":
            remove_setup()
        elif choice == "5":
            print(f"\n  {GR}Goodbye!{R}\n")
            sys.exit(0)
        else:
            err("Invalid choice.")
            time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n\n  {YL}Interrupted.{R}\n")
        sys.exit(0)






