"""Gaussian splatting: from the walk-through video to a training dataset, and back to the tour.

Scan A is a handheld walk through the apartment with the 360 camera recording
video on top of the scanner. The scanner gives the path; this module joins the
two and writes a dataset that the usual trainers read directly:

    python -m mantis_tour.splat prepare <job> --out <dataset>

    <dataset>/images/<view>_<frame>.jpg      flat pictures cut from the 360 frames
    <dataset>/sparse/0/cameras.txt ...        COLMAP model (text and binary)
    <dataset>/transforms.json                 the same cameras for nerfstudio
    <dataset>/sparse_pc.ply                   the scanner's points, thinned, as starting points
    <dataset>/dataset.json                    what was done, and warnings

Training needs an NVIDIA graphics card and is not done here: see
docs/gaussian-splatting.md. Other commands in this file:

    from-model   a stand-in splat made from the tour's surface model (not a trained splat)
    import       put a trained splat into a tour folder for the splat page
    compress     standard splat PLY -> a small .spz file
    mask-preview draw the operator mask over one 360 frame
    sync         estimate --video-start from the data (an estimate, tested on made-up data only)
    train        print the training commands for a dataset

Frames used here (all right-handed, metres):

    world    Z up; heading in degrees counter-clockwise from +X seen from above
    scanner  x forward, y left, z up              (the path file's own frame)
    photo    x forward (centre of the 360 picture), y left, z up
    view     one flat picture: x right, y down, z forward   (COLMAP's camera frame)

What is NOT proven here: the scanner's real axes, the rig numbers, and how the
video clock is tied to the scanner clock (`--video-start`). The geometry after
those inputs is tested in tests/test_splat.py.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import math
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator

import numpy as np
from PIL import Image

from .cloud import Cloud, Occupancy, read_cloud, thin
from .trajectory import Trajectory, quat_to_matrix, read_tum

Image.MAX_IMAGE_PIXELS = None           # 8K frames and 120 MP photos are expected here

IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"}
SH_C0 = 0.28209479177387814             # the constant of the first spherical-harmonic band


class SplatError(RuntimeError):
    """Something in the input does not fit; the message says what to do."""


# ------------------------------------------------------------------ rotations

def matrix_to_quat(r: np.ndarray) -> np.ndarray:
    """Rotation matrices (..., 3, 3) -> unit quaternions (..., 4) as qx qy qz qw, qw >= 0."""
    r = np.asarray(r, np.float64)
    m = r.reshape(-1, 3, 3)
    m00, m11, m22 = m[:, 0, 0], m[:, 1, 1], m[:, 2, 2]
    # four ways to get the same answer; each is exact, the one with the largest divisor is used
    four = np.stack([1.0 + m00 - m11 - m22, 1.0 - m00 + m11 - m22, 1.0 - m00 - m11 + m22, 1.0 + m00 + m11 + m22],
                    axis=1)
    pick = np.argmax(four, axis=1)
    s = 2.0 * np.sqrt(np.maximum(four[np.arange(len(m)), pick], 1e-20))
    out = np.empty((len(m), 4))
    k = pick == 0
    out[k] = np.column_stack([0.25 * s[k], (m[k, 0, 1] + m[k, 1, 0]) / s[k], (m[k, 0, 2] + m[k, 2, 0]) / s[k],
                              (m[k, 2, 1] - m[k, 1, 2]) / s[k]])
    k = pick == 1
    out[k] = np.column_stack([(m[k, 0, 1] + m[k, 1, 0]) / s[k], 0.25 * s[k], (m[k, 1, 2] + m[k, 2, 1]) / s[k],
                              (m[k, 0, 2] - m[k, 2, 0]) / s[k]])
    k = pick == 2
    out[k] = np.column_stack([(m[k, 0, 2] + m[k, 2, 0]) / s[k], (m[k, 1, 2] + m[k, 2, 1]) / s[k], 0.25 * s[k],
                              (m[k, 1, 0] - m[k, 0, 1]) / s[k]])
    k = pick == 3
    out[k] = np.column_stack([(m[k, 2, 1] - m[k, 1, 2]) / s[k], (m[k, 0, 2] - m[k, 2, 0]) / s[k],
                              (m[k, 1, 0] - m[k, 0, 1]) / s[k], 0.25 * s[k]])
    out /= np.linalg.norm(out, axis=1, keepdims=True)
    out[out[:, 3] < 0] *= -1
    return out.reshape(r.shape[:-2] + (4,))


def rot_x(deg: float) -> np.ndarray:
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], float)


def rot_y(deg: float) -> np.ndarray:
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], float)


def rot_z(deg: float) -> np.ndarray:
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], float)


def slerp(q0: np.ndarray, q1: np.ndarray, u: np.ndarray) -> np.ndarray:
    """Turn evenly from q0 to q1 (qx qy qz qw rows); u is 0..1 per row."""
    q0, q1 = np.atleast_2d(q0).astype(np.float64), np.atleast_2d(q1).astype(np.float64)
    u = np.atleast_1d(np.asarray(u, np.float64))[:, None]
    dot = np.sum(q0 * q1, axis=1, keepdims=True)
    q1 = np.where(dot < 0, -q1, q1)                 # the short way round
    dot = np.clip(np.abs(dot), 0.0, 1.0)
    angle = np.arccos(dot)
    small = angle < 1e-5
    sin = np.where(small, 1.0, np.sin(angle))
    w0 = np.where(small, 1.0 - u, np.sin((1.0 - u) * angle) / sin)
    w1 = np.where(small, u, np.sin(u * angle) / sin)
    out = w0 * q0 + w1 * q1
    return out / np.linalg.norm(out, axis=1, keepdims=True)


def interpolate_pose(traj: Trajectory, times: np.ndarray, *, max_gap: float = 1.0):
    """Scanner pose at each time: (xyz (N,3), quat (N,4), ok (N,)).

    Position is interpolated in a straight line and rotation by slerp between the two
    path samples around the time. `ok` is False outside the path, and inside a hole in
    the path longer than `max_gap` seconds.
    """
    times = np.atleast_1d(np.asarray(times, np.float64))
    hi = np.clip(np.searchsorted(traj.t, times, side="right"), 1, len(traj.t) - 1)
    lo = hi - 1
    span = traj.t[hi] - traj.t[lo]
    u = np.clip((times - traj.t[lo]) / span, 0.0, 1.0)
    xyz = traj.xyz[lo] + (traj.xyz[hi] - traj.xyz[lo]) * u[:, None]
    quat = slerp(traj.quat[lo], traj.quat[hi], u)
    ok = (times >= traj.t[0]) & (times <= traj.t[-1]) & (span <= max_gap)
    return xyz, quat, ok


# ------------------------------------------------------------------------ rig

@dataclass
class MaskRegion:
    """A patch of the 360 picture to leave out, in the photo's own frame, degrees.

    `yaw` is the middle of the patch, counter-clockwise from the centre of the picture
    (180 = straight behind), `width` how wide it is, and the patch runs from
    `pitch_min` to `pitch_max` (0 = horizon, -90 = straight down).
    """
    yaw: float = 180.0
    width: float = 90.0
    pitch_min: float = -90.0
    pitch_max: float = 40.0

    def covers(self, direction: np.ndarray) -> np.ndarray:
        d = np.asarray(direction, np.float64)
        yaw = np.degrees(np.arctan2(d[..., 1], d[..., 0]))
        pitch = np.degrees(np.arctan2(d[..., 2], np.hypot(d[..., 0], d[..., 1])))
        off = np.abs((yaw - self.yaw + 180.0) % 360.0 - 180.0)
        return (off <= self.width / 2.0) & (pitch >= self.pitch_min) & (pitch <= self.pitch_max)

    def to_json(self) -> dict:
        return {"yaw": self.yaw, "width": self.width, "pitch_min": self.pitch_min, "pitch_max": self.pitch_max}


# Where the person holding the scanner and the scanner's own body are expected to be in
# the picture. PLACEHOLDERS until the real kit is in hand: check with `mask-preview`.
DEFAULT_MASK = (
    MaskRegion(yaw=180.0, width=90.0, pitch_min=-90.0, pitch_max=40.0),    # the operator, behind
    MaskRegion(yaw=0.0, width=360.0, pitch_min=-90.0, pitch_max=-55.0),    # the scanner and the hand, below
)


@dataclass
class SplatRig:
    """Where the 360 camera sits on the scanner, with its full 3D rotation.

    Reads the same rig.json as `rig.Rig` (`camera_offset`, `camera_yaw_deg`) and, when
    they are present, `camera_pitch_deg`, `camera_roll_deg` and `operator_mask`.
    For a level scanner the position and heading it gives are the ones `Rig.camera_pose`
    gives; tests/test_splat.py checks that.
    """
    camera_offset: tuple[float, float, float] = (0.0, 0.0, 0.17)
    camera_yaw_deg: float = 0.0
    camera_pitch_deg: float = 0.0        # positive: the centre of the picture looks up
    camera_roll_deg: float = 0.0         # right-handed about the picture's forward axis
    mask: tuple[MaskRegion, ...] = DEFAULT_MASK
    name: str = "unmeasured"

    @classmethod
    def load(cls, path: str | Path | None) -> "SplatRig":
        if path is None or not Path(path).exists():
            return cls()
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        mask = DEFAULT_MASK
        if "operator_mask" in data:
            mask = tuple(MaskRegion(**{k: float(v) for k, v in m.items()}) for m in data["operator_mask"])
        return cls(
            camera_offset=tuple(float(v) for v in data.get("camera_offset", (0, 0, 0.17))),
            camera_yaw_deg=float(data.get("camera_yaw_deg", 0.0)),
            camera_pitch_deg=float(data.get("camera_pitch_deg", 0.0)),
            camera_roll_deg=float(data.get("camera_roll_deg", 0.0)),
            mask=mask, name=str(data.get("name", Path(path).stem)))

    def photo_in_scanner(self) -> np.ndarray:
        """Matrix turning photo-frame vectors into scanner-frame vectors."""
        return rot_z(self.camera_yaw_deg) @ rot_y(-self.camera_pitch_deg) @ rot_x(self.camera_roll_deg)

    def camera_pose(self, position: np.ndarray, rotation: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Scanner pose -> (camera position, matrix turning photo-frame vectors into world vectors)."""
        rotation = np.asarray(rotation, np.float64)
        centre = np.asarray(position, np.float64) + rotation @ np.asarray(self.camera_offset, np.float64)
        return centre, rotation @ self.photo_in_scanner()


def heading_rotation(heading_deg: float) -> np.ndarray:
    """Photo-to-world matrix of a level photo whose centre faces `heading_deg`."""
    return rot_z(heading_deg)


# ------------------------------------------------------------ 360 picture maths

def direction_to_equirect(direction: np.ndarray, width: int, height: int):
    """Pixel coordinates (px, py) in a 360 picture for photo-frame directions (..., 3).

    The same table as `tiles.direction_to_equirect`: col = (0.5 - theta / 2pi) * W,
    row = (0.5 - phi / pi) * H, with pixel centres at whole numbers plus one half.
    """
    x, y, z = direction[..., 0], direction[..., 1], direction[..., 2]
    theta = np.arctan2(y, x)
    phi = np.arctan2(z, np.hypot(x, y))
    return (0.5 - theta / (2 * np.pi)) * width - 0.5, (0.5 - phi / np.pi) * height - 0.5


def equirect_directions(width: int, height: int) -> np.ndarray:
    """Photo-frame direction of every pixel of a 360 picture, shape (height, width, 3)."""
    theta = (0.5 - (np.arange(width) + 0.5) / width) * 2 * np.pi
    phi = (0.5 - (np.arange(height) + 0.5) / height) * np.pi
    cp = np.cos(phi)[:, None]
    return np.stack([cp * np.cos(theta)[None, :], cp * np.sin(theta)[None, :],
                     np.repeat(np.sin(phi)[:, None], width, axis=1)], axis=-1)


@dataclass(frozen=True)
class View:
    """One flat picture cut from every chosen frame: where it looks, in the photo frame."""
    yaw: float            # degrees counter-clockwise from the centre of the 360 picture
    pitch: float = 0.0    # degrees up from the horizon

    @property
    def tag(self) -> str:
        yaw = int(round(self.yaw)) % 360
        pitch = int(round(self.pitch))
        return f"y{yaw:03d}{'p' if pitch >= 0 else 'm'}{abs(pitch):02d}"

    def rotation(self) -> np.ndarray:
        """Matrix turning view-frame vectors (x right, y down, z forward) into photo-frame vectors."""
        yaw, pitch = math.radians(self.yaw), math.radians(self.pitch)
        forward = np.array([math.cos(pitch) * math.cos(yaw), math.cos(pitch) * math.sin(yaw), math.sin(pitch)])
        right = np.array([math.sin(yaw), -math.cos(yaw), 0.0])
        down = np.cross(forward, right)
        return np.column_stack([right, down, forward])


def default_views(count: int = 8, *, up: bool = False, down: bool = False) -> list[View]:
    views = [View(yaw=360.0 * k / count) for k in range(count)]
    if up:
        views.append(View(yaw=0.0, pitch=90.0))
    if down:
        views.append(View(yaw=0.0, pitch=-90.0))
    return views


def focal_length(size: int, fov_deg: float) -> float:
    return (size / 2.0) / math.tan(math.radians(fov_deg) / 2.0)


def view_rays(size: int, fov_deg: float) -> np.ndarray:
    """View-frame direction through the centre of every pixel, shape (size, size, 3), z = 1."""
    f = focal_length(size, fov_deg)
    c = (np.arange(size) + 0.5 - size / 2.0) / f
    u, v = np.meshgrid(c, c)
    return np.stack([u, v, np.ones_like(u)], axis=-1)


@dataclass
class _Lookup:
    """Where each pixel of a flat picture comes from in the 360 picture (bilinear)."""
    i00: np.ndarray
    i01: np.ndarray
    i10: np.ndarray
    i11: np.ndarray
    fx: np.ndarray
    fy: np.ndarray

    @classmethod
    def build(cls, view: View, size: int, fov_deg: float, width: int, height: int) -> "_Lookup":
        rays = view_rays(size, fov_deg) @ view.rotation().T          # in the photo frame
        px, py = direction_to_equirect(rays, width, height)
        x0, y0 = np.floor(px).astype(np.int64), np.floor(py).astype(np.int64)
        fx, fy = (px - x0).astype(np.float32)[..., None], (py - y0).astype(np.float32)[..., None]
        x1 = (x0 + 1) % width                       # left and right edges of the picture meet
        x0 = x0 % width
        y1 = np.clip(y0 + 1, 0, height - 1)
        y0 = np.clip(y0, 0, height - 1)
        return cls(y0 * width + x0, y0 * width + x1, y1 * width + x0, y1 * width + x1, fx, fy)

    def apply(self, src: np.ndarray) -> np.ndarray:
        flat = src.reshape(-1, src.shape[-1])
        top = flat[self.i00] * (1 - self.fx) + flat[self.i01] * self.fx
        bottom = flat[self.i10] * (1 - self.fx) + flat[self.i11] * self.fx
        return np.clip(top * (1 - self.fy) + bottom * self.fy + 0.5, 0, 255).astype(np.uint8)


def render_view(equirect: np.ndarray, view: View, size: int, fov_deg: float) -> np.ndarray:
    """Cut one flat picture (size x size, uint8) out of a 360 picture."""
    h, w = equirect.shape[:2]
    return _Lookup.build(view, size, fov_deg, w, h).apply(equirect.astype(np.float32))


def mask_of_view(view: View, size: int, fov_deg: float, regions) -> np.ndarray:
    """True where a pixel of the view falls inside one of the masked patches."""
    rays = view_rays(size, fov_deg) @ view.rotation().T
    hit = np.zeros(rays.shape[:2], bool)
    for region in regions:
        hit |= region.covers(rays)
    return hit


# ------------------------------------------------------------------ sharpness

def sharpness(frame: np.ndarray, *, work_width: int = 2048) -> float:
    """How sharp a 360 frame is: the variance of its Laplacian (higher is sharper).

    Looked at in the middle band of the picture (60 degrees either side of the horizon),
    where a 360 picture is least stretched, shrunk by a whole factor to about
    `work_width` across so that the number does not depend on JPEG speckle.
    """
    h, w = frame.shape[:2]
    band = frame[h // 6: h - h // 6]
    grey = band[..., 1].astype(np.float32) if band.ndim == 3 else band.astype(np.float32)
    k = max(1, w // work_width)
    if k > 1:
        hh, ww = grey.shape[0] // k * k, grey.shape[1] // k * k
        grey = grey[:hh, :ww].reshape(hh // k, k, ww // k, k).mean(axis=(1, 3))
    lap = (grey[1:-1, :-2] + grey[1:-1, 2:] + grey[:-2, 1:-1] + grey[2:, 1:-1] - 4.0 * grey[1:-1, 1:-1])
    return float(lap.var())


# ------------------------------------------------------------- frame sources

def find_ffmpeg() -> str:
    """The ffmpeg program: the one on the machine, else the one in the imageio-ffmpeg package."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as err:            # ImportError, or no binary for this platform
        raise SplatError("Reading video needs ffmpeg. Install it, or run: pip install imageio-ffmpeg") from err


def _ffprobe_for(ffmpeg: str) -> str | None:
    side = Path(ffmpeg).with_name("ffprobe" + Path(ffmpeg).suffix)
    if side.exists():
        return str(side)
    return shutil.which("ffprobe")


def probe_video(path: str | Path, *, ffmpeg: str | None = None, ffprobe: str | None | bool = True) -> dict:
    """Size, frame rate and (when ffprobe is there) the time of every frame of a video.

    Returns {"width", "height", "fps", "times"}; `times` are seconds from the first
    frame, or None when they could not be read and frames must be assumed evenly spaced.
    """
    ffmpeg = ffmpeg or find_ffmpeg()
    probe = _ffprobe_for(ffmpeg) if ffprobe is True else (ffprobe or None)
    if probe:
        meta = subprocess.run(
            [probe, "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height,avg_frame_rate,r_frame_rate", "-of", "json", str(path)],
            capture_output=True, text=True)
        if meta.returncode == 0 and json.loads(meta.stdout or "{}").get("streams"):
            s = json.loads(meta.stdout)["streams"][0]
            rate = s.get("avg_frame_rate") or s.get("r_frame_rate") or "0/1"
            num, _, den = rate.partition("/")
            fps = float(num) / float(den or 1) if float(den or 1) else 0.0
            times = None
            pts = subprocess.run(
                [probe, "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
                 "-of", "csv=p=0", str(path)], capture_output=True, text=True)
            if pts.returncode == 0:
                values = []
                for line in pts.stdout.split():
                    try:
                        values.append(float(line.strip(",")))
                    except ValueError:
                        pass
                if values:
                    values = np.sort(np.array(values))
                    times = values - values[0]
                    if not fps and len(times) > 1:
                        fps = float((len(times) - 1) / times[-1])
            if fps:
                return {"width": int(s["width"]), "height": int(s["height"]), "fps": fps, "times": times}
    # no ffprobe: read what ffmpeg prints about the file
    text = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)], capture_output=True, text=True).stderr
    m = re.search(r"Stream #.*Video:.*?[ ,](\d{2,5})x(\d{2,5})[ ,\[]", text)
    r = re.search(r"Stream #.*Video:.*?([\d.]+) fps", text) or re.search(r"Stream #.*Video:.*?([\d.]+) tbr", text)
    if not m or not r:
        raise SplatError(f"{Path(path).name}: could not read the video's size and frame rate")
    return {"width": int(m.group(1)), "height": int(m.group(2)), "fps": float(r.group(1)), "times": None}


class VideoSource:
    """Frames of an equirectangular video, decoded one after another with ffmpeg."""

    def __init__(self, path: str | Path, *, start: float = 0.0, every: int = 1, hwaccel: str | None = None,
                 use_ffprobe: bool = True):
        self.path = Path(path)
        self.ffmpeg = find_ffmpeg()
        info = probe_video(self.path, ffmpeg=self.ffmpeg, ffprobe=True if use_ffprobe else None)
        self.width, self.height, self.fps = info["width"], info["height"], info["fps"]
        if abs(self.width - 2 * self.height) > 2:
            raise SplatError(
                f"{self.path.name} is {self.width}x{self.height}. A 360 video must be twice as wide as it "
                f"is high: export it from Insta360 Studio as a 360 (equirectangular) video.")
        self.every = max(1, int(every))
        self.hwaccel = hwaccel
        self.exact_times = info["times"] is not None
        if info["times"] is not None:
            base = info["times"]
        else:
            base = None
        self._base = base
        self._start = float(start)
        if base is not None:
            self.times = self._start + base[::self.every]
        else:
            self.times = None           # known only once the frames have been counted
        self.names = None

    def __len__(self) -> int:
        if self.times is None:
            raise SplatError("the number of frames is not known before decoding")
        return len(self.times)

    def count_frames(self) -> int:
        """Without ffprobe: decode once, throwing the pictures away, to count the frames."""
        if self.times is not None:
            return len(self.times)
        out = subprocess.run([self.ffmpeg, "-hide_banner", "-nostdin", "-i", str(self.path), "-map", "0:v:0",
                              "-f", "null", "-"], capture_output=True, text=True).stderr
        found = re.findall(r"frame=\s*(\d+)", out)
        if not found:
            raise SplatError(f"{self.path.name}: could not count the frames")
        total = int(found[-1])
        self.times = self._start + np.arange(0, total, self.every) / self.fps
        return len(self.times)

    def frames(self, wanted: np.ndarray | None = None) -> Iterator[tuple[int, np.ndarray]]:
        """Yield (index, picture) in order. `wanted[i]` False skips copying frame i out."""
        if self.times is None:
            self.count_frames()
        cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin"]
        if self.hwaccel:
            cmd += ["-hwaccel", self.hwaccel]
        cmd += ["-i", str(self.path), "-map", "0:v:0"]
        if self.every > 1:
            cmd += ["-vf", f"select='not(mod(n\\,{self.every}))'"]
        cmd += ["-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
        size = self.width * self.height * 3
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        try:
            index = 0
            while True:
                buf = bytearray(size)
                view, got = memoryview(buf), 0
                while got < size:
                    n = proc.stdout.readinto(view[got:])
                    if not n:
                        break
                    got += n
                if got < size:
                    break
                if index < len(self.times) and (wanted is None or wanted[index]):
                    yield index, np.frombuffer(buf, np.uint8).reshape(self.height, self.width, 3)
                index += 1
            proc.stdout.close()
            err = proc.stderr.read().decode("utf-8", "replace")
            if proc.wait() != 0:
                raise SplatError(f"ffmpeg stopped while reading {self.path.name}: {err.strip()[-400:]}")
            self.decoded = index
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


class FolderSource:
    """Frames that are already pictures in a folder, listed with their times in frames.csv.

    frames.csv has a header line. Needed columns: `file`, `time` (seconds). Optional:
    `x y z` with `heading` (degrees) or `qx qy qz qw`: the camera's own pose in the world
    (the photo frame), which then replaces the pose worked out from the scanner path.
    """

    def __init__(self, folder: str | Path, *, start: float = 0.0):
        self.folder = Path(folder)
        listing = self.folder / "frames.csv"
        if not listing.exists():
            raise SplatError(f"{self.folder} needs a frames.csv with the columns file,time")
        with listing.open("r", encoding="utf-8-sig", newline="") as fh:
            rows = [{k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
                    for row in csv.DictReader(fh)]
        if not rows or "file" not in rows[0] or "time" not in rows[0]:
            raise SplatError(f"{listing}: the first line must name the columns, at least file,time")
        rows.sort(key=lambda r: float(r["time"]))
        self.names = [r["file"] for r in rows]
        self.times = float(start) + np.array([float(r["time"]) for r in rows])
        self.poses = None
        if all(r.get("x") and r.get("y") and r.get("z") for r in rows):
            if all(r.get("qw") for r in rows):
                rot = quat_to_matrix(np.array([[float(r[k]) for k in ("qx", "qy", "qz", "qw")] for r in rows]))
            elif all(r.get("heading") for r in rows):
                rot = np.stack([heading_rotation(float(r["heading"])) for r in rows])
            else:
                raise SplatError(f"{listing}: x y z are given, so heading or qx qy qz qw are needed too")
            self.poses = (np.array([[float(r[k]) for k in "xyz"] for r in rows]), rot)
        missing = [n for n in self.names if not (self.folder / n).exists()]
        if missing:
            raise SplatError(f"{listing} lists {missing[0]}, which is not in {self.folder}")
        with Image.open(self.folder / self.names[0]) as im:
            self.width, self.height = im.size
        if abs(self.width - 2 * self.height) > 2:
            raise SplatError(f"{self.names[0]} is {self.width}x{self.height}; a 360 picture must be twice "
                             f"as wide as it is high")
        self.fps = None
        self.exact_times = True

    def __len__(self) -> int:
        return len(self.names)

    def frames(self, wanted: np.ndarray | None = None) -> Iterator[tuple[int, np.ndarray]]:
        for index, name in enumerate(self.names):
            if wanted is not None and not wanted[index]:
                continue
            with Image.open(self.folder / name) as im:
                frame = np.asarray(im.convert("RGB"))
            if frame.shape[1] != self.width or frame.shape[0] != self.height:
                raise SplatError(f"{name} is {frame.shape[1]}x{frame.shape[0]}, the first frame was "
                                 f"{self.width}x{self.height}: all frames must be the same size")
            yield index, frame


# ----------------------------------------------------------- choosing frames

def rotation_angle_deg(q0: np.ndarray, q1: np.ndarray) -> float:
    return float(np.degrees(2.0 * np.arccos(np.clip(abs(float(np.dot(q0, q1))), 0.0, 1.0))))


def plan_windows(xyz: np.ndarray, quat: np.ndarray, ok: np.ndarray, *, spacing: float,
                 turn_deg: float) -> np.ndarray:
    """Group the frames into stretches of the walk: one picture will be kept from each.

    A new stretch starts when the camera has moved `spacing` metres, or turned
    `turn_deg` degrees, away from where the current stretch started. Measuring from the
    start of the stretch (and not adding up every small step) means the scanner's
    jitter while standing still does not count as walking. Returns the stretch number
    of every frame, -1 for frames with no pose.
    """
    window = np.full(len(xyz), -1, np.int64)
    anchor, current = None, -1
    for i in range(len(xyz)):
        if not ok[i]:
            continue
        if anchor is None or np.linalg.norm(xyz[i] - xyz[anchor]) >= spacing \
                or rotation_angle_deg(quat[i], quat[anchor]) >= turn_deg:
            anchor, current = i, current + 1
        window[i] = current
    return window


# ------------------------------------------------------------- writing COLMAP

def colmap_pose(centre: np.ndarray, world_from_view: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Camera centre and view-to-world matrix -> COLMAP's (qw qx qy qz, tx ty tz).

    COLMAP stores the turn and shift that take a world point into the camera:
    X_camera = R * X_world + t, with the camera looking along +z, x right, y down.
    """
    r = np.asarray(world_from_view, np.float64).T
    q = matrix_to_quat(r)
    return np.array([q[3], q[0], q[1], q[2]]), -r @ np.asarray(centre, np.float64)


def nerfstudio_matrix(centre: np.ndarray, world_from_view: np.ndarray) -> np.ndarray:
    """The 4x4 camera-to-world matrix nerfstudio wants: camera x right, y UP, z BACKWARDS."""
    m = np.eye(4)
    m[:3, :3] = np.asarray(world_from_view, np.float64) @ np.diag([1.0, -1.0, -1.0])
    m[:3, 3] = centre
    return m


def write_colmap(folder: Path, *, size: int, focal: float, images: list[dict], points: Cloud,
                 tracks: dict[int, np.ndarray] | None = None) -> None:
    """Write cameras, images and points3D as COLMAP text and binary files.

    `images` rows hold id, name, q (qw qx qy qz), t. `tracks` maps an image id to the
    rows of `points` it sees (used by trainers that take depth from the points).
    """
    folder.mkdir(parents=True, exist_ok=True)
    cx = cy = size / 2.0
    rgb = points.rgb if points.rgb is not None else np.full((len(points), 3), 128, np.uint8)
    xyz = points.xyz.astype(np.float64)
    n = len(xyz)
    tracks = tracks or {}

    # where each seen point lands in its picture (the "2D points" COLMAP keeps per image)
    by_id = {im["id"]: im for im in images}
    obs_image, obs_point, obs_xy, obs_index = [], [], [], []
    for image_id, rows in tracks.items():
        im = by_id[image_id]
        r = quat_to_matrix(np.array([[im["q"][1], im["q"][2], im["q"][3], im["q"][0]]]))[0]
        cam = xyz[rows] @ r.T + im["t"]
        obs_xy.append(np.column_stack([focal * cam[:, 0] / cam[:, 2] + cx, focal * cam[:, 1] / cam[:, 2] + cy]))
        obs_image.append(np.full(len(rows), image_id, np.int64))
        obs_point.append(np.asarray(rows, np.int64))
        obs_index.append(np.arange(len(rows), dtype=np.int64))
    if obs_image:
        obs_image, obs_point = np.concatenate(obs_image), np.concatenate(obs_point)
        obs_xy, obs_index = np.concatenate(obs_xy), np.concatenate(obs_index)
    else:
        obs_image = obs_point = obs_index = np.zeros(0, np.int64)
        obs_xy = np.zeros((0, 2))

    # ---- text
    with (folder / "cameras.txt").open("w", encoding="ascii", newline="\n") as fh:
        fh.write("# Camera list with one line of data per camera:\n"
                 "#   CAMERA_ID, MODEL, WIDTH, HEIGHT, PARAMS[]\n# Number of cameras: 1\n")
        fh.write(f"1 PINHOLE {size} {size} {focal:.10f} {focal:.10f} {cx:.4f} {cy:.4f}\n")
    with (folder / "images.txt").open("w", encoding="utf-8", newline="\n") as fh:
        fh.write("# Image list with two lines of data per image:\n"
                 "#   IMAGE_ID, QW, QX, QY, QZ, TX, TY, TZ, CAMERA_ID, NAME\n"
                 "#   POINTS2D[] as (X, Y, POINT3D_ID)\n"
                 f"# Number of images: {len(images)}\n")
        for im in images:
            q, t = im["q"], im["t"]
            fh.write(f"{im['id']} {q[0]:.12f} {q[1]:.12f} {q[2]:.12f} {q[3]:.12f} "
                     f"{t[0]:.9f} {t[1]:.9f} {t[2]:.9f} 1 {im['name']}\n")
            sel = np.flatnonzero(obs_image == im["id"]) if len(obs_image) else []
            fh.write(" ".join(f"{obs_xy[k, 0]:.2f} {obs_xy[k, 1]:.2f} {obs_point[k] + 1}" for k in sel) + "\n")
    order = np.argsort(obs_point, kind="stable")
    track_start = np.searchsorted(obs_point[order], np.arange(n + 1))
    with (folder / "points3D.txt").open("w", encoding="ascii", newline="\n") as fh:
        fh.write("# 3D point list with one line of data per point:\n"
                 "#   POINT3D_ID, X, Y, Z, R, G, B, ERROR, TRACK[] as (IMAGE_ID, POINT2D_IDX)\n"
                 f"# Number of points: {n}\n")
        if not len(obs_point):
            block = np.column_stack([np.arange(1, n + 1), xyz, rgb.astype(np.int64), np.zeros(n)])
            np.savetxt(fh, block, fmt="%d %.5f %.5f %.5f %d %d %d %g")
        else:
            for i in range(n):
                line = (f"{i + 1} {xyz[i, 0]:.5f} {xyz[i, 1]:.5f} {xyz[i, 2]:.5f} "
                        f"{rgb[i, 0]} {rgb[i, 1]} {rgb[i, 2]} 0")
                for k in order[track_start[i]:track_start[i + 1]]:
                    line += f" {obs_image[k]} {obs_index[k]}"
                fh.write(line + "\n")

    # ---- binary (the same content; some loaders only read these)
    with (folder / "cameras.bin").open("wb") as fh:
        fh.write(np.uint64(1).tobytes())
        fh.write(np.array([1, 1], "<i4").tobytes())                       # camera id, model 1 = PINHOLE
        fh.write(np.array([size, size], "<u8").tobytes())
        fh.write(np.array([focal, focal, cx, cy], "<f8").tobytes())
    with (folder / "images.bin").open("wb") as fh:
        fh.write(np.uint64(len(images)).tobytes())
        for im in images:
            fh.write(np.uint32(im["id"]).tobytes())
            fh.write(np.asarray(im["q"], "<f8").tobytes())
            fh.write(np.asarray(im["t"], "<f8").tobytes())
            fh.write(np.uint32(1).tobytes())
            fh.write(im["name"].encode("utf-8") + b"\x00")
            sel = np.flatnonzero(obs_image == im["id"]) if len(obs_image) else np.zeros(0, np.int64)
            fh.write(np.uint64(len(sel)).tobytes())
            if len(sel):
                rec = np.empty(len(sel), np.dtype([("x", "<f8"), ("y", "<f8"), ("id", "<i8")]))
                rec["x"], rec["y"], rec["id"] = obs_xy[sel, 0], obs_xy[sel, 1], obs_point[sel] + 1
                fh.write(rec.tobytes())
    with (folder / "points3D.bin").open("wb") as fh:
        fh.write(np.uint64(n).tobytes())
        if not len(obs_point):
            rec = np.zeros(n, np.dtype([("id", "<u8"), ("xyz", "<f8", 3), ("rgb", "u1", 3),
                                        ("error", "<f8"), ("track", "<u8")]))
            rec["id"], rec["xyz"], rec["rgb"] = np.arange(1, n + 1), xyz, rgb
            fh.write(rec.tobytes())
        else:
            for i in range(n):
                ks = order[track_start[i]:track_start[i + 1]]
                fh.write(np.uint64(i + 1).tobytes() + xyz[i].astype("<f8").tobytes()
                         + rgb[i].astype(np.uint8).tobytes() + np.float64(0).tobytes()
                         + np.uint64(len(ks)).tobytes())
                if len(ks):
                    fh.write(np.column_stack([obs_image[ks], obs_index[ks]]).astype("<u4").tobytes())


def write_points_ply(path: Path, cloud: Cloud) -> None:
    """The starting points as a plain coloured PLY (what nerfstudio reads)."""
    from .cloud import write_ply
    rgb = cloud.rgb if cloud.rgb is not None else np.full((len(cloud), 3), 128, np.uint8)
    write_ply(path, Cloud(xyz=cloud.xyz.astype(np.float32), rgb=rgb))


# ------------------------------------------------------------------ what sees what

def _equirect_cells(direction: np.ndarray, width: int, height: int):
    px, py = direction_to_equirect(direction, width, height)
    col = np.floor(px + 0.5).astype(np.int64) % width
    row = np.clip(np.floor(py + 0.5).astype(np.int64), 0, height - 1)
    return row, col


def visible_from(points: np.ndarray, centre: np.ndarray, *, max_range: float = 8.0,
                 width: int = 360, point_size: float = 0.05) -> np.ndarray:
    """Which points a 360 camera at `centre` can see: not hidden behind nearer points.

    A coarse test (one degree cells) made for warnings and for choosing depth points,
    not for measuring. `point_size` is the spacing of the points: a near wall drawn in
    dots that far apart has gaps between the dots when seen from close by, so every dot
    is made to cover the cells its own patch of wall would cover.
    """
    height = width // 2
    d = points.astype(np.float32) - np.asarray(centre, np.float32)
    rng = np.linalg.norm(d, axis=1)
    row, col = _equirect_cells(d, width, height)
    cell = row * width + col
    cell_angle = 2.0 * np.pi / width
    reach = np.minimum(np.ceil(0.5 * point_size / np.maximum(rng, 1e-3) / cell_angle).astype(np.int64), 6)
    reach[point_size / np.maximum(rng, 1e-3) <= cell_angle] = 0          # far dots already fill their cells
    nearest = np.full(width * height, np.inf, np.float32)
    for k in np.unique(reach):
        layer = np.full(width * height, np.inf, np.float32)
        chosen = reach == k
        np.minimum.at(layer, cell[chosen], rng[chosen])
        if k:
            layer = layer.reshape(height, width)
            grown = layer.copy()
            for dy in range(-k, k + 1):
                for dx in range(-k, k + 1):
                    if not dy and not dx:
                        continue
                    shifted = np.roll(layer, dx, axis=1)            # left and right edges meet
                    if dy:
                        shifted = np.roll(shifted, dy, axis=0)
                        if dy > 0:
                            shifted[:dy] = np.inf
                        else:
                            shifted[dy:] = np.inf
                    grown = np.minimum(grown, shifted)
            layer = grown.reshape(-1)
        nearest = np.minimum(nearest, layer)
    return (rng <= max_range) & (rng <= nearest[cell] * 1.06 + 0.06)


def coverage_report(cloud: Cloud, centres: np.ndarray, *, places: list[dict] | None = None,
                    voxel: float = 0.05, max_range: float = 8.0, min_views: int = 2) -> dict:
    """How much of the scan the chosen frames see, and the places they miss."""
    coarse = thin(cloud, voxel)
    pts = coarse.xyz
    seen = np.zeros(len(pts), np.int32)
    for c in centres:
        seen += visible_from(pts, c, max_range=max_range, point_size=voxel)
    covered = seen >= min_views
    report = {"points_checked": int(len(pts)), "seen_fraction": round(float(covered.mean()), 4) if len(pts) else 0.0,
              "min_views": min_views, "unseen": []}
    warnings = []

    # clumps of scan that no frame sees
    cell = 0.5
    origin = pts.min(axis=0) - cell
    idx = np.floor((pts - origin) / cell).astype(np.int64)
    shape = idx.max(axis=0) + 2
    total = np.zeros(shape, np.int32)
    miss = np.zeros(shape, np.int32)
    np.add.at(total, (idx[:, 0], idx[:, 1], idx[:, 2]), 1)
    np.add.at(miss, (idx[:, 0], idx[:, 1], idx[:, 2]), (~covered).astype(np.int32))
    bad = (total >= 20) & (miss >= 0.6 * total)
    try:
        from scipy import ndimage
        labels, count = ndimage.label(bad, structure=np.ones((3, 3, 3), bool))
    except ImportError:                 # pragma: no cover - scipy is in requirements
        labels, count = bad.astype(np.int32), int(bad.any())
    for k in range(1, count + 1):
        cells = np.argwhere(labels == k)
        area = float(miss[labels == k].sum()) * voxel * voxel
        if area < 1.0:                  # under a square metre is not worth a warning
            continue
        centre = origin + (cells.mean(axis=0) + 0.5) * cell
        entry = {"centre": [round(float(v), 2) for v in centre], "area_m2": round(area, 1)}
        near = _nearest_place(centre, places)
        if near:
            entry["near"] = near
        report["unseen"].append(entry)
    report["unseen"].sort(key=lambda e: -e["area_m2"])
    for entry in report["unseen"][:12]:
        where = f" near '{entry['near']}'" if entry.get("near") else ""
        warnings.append(f"about {entry['area_m2']} m2 of scanned surface around x={entry['centre'][0]}, "
                        f"y={entry['centre'][1]}{where} is not seen by the chosen frames")

    # named places with no frame close by
    if places and len(centres):
        occupancy = Occupancy(coarse, voxel=voxel)
        for place in places:
            p = np.asarray(place["position"], np.float64)
            dist = np.linalg.norm(centres - p[None, :], axis=1)
            close = np.flatnonzero(dist <= 2.0)
            sighted = any(not occupancy.blocked(p, centres[i]) for i in close[np.argsort(dist[close])][:12])
            if not sighted:
                warnings.append(f"no frames in '{place['label']}': the nearest chosen frame is "
                                f"{float(dist.min()):.1f} m away" + ("" if not len(close) else ", behind a wall"))
    return {"report": report, "warnings": warnings}


def _nearest_place(point: np.ndarray, places: list[dict] | None) -> str | None:
    if not places:
        return None
    d = [float(np.linalg.norm(np.asarray(p["position"], float)[:2] - point[:2])) for p in places]
    k = int(np.argmin(d))
    return places[k]["label"] if d[k] <= 4.0 else None


def depth_tracks(points: np.ndarray, images: list[dict], *, size: int, focal: float, per_image: int,
                 max_range: float = 8.0, point_size: float = 0.015, seed: int = 0) -> dict[int, np.ndarray]:
    """For each picture, up to `per_image` scan points it really sees (not through walls)."""
    rng = np.random.default_rng(seed)
    out: dict[int, np.ndarray] = {}
    half = size / 2.0
    by_frame: dict[int, list[dict]] = {}
    for im in images:
        by_frame.setdefault(im["frame"], []).append(im)
    for group in by_frame.values():
        seen = np.flatnonzero(visible_from(points, group[0]["centre"], max_range=max_range,
                                           point_size=point_size))
        local = points[seen].astype(np.float64) - group[0]["centre"]
        for im in group:
            cam = local @ im["world_from_view"]
            ahead = cam[:, 2] > 0.1
            z = np.where(ahead, cam[:, 2], 1.0)
            u, v = focal * cam[:, 0] / z + half, focal * cam[:, 1] / z + half
            rows = seen[ahead & (u >= 1) & (u < size - 1) & (v >= 1) & (v < size - 1)]
            if len(rows) > per_image:
                rows = np.sort(rng.choice(rows, size=per_image, replace=False))
            if len(rows):
                out[im["id"]] = rows
    return out


# -------------------------------------------------------------------- prepare

@dataclass
class PrepareOptions:
    spacing: float = 0.25            # metres walked between kept frames
    turn_deg: float = 45.0           # or degrees turned
    views: int = 8                   # flat pictures around the horizon per kept frame
    fov_deg: float = 90.0
    up: bool = False
    down: bool = False
    size: int = 0                    # 0: from the frame size, at most 1600
    mask: tuple[MaskRegion, ...] | None = None      # None: the rig's own (or the default)
    mask_overlap: float = 0.05       # a view more masked than this is left out
    point_spacing: float = 0.015     # metres between the starting points
    max_points: int = 2_000_000
    depth_points: int = 0            # scan points listed per picture for depth training (0 = none)
    jpeg_quality: int = 95
    every: int = 1                   # look at every n-th video frame only
    max_frames: int = 0              # stop after this many kept frames (0 = no limit)
    hwaccel: str | None = None
    min_sharpness_ratio: float = 0.35


def _auto_size(width: int, fov_deg: float) -> int:
    # the size at which the middle of the flat picture has as many pixels per degree as the frame
    native = 2.0 * math.tan(math.radians(fov_deg) / 2.0) * width / (2.0 * math.pi)
    return int(min(1600, max(64, int(native) // 2 * 2)))


def _load_places(tour: str | Path | None) -> list[dict]:
    if not tour:
        return []
    path = Path(tour)
    path = path / "tour.json" if path.is_dir() else path
    data = json.loads(path.read_text(encoding="utf-8"))
    return [{"label": p.get("label") or p["id"], "position": p["position"], "heading": p.get("heading", 0.0),
             "source": p.get("source")} for p in data.get("panos", [])]


def prepare(job: str | Path, out: str | Path, *, options: PrepareOptions | None = None,
            video_start: float | None = None, tour: str | Path | None = None,
            source=None, cloud: Cloud | None = None, log: Callable = print) -> dict:
    """Write a training dataset for the job folder. Returns the summary also saved as dataset.json.

    The job folder holds `video.mp4` (or `frames/` with `frames.csv`), `trajectory.txt`,
    optionally `rig.json` and `cloud.ply` / `.las` / `.laz`. `video_start` is the time on
    the scanner's clock at which the first video frame was taken.
    """
    opt = options or PrepareOptions()
    job, out = Path(job), Path(out)
    t_begin = time.time()
    warnings: list[str] = []

    # ---- the frames
    if source is None:
        videos = [p for p in sorted(job.iterdir()) if p.is_file() and p.stem.lower() == "video"
                  and p.suffix.lower() in {".mp4", ".mov", ".mkv", ".m4v"}]
        if videos:
            source = VideoSource(videos[0], start=video_start or 0.0, every=opt.every, hwaccel=opt.hwaccel)
            source.count_frames()
            if video_start is None:
                warnings.append("--video-start was not given: the video is taken to start at scanner time 0, "
                                "which is almost certainly wrong for a real scan")
            if not source.exact_times:
                warnings.append("ffprobe was not found, so frame times assume a constant frame rate")
        elif (job / "frames").is_dir():
            source = FolderSource(job / "frames", start=video_start or 0.0)
        else:
            raise SplatError(f"{job} has no video.mp4 and no frames/ folder")
    times = np.asarray(source.times, np.float64)
    names = getattr(source, "names", None)

    # ---- where the camera was at each frame
    rig_path = job / "rig.json"
    rig = SplatRig.load(rig_path if rig_path.exists() else None)
    if not rig_path.exists():
        warnings.append("no rig.json: the camera is taken to sit 17 cm above the scanner, facing forward")
    given = getattr(source, "poses", None)
    if given is not None:
        centres, rotations = np.asarray(given[0], np.float64), np.asarray(given[1], np.float64)
        ok = np.ones(len(times), bool)
        pose_from = "frames.csv"
    else:
        traj_path = job / "trajectory.txt"
        if not traj_path.exists():
            raise SplatError(f"{job} has no trajectory.txt")
        traj = read_tum(traj_path)
        s_xyz, s_quat, ok = interpolate_pose(traj, times)
        s_rot = quat_to_matrix(s_quat)
        centres = s_xyz + np.einsum("nij,j->ni", s_rot, np.asarray(rig.camera_offset, np.float64))
        rotations = s_rot @ rig.photo_in_scanner()
        pose_from = "trajectory.txt"
        outside = int((~ok).sum())
        if outside == len(times):
            raise SplatError(
                f"no video frame falls inside the scanner path: frames run {times[0]:.2f}..{times[-1]:.2f} s, "
                f"the path {traj.t[0]:.2f}..{traj.t[-1]:.2f} s. Check --video-start.")
        if outside:
            warnings.append(f"{outside} of {len(times)} frames are outside the scanner path (or in a hole in "
                            f"it) and were not used. If that is unexpected, check --video-start.")
    quats = matrix_to_quat(rotations)
    window = plan_windows(centres, quats, ok, spacing=opt.spacing, turn_deg=opt.turn_deg)
    n_windows = int(window.max()) + 1 if (window >= 0).any() else 0
    if n_windows == 0:
        raise SplatError("no usable frames")

    # ---- the flat pictures cut from each kept frame
    size = opt.size or _auto_size(source.width, opt.fov_deg)
    focal = focal_length(size, opt.fov_deg)
    regions = rig.mask if opt.mask is None else opt.mask
    views, dropped_views, mask_files = [], [], {}
    (out / "images").mkdir(parents=True, exist_ok=True)
    for view in default_views(opt.views, up=opt.up, down=opt.down):
        hit = mask_of_view(view, size, opt.fov_deg, regions)
        share = float(hit.mean())
        if share > opt.mask_overlap:
            dropped_views.append({"view": view.tag, "masked": round(share, 3)})
            continue
        if share > 0:
            (out / "masks").mkdir(exist_ok=True)
            Image.fromarray(np.where(hit, 0, 255).astype(np.uint8), "L").save(out / "masks" / f"{view.tag}.png")
            mask_files[view.tag] = f"masks/{view.tag}.png"
        views.append(view)
    if not views:
        raise SplatError("the mask leaves no view: make the mask smaller or raise --mask-overlap")
    if mask_files:
        # nerfstudio takes masks for every picture or for none (its nerfstudio_dataparser.py
        # stops otherwise), so the views that are whole get a white one
        for view in views:
            if view.tag not in mask_files:
                Image.new("L", (size, size), 255).save(out / "masks" / f"{view.tag}.png")
                mask_files[view.tag] = f"masks/{view.tag}.png"

    # the frame is shrunk first when the flat pictures are small, so pixels are averaged, not skipped
    work_w = min(source.width, max(256, int(math.ceil(2 * math.pi * focal / 2)) * 2))
    work_h = work_w // 2
    lookups = [_Lookup.build(v, size, opt.fov_deg, work_w, work_h) for v in views]
    view_rot = [v.rotation() for v in views]

    images: list[dict] = []
    kept: list[dict] = []
    scores = np.full(len(times), np.nan)

    def keep(index: int, frame: np.ndarray, score: float) -> None:
        number = len(kept)
        if work_w != frame.shape[1]:
            src = np.asarray(Image.fromarray(frame).resize((work_w, work_h), Image.LANCZOS), np.float32)
        else:
            src = frame.astype(np.float32)
        for view, lookup, r_view in zip(views, lookups, view_rot):
            name = f"{view.tag}_{number:05d}.jpg"
            Image.fromarray(lookup.apply(src), "RGB").save(out / "images" / name, quality=opt.jpeg_quality,
                                                           subsampling=0)
            world_from_view = rotations[index] @ r_view
            q, t = colmap_pose(centres[index], world_from_view)
            images.append({"name": name, "q": q, "t": t, "centre": centres[index],
                           "world_from_view": world_from_view, "frame": number, "view": view.tag})
        kept.append({"frame": number, "source_index": int(index) * getattr(source, "every", 1),
                     "source": names[index] if names else None, "time": round(float(times[index]), 4),
                     "sharpness": round(score, 3),
                     "position": [round(float(v), 4) for v in centres[index]]})

    # one pass over the frames: in each stretch of the walk remember the sharpest frame, then keep it
    best = None                 # (score, index, picture) of the current stretch
    best_far = None             # the same, among frames far enough from the last kept one
    current = -1
    last_kept = None

    def flush() -> None:
        nonlocal best, best_far, last_kept
        choice = best_far or best
        if choice is not None:
            keep(choice[1], choice[2], choice[0])
            last_kept = choice[1]
        best = best_far = None

    log(f"frames: {len(times)} with {int(ok.sum())} on the path, in {n_windows} stretches of "
        f"{opt.spacing} m / {opt.turn_deg:g} deg; cutting {len(views)} views of {size}x{size} px each")
    stream = source.frames(window >= 0)
    try:
        for index, frame in stream:
            if window[index] != current:
                flush()
                current = int(window[index])
                if opt.max_frames and len(kept) >= opt.max_frames:
                    break
            score = sharpness(frame)
            scores[index] = score
            if best is None or score > best[0]:
                best = (score, index, frame)
            far = last_kept is None or (
                np.linalg.norm(centres[index] - centres[last_kept]) >= 0.5 * opt.spacing
                or rotation_angle_deg(quats[index], quats[last_kept]) >= 0.5 * opt.turn_deg)
            if far and (best_far is None or score > best_far[0]):
                best_far = (score, index, frame)
        else:
            flush()
    finally:
        stream.close()              # stops ffmpeg when the loop ends early
    if not kept:
        raise SplatError("no frame could be read")
    # sorted by name, pictures of one direction come together: a trainer that holds out
    # every 8th picture then holds out a spread of places, not one whole direction
    images.sort(key=lambda im: im["name"])
    for i, im in enumerate(images):
        im["id"] = i + 1

    # ---- the starting points
    if cloud is None:
        found = [job / n for n in ("cloud.ply", "cloud.las", "cloud.laz", "cloud.xyz") if (job / n).exists()]
        cloud = read_cloud(found[0]) if found else None
    kept_centres = np.array([k["position"] for k in kept], np.float64)
    places = _load_places(tour)
    tracks = None
    if cloud is not None and len(cloud):
        points = thin(cloud, opt.point_spacing, max_points=opt.max_points)
        if cloud.rgb is None:
            warnings.append("the point cloud has no colours: the starting points are grey")
        if opt.depth_points > 0:
            tracks = depth_tracks(points.xyz, images, size=size, focal=focal, per_image=opt.depth_points,
                                  point_size=opt.point_spacing)
        cover = coverage_report(cloud, kept_centres, places=places)
        warnings += cover["warnings"]
    else:
        points = Cloud(xyz=np.zeros((0, 3), np.float32), rgb=np.zeros((0, 3), np.uint8))
        cover = {"report": None}
        warnings.append("no point cloud: the dataset has no starting points, and the trainer will start "
                        "from random ones")
    write_colmap(out / "sparse" / "0", size=size, focal=focal, images=images, points=points, tracks=tracks)
    if len(points):
        write_points_ply(out / "sparse_pc.ply", points)

    # ---- the same cameras for nerfstudio
    transforms = {
        "camera_model": "PINHOLE", "w": size, "h": size,
        "fl_x": focal, "fl_y": focal, "cx": size / 2.0, "cy": size / 2.0,
        "k1": 0.0, "k2": 0.0, "p1": 0.0, "p2": 0.0,
        "frames": [],
    }
    if len(points):
        transforms["ply_file_path"] = "sparse_pc.ply"
    for im in images:
        entry = {"file_path": f"images/{im['name']}", "colmap_im_id": im["id"],
                 "transform_matrix": nerfstudio_matrix(im["centre"], im["world_from_view"]).tolist()}
        if im["view"] in mask_files:
            entry["mask_path"] = mask_files[im["view"]]
        transforms["frames"].append(entry)
    (out / "transforms.json").write_text(json.dumps(transforms, indent=1), encoding="utf-8")

    # ---- summary and warnings
    used = scores[np.isfinite(scores)]
    kept_scores = np.array([k["sharpness"] for k in kept])
    soft = int((kept_scores < opt.min_sharpness_ratio * np.median(used)).sum()) if len(used) else 0
    if soft:
        warnings.append(f"{soft} of the {len(kept)} kept frames are much softer than the rest (moving too "
                        f"fast, or dim light)")
    if len(kept) < 30:
        warnings.append(f"only {len(kept)} frames were kept: too few for a good splat of a whole apartment")
    if dropped_views:
        warnings.append(f"{len(dropped_views)} of {len(dropped_views) + len(views)} view directions are left "
                        f"out by the operator mask. The mask is a placeholder until it is checked on a real "
                        f"frame with: python -m mantis_tour.splat mask-preview")
    if given is None:
        step = np.linalg.norm(np.diff(kept_centres, axis=0), axis=1) if len(kept) > 1 else np.zeros(0)
        dt = np.diff([k["time"] for k in kept]) if len(kept) > 1 else np.zeros(0)
        speed = step / np.maximum(dt, 1e-6)
        if len(speed) and float(np.percentile(speed, 90)) > 1.2:
            warnings.append(f"the walk is fast ({float(np.percentile(speed, 90)):.1f} m/s in places): frames "
                            f"will be blurred. Walk at about 0.5 m/s.")
    lo, hi = kept_centres.min(axis=0), kept_centres.max(axis=0)
    summary = {
        "format": "mantis-splat-dataset", "version": 1,
        "job": str(job), "made": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "source": {"kind": type(source).__name__, "width": source.width, "height": source.height,
                   "fps": getattr(source, "fps", None), "frames": int(len(times)),
                   "frames_on_path": int(ok.sum()), "exact_frame_times": bool(source.exact_times),
                   "video_start": video_start, "poses_from": pose_from},
        "rig": {"name": rig.name, "camera_offset": list(rig.camera_offset), "camera_yaw_deg": rig.camera_yaw_deg,
                "camera_pitch_deg": rig.camera_pitch_deg, "camera_roll_deg": rig.camera_roll_deg},
        "selection": {"spacing_m": opt.spacing, "turn_deg": opt.turn_deg, "stretches": n_windows,
                      "frames_kept": len(kept)},
        "views": {"per_frame": len(views), "directions": [v.tag for v in views], "fov_deg": opt.fov_deg,
                  "size": size, "focal_px": round(focal, 4), "left_out": dropped_views,
                  "masks": mask_files, "mask": [m.to_json() for m in regions]},
        "images": len(images),
        "points": {"count": int(len(points)), "spacing_m": opt.point_spacing,
                   "depth_points_per_image": opt.depth_points},
        "extent": {"camera_min": [round(float(v), 3) for v in lo], "camera_max": [round(float(v), 3) for v in hi],
                   "path_length_m": round(float(np.linalg.norm(np.diff(kept_centres, axis=0), axis=1).sum()), 2)
                   if len(kept) > 1 else 0.0},
        "coverage": cover["report"],
        "world": "metres, Z up, the same frame as the tour: train without re-centring or re-scaling",
        "warnings": warnings,
        "frames": kept,
        "seconds": round(time.time() - t_begin, 1),
    }
    (out / "dataset.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    log(f"kept {len(kept)} frames -> {len(images)} pictures, {len(points)} starting points  "
        f"({summary['seconds']} s)")
    for w in warnings:
        log(f"warning: {w}")
    return summary


# --------------------------------------------------------------- splat files

@dataclass
class Splat:
    """A set of Gaussians as the standard 3DGS PLY keeps them.

    xyz      (N, 3) centres, metres
    f_dc     (N, 3) base colour as the first spherical-harmonic term: colour = 0.5 + 0.2821 * f_dc
    opacity  (N,)   before the sigmoid: opacity = 1 / (1 + exp(-value))
    scale    (N, 3) natural log of the three radii (one standard deviation), metres
    rot      (N, 4) unit quaternion qw qx qy qz of the Gaussian's own axes in the world
    f_rest   (N, 3 * k) the view-dependent colour terms, all red, then all green, then all blue
    """
    xyz: np.ndarray
    f_dc: np.ndarray
    opacity: np.ndarray
    scale: np.ndarray
    rot: np.ndarray
    f_rest: np.ndarray | None = None

    def __len__(self) -> int:
        return len(self.xyz)

    @property
    def sh_degree(self) -> int:
        k = 0 if self.f_rest is None else self.f_rest.shape[1] // 3
        return {0: 0, 3: 1, 8: 2, 15: 3, 24: 4}.get(k, 0)

    def rgb(self) -> np.ndarray:
        return np.clip(0.5 + SH_C0 * self.f_dc, 0.0, 1.0)

    def alpha(self) -> np.ndarray:
        return 1.0 / (1.0 + np.exp(-self.opacity.astype(np.float64)))

    def take(self, rows: np.ndarray) -> "Splat":
        return Splat(self.xyz[rows], self.f_dc[rows], self.opacity[rows], self.scale[rows], self.rot[rows],
                     None if self.f_rest is None else self.f_rest[rows])


def write_splat_ply(path: str | Path, splat: Splat) -> None:
    """Write the standard 3DGS PLY (the layout of the original INRIA code, which every viewer reads)."""
    n = len(splat)
    rest = 0 if splat.f_rest is None else splat.f_rest.shape[1]
    names = (["x", "y", "z", "nx", "ny", "nz", "f_dc_0", "f_dc_1", "f_dc_2"]
             + [f"f_rest_{i}" for i in range(rest)]
             + ["opacity", "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"])
    data = np.zeros((n, len(names)), "<f4")
    data[:, 0:3] = splat.xyz
    data[:, 6:9] = splat.f_dc
    if rest:
        data[:, 9:9 + rest] = splat.f_rest
    data[:, 9 + rest] = splat.opacity
    data[:, 10 + rest:13 + rest] = splat.scale
    data[:, 13 + rest:17 + rest] = splat.rot
    header = ["ply", "format binary_little_endian 1.0", f"element vertex {n}"]
    header += [f"property float {name}" for name in names] + ["end_header"]
    with open(path, "wb") as fh:
        fh.write(("\n".join(header) + "\n").encode("ascii"))
        fh.write(data.tobytes())


_PLY_NUMPY = {"char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1", "short": "i2", "int16": "i2",
              "ushort": "u2", "uint16": "u2", "int": "i4", "int32": "i4", "uint": "u4", "uint32": "u4",
              "float": "f4", "float32": "f4", "double": "f8", "float64": "f8"}


def read_splat_ply(path: str | Path) -> Splat:
    """Read a 3DGS PLY as written by the INRIA code, gsplat or nerfstudio."""
    path = Path(path)
    with path.open("rb") as fh:
        if fh.readline().strip() != b"ply":
            raise SplatError(f"{path.name} is not a PLY file")
        fmt, count, props, in_vertex = None, 0, [], False
        while True:
            line = fh.readline()
            if not line:
                raise SplatError(f"{path.name}: the header never ends")
            parts = line.decode("ascii", "replace").split()
            if not parts:
                continue
            if parts[0] == "format":
                fmt = parts[1]
            elif parts[0] == "element":
                in_vertex = parts[1] == "vertex"
                if in_vertex:
                    count = int(parts[2])
            elif parts[0] == "property" and in_vertex:
                props.append((parts[2], _PLY_NUMPY[parts[1]]))
            elif parts[0] == "end_header":
                break
        if fmt != "binary_little_endian":
            raise SplatError(f"{path.name}: only binary little-endian PLY files are read")
        rec = np.frombuffer(fh.read(), dtype=np.dtype([(n, "<" + t) for n, t in props]), count=count)
    have = set(rec.dtype.names)
    need = {"x", "y", "z", "f_dc_0", "opacity", "scale_0", "rot_0"}
    if not need <= have:
        if {"packed_position", "min_x"} & have or "packed_position" in have:
            raise SplatError(f"{path.name} is a compressed PLY; export the plain 3DGS PLY instead")
        raise SplatError(f"{path.name} is not a Gaussian splat PLY (missing {sorted(need - have)})")

    def cols(prefix: str, n: int) -> np.ndarray:
        return np.column_stack([rec[f"{prefix}{i}"] for i in range(n)]).astype(np.float32)

    rest = sum(1 for n in rec.dtype.names if n.startswith("f_rest_"))
    return Splat(
        xyz=np.column_stack([rec["x"], rec["y"], rec["z"]]).astype(np.float32),
        f_dc=cols("f_dc_", 3), opacity=rec["opacity"].astype(np.float32),
        scale=cols("scale_", 3), rot=cols("rot_", 4),
        f_rest=cols("f_rest_", rest) if rest else None)


def write_spz(path: str | Path, splat: Splat, *, version: int = 3, fractional_bits: int = 12) -> None:
    """Write the splat as .spz (Niantic's open format, gzip layout): about a tenth of the PLY.

    Numbers are rounded: positions to 1/4096 m, colours and opacity to 8 bits, sizes to
    1/16 of a natural-log step, rotations to 10 bits (version 3) or 8 bits (version 2).
    Positions are written as they are, in the tour's own Z-up frame, with no axis flip.
    """
    if version not in (2, 3):
        raise SplatError("only .spz versions 2 and 3 are written")
    n = len(splat)
    limit = (1 << 23) - 1
    fixed = np.round(splat.xyz.astype(np.float64) * (1 << fractional_bits)).astype(np.int64)
    if np.abs(fixed).max(initial=0) > limit:
        raise SplatError("the splat is too large for .spz at this precision; lower fractional_bits")
    fixed &= 0xFFFFFF
    pos = np.stack([fixed & 255, (fixed >> 8) & 255, (fixed >> 16) & 255], axis=-1).astype(np.uint8)

    def u8(x: np.ndarray) -> np.ndarray:
        return np.clip(np.round(x), 0, 255).astype(np.uint8)

    alphas = u8(splat.alpha() * 255.0)
    colors = u8(splat.f_dc.astype(np.float64) * (0.15 * 255.0) + 0.5 * 255.0)
    scales = u8((splat.scale.astype(np.float64) + 10.0) * 16.0)
    q = splat.rot.astype(np.float64)[:, [1, 2, 3, 0]]                       # to x y z w
    q /= np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-12)
    if version == 2:
        q = np.where(q[:, 3:4] < 0, -q, q)
        rot = u8(q[:, :3] * 127.5 + 127.5)
    else:
        largest = np.argmax(np.abs(q), axis=1)
        negate = q[np.arange(n), largest] < 0
        comp = largest.astype(np.uint32)
        for i in range(4):
            mag = (511.0 * (np.abs(q[:, i]) / math.sqrt(0.5)) + 0.5).astype(np.uint32)
            bit = ((q[:, i] < 0) ^ negate).astype(np.uint32)
            comp = np.where(i != largest, (comp << np.uint32(10)) | (bit << np.uint32(9)) | np.minimum(mag, 511),
                            comp).astype(np.uint32)
        rot = comp.astype("<u4").view(np.uint8).reshape(n, 4)
    degree = splat.sh_degree
    sh = b""
    if degree:
        k = splat.f_rest.shape[1] // 3
        coeff = splat.f_rest.astype(np.float64).reshape(n, 3, k).transpose(0, 2, 1)   # (N, k, colour)
        value = np.round(coeff * 128.0) + 128.0
        bucket = np.where(np.arange(k) < 3, 1 << (8 - 5), 1 << (8 - 4))[None, :, None]
        value = (value + bucket // 2) // bucket * bucket
        sh = np.clip(value, 0, 255).astype(np.uint8).tobytes()
    header = (np.array([0x5053474E, version, n], "<u4").tobytes()
              + bytes([degree, fractional_bits, 0, 0]))
    with gzip.open(path, "wb", compresslevel=6) as fh:
        fh.write(header + pos.tobytes() + alphas.tobytes() + colors.tobytes() + scales.tobytes()
                 + rot.tobytes() + sh)


def read_spz(path: str | Path) -> Splat:
    """Read back a version 2 or 3 .spz (used to check `write_spz`)."""
    raw = gzip.decompress(Path(path).read_bytes())
    magic, version, n = np.frombuffer(raw, "<u4", 3)
    if magic != 0x5053474E or version not in (2, 3):
        raise SplatError(f"{Path(path).name}: not a version 2 or 3 .spz file")
    degree, bits = raw[12], raw[13]
    k = {0: 0, 1: 3, 2: 8, 3: 15, 4: 24}[degree]
    at = 16

    def take(count: int) -> np.ndarray:
        nonlocal at
        out = np.frombuffer(raw, np.uint8, count, at)
        at += count
        return out

    p = take(n * 9).reshape(n, 3, 3).astype(np.int64)
    fixed = p[..., 0] | (p[..., 1] << 8) | (p[..., 2] << 16)
    fixed = np.where(fixed & 0x800000, fixed - (1 << 24), fixed)
    xyz = (fixed / float(1 << bits)).astype(np.float32)
    a = np.clip(take(n).astype(np.float64) / 255.0, 1e-6, 1 - 1e-6)
    opacity = np.log(a / (1 - a)).astype(np.float32)
    f_dc = ((take(n * 3).reshape(n, 3).astype(np.float64) / 255.0 - 0.5) / 0.15).astype(np.float32)
    scale = (take(n * 3).reshape(n, 3).astype(np.float64) / 16.0 - 10.0).astype(np.float32)
    if version == 2:
        v = take(n * 3).reshape(n, 3).astype(np.float64) / 127.5 - 1.0
        w = np.sqrt(np.maximum(0.0, 1.0 - np.sum(v * v, axis=1)))
        q = np.column_stack([v, w])
    else:
        comp = take(n * 4).view("<u4").astype(np.uint32).copy()
        largest = (comp >> np.uint32(30)).astype(np.int64)
        q = np.zeros((n, 4))
        for i in (3, 2, 1, 0):
            use = i != largest
            mag = (comp & np.uint32(511)).astype(np.float64) / 511.0 * math.sqrt(0.5)
            sign = np.where((comp >> np.uint32(9)) & np.uint32(1), -1.0, 1.0)
            q[use, i] = (mag * sign)[use]
            comp = np.where(use, comp >> np.uint32(10), comp)
        rest = np.sqrt(np.maximum(0.0, 1.0 - np.sum(q * q, axis=1)))
        q[np.arange(n), largest] = rest
    rot = q[:, [3, 0, 1, 2]].astype(np.float32)
    f_rest = None
    if k:
        coeff = (take(n * k * 3).reshape(n, k, 3).astype(np.float64) - 128.0) / 128.0
        f_rest = coeff.transpose(0, 2, 1).reshape(n, 3 * k).astype(np.float32)
    return Splat(xyz, f_dc, opacity, scale, rot, f_rest)


def _splat_info(splat: Splat, file: str, kind: str, note: str, extra: dict | None = None) -> dict:
    lo, hi = splat.xyz.min(axis=0), splat.xyz.max(axis=0)
    info = {"format": "mantis-splat", "version": 1, "file": file, "kind": kind, "count": int(len(splat)),
            "shDegree": splat.sh_degree,
            "bounds": [[round(float(v), 3) for v in lo], [round(float(v), 3) for v in hi]],
            "note": note, "made": time.strftime("%Y-%m-%dT%H:%M:%S")}
    info.update(extra or {})
    return info


def save_for_tour(tour: str | Path, splat: Splat, *, kind: str, note: str, compact: bool = False,
                  extra: dict | None = None, name: str | None = None) -> dict:
    """Put a splat in a tour folder for the splat page, with a small splat.json beside it."""
    tour = Path(tour)
    name = name or ("splat.spz" if compact else "splat.ply")
    if name.lower().endswith(".spz"):
        write_spz(tour / name, splat)
    else:
        write_splat_ply(tour / name, splat)
    info = _splat_info(splat, name, kind, note, extra)
    info["bytes"] = (tour / name).stat().st_size
    (tour / "splat.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    listed = tour / "tour.json"
    if listed.is_file():
        # the photo tour reads this to know whether to offer the 3D view (it offers only a trained one)
        data = json.loads(listed.read_text(encoding="utf-8"))
        data["splat"] = {"info": "splat.json", "kind": kind}
        listed.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return info


# ---------------------------------------------------- stand-in from the model

STAND_IN_NOTE = ("Stand-in made from the scan's surface model. It is not a trained Gaussian splat: "
                 "it shows where a splat will sit, not how one will look.")


def from_model(tour: str | Path, out: str | Path | None = None, *, spacing: float = 0.02,
               compact: bool | None = None, log: Callable = print) -> dict:
    """Make a stand-in splat from the tour's surface model and its wrapped picture.

    One small flat Gaussian is put on the surface every `spacing` metres, lying in the
    surface, with the colour the model has there. This is NOT a trained splat: it has no
    more detail than the model and no view-dependent shine. It exists so the splat page
    and the hand-over from the tour can be built and tested before a real one is trained.
    """
    from .mesh import read_model

    tour = Path(tour)
    info = json.loads((tour / "tour.json").read_text(encoding="utf-8")).get("model")
    if not info:
        raise SplatError(f"{tour} has no surface model: build the tour with the model first")
    vertices, triangles, uv = read_model(tour, info)
    with Image.open(tour / info["texture"]) as im:
        texture = np.asarray(im.convert("RGB"), np.float32)
    tex_size = texture.shape[0]

    a, b, c = (vertices[triangles[:, i]].astype(np.float64) for i in range(3))
    ua, ub, uc = (uv[triangles[:, i]].astype(np.float64) for i in range(3))
    normal = np.cross(b - a, c - a)
    area3 = 0.5 * np.linalg.norm(normal, axis=1)
    area_uv = 0.5 * np.abs((ub[:, 0] - ua[:, 0]) * (uc[:, 1] - ua[:, 1]) - (uc[:, 0] - ua[:, 0]) * (ub[:, 1] - ua[:, 1]))
    good = (area3 > 1e-10) & (area_uv > 1e-12)
    metres_per_texel = np.sqrt(area3[good] / area_uv[good]) / tex_size
    typical = float(np.average(metres_per_texel, weights=area3[good]))
    step = max(1, int(round(spacing / typical)))        # one Gaussian every `step` texels
    grid = int(math.ceil(tex_size / step))

    # which triangle lies under each sample spot of the wrapped picture
    from PIL import ImageDraw
    canvas = Image.new("I", (grid, grid), 0)
    draw = ImageDraw.Draw(canvas)
    scale = grid  # uv 0..1 -> sample grid
    for i in np.flatnonzero(good):
        draw.polygon([(ua[i, 0] * scale, ua[i, 1] * scale), (ub[i, 0] * scale, ub[i, 1] * scale),
                      (uc[i, 0] * scale, uc[i, 1] * scale)], fill=int(i) + 1, outline=int(i) + 1)
    owner = np.asarray(canvas, np.int64) - 1
    rows, cols = np.nonzero(owner >= 0)
    tri = owner[rows, cols]
    p = np.column_stack([(cols + 0.5) / grid, (rows + 0.5) / grid])          # the spot's place in the picture

    # where that spot is on the triangle (weights of its three corners)
    v0, v1, v2 = ub[tri] - ua[tri], uc[tri] - ua[tri], p - ua[tri]
    den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
    w1 = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
    w2 = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
    w = np.clip(np.column_stack([1.0 - w1 - w2, w1, w2]), 0.0, 1.0)
    w /= w.sum(axis=1, keepdims=True)
    xyz = w[:, 0:1] * a[tri] + w[:, 1:2] * b[tri] + w[:, 2:3] * c[tri]
    spot = w[:, 0:1] * ua[tri] + w[:, 1:2] * ub[tri] + w[:, 2:3] * uc[tri]

    # colour: the wrapped picture at that spot
    tx = np.clip(spot[:, 0] * tex_size - 0.5, 0, tex_size - 1)
    ty = np.clip(spot[:, 1] * tex_size - 0.5, 0, tex_size - 1)
    x0, y0 = np.floor(tx).astype(np.int64), np.floor(ty).astype(np.int64)
    x1, y1 = np.minimum(x0 + 1, tex_size - 1), np.minimum(y0 + 1, tex_size - 1)
    fx, fy = (tx - x0)[:, None], (ty - y0)[:, None]
    rgb = ((texture[y0, x0] * (1 - fx) + texture[y0, x1] * fx) * (1 - fy)
           + (texture[y1, x0] * (1 - fx) + texture[y1, x1] * fx) * fy) / 255.0

    # each Gaussian lies flat in its triangle: two wide axes in the surface, a thin one across it
    n_unit = normal / np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-20)
    t1 = (b - a) / np.maximum(np.linalg.norm(b - a, axis=1, keepdims=True), 1e-20)
    t2 = np.cross(n_unit, t1)
    quat_tri = matrix_to_quat(np.stack([t1, t2, n_unit], axis=-1))            # qx qy qz qw
    q = quat_tri[tri][:, [3, 0, 1, 2]]
    local = np.sqrt(area3[tri] / np.maximum(area_uv[tri], 1e-12)) / tex_size * step      # metres between spots here
    local = np.clip(local, 0.4 * spacing, 2.5 * spacing)
    # wide enough that neighbours close the gaps between them: at 0.62 of the spacing the
    # background showed through as a fine grid, at 0.8 it does not
    sigma = 0.8 * local
    scale_log = np.log(np.column_stack([sigma, sigma, 0.12 * sigma]))

    splat = Splat(xyz=xyz.astype(np.float32), f_dc=((rgb - 0.5) / SH_C0).astype(np.float32),
                  opacity=np.full(len(xyz), math.log(0.97 / 0.03), np.float32),
                  scale=scale_log.astype(np.float32), rot=q.astype(np.float32))
    extra = {"source": "model", "spacing_m": round(float(np.median(local)), 4)}
    if out is None:
        result = save_for_tour(tour, splat, kind="stand-in", note=STAND_IN_NOTE, compact=bool(compact), extra=extra)
    else:
        out = Path(out)
        compact = out.suffix.lower() == ".spz" if compact is None else compact
        if out.parent.resolve() == tour.resolve():
            result = save_for_tour(tour, splat, kind="stand-in", note=STAND_IN_NOTE, extra=extra, name=out.name)
        else:
            (write_spz if out.suffix.lower() == ".spz" else write_splat_ply)(out, splat)
            result = _splat_info(splat, out.name, "stand-in", STAND_IN_NOTE, extra)
    log(f"stand-in splat: {len(splat)} Gaussians, one every {extra['spacing_m'] * 100:.1f} cm "
        f"({result.get('bytes', 0) / 1e6:.1f} MB). This is not a trained splat.")
    return result


# ------------------------------------------------- bringing a trained splat in

def import_trained(source: str | Path, tour: str | Path, *, compact: bool = False, margin: float = 1.0,
                   min_opacity: float = 0.0, log: Callable = print) -> dict:
    """Put a trained splat (3DGS PLY, already in the tour's own metres and Z-up frame) into a tour.

    Gaussians further than `margin` metres outside the tour's scan are dropped: they are
    the "floaters" a trainer leaves in empty space. Nothing is turned or scaled, so the
    splat must have been trained without re-centring (see docs/gaussian-splatting.md).
    """
    tour = Path(tour)
    splat = read_splat_ply(source)
    before = len(splat)
    info = json.loads((tour / "tour.json").read_text(encoding="utf-8"))
    box = None
    if info.get("model"):
        box = np.array(info["model"]["bounds"], np.float64)
    elif info.get("panos"):
        pos = np.array([p["position"] for p in info["panos"]], np.float64)
        box = np.array([pos.min(axis=0) - 6.0, pos.max(axis=0) + 6.0])
    keep = np.isfinite(splat.xyz).all(axis=1) & np.isfinite(splat.scale).all(axis=1)
    if box is not None:
        keep &= np.all((splat.xyz >= box[0] - margin) & (splat.xyz <= box[1] + margin), axis=1)
    if min_opacity > 0:
        keep &= splat.alpha() >= min_opacity
    splat = splat.take(np.flatnonzero(keep))
    if not len(splat):
        raise SplatError("nothing of the splat lies inside the tour. Was it trained with re-centring or "
                         "re-scaling switched on? See docs/gaussian-splatting.md.")
    inside = len(splat) / max(before, 1)
    result = save_for_tour(tour, splat, kind="trained", note="", compact=compact,
                           extra={"source": Path(source).name, "dropped": before - len(splat)})
    log(f"trained splat: kept {len(splat)} of {before} Gaussians ({result['bytes'] / 1e6:.1f} MB)")
    if inside < 0.5:
        log("warning: more than half of the splat lies outside the tour; check that it was trained "
            "in the tour's own frame")
    return result


# ------------------------------------------------------------- mask preview

def estimate_video_start(job: str | Path, *, around: float = 0.0, search: float = 3.0, samples: int = 40,
                         width: int = 512, point_spacing: float = 0.05, max_points: int = 60_000,
                         max_range: float = 8.0, mask: tuple | None = None, log: Callable = print) -> dict:
    """Estimate `--video-start` from the data: try clock offsets, keep the one where the scan fits the frames.

    For each candidate offset the camera is placed where the scanner path says it was at
    that time, the scan's coloured points it would see are drawn into the frame, and their
    colours are compared with the frame's own. When the offset is right the points land
    on the things they belong to and the colours agree; when it is wrong they land
    somewhere else. Offsets from `around - search` to `around + search` seconds are tried.

    It needs a scan with colours and a walk that actually moves. It is an estimate to be
    checked, not a measurement: tested on made-up data only (tests/test_splat.py).
    """
    job = Path(job)
    videos = [p for p in sorted(job.iterdir()) if p.is_file() and p.stem.lower() == "video"
              and p.suffix.lower() in {".mp4", ".mov", ".mkv", ".m4v"}]
    if videos:
        source = VideoSource(videos[0], start=0.0)
        source.count_frames()
    elif (job / "frames").is_dir():
        source = FolderSource(job / "frames", start=0.0)
        if source.poses is not None:
            raise SplatError("frames.csv gives each frame its own pose: there is no clock offset to find")
    else:
        raise SplatError(f"{job} has no video.mp4 and no frames/ folder")
    if not (job / "trajectory.txt").exists():
        raise SplatError(f"{job} has no trajectory.txt")
    traj = read_tum(job / "trajectory.txt")
    rig = SplatRig.load(job / "rig.json" if (job / "rig.json").exists() else None)
    regions = rig.mask if mask is None else mask
    found = [job / n for n in ("cloud.ply", "cloud.las", "cloud.laz", "cloud.xyz") if (job / n).exists()]
    if not found:
        raise SplatError(f"{job} has no cloud file: the scan is what the frames are compared with")
    cloud = read_cloud(found[0])
    if cloud.rgb is None:
        raise SplatError("the scan has no colours, so it cannot be compared with the frames")
    cloud = thin(cloud, point_spacing, max_points)
    points, colours = cloud.xyz.astype(np.float64), cloud.rgb.astype(np.float32)

    # frames spread over the part of the video that stays on the path for every offset tried
    rel = np.asarray(source.times, np.float64)
    usable = np.flatnonzero((rel + around - search >= traj.t[0]) & (rel + around + search <= traj.t[-1]))
    if len(usable) < 3:
        raise SplatError(
            f"too little of the video lies on the scanner path for offsets {around - search:.2f}..{around + search:.2f} s "
            f"(video {rel[0]:.2f}..{rel[-1]:.2f} s long, path {traj.t[0]:.2f}..{traj.t[-1]:.2f} s). "
            "Give a closer --around or a smaller --search.")
    pick = usable[np.unique(np.linspace(0, len(usable) - 1, min(samples, len(usable))).round().astype(int))]
    wanted = np.zeros(len(rel), bool)
    wanted[pick] = True
    height = width // 2
    frames = {}
    stream = source.frames(wanted)
    try:
        for index, frame in stream:
            if wanted[index]:
                frames[index] = np.asarray(Image.fromarray(frame).resize((width, height), Image.BOX), np.float32)
    finally:
        stream.close()
    pick = np.array([i for i in pick if i in frames])
    offset_xyz, photo = np.asarray(rig.camera_offset, np.float64), rig.photo_in_scanner()

    def score(delta: float) -> float:
        s_xyz, s_quat, ok = interpolate_pose(traj, rel[pick] + around + delta)
        s_rot = quat_to_matrix(s_quat)
        got = []
        for k, index in enumerate(pick):
            if not ok[k]:
                continue
            centre = s_xyz[k] + s_rot[k] @ offset_xyz
            seen = np.flatnonzero(visible_from(points, centre, max_range=max_range, point_size=point_spacing))
            direction = (points[seen] - centre) @ (s_rot[k] @ photo)          # into the photo frame
            for region in regions:                                            # not where the operator stands
                clear = ~region.covers(direction)
                direction, seen = direction[clear], seen[clear]
            if len(direction) < 30:
                continue
            px, py = direction_to_equirect(direction, width, height)
            col = np.clip(np.round(px).astype(int), 0, width - 1)
            row = np.clip(np.round(py).astype(int), 0, height - 1)
            a = frames[index][row, col]
            b = colours[seen]
            a = a - a.mean(axis=0)
            b = b - b.mean(axis=0)
            bottom = float(np.sqrt((a * a).sum() * (b * b).sum()))
            if bottom > 0:
                got.append(float((a * b).sum()) / bottom)
        return float(np.mean(got)) if len(got) >= 3 else float("nan")

    coarse_step = 0.1
    coarse = np.arange(-search, search + 1e-9, coarse_step)
    coarse_scores = np.array([score(d) for d in coarse])
    if not np.isfinite(coarse_scores).any():
        raise SplatError("no frame could be compared with the scan: is the scan in the same place as the path?")
    centre_d = float(coarse[int(np.nanargmax(coarse_scores))])
    fine = np.arange(centre_d - 0.15, centre_d + 0.15 + 1e-9, 0.01)
    fine_scores = np.array([score(d) for d in fine])
    k = int(np.nanargmax(fine_scores))
    best = float(fine[k])
    if 0 < k < len(fine) - 1 and np.isfinite(fine_scores[k - 1:k + 2]).all():
        l, m, r = fine_scores[k - 1:k + 2]                      # the top of a parabola through three points
        bend = l - 2 * m + r
        if bend < 0:
            best += 0.01 * 0.5 * (l - r) / bend
    peak = float(np.nanmax(fine_scores))
    typical = float(np.nanmedian(coarse_scores))
    spread = float(np.nanstd(coarse_scores))
    # how far the best offset stands out from the rest; a second, separate peak nearly as high is a bad sign
    apart = np.abs(coarse - centre_d) > 0.5
    rival = float(np.nanmax(coarse_scores[apart])) if apart.any() and np.isfinite(coarse_scores[apart]).any() else float("nan")
    warnings = []
    if abs(centre_d) > search - 0.25:
        warnings.append("the best offset is at the edge of the range tried: search again around it")
    if not (peak - typical > 3 * max(spread, 1e-6) or peak - typical > 0.1):
        warnings.append("the best offset barely stands out from the others: do not trust it")
    if np.isfinite(rival) and peak - rival < 0.25 * (peak - typical):
        warnings.append("another offset fits almost as well: do not trust it without checking by eye")
    result = {
        "video_start": round(around + best, 3), "offset_from_guess": round(best, 3),
        "agreement": round(peak, 3), "typical_agreement": round(typical, 3),
        "next_best_elsewhere": None if not np.isfinite(rival) else round(rival, 3),
        "frames_compared": int(len(pick)), "points": int(len(points)),
        "searched": [round(around - search, 3), round(around + search, 3)],
        "curve": [[round(around + float(d), 2), None if not np.isfinite(v) else round(float(v), 3)]
                  for d, v in zip(coarse, coarse_scores)],
        "warnings": warnings,
        "note": "An estimate from colour agreement between the scan and the frames. Tested on made-up data only.",
    }
    log(f"best --video-start {result['video_start']} s  (agreement {peak:.3f}; typical elsewhere {typical:.3f}; "
        f"{len(pick)} frames, {len(points)} scan points)")
    for w in warnings:
        log(f"warning: {w}")
    return result


def mask_preview(frame: str | Path, out: str | Path, *, rig: SplatRig | None = None, views: int = 8,
                 fov_deg: float = 90.0, overlap: float = 0.05) -> dict:
    """Draw the operator mask and the view directions over one 360 frame, to check them by eye."""
    rig = rig or SplatRig()
    with Image.open(frame) as im:
        img = np.asarray(im.convert("RGB"), np.float32)
    h, w = img.shape[:2]
    scale = max(1, w // 2048)
    img = img[::scale, ::scale]
    h, w = img.shape[:2]
    dirs = equirect_directions(w, h)
    hit = np.zeros((h, w), bool)
    for region in rig.mask:
        hit |= region.covers(dirs)
    img[hit] = img[hit] * 0.35 + np.array([200.0, 40.0, 40.0]) * 0.65
    kept, dropped = [], []
    for view in default_views(views):
        share = float(mask_of_view(view, 96, fov_deg, rig.mask).mean())
        (dropped if share > overlap else kept).append(view.tag)
        # outline of the view: its border pixels, sent back to the 360 picture
        edge = np.linspace(-1, 1, 400) * math.tan(math.radians(fov_deg) / 2)
        one = np.ones_like(edge)
        border = np.concatenate([np.column_stack([edge, -one * edge[-1], one]), np.column_stack([edge, one * edge[-1], one]),
                                 np.column_stack([-one * edge[-1], edge, one]), np.column_stack([one * edge[-1], edge, one])])
        px, py = direction_to_equirect(border @ view.rotation().T, w, h)
        colour = np.array([230.0, 80.0, 60.0]) if share > overlap else np.array([166.0, 220.0, 95.0])
        img[np.clip(np.round(py).astype(int), 0, h - 1), np.round(px).astype(int) % w] = colour
    Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB").save(out, quality=90)
    return {"kept": kept, "left_out": dropped, "mask": [m.to_json() for m in rig.mask]}


# ------------------------------------------------------------------ training

def train_commands(dataset: str | Path, *, result: str | Path | None = None, tour: str | Path | None = None,
                   max_steps: int = 30_000) -> dict:
    """The commands that train a splat from a prepared dataset. NOT RUN on the machine that wrote them.

    The option names were read from the trainers' own sources (gsplat examples/simple_trainer.py,
    nerfstudio's nerfstudio_dataparser.py and scripts/exporter.py); docs/gaussian-splatting.md says
    which lines, and what is still unproven. The options that matter most are the ones that
    stop the trainer from re-centring and re-scaling the scene: without them the result is
    not in the tour's metres and will not line up with the photos.
    """
    dataset = Path(dataset)
    result = Path(result) if result else dataset.parent / (dataset.name + "-result")
    tour_text = str(tour) if tour else "<tour>"
    last = max_steps - 1                         # gsplat names the file by the step counted from 0
    return {
        "gsplat (run inside the gsplat checkout's examples folder)": [
            f'python simple_trainer.py default --data_dir "{dataset}" --data_factor 1 '
            f'--result_dir "{result}" --no-normalize-world-space --max_steps {max_steps} '
            f'--save_ply --ply_steps {max_steps} --disable_viewer',
            f'python -m mantis_tour.splat import "{result / "ply" / f"point_cloud_{last}.ply"}" '
            f'--tour "{tour_text}" --compact',
        ],
        "nerfstudio": [
            f'ns-train splatfacto --data "{dataset}" --output-dir "{result}" --max-num-iterations {max_steps} '
            f'nerfstudio-data --orientation-method none --center-method none --auto-scale-poses False',
            f'ns-export gaussian-splat --load-config "{result}/<run folder>/config.yml" '
            f'--output-dir "{result / "export"}"',
            f'python -m mantis_tour.splat import "{result / "export" / "splat.ply"}" --tour "{tour_text}" --compact',
        ],
    }


# ------------------------------------------------------------------------ CLI

def _parse_mask(text: str) -> MaskRegion:
    parts = [float(v) for v in text.replace(":", ",").split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("a mask is four numbers: yaw,width,pitch_min,pitch_max")
    return MaskRegion(*parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m mantis_tour.splat",
        description="Gaussian splatting: prepare a training dataset from the walk-through video, and put "
                    "the result into a tour.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("prepare", help="write a training dataset from a job folder")
    p.add_argument("job", help="folder with video.mp4 (or frames/ and frames.csv), trajectory.txt, rig.json, cloud.ply")
    p.add_argument("--out", required=True, help="dataset folder to write")
    p.add_argument("--video-start", type=float, default=None,
                   help="time on the scanner's clock, in seconds, at which the first video frame was taken")
    p.add_argument("--tour", default=None, help="a built tour folder: its place names are used in warnings")
    p.add_argument("--spacing", type=float, default=0.25, help="metres walked between kept frames (default 0.25)")
    p.add_argument("--turn", type=float, default=45.0, help="or degrees turned (default 45)")
    p.add_argument("--views", type=int, default=8, help="flat pictures around the horizon per frame (default 8)")
    p.add_argument("--fov", type=float, default=90.0, help="field of view of each, degrees (default 90)")
    p.add_argument("--up", action="store_true", help="add a picture looking straight up")
    p.add_argument("--down", action="store_true", help="add a picture looking straight down")
    p.add_argument("--size", type=int, default=0, help="pixels across each picture (default: from the frame, at most 1600)")
    p.add_argument("--mask", type=_parse_mask, action="append", default=None, metavar="YAW,WIDTH,PITCH_MIN,PITCH_MAX",
                   help="a patch of the 360 picture to leave out (repeatable); replaces the rig's own mask")
    p.add_argument("--no-mask", action="store_true", help="leave nothing out")
    p.add_argument("--mask-overlap", type=float, default=0.05, help="a view more masked than this share is left out (default 0.05)")
    p.add_argument("--point-spacing", type=float, default=0.015, help="metres between starting points (default 0.015)")
    p.add_argument("--max-points", type=int, default=2_000_000)
    p.add_argument("--depth-points", type=int, default=0,
                   help="list this many seen scan points per picture, for trainers that use depth (default 0)")
    p.add_argument("--every", type=int, default=1, help="look at every n-th video frame only")
    p.add_argument("--max-frames", type=int, default=0, help="stop after this many kept frames (for a quick trial)")
    p.add_argument("--hwaccel", default=None, help="passed to ffmpeg as -hwaccel, for example cuda")
    p.add_argument("--quality", type=int, default=95, help="JPEG quality (default 95)")

    p = sub.add_parser("from-model", help="make a stand-in splat from a tour's surface model (not a trained splat)")
    p.add_argument("tour")
    p.add_argument("--out", default=None, help="file to write (default <tour>/splat.ply)")
    p.add_argument("--spacing", type=float, default=0.02, help="metres between Gaussians (default 0.02)")
    p.add_argument("--compact", action="store_true", help="write .spz instead of .ply")

    p = sub.add_parser("import", help="put a trained splat PLY into a tour folder")
    p.add_argument("ply")
    p.add_argument("--tour", required=True)
    p.add_argument("--compact", action="store_true", help="write .spz instead of .ply")
    p.add_argument("--margin", type=float, default=1.0, help="metres kept around the scan (default 1)")
    p.add_argument("--min-opacity", type=float, default=0.0)

    p = sub.add_parser("compress", help="standard splat PLY -> .spz")
    p.add_argument("ply")
    p.add_argument("--out", required=True)

    p = sub.add_parser("mask-preview", help="draw the operator mask over one 360 frame")
    p.add_argument("frame")
    p.add_argument("--out", required=True)
    p.add_argument("--rig", default=None)
    p.add_argument("--mask", type=_parse_mask, action="append", default=None)

    p = sub.add_parser("sync", help="estimate --video-start by trying clock offsets against the scan's colours")
    p.add_argument("job")
    p.add_argument("--around", type=float, default=0.0, help="your best guess of --video-start, seconds")
    p.add_argument("--search", type=float, default=3.0, help="seconds tried either side of the guess (default 3)")
    p.add_argument("--frames", type=int, default=40, help="frames compared (default 40)")
    p.add_argument("--no-mask", action="store_true", help="compare the whole picture, operator included")

    p = sub.add_parser("train", help="print the training commands for a dataset (they are not run here)")
    p.add_argument("dataset")
    p.add_argument("--result", default=None, help="folder for the trainer's output (default <dataset>-result)")
    p.add_argument("--tour", default=None, help="the tour folder the finished splat goes into")
    p.add_argument("--steps", type=int, default=30_000, help="training steps (default 30000)")

    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            mask = () if args.no_mask else (tuple(args.mask) if args.mask else None)
            options = PrepareOptions(
                spacing=args.spacing, turn_deg=args.turn, views=args.views, fov_deg=args.fov, up=args.up,
                down=args.down, size=args.size, mask=mask, mask_overlap=args.mask_overlap,
                point_spacing=args.point_spacing, max_points=args.max_points, depth_points=args.depth_points,
                jpeg_quality=args.quality, every=args.every, max_frames=args.max_frames, hwaccel=args.hwaccel)
            prepare(args.job, args.out, options=options, video_start=args.video_start, tour=args.tour)
        elif args.command == "from-model":
            from_model(args.tour, args.out, spacing=args.spacing, compact=args.compact or None)
        elif args.command == "import":
            import_trained(args.ply, args.tour, compact=args.compact, margin=args.margin,
                           min_opacity=args.min_opacity)
        elif args.command == "compress":
            splat = read_splat_ply(args.ply)
            write_spz(args.out, splat)
            print(f"{len(splat)} Gaussians: {Path(args.ply).stat().st_size / 1e6:.1f} MB -> "
                  f"{Path(args.out).stat().st_size / 1e6:.1f} MB")
        elif args.command == "mask-preview":
            rig = SplatRig.load(args.rig)
            if args.mask:
                rig.mask = tuple(args.mask)
            print(json.dumps(mask_preview(args.frame, args.out, rig=rig), indent=1))
        elif args.command == "sync":
            got = estimate_video_start(args.job, around=args.around, search=args.search, samples=args.frames,
                                       mask=() if args.no_mask else None)
            print("This is an estimate: confirm it by eye (prepare a short stretch and look at the pictures).")
            print(json.dumps({k: v for k, v in got.items() if k != "curve"}, indent=1))
        elif args.command == "train":
            print("These commands are for the PC with the NVIDIA card. They were not run where this was\n"
                  "written: no such card was there. Read docs/gaussian-splatting.md first, which says how\n"
                  "to install each trainer and what is still unproven.\n")
            for name, lines in train_commands(args.dataset, result=args.result, tour=args.tour,
                                              max_steps=args.steps).items():
                print(f"# {name}")
                for line in lines:
                    print(line)
                print()
    except (SplatError, FileNotFoundError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
