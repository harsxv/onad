from __future__ import annotations

import asyncio
import xml.etree.ElementTree as ET
import xmlrpc.client

from config import ONE_PASSWORD, ONE_USERNAME, ONE_XMLRPC

VM_STATE_MAP = {
    0: "INIT",
    1: "PENDING",
    2: "HOLD",
    3: "ACTIVE",
    4: "STOPPED",
    5: "SUSPENDED",
    6: "DONE",
    7: "FAILED",
    8: "POWEROFF",
    9: "UNDEPLOYED",
    10: "CLONING",
    11: "CLONING_FAILURE",
}

LCM_STATE_MAP = {
    0: "LCM_INIT",
    1: "PROLOG",
    2: "BOOT",
    3: "RUNNING",
    4: "MIGRATE",
    5: "SAVE_STOP",
    6: "SAVE_SUSPEND",
    7: "SAVE_MIGRATE",
    8: "PROLOG_MIGRATE",
    9: "PROLOG_RESUME",
    10: "EPILOG_STOP",
    11: "EPILOG",
    12: "SHUTDOWN",
    13: "CLEANUP_RESUBMIT",
    14: "UNKNOWN",
    15: "HOTPLUG",
    16: "SHUTDOWN_POWEROFF",
    17: "BOOT_UNKNOWN",
    18: "BOOT_POWEROFF",
    19: "BOOT_SUSPENDED",
    20: "BOOT_STOPPED",
    21: "CLEANUP_DELETE",
    22: "HOTPLUG_SNAPSHOT",
    23: "HOTPLUG_NIC",
    24: "HOTPLUG_SAVEAS",
    25: "HOTPLUG_SAVEAS_POWEROFF",
    26: "HOTPLUG_SAVEAS_SUSPENDED",
    27: "SHUTDOWN_UNDEPLOY",
    28: "EPILOG_UNDEPLOY",
    29: "PROLOG_UNDEPLOY",
    30: "BOOT_UNDEPLOY",
    31: "HOTPLUG_PROLOG_POWEROFF",
    32: "HOTPLUG_EPILOG_POWEROFF",
    33: "BOOT_MIGRATE",
    34: "BOOT_FAILURE",
    35: "BOOT_MIGRATE_FAILURE",
    36: "PROLOG_MIGRATE_FAILURE",
    37: "PROLOG_FAILURE",
    38: "EPILOG_FAILURE",
    39: "EPILOG_STOP_FAILURE",
    40: "EPILOG_UNDEPLOY_FAILURE",
    41: "PROLOG_MIGRATE_POWEROFF",
    42: "PROLOG_MIGRATE_POWEROFF_FAILURE",
    43: "PROLOG_MIGRATE_SUSPEND",
    44: "PROLOG_MIGRATE_SUSPEND_FAILURE",
    45: "BOOT_UNDEPLOY_FAILURE",
    46: "BOOT_STOPPED_FAILURE",
    47: "PROLOG_RESUME_FAILURE",
    48: "PROLOG_UNDEPLOY_FAILURE",
    49: "DISK_SNAPSHOT_POWEROFF",
    50: "DISK_SNAPSHOT_REVERT_POWEROFF",
    51: "DISK_SNAPSHOT_DELETE_POWEROFF",
    52: "DISK_SNAPSHOT_SUSPENDED",
    53: "DISK_SNAPSHOT_REVERT_SUSPENDED",
    54: "DISK_SNAPSHOT_DELETE_SUSPENDED",
    55: "DISK_SNAPSHOT",
    56: "DISK_SNAPSHOT_DELETE",
    57: "PROLOG_MIGRATE_UNKNOWN",
    58: "PROLOG_MIGRATE_UNKNOWN_FAILURE",
    59: "DISK_RESIZE",
    60: "DISK_RESIZE_POWEROFF",
    61: "DISK_RESIZE_UNDEPLOYED",
}


def _get_state_str(state: int, lcm_state: int) -> str:
    if state == 3:
        return LCM_STATE_MAP.get(lcm_state, f"UNKNOWN({lcm_state})")
    return VM_STATE_MAP.get(state, f"UNKNOWN({state})")


def _state_emoji(state_str: str) -> str:
    mapping = {
        "RUNNING": "🟢",
        "POWEROFF": "🔴",
        "STOPPED": "🔴",
        "SUSPENDED": "🟡",
        "PENDING": "🟡",
        "HOLD": "🟡",
        "DONE": "⚫",
        "BOOT": "🟡",
        "PROLOG": "🟡",
        "EPILOG": "🟡",
        "SHUTDOWN": "🟡",
        "SHUTDOWN_POWEROFF": "🟡",
        "INIT": "🟡",
        "LCM_INIT": "🟡",
        "UNDEPLOYED": "⚫",
        "FAILED": "🔴",
    }
    return mapping.get(state_str, "⚪")


def format_size(mb_str: str, compact: bool = False) -> str:
    if not mb_str or mb_str == "N/A":
        return "N/A"
    try:
        mb = int(mb_str)
    except ValueError:
        return mb_str
    if mb >= 1024:
        gb = mb / 1024
        return f"{gb:.0f} GB" if (compact or gb == int(gb)) else f"{gb:.1f} GB"
    return f"{mb} MB"


class OneClient:
    def __init__(self):
        self._server = xmlrpc.client.ServerProxy(ONE_XMLRPC)
        self._auth = f"{ONE_USERNAME}:{ONE_PASSWORD}"

    def _call(self, method: str, *args):
        func = self._server
        for part in method.split("."):
            func = getattr(func, part)
        result = func(self._auth, *args)
        if not result[0]:
            raise Exception(f"OpenNebula error: {result[1]}")
        return result[1]

    async def _acall(self, method: str, *args):
        return await asyncio.to_thread(self._call, method, *args)

    # ── Templates ──────────────────────────────────────────────

    async def template_pool(self) -> list[dict]:
        xml_str = await self._acall("one.templatepool.info", -2, -1, -1)
        root = ET.fromstring(xml_str)
        return [self._parse_template(t) for t in root.findall("VMTEMPLATE")]

    async def template_info(self, tid: int) -> dict:
        xml_str = await self._acall("one.template.info", tid, False)
        return self._parse_template(ET.fromstring(xml_str))

    @staticmethod
    def _parse_template(el: ET.Element) -> dict:
        return {
            "id": el.findtext("ID", ""),
            "name": el.findtext("NAME", ""),
            "cpu": el.findtext("TEMPLATE/CPU", "1"),
            "vcpu": el.findtext("TEMPLATE/VCPU", "1"),
            "memory": el.findtext("TEMPLATE/MEMORY", "1024"),
            "disk_size": el.findtext("TEMPLATE/DISK/SIZE", "N/A"),
            "logo": el.findtext("TEMPLATE/LOGO", ""),
        }

    # ── Instantiate ────────────────────────────────────────────

    async def instantiate(
        self,
        tid: int,
        name: str,
        extra_template: str = "",
        on_hold: bool = False,
        persistent: bool = False,
    ) -> int:
        vm_id = await self._acall(
            "one.template.instantiate", tid, name, on_hold, extra_template, persistent
        )
        return int(vm_id)

    # ── VMs ────────────────────────────────────────────────────

    async def vm_pool(self) -> list[dict]:
        xml_str = await self._acall("one.vmpool.info", -2, -1, -1, -1)
        root = ET.fromstring(xml_str)
        vms = [self._parse_vm(v) for v in root.findall("VM")]
        return [v for v in vms if v["state_str"] != "DONE"]

    async def vm_info(self, vid: int) -> dict:
        xml_str = await self._acall("one.vm.info", vid)
        return self._parse_vm(ET.fromstring(xml_str))

    async def vm_action(self, action: str, vid: int) -> int:
        return await self._acall("one.vm.action", action, vid)

    @staticmethod
    def _parse_vm(el: ET.Element) -> dict:
        state = int(el.findtext("STATE", "0"))
        lcm = int(el.findtext("LCM_STATE", "0"))
        state_str = _get_state_str(state, lcm)

        ips: list[str] = []
        for nic in el.findall("TEMPLATE/NIC"):
            ip = nic.findtext("IP")
            if ip:
                ips.append(ip)

        primary_ip = (
            ips[0]
            if ips
            else el.findtext("MONITORING/GUEST_IP", "N/A")
        )

        vcpu = el.findtext("TEMPLATE/VCPU") or el.findtext("TEMPLATE/CPU", "N/A")

        return {
            "id": el.findtext("ID", ""),
            "name": el.findtext("NAME", ""),
            "state": state,
            "lcm_state": lcm,
            "state_str": state_str,
            "state_emoji": _state_emoji(state_str),
            "cpu": el.findtext("TEMPLATE/CPU", "N/A"),
            "vcpu": vcpu,
            "memory": el.findtext("TEMPLATE/MEMORY", "N/A"),
            "disk_size": el.findtext("TEMPLATE/DISK/SIZE", "N/A"),
            "ip": primary_ip,
            "ips": ips or [primary_ip],
        }


one = OneClient()
