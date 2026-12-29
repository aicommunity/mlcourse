"""Handles must describe the separator itself and remain reachable."""
import numpy as np
import pytest

from mlcourse.experiments.support import _line_handles


@pytest.mark.parametrize("angle", [-90, -89, -45, -1, 0, 1, 45, 89, 90])
@pytest.mark.parametrize("bias", [-2., 0., 2.])
def test_manual_separator_handles(angle, bias):
    a = np.deg2rad(angle)
    normal = np.array([np.cos(a), np.sin(a)])
    handles = _line_handles(normal, bias)
    points = np.array([handles['p1'], handles['p2']])
    assert np.abs(points).max() <= 2.7
    assert np.linalg.norm(points[0] - points[1]) > .5
    np.testing.assert_allclose(points @ normal + bias, 0., atol=1e-10)


def test_learned_separator_outside_preferred_handle_region():
    # x + y = 6.4 crosses the visible corner of the plot but not the inner box.
    normal = np.ones(2)
    handles = _line_handles(normal, -6.4)
    points = np.array([handles['p1'], handles['p2']])
    assert np.abs(points).max() < 4.
    np.testing.assert_allclose(points @ normal, 6.4)
    assert _line_handles(normal, -9.) is None
    assert _line_handles(np.array([1., 0.]), -4.5) is None
    assert _line_handles(np.zeros(2), 0.) is None
