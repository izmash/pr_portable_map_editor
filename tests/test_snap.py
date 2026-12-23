"""Przyciąganie obiektów do siatki, rogów, boków i wierzchów."""
import numpy as np

from bf2map import objects as ob, snap

BOX = np.array([-2.0, 0, -1]), np.array([2.0, 3, 1])


def test_grid():
    assert snap.to_grid([3.1, -2.9], 2).tolist() == [4, -2] and snap.to_grid(3.1, 0) == 3.1


def test_corners_follow_rotation():
    C = snap.corners((10, 5, 0, 90, 0, 0), BOX)
    assert np.allclose(C[:, 1], 5) and np.allclose(sorted(C[:, 0]), [9, 9, 11, 11]) and np.allclose(sorted(C[:, 2]), [-2, -2, 2, 2])


def test_corner_to_corner_any_angle():
    for yaw in (0, 33, 140):
        r = ob.rotation(yaw, 0, 0) @ np.array([4.3, 0, 0.2])
        A, B = snap.corners((*r, yaw, 0, 0), BOX), snap.corners((0, 0, 0, yaw, 0, 0), BOX)
        d, at = snap.points(snap.anchors(A), snap.anchors(B), 1.0)
        assert np.allclose(np.linalg.norm(d), np.hypot(0.3, 0.2)) and np.allclose(r + d, ob.rotation(yaw, 0, 0) @ np.array([4, 0, 0]))
    assert snap.points(snap.anchors(A), snap.anchors(B), 0.1) is None


def test_side_slides_along_neighbour():
    A, B = snap.corners((0.9, 0, 2.4, 0, 0, 0), BOX), snap.corners((0, 0, 0, 180, 0, 0), BOX)
    d, _ = snap.faces(A, [B], 0.6)
    assert np.allclose(d, [0, 0, -0.4])
    assert snap.faces(snap.corners((9, 0, 2.4, 0, 0, 0), BOX), [B], 0.6) is None           # obok, nie naprzeciw
    assert snap.faces(snap.corners((0.9, 0, 2.4, 20, 0, 0), BOX), [B], 0.6) is None        # nie równolegle


def test_along_axis_only():
    A, B = snap.corners((4.5, 0, 0.7, 0, 0, 0), BOX), snap.corners((0, 0, 0, 0, 0, 0), BOX)
    d, _ = snap.along(snap.anchors(A), snap.anchors(B), np.array([1.0, 0, 0]), 1.0)
    assert np.allclose(d, [-0.5, 0, 0])


def test_stack_on_top():
    d, _ = snap.height((0.5, 3.3, 0, 45, 0, 0), BOX, [((0, 0, 0, 0, 0, 0), BOX)], 0.5)
    assert np.allclose(d, [0, -0.3, 0])
    assert snap.height((8, 3.3, 0, 0, 0, 0), BOX, [((0, 0, 0, 0, 0, 0), BOX)], 0.5) is None
