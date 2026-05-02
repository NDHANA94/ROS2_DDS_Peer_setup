# ros2_dds_peer_setup.py

Interactive TUI for configuring **FastDDS unicast peer discovery** between two ROS2 machines over any network where multicast is unavailable or unreliable.

## What it solves

ROS2 (FastDDS) uses UDP multicast for node discovery by default. Many networks block or do not forward multicast:

- WiFi mesh networks (DDL, DJI, Silvus, etc.)
- Enterprise / corporate WiFi (IGMP snooping, AP isolation)
- VLANs that don't cross-route multicast
- VPN tunnels (WireGuard, OpenVPN)
- Machines with multiple interfaces where FastDDS picks the wrong one (Docker, VPN, WiFi all up simultaneously)

This tool replaces multicast discovery with **unicast peer lists**, whitelists one specific interface, and deploys the config to both machines automatically.

## Requirements

| Requirement | Host machine | Remote machine |
|---|---|---|
| Python 3 | ✔ | — |
| `sshpass` | ✔ (for remote ops) | — |
| `stdbuf` (coreutils) | ✔ | — |
| ROS2 (any distro) | ✔ | ✔ |
| `demo_nodes_cpp` | ✔ (for tests) | ✔ (for tests) |
| SSH server | — | ✔ |

```bash
sudo apt install sshpass
```

## Quick start

```bash
chmod +x ros2_dds_peer_setup.py
./ros2_dds_peer_setup.py
```

## Menu overview

```
  1)  Setup Host          — configure this machine
  2)  Setup Remote Device — deploy over SSH to the remote machine
  3)  Test ROS2           — bidirectional talker ↔ listener test
  4)  Remove Setup        — uninstall profiles and bashrc entries
  5)  Exit
```

---

## Option 1 — Setup Host

Configures the machine you are running the app on.

**Steps performed:**
1. Detects all non-loopback IPv4 interfaces via `ip -4 addr show`
2. You pick the interface that faces the remote device
3. You enter the remote device's IP and your local ROS2 distro
4. Generates `~/ros2_fastdds_profile.xml` with:
   - UDP transport whitelisted to your chosen interface IP
   - Built-in transports disabled (no multicast fallback)
   - Unicast peer list covering the remote IP on ports 7410–7416
5. Appends the following block to `~/.bashrc`:
   ```bash
   # === ROS2 Mesh Network Fix ===
   source /opt/ros/<distro>/setup.bash
   export ROS_DOMAIN_ID=0
   export FASTRTPS_DEFAULT_PROFILES_FILE=$HOME/ros2_fastdds_profile.xml
   export RMW_IMPLEMENTATION=rmw_fastrtps_cpp
   # === END ROS2 Mesh Network Fix ===
   ```
6. Restarts the ROS2 daemon

**After setup:**
```bash
source ~/.bashrc
```

---

## Option 2 — Setup Remote Device

Configures a remote machine over SSH (using `sshpass` + `scp`).

**Steps performed:**
1. Prompts for remote IP, username, SSH password, and ROS2 distro
2. Verifies SSH connectivity
3. Lists remote interfaces (`ip -4 addr show` over SSH) — you pick one
4. Lists local interfaces — you pick the one facing the remote
5. Generates an XML profile for the **remote** machine and SCPs it to `~/ros2_fastdds_profile.xml` on the remote
6. Updates `~/.bashrc` on the remote via SSH
7. Generates an XML profile for **this** machine and writes it locally
8. Updates local `~/.bashrc`

**After setup, on both machines:**
```bash
source ~/.bashrc && ros2 daemon stop && ros2 daemon start
```

---

## Option 3 — Test ROS2

Runs a live `demo_nodes_cpp` talker/listener test and reports PASS/FAIL.

**Inputs:** Remote IP, SSH credentials, both distros, test direction.

**Test directions:**
- `1` Host → Remote: talker on this machine, listener on remote
- `2` Remote → Host: talker on remote, listener on this machine
- `3` Both directions (runs 1 then 2 with cleanup between)

**What it checks before starting:**
- `~/ros2_fastdds_profile.xml` exists locally (hard stop if missing)
- `~/ros2_fastdds_profile.xml` exists on the remote (hard stop if missing)

**How the test works:**
1. Starts talker → waits 5 s for FastDDS discovery
2. Starts listener → monitors output for 20 s
3. Collects up to 3 `I heard:` messages — PASS if any received
4. Kills all local nodes via process group (SIGTERM → SIGKILL) + `pkill -f demo_nodes_cpp`
5. Kills remote nodes via `pkill -f demo_nodes_cpp` over SSH

**Prerequisites for the test to pass:**
- Both `~/ros2_fastdds_profile.xml` files must exist (run Setup first)
- `stdbuf` must be installed on the host (`sudo apt install coreutils`)

---

## Option 4 — Remove Setup

Uninstalls the FastDDS configuration from one or both machines.

**Submenu:** Host only / Remote only / Both

**What is removed:**
- `~/ros2_fastdds_profile.xml` (deleted)
- The `# === ROS2 Mesh Network Fix === … # === END ROS2 Mesh Network Fix ===` block from `~/.bashrc`

The remote removal runs a Python3 heredoc over SSH to safely strip the bashrc block without fragile sed quoting.

**After removal:**
```bash
source ~/.bashrc
ros2 daemon stop && ros2 daemon start
```

ROS2 will return to default multicast discovery.

---

## What the XML profile does

```xml
<interfaceWhiteList>
    <address>192.168.X.X</address>   <!-- only this interface sends/receives DDS traffic -->
</interfaceWhiteList>

<useBuiltinTransports>false</useBuiltinTransports>   <!-- disables multicast -->

<initialPeersList>
    <!-- peer ports: 7410 + 2 * participantId, covering IDs 0–3 -->
    <locator><udpv4><address>PEER_IP</address><port>7410</port></udpv4></locator>
    <locator><udpv4><address>PEER_IP</address><port>7412</port></udpv4></locator>
    <locator><udpv4><address>PEER_IP</address><port>7414</port></udpv4></locator>
    <locator><udpv4><address>PEER_IP</address><port>7416</port></udpv4></locator>
    <!-- same ports for self-discovery -->
</initialPeersList>
```

Port formula for domain 0: `7410 + 2 × participantId`

For other domain IDs: `base = 7400 + 250 × domain_id + 10`

---

## Tested configurations

| Host distro | Remote distro | Network | Result |
|---|---|---|---|
| Jazzy (Ubuntu 24.04) | Humble (Jetson) | DDL WiFi mesh over Ethernet | ✔ |
| Jazzy | Jazzy | Enterprise WiFi | ✔ (expected) |
| Jazzy | Humble | WireGuard VPN | ✔ (expected) |

## Known limitations

- FastDDS only — CycloneDDS requires a different XML schema
- Password-based SSH only (no key-based auth prompt, though key auth works transparently if already configured)
- Single peer — for multi-robot fleets, the XML `<initialPeersList>` needs additional entries (not yet in the app)
- `ROS_DOMAIN_ID` is hardcoded to `0` — edit `_bashrc_block()` to change it
