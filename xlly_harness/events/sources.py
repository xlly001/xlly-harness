
import threading
import time
import subprocess
import shutil
import json
import os
from .. import logger
from .bus import bus, Event

_running = True
_threads = []


def _have(cmd):
    return shutil.which(cmd) is not None


def _battery_source(interval, cfg):
    threshold_low = cfg.get("battery_low", 20)
    threshold_high = cfg.get("battery_high", 80)
    last_zone = None

    while _running:
        try:
            pct, status = _get_battery()
            if pct is not None:
                zone = "low" if pct <= threshold_low else (
                    "high" if pct >= threshold_high else "mid")
                if zone != last_zone:
                    bus().publish(Event("battery.change", {
                        "percent": pct, "status": status, "zone": zone,
                    }, "battery"))
                    if zone == "low":
                        bus().publish(Event("battery.low",
                                            {"percent": pct}, "battery"))
                    elif zone == "high" and last_zone == "low":
                        bus().publish(Event("battery.recovered",
                                            {"percent": pct}, "battery"))
                    last_zone = zone
        except Exception as e:
            logger.log(f"battery source error: {e}")
        time.sleep(interval)


def _get_battery():
    if _have("termux-battery-status"):
        try:
            r = subprocess.run(["termux-battery-status"],
                               capture_output=True, text=True, timeout=5)
            d = json.loads(r.stdout)
            return d.get("percentage"), d.get("status")
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "events/sources:52")
    try:
        with open("/sys/class/power_supply/battery/capacity") as f:
            return int(f.read().strip()), "unknown"
    except Exception:
        return None, None


def _sms_source(interval, cfg):
    if not _have("termux-sms-list"):
        return
    last_id = None
    try:
        cur = _list_sms(1)
        if cur:
            last_id = cur[0].get("received") or cur[0].get("id")
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "events/sources:69")
    while _running:
        try:
            msgs = _list_sms(3)
            for m in msgs:
                mid = m.get("received") or m.get("id")
                if mid and mid != last_id:
                    bus().publish(Event("sms.received", {
                        "number": m.get("number"),
                        "body": (m.get("body") or "")[:200],
                        "received": m.get("received"),
                    }, "sms"))
                    last_id = mid
        except Exception as e:
            logger.log(f"sms source error: {e}")
        time.sleep(interval)


def _list_sms(limit):
    try:
        r = subprocess.run(["termux-sms-list", "-l", str(limit)],
                           capture_output=True, text=True, timeout=10)
        return json.loads(r.stdout) or []
    except Exception:
        return []


def _location_source(interval, cfg):
    if not _have("termux-location"):
        return
    last = None
    while _running:
        try:
            r = subprocess.run(["termux-location", "-p", "network"],
                               capture_output=True, text=True, timeout=20)
            d = json.loads(r.stdout)
            lat, lon = d.get("latitude"), d.get("longitude")
            if lat is None or lon is None:
                time.sleep(interval)
                continue
            if last:
                dist = _haversine(last[0], last[1], lat, lon)
                if dist >= 500:
                    bus().publish(Event("location.moved", {
                        "from": {"lat": last[0], "lon": last[1]},
                        "to": {"lat": lat, "lon": lon},
                        "distance_m": int(dist),
                    }, "location"))
                    last = (lat, lon)
            else:
                last = (lat, lon)
                bus().publish(Event("location.first",
                                    {"lat": lat, "lon": lon}, "location"))
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "events/sources:123")
        time.sleep(max(interval, 300))


def _haversine(lat1, lon1, lat2, lon2):
    import math
    R = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def _file_source(interval, cfg):
    watch = cfg.get("files", []) or []
    if not watch:
        return
    mtimes = {}
    for path in watch:
        p = os.path.expanduser(path)
        try:
            mtimes[p] = os.path.getmtime(p) if os.path.exists(p) else 0
        except Exception:
            mtimes[p] = 0
    while _running:
        for path in watch:
            p = os.path.expanduser(path)
            try:
                if os.path.exists(p):
                    mt = os.path.getmtime(p)
                    if mt != mtimes.get(p):
                        mtimes[p] = mt
                        bus().publish(Event("file.changed",
                                            {"path": p, "mtime": mt}, "file"))
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "events/sources:159")
        time.sleep(interval)


def start_all(cfg):
    if not cfg.get("enabled"):
        return
    sources = cfg.get("sources", {})
    interval = cfg.get("poll_interval", 30)
    if sources.get("battery", True) and _have("termux-battery-status"):
        _spawn(_battery_source, interval, sources.get("battery_cfg", {}))
    if sources.get("sms", False):
        _spawn(_sms_source, max(interval, 20), sources.get("sms_cfg", {}))
    if sources.get("location", False):
        _spawn(_location_source, sources.get("location_interval", 600),
               sources.get("location_cfg", {}))
    if sources.get("file", False):
        _spawn(_file_source, max(interval, 10), sources.get("file_cfg", {}))


def _spawn(fn, interval, cfg):
    t = threading.Thread(target=fn, args=(interval, cfg),
                         daemon=True, name=f"evt-{fn.__name__}")
    t.start()
    _threads.append(t)


def stop_all():
    global _running
    _running = False
