"""Task 4: Protocol Encode/Decode & Transfer Hot Paths (libflagship + cli.util)."""

import gc
import hashlib
import json
import logging
import multiprocessing
import os
import statistics
import struct
import sys
import threading
import time
import tracemalloc
from collections import deque
from pathlib import Path

SCRATCH_VP4 = Path(__file__).resolve().parent
WT = Path("<scratch>/agy-audit-wt")
sys.path.insert(0, str(WT))
sys.path.insert(0, str(SCRATCH_VP4))

from bench_helpers import make_synthetic_gcode, read_proc_status_kb
import cli.util
from libflagship.mqtt import MqttMsg, MqttPktType
from libflagship.megajank import mqtt_aes_decrypt, mqtt_aes_encrypt, xor_bytes
from libflagship.pppp import Aabb, FileTransfer, Message, P2PCmdType, PktAlive, PktDrw, PktDrwAck, Xzyh
from libflagship.ppppapi import AnkerPPPPBaseApi, Channel, FileUploadInfo, PPPPState, Wire
from libflagship.util import ppcs_crc16


def bench_loop(fn, iters: int, warmup: int = 50):
    for _ in range(warmup):
        fn()
    t0 = time.perf_counter()
    for _ in range(iters):
        fn()
    dt = time.perf_counter() - t0
    us_per_op = (dt / iters) * 1e6
    ops_per_sec = iters / dt
    return {
        "iters": iters,
        "total_ms": round(dt * 1000, 3),
        "us_per_op": round(us_per_op, 3),
        "ops_per_sec": round(ops_per_sec, 1),
    }


def bench_pppp_packets():
    payload_1k = os.urandom(1024)
    drw = PktDrw(chan=1, index=42, data=payload_1k)
    drw_raw = drw.pack()

    ack = PktDrwAck(chan=1, count=1, acks=[42])
    ack_raw = ack.pack()

    alive = PktAlive()
    alive_raw = alive.pack()

    xzyh = Xzyh(cmd=P2PCmdType.APP_CMD_VIDEO_FRAME, len=len(payload_1k), unk0=0, unk1=0, chan=1, sign_code=0, unk3=0, dev_type=0, data=payload_1k)
    xzyh_raw = xzyh.pack()

    block_32k = os.urandom(32768)
    aabb = Aabb(frametype=FileTransfer.DATA, sn=0, pos=0, len=len(block_32k))
    aabb_raw = aabb.pack_with_crc(block_32k)

    # Compare ppcs_crc16 (calls mkCrcFun every time!) vs precompiled crc16
    import crcmod
    precompiled_crc16 = crcmod.mkCrcFun(0x11021, rev=False, initCrc=0x0000, xorOut=0x0000)

    # Measure AnkerPPPPBaseApi.send() re-parse + f-string overhead when logging is at WARNING
    logging.getLogger().setLevel(logging.WARNING)
    class NullSock:
        def sendto(self, data, addr):
            return len(data)
    api = AnkerPPPPBaseApi(NullSock(), duid=None, addr=("127.0.0.1", 32108))
    api.state = PPPPState.Connected

    def send_current():
        api.send(drw)

    def send_without_reparse():
        resp = drw.pack()
        api.sock.sendto(resp, api.addr)

    return {
        "PktDrw_1KB_pack": bench_loop(lambda: drw.pack(), 20000),
        "PktDrw_1KB_parse": bench_loop(lambda: Message.parse(drw_raw), 20000),
        "PktDrwAck_pack": bench_loop(lambda: ack.pack(), 20000),
        "PktDrwAck_parse": bench_loop(lambda: Message.parse(ack_raw), 20000),
        "PktAlive_pack": bench_loop(lambda: alive.pack(), 20000),
        "PktAlive_parse": bench_loop(lambda: Message.parse(alive_raw), 20000),
        "Xzyh_1KB_pack": bench_loop(lambda: xzyh.pack(), 20000),
        "Xzyh_1KB_parse": bench_loop(lambda: Xzyh.parse(xzyh_raw), 20000),
        "Aabb_32KB_pack_with_crc": bench_loop(lambda: aabb.pack_with_crc(block_32k), 1000, warmup=10),
        "Aabb_32KB_parse_with_crc": bench_loop(lambda: Aabb.parse_with_crc(aabb_raw), 1000, warmup=10),
        "ppcs_crc16_32KB_current": bench_loop(lambda: ppcs_crc16(block_32k), 1000, warmup=10),
        "ppcs_crc16_32KB_precompiled": bench_loop(lambda: struct.pack("<H", precompiled_crc16(block_32k)), 1000, warmup=10),
        "AnkerPPPPBaseApi_send_1KB_current_WARNING_lvl": bench_loop(send_current, 10000),
        "AnkerPPPPBaseApi_send_1KB_no_reparse": bench_loop(send_without_reparse, 10000),
        "AnkerPPPPBaseApi_send_DRW_ACK_current_WARNING_lvl": bench_loop(lambda: api.send(ack), 10000),
    }


def bench_wire_throughput():
    """Measure Wire (bytearray + Condition) vs multiprocessing.Pipe vs deque on 10,000 x 1 KB chunks."""
    n_chunks = 10000
    chunk = b"X" * 1024

    # 1. Production Wire (two threads: producer + consumer, simulating 10,000 1KB DRW packets)
    wire = Wire()
    cpu_t0 = time.process_time()
    wall_t0 = time.perf_counter()

    def prod_wire():
        for _ in range(n_chunks):
            wire.write(chunk)

    def cons_wire():
        for _ in range(n_chunks):
            d = wire.read(1024, timeout=5.0)
            assert len(d) == 1024

    tp = threading.Thread(target=prod_wire)
    tc = threading.Thread(target=cons_wire)
    tp.start()
    tc.start()
    tp.join()
    tc.join()
    wire_wall = time.perf_counter() - wall_t0
    wire_cpu = time.process_time() - cpu_t0

    # 2. Wire under backlog (write 10,000 chunks first -> 10 MB bytearray, then read 1 KB at a time -> tests del buf[:1024] O(N^2)!)
    wire_bl = Wire()
    for _ in range(n_chunks):
        wire_bl.write(chunk)
    t0 = time.perf_counter()
    for _ in range(n_chunks):
        wire_bl.read(1024, timeout=1.0)
    wire_backlog_wall = time.perf_counter() - t0

    # 3. multiprocessing.Pipe (what older upstream used before Wire was rewritten to bytearray)
    r_conn, w_conn = multiprocessing.Pipe(duplex=False)
    cpu_t0 = time.process_time()
    wall_t0 = time.perf_counter()

    def prod_pipe():
        for _ in range(n_chunks):
            w_conn.send_bytes(chunk)

    def cons_pipe():
        for _ in range(n_chunks):
            d = r_conn.recv_bytes()
            assert len(d) == 1024

    tp = threading.Thread(target=prod_pipe)
    tc = threading.Thread(target=cons_pipe)
    tp.start()
    tc.start()
    tp.join()
    tc.join()
    pipe_wall = time.perf_counter() - wall_t0
    pipe_cpu = time.process_time() - cpu_t0
    r_conn.close()
    w_conn.close()

    # 4. Simulated 1,500 chunks/sec (720p H.264 stream) CPU% over 3,000 chunks (2 seconds real-time)
    # Using batches of 15 chunks every 10ms to avoid sleep jitter dominating
    wire_rt = Wire()
    stop_ev = threading.Event()
    received = [0]

    def cons_rt():
        while received[0] < 3000:
            d = wire_rt.read(1024, timeout=1.0)
            if d:
                received[0] += 1

    tc = threading.Thread(target=cons_rt)
    tc.start()
    cpu0 = time.process_time()
    w0 = time.perf_counter()
    for batch in range(200):  # 200 * 15 = 3000 chunks over 2.0s
        for _ in range(15):
            wire_rt.write(chunk)
        target = w0 + (batch + 1) * 0.01
        rem = target - time.perf_counter()
        if rem > 0:
            time.sleep(rem)
    tc.join()
    rt_wall = time.perf_counter() - w0
    rt_cpu = time.process_time() - cpu0

    return {
        "n_chunks": n_chunks,
        "chunk_bytes": 1024,
        "wire_bytearray_concurrent": {
            "wall_ms": round(wire_wall * 1000, 2),
            "cpu_ms": round(wire_cpu * 1000, 2),
            "us_per_chunk": round((wire_wall / n_chunks) * 1e6, 2),
            "chunks_per_sec": round(n_chunks / wire_wall, 1),
            "throughput_mib_s": round((n_chunks / 1024) / wire_wall, 1),
        },
        "wire_bytearray_10mb_backlog_drain": {
            "wall_ms": round(wire_backlog_wall * 1000, 2),
            "us_per_chunk": round((wire_backlog_wall / n_chunks) * 1e6, 2),
        },
        "multiprocessing_pipe_concurrent": {
            "wall_ms": round(pipe_wall * 1000, 2),
            "cpu_ms": round(pipe_cpu * 1000, 2),
            "us_per_chunk": round((pipe_wall / n_chunks) * 1e6, 2),
            "chunks_per_sec": round(n_chunks / pipe_wall, 1),
            "throughput_mib_s": round((n_chunks / 1024) / pipe_wall, 1),
        },
        "wire_realtime_1500_chunks_sec_2s": {
            "chunks": 3000,
            "wall_s": round(rt_wall, 3),
            "cpu_ms": round(rt_cpu * 1000, 2),
            "cpu_pct_x86": round((rt_cpu / rt_wall) * 100, 2),
        },
    }


def bench_channel_and_upload_payloads():
    results = {}
    for mb in (10, 50):
        payload = os.urandom(mb * 1024 * 1024)
        gc.collect()

        # 1. FileUploadInfo.from_data
        tracemalloc.start()
        tracemalloc.reset_peak()
        rss0 = read_proc_status_kb()["VmRSS"]
        t0 = time.perf_counter()
        fui = FileUploadInfo.from_data(payload, f"test_{mb}mb.gcode", "bench", "uid", "mid")
        fui_ms = (time.perf_counter() - t0) * 1000
        _, fui_peak = tracemalloc.get_traced_memory()
        rss1 = read_proc_status_kb()["VmRSS"]
        tracemalloc.stop()

        # 2. cli.util.split_chunks(payload, 32768) — called by cli/pppp.py:340!
        gc.collect()
        tracemalloc.start()
        tracemalloc.reset_peak()
        rss_sc0 = read_proc_status_kb()["VmRSS"]
        t0 = time.perf_counter()
        chunks = cli.util.split_chunks(payload, 32768)
        sc_ms = (time.perf_counter() - t0) * 1000
        _, sc_peak = tracemalloc.get_traced_memory()
        rss_sc1 = read_proc_status_kb()["VmRSS"]
        tracemalloc.stop()
        n_sc = len(chunks)
        del chunks
        gc.collect()

        # 3. Channel.write(payload, block=False) + draining backlog via Channel.poll()
        ch = Channel(index=1)
        tracemalloc.start()
        tracemalloc.reset_peak()
        rss_cw0 = read_proc_status_kb()["VmRSS"]
        t0 = time.perf_counter()
        ch.write(payload, block=False)
        cw_ms = (time.perf_counter() - t0) * 1000
        _, cw_peak = tracemalloc.get_traced_memory()
        rss_cw1 = read_proc_status_kb()["VmRSS"]
        n_pkts = len(ch.backlog)

        # Drain entire backlog via poll() + rx_ack() (measures backlog.pop(0) O(N^2)!)
        t0 = time.perf_counter()
        polls = 0
        while ch.backlog or ch.txqueue:
            pkts = ch.poll()
            polls += 1
            if pkts:
                ch.rx_ack([p.index for p in pkts])
            else:
                # clear any non-expired txqueue items
                ch.rx_ack([tx[1] for tx in ch.txqueue])
        drain_ms = (time.perf_counter() - t0) * 1000
        tracemalloc.stop()

        results[f"{mb}mb"] = {
            "payload_bytes": len(payload),
            "FileUploadInfo_from_data": {
                "ms": round(fui_ms, 2),
                "throughput_mib_s": round(mb / (fui_ms / 1000), 1),
                "traced_peak_mib": round(fui_peak / 1048576, 2),
                "rss_delta_mib": round((rss1 - rss0) / 1024, 2),
            },
            "cli_util_split_chunks_32k": {
                "chunks": n_sc,
                "ms": round(sc_ms, 2),
                "traced_peak_mib": round(sc_peak / 1048576, 2),
                "rss_delta_mib": round((rss_sc1 - rss_sc0) / 1024, 2),
            },
            "Channel_write_nonblock": {
                "packets_1kb": n_pkts,
                "ms": round(cw_ms, 2),
                "traced_peak_mib": round(cw_peak / 1048576, 2),
                "rss_delta_mib": round((rss_cw1 - rss_cw0) / 1024, 2),
            },
            "Channel_poll_drain_all": {
                "polls": polls,
                "ms": round(drain_ms, 2),
                "us_per_packet": round((drain_ms * 1000) / n_pkts, 2),
            },
        }
        del payload, ch
        gc.collect()
    return results


def bench_mqtt():
    key = bytes(range(16))
    guid = "a1b2c3d4-e5f6-4789-8012-3456789abcde"
    telemetry = json.dumps({
        "commandType": 1001,
        "progress": 4250,
        "time": 12450,
        "totalTime": 9180,
        "name": "Voron_StealthBurner_MainBody_PLA_4h44m.gcode",
        "task_id": "20261128120000123456",
        "currentTemp": 21500,
        "targetTemp": 21500,
    }).encode("utf-8")

    msg = MqttMsg(
        size=0,
        m3=5, m4=1, m5=2, m6=5, m7=ord("F"),
        packet_type=MqttPktType.Single,
        packet_num=1,
        time=1795860000,
        device_guid=guid,
        padding=b"\x00" * 11,
        data=telemetry,
    )
    packed = msg.pack(key=key)
    encrypted_only = mqtt_aes_encrypt(telemetry, key)

    return {
        "payload_bytes": len(telemetry),
        "packed_bytes": len(packed),
        "MqttMsg_pack_1000": bench_loop(lambda: msg.pack(key=key), 1000, warmup=20),
        "MqttMsg_parse_1000": bench_loop(lambda: MqttMsg.parse(packed, key=key), 1000, warmup=20),
        "mqtt_aes_encrypt_1000": bench_loop(lambda: mqtt_aes_encrypt(telemetry, key), 1000, warmup=20),
        "mqtt_aes_decrypt_1000": bench_loop(lambda: mqtt_aes_decrypt(encrypted_only, key), 1000, warmup=20),
        "xor_bytes_python_1000": bench_loop(lambda: xor_bytes(packed), 1000, warmup=20),
    }


def bench_gcode_processing():
    out = {}
    for label, footer_meta, has_layer_hdr in [
        ("25mb_orca_footer_meta", True, True),
        ("25mb_prusa_no_layer_hdr", True, False),
    ]:
        data = make_synthetic_gcode(25.0, footer_metadata=footer_meta, include_thumbnail=True)
        if not has_layer_hdr:
            data = data.replace(b"; total layer number: 420\n", b"").replace(b";LAYER_COUNT:420\n", b"")

        case = {"size_mib": round(len(data) / 1048576, 2), "lines": data.count(b"\n")}
        for name, fn in [
            ("patch_gcode_time", lambda: cli.util.patch_gcode_time(data)),
            ("extract_layer_count", lambda: cli.util.extract_layer_count(data)),
            ("extract_filament_info", lambda: cli.util.extract_filament_info(data)),
            ("extract_gcode_thumbnail", lambda: cli.util.extract_gcode_thumbnail(data)),
        ]:
            gc.collect()
            tracemalloc.start()
            tracemalloc.reset_peak()
            rss0 = read_proc_status_kb()["VmRSS"]
            t0 = time.perf_counter()
            res = fn()
            dt_ms = (time.perf_counter() - t0) * 1000
            _, pk = tracemalloc.get_traced_memory()
            rss1 = read_proc_status_kb()["VmRSS"]
            tracemalloc.stop()
            case[name] = {
                "ms": round(dt_ms, 2),
                "traced_peak_mib": round(pk / 1048576, 2),
                "rss_delta_mib": round((rss1 - rss0) / 1024, 2),
                "result_summary": (
                    f"bytes({len(res)})" if isinstance(res, bytes) else repr(res)
                ),
            }
            del res
            gc.collect()
        out[label] = case
        del data
        gc.collect()
    return out


def main():
    results = {}
    print("Benchmarking PPPP packets...", flush=True)
    results["pppp_packets"] = bench_pppp_packets()
    print("Benchmarking Wire throughput...", flush=True)
    results["wire"] = bench_wire_throughput()
    print("Benchmarking Channel / split_chunks / FileUploadInfo (10MB & 50MB)...", flush=True)
    results["transfer_payloads"] = bench_channel_and_upload_payloads()
    print("Benchmarking MQTT pack/parse...", flush=True)
    results["mqtt"] = bench_mqtt()
    print("Benchmarking 25MB GCode processing...", flush=True)
    results["gcode_25mb"] = bench_gcode_processing()

    out_path = SCRATCH_VP4 / "protocol_results.json"
    out_path.write_text(json.dumps(results, indent=2))
    print(f"Saved {out_path}")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
