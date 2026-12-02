"""Micro par GStreamer (déjà là : pulsesrc parle à PipeWire), converti en PCM 16 bits mono 16 kHz pour Vosk.

`Microphone(on_pcm, on_level, device)` : `on_pcm(bytes)` et `on_level(0..1)` sont appelés depuis le fil de
GStreamer. `device` : nom d'une source PipeWire / PulseAudio (« » = celle du système). `MENTOR_AUDIO_FILE` (tests,
démonstration) : un fichier son à la place du micro, lu en temps réel.
"""

from __future__ import annotations

import array
import os
from typing import Callable, Optional

import gi

gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst  # noqa: E402

CAPS = "audio/x-raw,format=S16LE,channels=1,rate=16000"
BLOCK = 3200                    # 0,1 s


def init():
    if not Gst.is_initialized():
        Gst.init(None)


def sources() -> list[tuple[str, str]]:
    """Micros présents : [(nom de la source, description)] (GstDeviceMonitor)."""
    init()
    mon = Gst.DeviceMonitor.new()
    mon.add_filter("Audio/Source", None)
    out = []
    if mon.start():
        for dev in mon.get_devices():
            props = dev.get_properties()
            name = props.get_string("node.name") if props is not None else None
            if props is not None and not name:
                name = props.get_string("device.name") or props.get_string("udev.id")
            klass = props.get_string("device.class") if props is not None else ""
            if name and klass != "monitor" and not name.endswith(".monitor"):
                out.append((name, dev.get_display_name()))
        mon.stop()
    return out


def level(pcm: bytes) -> float:
    """Niveau (crête, 0 à 1) d'un morceau."""
    a = array.array("h")
    a.frombytes(pcm[: len(pcm) // 2 * 2])
    if not a:
        return 0.0
    return min(1.0, max(abs(min(a)), max(a)) / 32768)


class Microphone:
    def __init__(self, on_pcm: Callable[[bytes], None], on_level: Optional[Callable[[float], None]] = None,
                 device: str = "", on_error: Optional[Callable[[str], None]] = None):
        init()
        self.on_pcm, self.on_level, self.on_error = on_pcm, on_level, on_error
        test = os.environ.get("MENTOR_AUDIO_FILE")
        if test:
            src = f'filesrc location="{test}" ! decodebin ! audioconvert ! audioresample ! {CAPS} ! identity sync=true'
        else:
            factory = "pulsesrc" if Gst.ElementFactory.find("pulsesrc") else "autoaudiosrc"
            dev = f' device="{device}"' if device and factory == "pulsesrc" else ""
            # client-name : le nom montré par pavucontrol / les réglages du son (« Mentor » qui écoute)
            name = ' client-name="Mentor"' if factory == "pulsesrc" else ""
            src = f"{factory}{dev}{name} ! audioconvert ! audioresample ! {CAPS}"
        self.pipeline = Gst.parse_launch(
            f"{src} ! appsink name=sink emit-signals=true sync=false max-buffers=50 drop=true")
        sink = self.pipeline.get_by_name("sink")
        sink.connect("new-sample", self._sample)
        self._buf = b""
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message::error", self._error)
        bus.connect("message::eos", lambda *_: self._flush())

    def start(self) -> bool:
        return self.pipeline.set_state(Gst.State.PLAYING) != Gst.StateChangeReturn.FAILURE

    def stop(self):
        self.pipeline.set_state(Gst.State.NULL)
        self.pipeline.get_bus().remove_signal_watch()

    def _sample(self, sink):
        sample = sink.emit("pull-sample")
        if sample is None:
            return Gst.FlowReturn.OK
        buf = sample.get_buffer()
        ok, info = buf.map(Gst.MapFlags.READ)
        if ok:
            self._buf += bytes(info.data)
            buf.unmap(info)
        while len(self._buf) >= BLOCK:
            block, self._buf = self._buf[:BLOCK], self._buf[BLOCK:]
            self.on_pcm(block)
            if self.on_level is not None:
                self.on_level(level(block))
        return Gst.FlowReturn.OK

    def _flush(self):
        """Fin d'un fichier de test : un peu de silence, pour que Vosk termine l'énoncé."""
        if self._buf:
            self.on_pcm(self._buf)
            self._buf = b""
        for _ in range(15):
            self.on_pcm(bytes(BLOCK))

    def _error(self, _bus, msg):
        err, _dbg = msg.parse_error()
        if self.on_error is not None:
            GLib.idle_add(lambda: (self.on_error(err.message), False)[1])
