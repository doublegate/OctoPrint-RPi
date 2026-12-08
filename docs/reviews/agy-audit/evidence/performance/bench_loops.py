"""Task 6: Measure Service idle wakeups, PPPPService loop behavior (idle vs burst vs non-blocking),
and AnkerPPPPAsyncApi.poll() channel-poll overhead using local loopback UDP sockets only."""

import json
import logging
import socket
import sys
import threading
import time
from pathlib import Path

SCRATCH_VP4 = Path(__file__).resolve().parent
WT = Path("<scratch>/agy-audit-wt")
sys.path.insert(0, str(WT))
sys.path.insert(0, str(SCRATCH_VP4))

logging.getLogger().setLevel(logging.WARNING)

from libflagship.pppp import Duid, PktDrw, PktAlive
from libflagship.ppppapi import AnkerPPPPAsyncApi, PPPPState
from web.lib.service import Service, RunState
from web.service.pppp import PPPPService


def bench_stopped_service_wakeups():
    """Measure how many times stopped Service threads wake up in 2.0s (Service.run idle(timeout=0.1))."""
    wakeups = []

    class InstrumentedService(Service):
        def __init__(self):
            self.idle_calls = 0
            super().__init__()

        def idle(self, timeout=None):
            self.idle_calls += 1
            super().idle(timeout=timeout)

    svcs = [InstrumentedService() for _ in range(4)]  # 1-printer typical: mqtt, pppp, video, filetransfer
    time.sleep(0.1)
    for s in svcs:
        s.idle_calls = 0
    cpu0 = time.process_time()
    t0 = time.perf_counter()
    time.sleep(2.0)
    wall = time.perf_counter() - t0
    cpu = time.process_time() - cpu0
    counts = [s.idle_calls for s in svcs]
    for s in svcs:
        s.shutdown()

    return {
        "num_stopped_services": len(svcs),
        "wall_s": round(wall, 3),
        "wakeups_per_service": counts,
        "total_wakeups_per_sec": round(sum(counts) / wall, 1),
        "cpu_ms_over_window": round(cpu * 1000, 2),
    }


def bench_pppp_service_idle_and_burst():
    """Measure PPPPService.worker_run() behavior with loopback UDP sockets:
    1) Normal blocking socket with timeout=0.1 (idle)
    2) Non-blocking socket (setblocking(False) -> timeout=0.0) with _min_iteration_sec=0.0 (busy-wait check!)
    3) Burst of 1,500 1KB DRW packets/sec over loopback (measures CPU% of PPPPService + AnkerPPPPAsyncApi.poll!)
    """
    results = {}

    # Case 1: Idle PPPPService with normal UDP socket (timeout=None default)
    sock_rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock_rx.bind(("127.0.0.1", 0))
    rx_port = sock_rx.getsockname()[1]

    sock_tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock_tx.bind(("127.0.0.1", 0))
    tx_port = sock_tx.getsockname()[1]

    api = AnkerPPPPAsyncApi(sock_rx, duid=Duid.from_string("EUPRAKM-100000-BENCH"), addr=("127.0.0.1", tx_port))
    api.state = PPPPState.Connected

    # Construct PPPPService without starting its thread yet so we can drive _attempt_run directly
    svc = object.__new__(PPPPService)
    svc.printer_index = 0
    svc.xzyh_handlers = []
    svc._handler_lock = threading.Lock()
    svc.wanted = True
    svc.running = True
    svc.state = RunState.Running
    svc._api = api
    svc._connected_since = None
    svc._connect_failure_count = 0

    iters = 0
    cpu0 = time.process_time()
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < 1.0:
        svc._attempt_run()
        iters += 1
    wall = time.perf_counter() - t0
    cpu = time.process_time() - cpu0
    results["idle_blocking_socket_1s"] = {
        "iterations": iters,
        "wall_s": round(wall, 3),
        "cpu_ms": round(cpu * 1000, 2),
        "cpu_pct_x86": round((cpu / wall) * 100, 2),
        "note": "api.poll(timeout=0.1) blocks in recvfrom(timeout=0.1), ~10 iter/s",
    }

    # Case 2: Active 1,500 pkt/s 1KB DRW stream over loopback for 2.0s (simulating 720p H.264 stream)
    # Receiver runs PPPPService._attempt_run() while sender sends 3000 DRW packets at ~1500/s
    # and drains ACKs on sock_tx so OS buffers don't stall.
    pkt_payload = b"V" * 1024
    raw_pkts = [PktDrw(chan=1, index=i & 0xFFFF, data=pkt_payload).pack() for i in range(3000)]

    stop_tx_drain = threading.Event()
    acks_seen = [0]

    def drain_acks():
        sock_tx.settimeout(0.05)
        while not stop_tx_drain.is_set():
            try:
                sock_tx.recvfrom(4096)
                acks_seen[0] += 1
            except (TimeoutError, socket.timeout, OSError):
                pass

    def send_stream():
        # Send 30 packets every 20ms -> 1500 pkts/sec
        w0 = time.perf_counter()
        for batch in range(100):
            base = batch * 30
            for j in range(30):
                sock_tx.sendto(raw_pkts[base + j], ("127.0.0.1", rx_port))
            target = w0 + (batch + 1) * 0.02
            rem = target - time.perf_counter()
            if rem > 0:
                time.sleep(rem)

    t_ack = threading.Thread(target=drain_acks, daemon=True)
    t_ack.start()
    t_send = threading.Thread(target=send_stream, daemon=True)

    # Reset channel 1 rx buffer & counter
    api.chans[1].rx.buf.clear()
    cpu0 = time.process_time()
    t0 = time.perf_counter()
    t_send.start()
    loop_iters = 0
    while t_send.is_alive() or (time.perf_counter() - t0 < 2.15):
        svc._attempt_run()
        # Drain channel 1 rx buffer so it doesn't grow unboundedly
        with api.chans[1].rx._cond:
            api.chans[1].rx.buf.clear()
        loop_iters += 1
        if not t_send.is_alive() and acks_seen[0] >= 2950:
            break
    wall = time.perf_counter() - t0
    cpu = time.process_time() - cpu0
    stop_tx_drain.set()
    t_send.join(timeout=2.0)
    t_ack.join(timeout=1.0)

    results["loopback_1500_drw_pkt_sec_2s"] = {
        "packets_sent": len(raw_pkts),
        "acks_received": acks_seen[0],
        "attempt_run_iters": loop_iters,
        "wall_s": round(wall, 3),
        "cpu_ms_total_process": round(cpu * 1000, 2),
        "cpu_pct_x86_single_core": round((cpu / wall) * 100, 2),
        "us_cpu_per_drw_pkt_incl_ack": round((cpu * 1e6) / max(1, acks_seen[0]), 2),
    }

    # Case 3: Pure single-thread breakdown: api.poll() cost on 10,000 buffered packets (no sleep)
    # vs cost of 8x ch.poll() inside api.poll()!
    ch_poll_t0 = time.perf_counter()
    for _ in range(10000):
        for ch in api.chans:
            ch.poll()
    ch_poll_dt = (time.perf_counter() - ch_poll_t0) * 1000
    results["eight_channel_poll_10000x"] = {
        "total_ms": round(ch_poll_dt, 2),
        "us_per_api_poll_call": round((ch_poll_dt * 1000) / 10000, 2),
    }

    sock_rx.close()
    sock_tx.close()
    return results


def main():
    results = {
        "stopped_service_wakeups": bench_stopped_service_wakeups(),
        "pppp_service_loops": bench_pppp_service_idle_and_burst(),
    }
    out_path = SCRATCH_VP4 / "loops_results.json"
    out_path.write_text(json.dumps(results, indent=2))
    print(f"Saved {out_path}")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
