"""Orthographic tactical board terrain, using native chart art and registered model heights."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import hashlib
from io import BytesIO
import json
import math
from zipfile import BadZipFile

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QTransform

from ..map_terrain import LAND_HEIGHT, _alignment, read_raster
from ..ordinary_replay import _root
from ..tactical_map_catalog import _verified_bytes, load_map_catalog, read_map_art, read_map_preview


NATIVE_RELIEF_NAME = "tactical-relief-15.10.json"
NATIVE_RELIEF_SHA = "96aa58bd9cae48915a7f295a71f50a74e0143cda15f9a75610e69b121187ace0"
SURFACE_NAME = "tactical-surface-15.10.json"
SURFACE_SHA = "63b95f9e38a78babe4d8795b75ea48f1b7d136ea19dd32194dd79bcaa13b1a4c"


@dataclass(frozen=True)
class BoardProjection:
    frame: tuple[float, float, float, float]
    # Qt affine coefficients mapping normalized, north-up chart coordinates to widget pixels.
    coefficients: tuple[float, float, float, float, float, float]
    vertical_scale: float

    @classmethod
    def fit(cls, viewport: QRectF, bounds, azimuth=0., elevation=48., max_height=0.):
        """Fit the ground corners and maximum elevation with equal world-unit scales on all axes."""
        left, right, south, north = bounds
        width, depth = right - left, north - south
        if not all(math.isfinite(n) for n in (*bounds, azimuth, elevation, max_height)):
            raise ValueError("投影参数必须是有限数值")
        if min(width, depth, viewport.width(), viewport.height()) <= 0 or max_height < 0 or not 0 < elevation <= 90:
            raise ValueError("投影范围或仰角无效")
        angle = math.radians(azimuth)
        tilt = math.radians(elevation)
        c, s = math.cos(angle), math.sin(angle)
        horizontal = abs(c) * width + abs(s) * depth
        ground_depth = (abs(s) * width + abs(c) * depth) * math.sin(tilt)
        headroom = max_height * math.cos(tilt)
        scale = min(viewport.width() / horizontal, viewport.height() / (ground_depth + headroom))
        ux, uy = scale * width * c, scale * width * s * math.sin(tilt)
        vx, vy = -scale * depth * s, scale * depth * c * math.sin(tilt)
        cx, cy = viewport.center().x(), viewport.center().y() + scale * headroom / 2
        return cls(viewport.getRect(), (ux, uy, vx, vy, cx - (ux + vx) / 2, cy - (uy + vy) / 2),
                   scale * math.cos(tilt))

    def ground_transform(self):
        return QTransform(*self.coefficients)

    def project(self, u, v, height=0.):
        ux, uy, vx, vy, ox, oy = self.coefficients
        return QPointF(ox + ux * u + vx * v, oy + uy * u + vy * v - self.vertical_scale * height)


@dataclass(frozen=True, eq=False)
class BoardTerrain:
    bounds: tuple[float, float, float, float]
    kind: str
    texture: QImage
    heights: np.ndarray | None
    max_height: float
    source: str = "客户端小地图"


def _rgba(image):
    return np.frombuffer(image.bits(), np.uint8).reshape(image.height(), image.bytesPerLine())[
        :, :image.width() * 4].reshape(image.height(), image.width(), 4)


def _interpolate_centers(values, u, v):
    """Bilinear interpolation of cell-centered heights. Row zero is north."""
    rows, cols = values.shape
    x = np.clip(u * cols - .5, 0, cols - 1)
    y = np.clip(v * rows - .5, 0, rows - 1)
    x0, y0 = x.astype(np.intp), y.astype(np.intp)
    x1, y1 = np.minimum(x0 + 1, cols - 1), np.minimum(y0 + 1, rows - 1)
    fx, fy = x - x0, y - y0
    return ((values[y0, x0] * (1 - fx) + values[y0, x1] * fx) * (1 - fy)
            + (values[y1, x0] * (1 - fx) + values[y1, x1] * fx) * fy)


@lru_cache(maxsize=2)
def _manifest(name, digest):
    try:
        return json.loads(_verified_bytes(_root() / name, digest, 256 * 1024))
    except (OSError, ValueError):
        return {}


def _height_samples(row, expected, has_relief):
    root = _root().resolve()
    path = (root / expected).resolve()
    if row["path"] != expected or not path.is_relative_to(root):
        raise ValueError("地表资料路径与清单不符")
    payload = _verified_bytes(path, row["raster_sha256"], 256 * 1024)
    try:
        with np.load(BytesIO(payload), allow_pickle=False) as data:
            samples = data["height"]
    except (OSError, ValueError, KeyError, BadZipFile) as error:
        raise ValueError("无法解析地表高度栅格") from error
    if (samples.dtype != np.dtype("<f2") or samples.shape != (128, 128)
            or not np.isfinite(samples).all() or samples.min() < 0 or samples.max() > 5000
            or bool(np.any(samples > 0)) != has_relief):
        raise ValueError("地表高度栅格与清单不符")
    return samples


def _native_heights(entry, coast_digest, version):
    manifest = _manifest(NATIVE_RELIEF_NAME, NATIVE_RELIEF_SHA)
    if manifest.get("client_version") != version:
        return None
    row = manifest["maps"].get(entry.map_id)
    if (not row or row["status"] not in {"registered_relief", "registered_flat"}
            or tuple(row["bounds"] or ()) != entry.bounds or row["minimap_sha256"] != coast_digest):
        return None
    try:
        has_relief = row["status"] == "registered_relief"
        samples = _height_samples(row, f"tactical_relief/{entry.map_id}.npz", has_relief)
        return samples, has_relief, "客户端原生地形"
    except ValueError:
        return None


def _registered_heights(entry, coast_digest, version):
    native = _native_heights(entry, coast_digest, version)
    if native is not None:
        return native
    match = _alignment().get(version, {}).get(entry.map_id)
    if match and tuple(match["bounds"]) == entry.bounds and match["coast_sha256"] == coast_digest:
        raster = read_raster(entry.map_id)
        if raster and raster.bounds == entry.bounds and raster.digest == match["raster_sha256"]:
            return np.where(raster.heights > LAND_HEIGHT, raster.heights, 0.), match["has_relief"], "WoWSP 参考地形"
    return None


def _slope_light(raster, bounds, u, v):
    # World-unit normals keep illumination independent of the raster size and aspect.
    left, right, south, north = bounds
    dy, dx = np.gradient(raster.astype(np.float32), (north - south) / raster.shape[0],
                         (right - left) / raster.shape[1])
    lambert = (.55 * dx + .45 * dy + .70) / np.sqrt(1. + dx * dx + dy * dy)
    return _interpolate_centers(np.clip(.66 + .55 * lambert, .67, 1.20), u, v)


def has_surface_preview(map_id):
    """Check the small pinned index without decoding a chart or height array."""
    manifest = _manifest(SURFACE_NAME, SURFACE_SHA)
    return (manifest.get("client_version") == load_map_catalog().client_version
            and map_id in manifest["maps"] and manifest["maps"][map_id]["status"] in {"scene_surface", "flat_surface"})


def _scene_surface(map_id):
    row = _manifest(SURFACE_NAME, SURFACE_SHA)["maps"][map_id]
    has_relief = row["status"] == "scene_surface"
    bounds = tuple(row["bounds"])
    if (len(bounds) != 4 or not all(math.isfinite(value) for value in bounds)
            or bounds[0] >= bounds[1] or bounds[2] >= bounds[3]):
        raise ValueError("场景地表边界无效")
    raster = _height_samples(row, f"tactical_surface/{map_id}.npz", has_relief)
    side = raster.shape[0] * 3
    texture = QImage(side, side, QImage.Format.Format_RGBA8888)
    sea = (39, 81, 99, 255)
    pixels = _rgba(texture)
    pixels[:] = sea
    if not has_relief:
        return BoardTerrain(bounds, "surface", texture, None, 0., "原生地表")
    centers = (np.arange(side, dtype=np.float32) + .5) / side
    u, v = centers[None, :], centers[:, None]
    heights = _interpolate_centers(raster, u, v).astype(np.float32)
    peak = float(raster.max())
    raised = heights > 0
    relative = np.sqrt(heights[raised] / peak)
    # The untextured model uses a terrain palette. No coast, objects or grid are supplied by a minimap.
    palette = np.array([[209, 202, 165], [141, 169, 141], [123, 150, 136], [194, 192, 175]])
    levels = [0., .28, .67, 1.]
    colors = np.column_stack([np.interp(relative, levels, channel) for channel in palette.T])
    light = _slope_light(raster, bounds, u, v)
    pixels[raised, :3] = np.clip(colors * light[raised, None], 0, 255).astype(np.uint8)
    heights.setflags(write=False)
    return BoardTerrain(bounds, "surface", texture, heights, peak, "原生地表")


@lru_cache(maxsize=3)
def load_board_terrain(map_id: str) -> BoardTerrain | None:
    catalog = load_map_catalog()
    entry = next((m for m in catalog.maps if m.map_id == map_id), None)
    if entry is None:
        return None
    if not (entry.has_art or entry.preview_only):
        return _scene_surface(map_id) if has_surface_preview(map_id) else None
    water_bytes, land_bytes = (read_map_art if entry.has_art else read_map_preview)(map_id)
    water, land = (QImage.fromData(blob, "PNG") for blob in (water_bytes, land_bytes))
    if water.isNull() or land.isNull():
        raise ValueError("地图图层无法解码")
    width, height = land.width(), land.height()
    rgba = QImage.Format.Format_RGBA8888
    land = land.convertToFormat(rgba)
    texture = QImage(width, height, rgba)
    texture.fill(Qt.GlobalColor.transparent)
    with QPainter(texture) as painter:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(QRectF(texture.rect()), water)
        painter.drawImage(0, 0, land)
    if entry.bounds is None:
        return BoardTerrain((0., width / height, 0., 1.), "preview", texture, None, 0.)
    samples = _registered_heights(entry, hashlib.sha256(land_bytes).hexdigest(), entry.client_version)
    if samples is None:
        return BoardTerrain(entry.bounds, "art", texture, None, 0.)
    raster, has_relief, source = samples
    if not has_relief:
        return BoardTerrain(entry.bounds, "flat", texture, None, 0., source)
    # Keep original islands' alpha edges at sea level where the coarser model overlaps water.
    u = (np.arange(width, dtype=np.float32)[None, :] + .5) / width
    v = (np.arange(height, dtype=np.float32)[:, None] + .5) / height
    heights = _interpolate_centers(raster, u, v).astype(np.float32)
    heights[_rgba(land)[..., 3] <= 127] = 0.
    # Soft northwest illumination makes the actual slopes legible against the native terrain texture.
    light = _slope_light(raster, entry.bounds, u, v)
    rgb = _rgba(texture)[..., :3]
    rgb[:] = np.clip(rgb * np.where(heights > 0., light, 1.)[..., None], 0, 255).astype(np.uint8)
    heights.setflags(write=False)
    return BoardTerrain(entry.bounds, "relief", texture, heights, float(heights.max()), source)


@lru_cache(maxsize=1)
def _relief_frame(terrain, projection):
    # Heights only change the screen y coordinate under this orthographic camera.
    # Per column, the frontmost ground sample covering a screen row wins. This
    # preserves occlusion at steep ridges without a GPU or a per-frame triangle mesh.
    left, top, width, height = projection.frame
    ratio = min(1., 1280 / max(width, height))
    w, h = max(1, math.ceil(width * ratio)), max(1, math.ceil(height * ratio))
    sx, sy = w / width, h / height
    ux, uy, vx, vy, ox, oy = projection.coefficients
    ground = QTransform(ux * sx, uy * sy, vx * sx, vy * sy, (ox - left) * sx, (oy - top) * sy)
    surface = QImage(w, h, QImage.Format.Format_RGBA8888)
    surface.fill(Qt.GlobalColor.transparent)
    with QPainter(surface) as painter:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setWorldTransform(ground)
        painter.drawImage(QRectF(0, 0, 1, 1), terrain.texture)

    inverse, _ = ground.inverted()
    rows = np.arange(h, dtype=np.int32)[:, None]
    cols = np.arange(w, dtype=np.int32)[None, :]
    x, y = cols + .5, rows + .5
    u = inverse.m11() * x + inverse.m21() * y + inverse.dx()
    v = inverse.m12() * x + inverse.m22() * y + inverse.dy()
    tw, th = terrain.texture.width(), terrain.texture.height()
    height_at = terrain.heights[np.clip((v * th).astype(np.intp), 0, th - 1),
                                np.clip((u * tw).astype(np.intp), 0, tw - 1)]
    on_map = (u >= 0) & (u < 1) & (v >= 0) & (v < 1)
    raised = on_map & (height_at > 0)
    # Each raised column covers [summit, sea level]. The prefix maximum chooses
    # the closest covering column, including the ground surface at the output row.
    ry, rx = np.nonzero(raised)
    summit = np.maximum(0, ry - np.rint(height_at[ry, rx] * projection.vertical_scale * sy).astype(np.int32))
    depth = np.broadcast_to(rows, (h, w)).copy()
    np.maximum.at(depth, (summit, rx), ry)
    np.maximum.accumulate(depth, axis=0, out=depth)
    pixels = np.ascontiguousarray(_rgba(surface)[depth, cols])
    return QImage(pixels.data, w, h, pixels.strides[0], QImage.Format.Format_RGBA8888).copy()


def paint_board_terrain(painter, terrain: BoardTerrain, projection: BoardProjection):
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    if terrain.heights is not None and projection.vertical_scale > 1e-8:
        painter.drawImage(QRectF(*projection.frame), _relief_frame(terrain, projection))
    else:
        painter.setWorldTransform(projection.ground_transform(), combine=True)
        painter.drawImage(QRectF(0, 0, 1, 1), terrain.texture)
    painter.restore()
