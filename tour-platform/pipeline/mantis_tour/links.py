"""Decide which photos get an arrow to which other photos."""

from __future__ import annotations

import numpy as np

from .cloud import Occupancy


def build_links(
    positions: np.ndarray,
    occupancy: Occupancy | None,
    *,
    max_distance: float = 7.0,
    max_links: int = 6,
) -> list[list[int]]:
    """Link two photos when they are close and nothing scanned lies between them.

    Without a point cloud every pair within `max_distance` is linked. A photo
    that ends up with no link at all is tied to its nearest neighbour, so no
    room is ever unreachable.
    """
    n = len(positions)
    dist = np.linalg.norm(positions[:, None, :] - positions[None, :, :], axis=2)
    linked = np.zeros((n, n), dtype=bool)
    for i in range(n):
        for j in range(i + 1, n):
            if dist[i, j] > max_distance:
                continue
            if occupancy is not None and occupancy.blocked(positions[i], positions[j]):
                continue
            linked[i, j] = linked[j, i] = True

    # keep the nearest few per photo; a link survives if either end keeps it
    keep = np.zeros_like(linked)
    for i in range(n):
        near = [j for j in np.argsort(dist[i]) if linked[i, j]][:max_links]
        keep[i, near] = True
    linked = keep | keep.T

    for i in range(n):                       # nobody left alone
        if n > 1 and not linked[i].any():
            j = int(np.argsort(dist[i])[1])
            linked[i, j] = linked[j, i] = True

    return [[int(j) for j in np.argsort(dist[i]) if linked[i, j]] for i in range(n)]
