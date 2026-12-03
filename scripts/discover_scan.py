#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["zeroconf"]
# ///
"""Check whether EcoFlow devices announce themselves over mDNS / DNS-SD.

EcoFlow's local API documentation says devices publish `_ecoflow._tcp.local.` with
the model and serial in the TXT records. The integration's README says the PowerOcean
doesn't announce anything. This script settles it. Run it on a machine on the same
network (same subnet) as the inverter, for example a MacBook:

    uv run scripts/discover_scan.py
    uv run scripts/discover_scan.py --timeout 30 --all

It needs nothing from the repository, and nothing is written to the inverter. With
--all it also lists every other mDNS service on the network, which shows whether
mDNS reaches you at all when the EcoFlow service is missing. Each device found is
probed on its announced Modbus TCP port.

On macOS, the first run may prompt to allow "Local Network" access for your terminal.
Allow it, or no mDNS traffic arrives.
"""

from __future__ import annotations

import argparse
import socket
import sys
import time

from zeroconf import ServiceBrowser, ServiceListener, Zeroconf

ECOFLOW_TYPE = "_ecoflow._tcp.local."
META_QUERY = "_services._dns-sd._udp.local."


class Collector(ServiceListener):
    """Resolve each announced service and print it once."""

    def __init__(self, zc: Zeroconf, probe: bool) -> None:
        self.zc = zc
        self.probe = probe
        self.seen: dict[str, dict] = {}

    def add_service(self, zc: Zeroconf, type_: str, name: str) -> None:
        info = zc.get_service_info(type_, name, timeout=3000)
        if info is None:
            print(f"  ? {name} announced but did not resolve")
            return
        txt = {
            k.decode(errors="replace"): (v or b"").decode(errors="replace")
            for k, v in info.properties.items()
        }
        addrs = info.parsed_addresses()
        self.seen[name] = {"type": type_, "addrs": addrs, "port": info.port, "txt": txt}
        print(f"  + {name}")
        print(f"      host:  {info.server}")
        print(f"      addr:  {', '.join(addrs) or '-'}  port: {info.port}")
        print(f"      txt:   {txt or '-'}")
        if self.probe and type_ == ECOFLOW_TYPE:
            for addr in addrs:
                if ":" not in addr:
                    result = probe_port(addr, info.port)
                    print(f"      modbus {addr}:{info.port}: {result}")

    def update_service(self, zc: Zeroconf, type_: str, name: str) -> None:
        pass

    def remove_service(self, zc: Zeroconf, type_: str, name: str) -> None:
        pass


def probe_port(host: str, port: int) -> str:
    try:
        with socket.create_connection((host, port), timeout=3):
            return "TCP port open"
    except OSError as err:
        return f"closed/unreachable ({err})"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--timeout", type=float, default=15, help="seconds to listen")
    parser.add_argument(
        "--all", action="store_true", help="also list every other mDNS service seen"
    )
    parser.add_argument(
        "--no-probe", action="store_true", help="skip the TCP connect to found devices"
    )
    args = parser.parse_args()

    zc = Zeroconf()
    collector = Collector(zc, probe=not args.no_probe)
    print(f"Browsing for {ECOFLOW_TYPE} for {args.timeout:g}s ...")
    browsers = [ServiceBrowser(zc, ECOFLOW_TYPE, collector)]

    other_types: set[str] = set()
    if args.all:
        # Ask which service types exist, then browse each to show mDNS traffic.
        class Types(ServiceListener):
            def add_service(self, zc, _type, name):
                if name not in other_types and name != ECOFLOW_TYPE:
                    other_types.add(name)
                    browsers.append(ServiceBrowser(zc, name, collector))

            def update_service(self, zc, type_, name):
                pass

            def remove_service(self, zc, type_, name):
                pass

        browsers.append(ServiceBrowser(zc, META_QUERY, Types()))

    try:
        time.sleep(args.timeout)
    except KeyboardInterrupt:
        pass
    finally:
        for b in browsers:
            b.cancel()
        zc.close()

    found = {n: s for n, s in collector.seen.items() if s["type"] == ECOFLOW_TYPE}
    print()
    if found:
        print(f"RESULT: {len(found)} EcoFlow device(s) discovered via mDNS.")
        for s in found.values():
            model = s["txt"].get("model", "?")
            serial = s["txt"].get("serial", "?")
            print(f"  {model} serial={serial} -> {s['addrs']}:{s['port']}")
        return 0
    print("RESULT: no EcoFlow mDNS service found.")
    if args.all:
        verdict = (
            "mDNS works on this network" if collector.seen else "no mDNS traffic at all"
        )
        print(f"  Other mDNS services seen: {len(collector.seen)} ({verdict}).")
    else:
        print("  Re-run with --all to check whether mDNS works on this network at all.")
    print(
        "  Check: same subnet/VLAN as the inverter, no client isolation, "
        "UDP 5353 allowed, and the inverter firmware is recent enough."
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
