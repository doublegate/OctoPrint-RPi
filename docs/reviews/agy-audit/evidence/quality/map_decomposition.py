#!/usr/bin/env python3
"""Map exact decomposition modules for web/__init__.py, static/ankersrv.js, mqtt.py, and timelapse.py."""

from __future__ import annotations

import ast
import json
import re
from collections import defaultdict
from pathlib import Path

WT = Path(
    "<scratch>/"
    "8617623e-6e32-4540-b5b4-d4b7c5aaae9d/scratchpad/agy-audit-wt"
)
SCRATCH = Path(
    "<scratch>/"
    "8617623e-6e32-4540-b5b4-d4b7c5aaae9d/scratchpad/agy-scratch/vp5"
)


def map_web_init():
    src = (WT / "web/__init__.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    total_lines = len(src.splitlines())

    # Categorize every top-level AST node into a proposed target module
    def classify(node: ast.AST) -> str:
        ln = node.lineno
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            return "web/__init__.py (app factory / core wiring)"
        if isinstance(node, ast.ClassDef):
            if node.name in ("_AccessLogNoiseFilter", "_ConsoleLogBuffer", "_ConsoleLogFormatter", "_ConsoleLogBufferHandler", "_PrinterAlertBuffer"):
                return "web/logging_buffers.py"
            if node.name == "_FilamentSwapCancelled":
                return "web/filament_swap.py"
            return "web/__init__.py (app factory / core wiring)"
        if isinstance(node, ast.If):
            # Line 5839: if os.getenv("ANKERCTL_DEV_MODE", ...):
            if ln >= 5835:
                return "web/routes/debug.py"
            if 620 <= ln <= 630:
                return "web/auth.py"
            return "web/__init__.py (app factory / core wiring)"
        if isinstance(node, ast.FunctionDef):
            name = node.name
            decos = [ast.unparse(d) for d in node.decorator_list]
            djoin = " ".join(decos)
            # Logging & alert buffers
            if name in ("_configure_access_log_noise", "_get_console_log_buffer", "_get_printer_alert_buffer", "_record_printer_alert", "app_api_console_logs", "app_api_printer_alerts"):
                if "app.get" in djoin:
                    return "web/routes/debug.py" if "console" in name else "web/routes/printer.py"
                return "web/logging_buffers.py"
            # Auth & security middleware
            if name in ("_mark_session_authenticated", "_api_key_fingerprint", "_session_is_authenticated", "_validate_ws_auth", "add_security_headers", "_require_printer_for_control", "_block_unsupported_device", "_safe_same_site_redirect_target", "_check_api_key"):
                return "web/auth.py"
            # Service registry & printer routing helpers
            if name in (
                "_default_pppp_probe_state", "_env_int", "_active_printer", "_requested_printer_index",
                "_printer_video_supported", "_printer_is_unsupported", "_get_pppp_probe_state",
                "_build_runtime_state_payload", "_service_printer_index", "mqtt_service_name",
                "_mqtt_service_candidates", "video_service_name", "_video_service_candidates",
                "pppp_service_name", "_pppp_service_candidates", "borrow_mqtt", "borrow_pppp",
                "stream_mqtt", "get_mqtt_service", "borrow_videoqueue", "stream_videoqueue",
                "get_video_service", "get_pppp_service", "_send_pppp_light_state",
                "_await_pppp_connected", "_call_videoqueue_light_state",
                "_send_light_via_videoqueue_session", "set_printer_light_state",
                "resolve_video_service_name", "resolve_pppp_service_name", "iter_mqtt_services",
                "_stop_switchable_services", "_printer_sn", "_disconnect_mqtt_client",
                "_maybe_start_pppp_probe", "_pppp_probe_interval", "register_services",
            ):
                return "web/services_registry.py"
            # Filament swap state machine & helpers
            if ("filament" in name or "hotend" in name or name in ("_format_extrusion_mm", "_open_file_with_default_app")) and not any(x in djoin for x in ("app.get", "app.post", "app.put", "app.delete")):
                return "web/filament_swap.py"
            # Z-offset & printer report/bed-level helpers
            if name in (
                "_z_offset_steps_to_mm", "_z_offset_mm_to_steps", "_format_signed_mm",
                "_serialize_z_offset_state", "_parse_z_offset_mm", "_set_printer_z_offset",
                "_gcode_unsafe_while_printing", "_read_bed_leveling_grid",
                "_clean_printer_report_output", "_collect_printer_gcode_output",
                "_read_printer_report", "_extract_report_commands", "_build_command_group",
                "_read_printer_settings_summary",
            ):
                return "web/printer_ops.py"
            # Camera / ffmpeg helpers
            if name in (
                "_ffmpeg_path", "_ffmpeg_available", "_video_has_recent_frame",
                "_resolve_camera_settings", "_camera_feature_available",
                "_local_web_host_port", "_validate_selected_printer_camera",
                "_capture_selected_camera_snapshot_temp", "_prewarm_video_service",
                "_enrich_camera_integration",
            ):
                return "web/camera.py (merge existing)"
            # File storage/preview helpers
            if name in ("_probe_printer_storage_files", "_validate_printer_storage_path", "_fetch_remote_image", "_proxy_preview_image_response"):
                return "web/routes/files.py"
            # Settings / notification / launcher helpers
            if name in ("_deep_update", "_resolve_notifications", "_resolve_apprise", "_build_windows_launcher_bat"):
                return "web/routes/settings.py"
            if name in ("_queue_post_reload_flash", "_config_import_status_message"):
                return "web/routes/config.py"
            # WebSocket routes
            if "sock.route" in djoin:
                return "web/routes/ws.py"
            # HTTP routes by prefix
            if "/api/filaments" in djoin:
                return "web/routes/filaments.py"
            if "/api/timelapse" in djoin:
                return "web/routes/timelapse.py"
            if "/api/history" in djoin:
                return "web/routes/history.py"
            if "/api/camera" in djoin or "/api/snapshot" in djoin or "'/video'" in djoin or '"/video"' in djoin:
                return "web/routes/camera.py"
            if "/api/files" in djoin:
                return "web/routes/files.py"
            if "/api/printer/" in djoin or "/api/mqtt/reconnect" in djoin:
                return "web/routes/printer.py"
            if "/api/settings/" in djoin or "/api/notifications/" in djoin:
                return "web/routes/settings.py"
            if "/api/ankerctl/" in djoin or "/api/printers" in djoin or "/api/version" in djoin or "/api/health" in djoin or "app.get('/')" in djoin or 'app.get("/")' in djoin:
                return "web/routes/config.py"
            if name in ("_configure_request_limits", "webserver"):
                return "web/__init__.py (app factory / core wiring)"
            return f"UNCLASSIFIED:{name}"
        if isinstance(node, ast.Assign):
            targets = [ast.unparse(t) for t in node.targets]
            t0 = targets[0]
            if t0.startswith("FILAMENT_") or t0.startswith("_FILAMENT_"):
                return "web/filament_swap.py"
            if t0.startswith(("Z_OFFSET_", "GCODE_CONSOLE_", "_UNSAFE_GCODE", "_PRINTER_REPORT", "_SUMMARY_COMMAND")):
                return "web/printer_ops.py"
            if t0 in ("_PROTECTED_GET_PATHS", "_PRINTER_CONTROL_PREFIXES") or "SESSION_COOKIE" in t0:
                return "web/auth.py"
            if t0.startswith(("SNAPSHOT_", "PRINTERS_WITHOUT_CAMERA")):
                return "web/camera.py (merge existing)"
            if t0.startswith(("MQTT_SERVICE", "LEGACY_", "VIDEO_SERVICE", "PPPP_SERVICE", "UNSUPPORTED_PRINTERS", "VIDEO_STREAM", "MQTT_STREAM", "UPLOAD_STREAM")):
                return "web/services_registry.py"
            return "web/__init__.py (app factory / core wiring)"
        return "web/__init__.py (app factory / core wiring)"

    by_mod = defaultdict(lambda: {"nodes": 0, "loc": 0, "routes": 0, "funcs": [], "classes": []})
    for node in tree.body:
        mod = classify(node)
        loc = (node.end_lineno - node.lineno + 1) if hasattr(node, "end_lineno") else 1
        by_mod[mod]["nodes"] += 1
        by_mod[mod]["loc"] += loc
        if isinstance(node, ast.FunctionDef):
            by_mod[mod]["funcs"].append(node.name)
            decos = " ".join(ast.unparse(d) for d in node.decorator_list)
            if any(p in decos for p in ("app.get(", "app.post(", "app.put(", "app.delete(", "sock.route(")):
                by_mod[mod]["routes"] += 1
        elif isinstance(node, ast.ClassDef):
            by_mod[mod]["classes"].append(node.name)
        elif isinstance(node, ast.If) and mod == "web/routes/debug.py":
            # Count nested debug routes
            for sub in ast.walk(node):
                if isinstance(sub, ast.FunctionDef):
                    by_mod[mod]["funcs"].append(sub.name)
                    by_mod[mod]["routes"] += 1

    print(f"=== web/__init__.py ({total_lines} LOC) DECOMPOSITION MAP ===")
    sum_loc = 0
    sum_routes = 0
    for mod, info in sorted(by_mod.items(), key=lambda kv: -kv[1]["loc"]):
        sum_loc += info["loc"]
        sum_routes += info["routes"]
        print(f"  {mod:46s} | ~{info['loc']:4d} LOC | {len(info['funcs']):2d} funcs | {info['routes']:2d} routes | classes={info['classes']}")
    print(f"  SUM OF AST NODE LOC: {sum_loc} / {total_lines} (diff = {total_lines - sum_loc} blank/comment/docstring lines)")
    print(f"  TOTAL ROUTES ACCOUNTED FOR: {sum_routes}")


def map_mqtt_and_timelapse():
    for relp in ("web/service/mqtt.py", "web/service/timelapse.py"):
        src = (WT / relp).read_text(encoding="utf-8")
        tree = ast.parse(src)
        print(f"\n=== ALL METHODS IN {relp} ({len(src.splitlines())} LOC) ===")
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name in ("MqttQueue", "TimelapseService"):
                for m in node.body:
                    if isinstance(m, ast.FunctionDef):
                        loc = m.end_lineno - m.lineno + 1
                        print(f"  L{m.lineno:4d}-L{m.end_lineno:4d} ({loc:3d} LOC) {m.name}")


def map_js_regions():
    lines = (WT / "static/ankersrv.js").read_text(encoding="utf-8").splitlines()
    print(f"\n=== static/ankersrv.js ({len(lines)} LOC) REGION BOUNDARIES ===")
    markers = []
    for i, l in enumerate(lines, 1):
        s = l.strip()
        if re.match(r"^(//\s*[-=]{4,}|/\*\*|\$\(['\"]#[\w-]+['\"]\)\.on\(|const\s+\w+Form\s*=|if\s*\(\$\(['\"]#[\w-]+['\"]\)\.length\))", s):
            if len(l) - len(l.lstrip()) <= 8:
                nxt = lines[i].strip() if i < len(lines) and s.startswith(("/**", "// ---")) else ""
                markers.append((i, f"{s[:75]} {nxt[:50]}".strip()))
    for i, txt in markers:
        print(f"  L{i:4d}: {txt}")


if __name__ == "__main__":
    map_web_init()
    map_mqtt_and_timelapse()
    map_js_regions()
