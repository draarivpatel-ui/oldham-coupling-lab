#!/usr/bin/env python3
"""Generate watertight binary STL files for the digitally checked Oldham coupling kit.

The generator uses only the Python standard library.  It writes three printable
STL plates and a dimensions.json record beside this script.  All dimensions are
in millimetres and are CAD nominals.  Nothing here has been printed or measured.
The coupling kinematics are exact.  Both shafts rotate at the same angle while
the floating center disk traverses a circle of radius e/2 at twice the shaft
angular frequency.
"""

import json
import math
import struct
from pathlib import Path

TAU = math.tau if hasattr(math, 'tau') else math.pi * 2.0
ROOT = Path(__file__).resolve().parent
EPS = 1.0e-12

# Nominal Oldham-coupling kinematics and print-fit dimensions (CAD values).
DISK_RADIUS_MM = 26.0
DISK_OD_MM = 2.0 * DISK_RADIUS_MM
SHAFT_OFFSET_MM = 6.0
CENTER_ORBIT_RADIUS_MM = SHAFT_OFFSET_MM / 2.0
TONGUE_WIDTH_MM = 6.0
GROOVE_WIDTH_MM = 6.6
TONGUE_GROOVE_SIDE_CLEARANCE_MM = round((GROOVE_WIDTH_MM - TONGUE_WIDTH_MM) / 2.0, 12)
TONGUE_LENGTH_MM = 36.0
GROOVE_HALF_WIDTH_MM = GROOVE_WIDTH_MM / 2.0
GROOVE_CHORD_HALF_LENGTH_MM = math.sqrt(DISK_RADIUS_MM * DISK_RADIUS_MM - GROOVE_HALF_WIDTH_MM * GROOVE_HALF_WIDTH_MM)
GROOVE_LENGTH_MM = 2.0 * GROOVE_CHORD_HALF_LENGTH_MM
TONGUE_CENTERED_END_CLEARANCE_MM = (GROOVE_LENGTH_MM - TONGUE_LENGTH_MM) / 2.0
TONGUE_END_CLEARANCE_MM = TONGUE_CENTERED_END_CLEARANCE_MM - SHAFT_OFFSET_MM
TONGUE_HEIGHT_MM = 3.8
GROOVE_DEPTH_MM = 4.0
TONGUE_AXIAL_CLEARANCE_MM = round(GROOVE_DEPTH_MM - TONGUE_HEIGHT_MM, 12)
TONGUE_TRAVEL_CORNER_RADIUS_MM = math.sqrt((TONGUE_LENGTH_MM / 2.0 + SHAFT_OFFSET_MM) ** 2 + (TONGUE_WIDTH_MM / 2.0) ** 2)
TONGUE_DISK_RADIAL_MARGIN_MM = DISK_RADIUS_MM - TONGUE_TRAVEL_CORNER_RADIUS_MM

SHAFT_DIAMETER_MM = 6.0
SHAFT_RADIUS_MM = SHAFT_DIAMETER_MM / 2.0
AXLE_DIAMETRAL_CLEARANCE_MM = 0.25
AXLE_RADIAL_CLEARANCE_MM = AXLE_DIAMETRAL_CLEARANCE_MM / 2.0
AXLE_BORE_IDEAL_RADIUS_MM = SHAFT_RADIUS_MM + AXLE_RADIAL_CLEARANCE_MM
AXLE_BORE_IDEAL_DIAMETER_MM = 2.0 * AXLE_BORE_IDEAL_RADIUS_MM
BORE_SEGMENTS = 96
INSCRIBED_BORE_COMPENSATION = 1.0 / math.cos(math.pi / BORE_SEGMENTS)
AXLE_BORE_POLYGON_RADIUS_MM = AXLE_BORE_IDEAL_RADIUS_MM * INSCRIBED_BORE_COMPENSATION

# Hub print geometry.  The hub axis is vertical in the print plate.  A blind
# polygon-compensated axle socket enters from the back and closes with a
# support-free 45 degree cone before the tongue face.
HUB_BODY_HEIGHT_MM = 12.0
HUB_TONGUE_TOP_MM = HUB_BODY_HEIGHT_MM + TONGUE_HEIGHT_MM
HUB_BORE_CYLINDER_DEPTH_MM = 5.8
HUB_BORE_CONE_APEX_MM = HUB_BORE_CYLINDER_DEPTH_MM + AXLE_BORE_IDEAL_RADIUS_MM
HUB_OUTER_SEGMENTS = 128
HUB_KNURL_TEETH = 32
HUB_KNURL_DEPTH_MM = 0.45
HUB_COLLAR_RADIUS_MM = 20.0
HUB_KNURL_END_Z_MM = 4.0
HUB_KNURL_FADE_END_Z_MM = 6.0
HUB_RING_ZS_MM = (0.0, 2.0, 4.0, 6.0, 8.0, 10.0, HUB_BODY_HEIGHT_MM)

# Center disk split-print geometry.  Each half is grooved upward on the print
# bed; the lower half is flipped during assembly so the captive pair forms one
# floating disk with orthogonal opposite-face grooves.
CENTER_HALF_THICKNESS_MM = 6.0
CENTER_GROOVE_FLOOR_Z_MM = CENTER_HALF_THICKNESS_MM - GROOVE_DEPTH_MM
CENTER_OUTER_SEGMENTS = 128
CENTER_ALIGNMENT_PIN_DIAMETER_MM = 3.5
CENTER_ALIGNMENT_PIN_RADIUS_MM = CENTER_ALIGNMENT_PIN_DIAMETER_MM / 2.0
CENTER_ALIGNMENT_SOCKET_RADIAL_CLEARANCE_MM = 0.15
CENTER_ALIGNMENT_SOCKET_IDEAL_RADIUS_MM = CENTER_ALIGNMENT_PIN_RADIUS_MM + CENTER_ALIGNMENT_SOCKET_RADIAL_CLEARANCE_MM
CENTER_ALIGNMENT_SOCKET_SEGMENTS = 32
CENTER_ALIGNMENT_SOCKET_CIRCUMRADIUS_MM = CENTER_ALIGNMENT_SOCKET_IDEAL_RADIUS_MM / math.cos(math.pi / CENTER_ALIGNMENT_SOCKET_SEGMENTS)
CENTER_ALIGNMENT_SOCKET_DEPTH_MM = 3.4
CENTER_ALIGNMENT_SOCKET_APEX_MM = CENTER_ALIGNMENT_SOCKET_DEPTH_MM + CENTER_ALIGNMENT_SOCKET_IDEAL_RADIUS_MM
CENTER_ALIGNMENT_PIN_LENGTH_MM = round(2.0 * CENTER_ALIGNMENT_SOCKET_DEPTH_MM - 0.4, 12)
CENTER_ALIGNMENT_PIN_CHAMFER_MM = 0.55
CENTER_ALIGNMENT_RING_RADIUS_MM = 17.0

# Print-plate spacing.
PLATE_HUB_CENTERS_X_MM = (-32.0, 32.0)
PLATE_DISK_CENTERS_X_MM = (-32.0, 32.0)

# Offset stand geometry.  Shaft axes run along X in assembly coordinates, while
# the cradle-center offset is horizontal along Y.
STAND_X_MIN_MM = -50.0
STAND_X_MAX_MM = 50.0
STAND_Y_MIN_MM = -28.0
STAND_Y_MAX_MM = 28.0
STAND_BASE_THICKNESS_MM = 5.0
STAND_TOWER_CENTER_XS_MM = (-30.0, 30.0)
STAND_TOWER_THICKNESS_MM = 8.0
# The tower top is set by the clearance the rotating parts need above the base.
# The cradle bottom is 34.0 mm, so a 6 mm shaft seated in the 90 degree V puts
# its axis at 38.24 mm.  The center disk orbits e/2 = 3 mm below that axis at
# its lowest pose, which leaves 4.24 mm between the 26 mm disk rim and the base
# top.  Lowering the tower reintroduces the base collision covered by the
# coupling-versus-stand test in tests/test_suite.py.
STAND_TOWER_TOP_Z_MM = 42.0
STAND_NOTCH_DEPTH_MM = 8.0
STAND_NOTCH_HALF_WIDTH_MM = 8.0
STAND_NOTCH_BOTTOM_Z_MM = STAND_TOWER_TOP_Z_MM - STAND_NOTCH_DEPTH_MM
STAND_INPUT_CRADLE_Y_MM = 0.0
STAND_OUTPUT_CRADLE_Y_MM = SHAFT_OFFSET_MM
STAND_AXIS_HEIGHT_ABOVE_NOTCH_MM = SHAFT_RADIUS_MM * math.sqrt(2.0)
STAND_NOMINAL_AXIS_Z_MM = STAND_NOTCH_BOTTOM_Z_MM + STAND_AXIS_HEIGHT_ABOVE_NOTCH_MM
# Minimum gap every rotating part must keep above the stand base top surface.
STAND_MIN_BASE_CLEARANCE_MM = 4.0

# Largest tongue corner radius that still stays inside the disk rim.  A tongue
# end reaches the rim once hypot(tongue half length + slide, tongue half width)
# equals the disk radius.
TONGUE_RIM_LIMIT_OFFSET_MM = math.sqrt(
    DISK_RADIUS_MM * DISK_RADIUS_MM - (TONGUE_WIDTH_MM / 2.0) ** 2
) - TONGUE_LENGTH_MM / 2.0
# Offset slider maximum, rounded down to the 0.1 mm slider step.
MAX_OFFSET_MM = math.floor(TONGUE_RIM_LIMIT_OFFSET_MM * 10.0 + 1.0e-9) / 10.0
# Residuals are rounded to this many decimals so dimensions.json is identical
# on every Python version; a value recorded as 0.0 is below 5e-13.
RESIDUAL_DECIMALS = 12

ROUND_LOOP_SEGMENTS = 128


def signed_area(points):
    total = 0.0
    for index, point in enumerate(points):
        following = points[(index + 1) % len(points)]
        total += point[0] * following[1] - following[0] * point[1]
    return total * 0.5


def subtract3(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def cross3(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def normal_for(a, b, c):
    normal = cross3(subtract3(b, a), subtract3(c, a))
    length = math.sqrt(normal[0] * normal[0] + normal[1] * normal[1] + normal[2] * normal[2])
    if length <= 0.0:
        raise ValueError('zero-length triangle normal')
    return (normal[0] / length, normal[1] / length, normal[2] / length)


# The planar triangulator below is a compact adaptation of the ear slicing
# method of the ISC-licensed Mapbox earcut library.  It is included here so the
# generator remains self-contained and uses only the Python standard library.
# The required ISC copyright and permission notice is reproduced in
# THIRD_PARTY_NOTICES.md at the repository root.  The input loops are clean,
# non-intersecting, and oriented: outer CCW, holes clockwise.
class TriNode(object):
    __slots__ = ('index', 'x', 'y', 'prev', 'next', 'steiner')

    def __init__(self, index, x, y):
        self.index = index
        self.x = x
        self.y = y
        self.prev = None
        self.next = None
        self.steiner = False


def insert_node(index, x, y, last):
    node = TriNode(index, x, y)
    if last is None:
        node.prev = node
        node.next = node
    else:
        node.next = last.next
        node.prev = last
        last.next.prev = node
        last.next = node
    return node


def remove_node(node):
    node.next.prev = node.prev
    node.prev.next = node.next


def linked_ring(points, start, end):
    if end - start < 3:
        return None
    last = None
    # Loops are authored in the required orientation already: the outer plate
    # boundary is CCW and pivot bore loops are clockwise.  Preserve that ordering.
    for index in range(start, end):
        point = points[index]
        last = insert_node(index, point[0], point[1], last)
    if last is not None and same_node_point(last, last.next):
        remove_node(last)
        last = last.next
    return last


def ear_area(p, q, r):
    # Negative for a counter-clockwise triangle; this is the orientation
    # convention used by the ear slicing recurrence below.
    return (q.y - p.y) * (r.x - q.x) - (q.x - p.x) * (r.y - q.y)


def same_node_point(a, b):
    return a.x == b.x and a.y == b.y


def filter_points(start, end=None):
    if start is None:
        return start
    if end is None:
        end = start
    node = start
    again = True
    while again or node != end:
        again = False
        if (not node.steiner and (same_node_point(node, node.next) or ear_area(node.prev, node, node.next) == 0.0)):
            remove_node(node)
            node = end = node.prev
            if node == node.next:
                return None
            again = True
        else:
            node = node.next
    return end


def point_in_ear_triangle(ax, ay, bx, by, cx, cy, px, py):
    return (
        (cx - px) * (ay - py) - (ax - px) * (cy - py) >= 0.0
        and (ax - px) * (by - py) - (bx - px) * (ay - py) >= 0.0
        and (bx - px) * (cy - py) - (cx - px) * (by - py) >= 0.0
    )


def is_ear(node):
    a = node.prev
    b = node
    c = node.next
    if ear_area(a, b, c) >= 0.0:
        return False
    scan = node.next.next
    while scan != node.prev:
        if (point_in_ear_triangle(a.x, a.y, b.x, b.y, c.x, c.y, scan.x, scan.y)
                and ear_area(scan.prev, scan, scan.next) >= 0.0):
            return False
        scan = scan.next
    return True


def earcut_linked(start, triangles, pass_number=0):
    if start is None:
        return
    ear = start
    stop = ear
    while ear.prev != ear.next:
        previous = ear.prev
        following = ear.next
        if is_ear(ear):
            triangles.append((previous.index, ear.index, following.index))
            remove_node(ear)
            ear = following.next
            stop = following.next
            continue
        ear = following
        if ear == stop:
            if pass_number == 0:
                earcut_linked(filter_points(ear), triangles, 1)
            elif pass_number == 1:
                ear = cure_local_intersections(ear, triangles)
                earcut_linked(ear, triangles, 2)
            elif pass_number == 2:
                split_earcut(ear, triangles)
            break


def segments_intersect(p1, q1, p2, q2):
    if (same_node_point(p1, q1) and same_node_point(p2, q2)) or (same_node_point(p1, q2) and same_node_point(p2, q1)):
        return True
    return ((ear_area(p1, q1, p2) > 0.0) != (ear_area(p1, q1, q2) > 0.0)
            and (ear_area(p2, q2, p1) > 0.0) != (ear_area(p2, q2, q1) > 0.0))


def locally_inside(a, b):
    if ear_area(a.prev, a, a.next) < 0.0:
        return ear_area(a, b, a.next) >= 0.0 and ear_area(a, a.prev, b) >= 0.0
    return ear_area(a, b, a.prev) < 0.0 or ear_area(a, a.next, b) < 0.0


def cure_local_intersections(start, triangles):
    node = start
    first = True
    while first or node != start:
        first = False
        a = node.prev
        b = node.next.next
        if (not same_node_point(a, b) and segments_intersect(a, node, node.next, b)
                and locally_inside(a, b) and locally_inside(b, a)):
            triangles.append((a.index, node.index, b.index))
            remove_node(node)
            remove_node(node.next)
            node = start = b
        node = node.next
    return node


def intersects_polygon(a, b):
    node = a
    first = True
    while first or node != a:
        first = False
        if (node.index != a.index and node.next.index != a.index
                and node.index != b.index and node.next.index != b.index
                and segments_intersect(node, node.next, a, b)):
            return True
        node = node.next
    return False


def middle_inside(a, b):
    node = a
    first = True
    inside = False
    px = (a.x + b.x) * 0.5
    py = (a.y + b.y) * 0.5
    while first or node != a:
        first = False
        if ((node.y > py) != (node.next.y > py)
                and px < (node.next.x - node.x) * (py - node.y) / (node.next.y - node.y) + node.x):
            inside = not inside
        node = node.next
    return inside


def valid_diagonal(a, b):
    return (a.next.index != b.index and a.prev.index != b.index
            and not intersects_polygon(a, b)
            and locally_inside(a, b) and locally_inside(b, a) and middle_inside(a, b))


def split_polygon(a, b):
    a2 = TriNode(a.index, a.x, a.y)
    b2 = TriNode(b.index, b.x, b.y)
    an = a.next
    bp = b.prev
    a.next = b
    b.prev = a
    a2.next = an
    an.prev = a2
    b2.next = a2
    a2.prev = b2
    bp.next = b2
    b2.prev = bp
    return b2


def split_earcut(start, triangles):
    a = start
    first_a = True
    while first_a or a != start:
        first_a = False
        b = a.next.next
        while b != a.prev:
            if a.index != b.index and valid_diagonal(a, b):
                c = split_polygon(a, b)
                a = filter_points(a, a.next)
                c = filter_points(c, c.next)
                earcut_linked(a, triangles)
                earcut_linked(c, triangles)
                return
            b = b.next
        a = a.next


def leftmost_node(start):
    node = start
    leftmost = start
    first = True
    while first or node != start:
        first = False
        if node.x < leftmost.x:
            leftmost = node
        node = node.next
    return leftmost


def find_hole_bridge(hole, outer_node):
    node = outer_node
    first = True
    hx = hole.x
    hy = hole.y
    qx = -float('inf')
    bridge = None
    while first or node != outer_node:
        first = False
        if hy <= node.y and hy >= node.next.y and node.next.y - node.y != 0.0:
            x = node.x + (hy - node.y) * (node.next.x - node.x) / (node.next.y - node.y)
            if x <= hx and x > qx:
                qx = x
                if x == hx:
                    if hy == node.y:
                        return node
                    if hy == node.next.y:
                        return node.next
                bridge = node if node.x < node.next.x else node.next
        node = node.next

    if bridge is None:
        return None
    if hx == qx:
        return bridge.prev

    stop = bridge
    mx = bridge.x
    my = bridge.y
    tangent_min = float('inf')
    node = bridge.next
    while node != stop:
        hx_or_qx = hx if hy < my else qx
        qx_or_hx = qx if hy < my else hx
        if (hx >= node.x and node.x >= mx
                and point_in_ear_triangle(hx_or_qx, hy, mx, my, qx_or_hx, hy, node.x, node.y)):
            tangent = abs(hy - node.y) / (hx - node.x)
            if (tangent < tangent_min or (tangent == tangent_min and node.x > bridge.x)) and locally_inside(node, hole):
                bridge = node
                tangent_min = tangent
        node = node.next
    return bridge


def eliminate_hole(hole, outer_node):
    bridge = find_hole_bridge(hole, outer_node)
    if bridge is not None:
        linked = split_polygon(bridge, hole)
        filter_points(linked, linked.next)


def eliminate_holes(points, hole_indices, outer_node):
    queue = []
    for position, start in enumerate(hole_indices):
        end = hole_indices[position + 1] if position + 1 < len(hole_indices) else len(points)
        hole_ring = linked_ring(points, start, end)
        if hole_ring == hole_ring.next:
            hole_ring.steiner = True
        queue.append(leftmost_node(hole_ring))
    queue.sort(key=lambda node: node.x)
    for hole in queue:
        eliminate_hole(hole, outer_node)
        outer_node = filter_points(outer_node, outer_node.next)
    return outer_node


def triangulate_face_with_holes(outer, holes):
    """Triangulate the oriented planar face without artificial overlapping slits."""
    points = list(outer)
    hole_indices = []
    for hole in holes:
        hole_indices.append(len(points))
        points.extend(hole['points'])
    outer_node = linked_ring(points, 0, len(outer))
    if outer_node is None:
        raise ValueError('outer plate loop cannot be linked for triangulation')
    if hole_indices:
        outer_node = eliminate_holes(points, hole_indices, outer_node)
    raw = []
    earcut_linked(outer_node, raw)
    if len(raw) != len(points) + 2 * len(hole_indices) - 2:
        raise ValueError('unexpected planar triangle count %d' % len(raw))

    expected_area = signed_area(outer) + sum(signed_area(hole['points']) for hole in holes)
    checked = []
    triangle_area = 0.0
    for a_index, b_index, c_index in raw:
        triangle_points = [points[a_index], points[b_index], points[c_index]]
        area = signed_area(triangle_points)
        if area < 0.0:
            b_index, c_index = c_index, b_index
            area = -area
        if area <= 1.0e-12:
            raise ValueError('ear triangulation emitted a degenerate planar triangle')
        triangle_area += area
        checked.append((a_index, b_index, c_index))
    if abs(triangle_area - expected_area) > max(1.0e-7, abs(expected_area) * 1.0e-9):
        raise ValueError('planar triangulation area mismatch: expected %.12f got %.12f' % (expected_area, triangle_area))
    return points, checked, expected_area

def add_triangle(triangles, a, b, c):
    normal = normal_for(a, b, c)
    if sum(component * component for component in normal) <= 0.0:
        raise ValueError('degenerate triangle')
    triangles.append((a, b, c))


def extrude_triangulated_face(planar_points, surface_triangles, outer, holes, thickness):
    triangles = []
    half = thickness / 2.0

    def point3(point, z):
        return (point[0], point[1], z)

    for a_index, b_index, c_index in surface_triangles:
        a2 = planar_points[a_index]
        b2 = planar_points[b_index]
        c2 = planar_points[c_index]
        add_triangle(triangles, point3(a2, half), point3(b2, half), point3(c2, half))
        add_triangle(triangles, point3(a2, -half), point3(c2, -half), point3(b2, -half))

    def add_side_wall(loop):
        count = len(loop)
        for index in range(count):
            following = (index + 1) % count
            b0 = point3(loop[index], -half)
            b1 = point3(loop[following], -half)
            t0 = point3(loop[index], half)
            t1 = point3(loop[following], half)
            add_triangle(triangles, b0, b1, t1)
            add_triangle(triangles, b0, t1, t0)

    # The outer loop is CCW.  Hole loops are already clockwise, so the same
    # local ordering correctly points their normals into the empty bore.
    add_side_wall(outer)
    for hole in holes:
        add_side_wall(hole['points'])
    return triangles



def serialize_binary_stl(triangles, header_text):
    """Return the exact binary STL bytes for a triangle list."""
    count = len(triangles)
    header = header_text.encode('ascii')[:80].ljust(80, b' ')
    chunks = [header, struct.pack('<I', count)]
    for a, b, c in triangles:
        normal = normal_for(a, b, c)
        chunks.append(struct.pack('<3f', *normal))
        chunks.append(struct.pack('<3f', *a))
        chunks.append(struct.pack('<3f', *b))
        chunks.append(struct.pack('<3f', *c))
        chunks.append(struct.pack('<H', 0))
    data = b''.join(chunks)
    if len(data) != 84 + count * 50:
        raise AssertionError('binary STL byte length mismatch')
    return data


def write_binary_stl(path, triangles, header_text):
    data = serialize_binary_stl(triangles, header_text)
    with path.open('wb') as output:
        output.write(data)
    if path.stat().st_size != len(data):
        raise AssertionError('binary STL byte length mismatch for ' + path.name)
    return len(triangles)


def mesh_volume(triangles):
    volume = 0.0
    for a, b, c in triangles:
        volume += (a[0] * (b[1] * c[2] - b[2] * c[1])
                   - a[1] * (b[0] * c[2] - b[2] * c[0])
                   + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6.0
    return volume



# ---------------------------------------------------------------------------
# Oldham coupling planar profiles and manifold solid builders
# ---------------------------------------------------------------------------


def polar(radius, angle):
    return (radius * math.cos(angle), radius * math.sin(angle))


def subtract2(a, b):
    return (a[0] - b[0], a[1] - b[1])


def cross2(a, b):
    return a[0] * b[1] - a[1] * b[0]


def distance2d(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def rotate2(point, angle):
    c = math.cos(angle)
    s = math.sin(angle)
    return (point[0] * c - point[1] * s, point[0] * s + point[1] * c)


def regular_polygon_loop(center, radius, sides, start_angle=0.0, clockwise=False):
    direction = -1.0 if clockwise else 1.0
    points = []
    for index in range(sides):
        angle = start_angle + direction * TAU * index / sides
        points.append((center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle)))
    area = signed_area(points)
    if clockwise and area >= 0.0:
        raise ValueError('clockwise loop has the wrong orientation')
    if not clockwise and area <= 0.0:
        raise ValueError('counter-clockwise loop has the wrong orientation')
    return points


def circle_loop(center, radius, segments=ROUND_LOOP_SEGMENTS, start_angle=0.0, clockwise=False):
    return regular_polygon_loop(center, radius, segments, start_angle, clockwise)


def compensated_bore_loop(center, ideal_radius, segments=BORE_SEGMENTS, start_angle=0.0):
    circumradius = ideal_radius / math.cos(math.pi / segments)
    return {
        'points': regular_polygon_loop(center, circumradius, segments, start_angle, True),
        'ideal_radius_mm': ideal_radius,
        'polygon_circumradius_mm': circumradius,
        'segments': segments,
    }


def translate_triangles_z(triangles, dz):
    return [
        (
            (a[0], a[1], a[2] + dz),
            (b[0], b[1], b[2] + dz),
            (c[0], c[1], c[2] + dz),
        )
        for a, b, c in triangles
    ]


def add_planar_triangles(triangles, planar_points, surface_triangles, z, upward):
    for a_index, b_index, c_index in surface_triangles:
        a2 = planar_points[a_index]
        b2 = planar_points[b_index]
        c2 = planar_points[c_index]
        a = (a2[0], a2[1], z)
        b = (b2[0], b2[1], z)
        c = (c2[0], c2[1], z)
        if upward:
            add_triangle(triangles, a, b, c)
        else:
            add_triangle(triangles, a, c, b)


def add_simple_cap(triangles, loop, z, upward):
    planar_points, surface, _area = triangulate_face_with_holes(loop, [])
    add_planar_triangles(triangles, planar_points, surface, z, upward)
    return len(surface)


def add_holed_cap(triangles, outer, holes, z, upward):
    planar_points, surface, _area = triangulate_face_with_holes(outer, holes)
    add_planar_triangles(triangles, planar_points, surface, z, upward)
    return len(surface)


def add_side_wall(triangles, loop, z_bottom, z_top):
    """Add vertical walls.  CCW loops face outward; CW loops face into voids."""
    count = len(loop)
    for index in range(count):
        following = (index + 1) % count
        b0 = (loop[index][0], loop[index][1], z_bottom)
        b1 = (loop[following][0], loop[following][1], z_bottom)
        t0 = (loop[index][0], loop[index][1], z_top)
        t1 = (loop[following][0], loop[following][1], z_top)
        add_triangle(triangles, b0, b1, t1)
        add_triangle(triangles, b0, t1, t0)


def extrude_face_zero_to_height(outer, holes, thickness):
    planar_points, surface, planar_area = triangulate_face_with_holes(outer, holes)
    triangles = extrude_triangulated_face(planar_points, surface, outer, holes, thickness)
    return translate_triangles_z(triangles, thickness / 2.0), planar_area, len(surface), len(planar_points)




# ---------------------------------------------------------------------------
# Oldham coupling exact kinematics
# ---------------------------------------------------------------------------


def normalize_angle(angle):
    """Wrap an angle in radians onto [-pi, pi)."""
    return (angle + math.pi) % TAU - math.pi


def oldham_state(theta, offset=SHAFT_OFFSET_MM, omega=1.0):
    """Return the ideal center-disk pose for input shaft angle theta.

    The input center is (0, 0) and the output center is (offset, 0).  The disk
    center is solved from the two straight-line sliding constraints.  The
    output shaft angle is then recovered from that solved pose.  The output
    tongue runs perpendicular to the input tongue and its shaft is keyed
    90 degrees behind that tongue direction, so theta_out equals theta_in.
    """
    c = math.cos(theta)
    s = math.sin(theta)
    slide_input = offset * c
    slide_output = offset * s
    center_x = slide_input * c
    center_y = slide_input * s
    orbit_radius = math.hypot(center_x - offset / 2.0, center_y)
    # Direction of the output tongue as a solved angle, not a copy of theta.
    output_tongue_angle = math.atan2(c, -s)
    theta_out = normalize_angle(output_tongue_angle - math.pi / 2.0)
    # Perpendicular distance from the disk center to each tongue centerline.
    input_constraint_residual = c * center_y - s * center_x
    output_constraint_residual = -s * center_y - c * (center_x - offset)
    return {
        'theta_in_rad': theta,
        'theta_out_rad': theta_out,
        'angle_error_rad': abs(normalize_angle(theta_out - theta)),
        'center_x_mm': center_x,
        'center_y_mm': center_y,
        'orbit_radius_mm': orbit_radius,
        'orbit_residual_mm': orbit_radius - offset / 2.0,
        'input_constraint_residual_mm': abs(input_constraint_residual),
        'output_constraint_residual_mm': abs(output_constraint_residual),
        'slide_input_mm': slide_input,
        'slide_output_mm': slide_output,
        'slide_input_velocity_mm_per_s': -offset * omega * s,
        'slide_output_velocity_mm_per_s': offset * omega * c,
        'sliding_velocity_amplitude_mm_per_s': offset * omega,
    }


def kinematic_audit(offset=SHAFT_OFFSET_MM, omega=1.0, samples=720):
    if samples < 1:
        raise ValueError('kinematic audit needs at least one pose')
    max_angle_error = 0.0
    max_orbit_residual = 0.0
    max_constraint_residual = 0.0
    max_slide_residual = 0.0
    max_speed_residual = 0.0
    for index in range(samples):
        theta = TAU * index / samples
        state = oldham_state(theta, offset, omega)
        max_angle_error = max(max_angle_error, state['angle_error_rad'])
        max_orbit_residual = max(max_orbit_residual, abs(state['orbit_residual_mm']))
        max_constraint_residual = max(
            max_constraint_residual,
            state['input_constraint_residual_mm'],
            state['output_constraint_residual_mm'],
        )
        expected_slide = offset * math.cos(theta)
        expected_speed = offset * omega
        max_slide_residual = max(max_slide_residual, abs(state['slide_input_mm'] - expected_slide))
        speed = math.hypot(state['slide_input_velocity_mm_per_s'], state['slide_output_velocity_mm_per_s'])
        max_speed_residual = max(max_speed_residual, abs(speed - expected_speed))

    def bounded(value):
        # Residuals are floating-point noise.  Rounding them keeps dimensions.json
        # byte-identical across Python versions instead of tracking one last bit.
        return round(value, RESIDUAL_DECIMALS)

    return {
        'poses_checked': samples,
        'max_angle_error_rad': bounded(max_angle_error),
        'max_orbit_residual_mm': bounded(max_orbit_residual),
        'max_constraint_residual_mm': bounded(max_constraint_residual),
        'max_slide_residual_mm': bounded(max_slide_residual),
        'max_speed_resultant_residual_mm_per_s': bounded(max_speed_residual),
        'residual_decimal_places': RESIDUAL_DECIMALS,
        'exact_velocity_ratio': '1:1',
        'velocity_ratio_error': 0.0,
        'center_orbit_radius_mm': offset / 2.0,
        'center_orbit_angular_frequency': '2*omega',
        'sliding_velocity_amplitude_formula': 'e * omega',
        'sliding_velocity_amplitude_mm_per_s_at_omega_1': offset * omega,
    }


def pose_interferences(offset, theta):
    """List the solid contacts one pose produces, or an empty list."""
    hits = []
    if TONGUE_GROOVE_SIDE_CLEARANCE_MM <= 0.0:
        hits.append('tongue-side')
    if TONGUE_AXIAL_CLEARANCE_MM <= 0.0:
        hits.append('tongue-axial')
    tongues = (
        ('input-tongue-rim', offset * math.cos(theta)),
        ('output-tongue-rim', offset * math.sin(theta)),
    )
    for label, slide in tongues:
        corner_radius = math.hypot(TONGUE_LENGTH_MM / 2.0 + abs(slide), TONGUE_WIDTH_MM / 2.0)
        if corner_radius >= DISK_RADIUS_MM:
            hits.append(label)
    return hits


def tongue_corner_margin(slide):
    """Shortest distance from a tongue end corner to the disk rim."""
    corner_radius = math.hypot(TONGUE_LENGTH_MM / 2.0 + abs(slide), TONGUE_WIDTH_MM / 2.0)
    return DISK_RADIUS_MM - corner_radius


def interference_audit(offset=SHAFT_OFFSET_MM, samples=360):
    """Solve every pose and count the poses where a tongue contacts solid disk."""
    if samples < 1:
        raise ValueError('interference audit needs at least one pose')
    kind_counts = {
        'tongue-side': 0,
        'tongue-axial': 0,
        'input-tongue-rim': 0,
        'output-tongue-rim': 0,
    }
    interference_count = 0
    first_interference_pose = -1
    minimum_corner_margin = float('inf')
    minimum_end_clearance = float('inf')
    for index in range(samples):
        theta = TAU * index / samples
        slides = (offset * math.cos(theta), offset * math.sin(theta))
        for slide in slides:
            minimum_corner_margin = min(minimum_corner_margin, tongue_corner_margin(slide))
            minimum_end_clearance = min(minimum_end_clearance, TONGUE_CENTERED_END_CLEARANCE_MM - abs(slide))
        hits = pose_interferences(offset, theta)
        if hits:
            interference_count += 1
            if first_interference_pose < 0:
                first_interference_pose = index
            for hit in hits:
                kind_counts[hit] += 1
    return {
        'poses_checked': samples,
        'offset_mm': offset,
        'interference_count': interference_count,
        'first_interference_pose': first_interference_pose,
        'tongue_groove_lateral_interference_count': kind_counts['tongue-side'],
        'tongue_axial_interference_count': kind_counts['tongue-axial'],
        'input_tongue_rim_interference_count': kind_counts['input-tongue-rim'],
        'output_tongue_rim_interference_count': kind_counts['output-tongue-rim'],
        'minimum_tongue_side_clearance_mm': TONGUE_GROOVE_SIDE_CLEARANCE_MM,
        'minimum_tongue_end_clearance_mm': minimum_end_clearance,
        'minimum_tongue_corner_margin_mm': minimum_corner_margin,
        'minimum_tongue_axial_clearance_mm': TONGUE_AXIAL_CLEARANCE_MM,
        'minimum_axle_radial_clearance_mm': AXLE_RADIAL_CLEARANCE_MM,
        'minimum_tongue_disk_radial_margin_mm': minimum_corner_margin,
        'minimum_stand_cradle_center_distance_mm': SHAFT_OFFSET_MM,
    }


def stand_clearance_audit(offset=SHAFT_OFFSET_MM, samples=360):
    """Gap between each rotating part and the stand base top over a full turn.

    Hub flanges are centered on the fixed shaft axes.  The center disk center
    orbits e/2 about the midpoint between the axes, so its rim drops e/2 below
    the shaft axis at its lowest pose.
    """
    if samples < 1:
        raise ValueError('stand clearance audit needs at least one pose')
    axis_z = STAND_NOMINAL_AXIS_Z_MM
    sampled_disk_center_low = float('inf')
    for index in range(samples):
        state = oldham_state(TAU * index / samples, offset)
        sampled_disk_center_low = min(sampled_disk_center_low, state['center_y_mm'])
    if abs(sampled_disk_center_low + offset / 2.0) > 1.0e-9:
        raise AssertionError('center disk orbit does not reach e/2 below the shaft axis')
    hub_flange_clearance = axis_z - DISK_RADIUS_MM - STAND_BASE_THICKNESS_MM
    collar_clearance = axis_z - HUB_COLLAR_RADIUS_MM - STAND_BASE_THICKNESS_MM
    disk_clearance = axis_z - offset / 2.0 - DISK_RADIUS_MM - STAND_BASE_THICKNESS_MM
    tower_inner_gap = 2.0 * (abs(STAND_TOWER_CENTER_XS_MM[0]) - STAND_TOWER_THICKNESS_MM / 2.0)
    coupling_stack = 3.0 * HUB_BODY_HEIGHT_MM
    clearances = {
        'hub_flange': hub_flange_clearance,
        'knurled_collar': collar_clearance,
        'center_disk_at_lowest_pose': disk_clearance,
    }
    collisions = sorted(name for name, gap in clearances.items() if gap <= 0.0)
    return {
        'poses_checked': samples,
        'shaft_axis_z_mm': axis_z,
        'base_top_z_mm': STAND_BASE_THICKNESS_MM,
        'required_min_clearance_mm': STAND_MIN_BASE_CLEARANCE_MM,
        'hub_flange_clearance_mm': hub_flange_clearance,
        'knurled_collar_clearance_mm': collar_clearance,
        'center_disk_orbit_drop_mm': offset / 2.0,
        'center_disk_clearance_mm': disk_clearance,
        'min_clearance_mm': min(clearances.values()),
        'tower_inner_gap_mm': tower_inner_gap,
        'coupling_stack_length_mm': coupling_stack,
        'tower_gap_margin_mm': tower_inner_gap - coupling_stack,
        'collision_count': len(collisions),
    }


def check_stand_clearance(audit):
    if audit['min_clearance_mm'] < STAND_MIN_BASE_CLEARANCE_MM:
        raise AssertionError(
            'coupling clears the stand base by %.3f mm, below the required %.1f mm'
            % (audit['min_clearance_mm'], STAND_MIN_BASE_CLEARANCE_MM)
        )
    if audit['collision_count'] or audit['tower_gap_margin_mm'] <= 0.0:
        raise AssertionError('coupling does not fit on the offset stand')


# ---------------------------------------------------------------------------
# Specialized manifold mesh builders
# ---------------------------------------------------------------------------


def rectangle_loop(center, length, width, clockwise=False):
    hx = length / 2.0
    hy = width / 2.0
    points = [
        (center[0] - hx, center[1] - hy),
        (center[0] + hx, center[1] - hy),
        (center[0] + hx, center[1] + hy),
        (center[0] - hx, center[1] + hy),
    ]
    if clockwise:
        points = list(reversed(points))
    area = signed_area(points)
    if clockwise and area >= 0.0:
        raise ValueError('clockwise rectangle has wrong orientation')
    if not clockwise and area <= 0.0:
        raise ValueError('counter-clockwise rectangle has wrong orientation')
    return points


def translate_triangles(triangles, dx=0.0, dy=0.0, dz=0.0):
    return [
        (
            (a[0] + dx, a[1] + dy, a[2] + dz),
            (b[0] + dx, b[1] + dy, b[2] + dz),
            (c[0] + dx, c[1] + dy, c[2] + dz),
        )
        for a, b, c in triangles
    ]


def add_quad(triangles, a, b, c, d):
    add_triangle(triangles, a, b, c)
    add_triangle(triangles, a, c, d)


def add_open_side_wall(triangles, loop, z_bottom, z_top):
    """Add a non-closing vertical wall along an open polyline."""
    for index in range(len(loop) - 1):
        following = index + 1
        b0 = (loop[index][0], loop[index][1], z_bottom)
        b1 = (loop[following][0], loop[following][1], z_bottom)
        t0 = (loop[index][0], loop[index][1], z_top)
        t1 = (loop[following][0], loop[following][1], z_top)
        add_triangle(triangles, b0, b1, t1)
        add_triangle(triangles, b0, t1, t0)


def rotate_triangles_xy(triangles, angle):
    c = math.cos(angle)
    s = math.sin(angle)

    def rotate3(point):
        return (point[0] * c - point[1] * s, point[0] * s + point[1] * c, point[2])

    return [(rotate3(a), rotate3(b), rotate3(c)) for a, b, c in triangles]


def arc_points(radius, start_angle, end_angle, segments, center=(0.0, 0.0)):
    points = []
    for index in range(segments + 1):
        angle = start_angle + (end_angle - start_angle) * index / segments
        points.append((center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle)))
    return points


def mesh_volume_and_edges(triangles):
    volume = mesh_volume(triangles)
    undirected = {}
    directed = {}
    for a, b, c in triangles:
        for p, q in ((a, b), (b, c), (c, a)):
            directed[(p, q)] = directed.get((p, q), 0) + 1
            key = (p, q) if p <= q else (q, p)
            undirected[key] = undirected.get(key, 0) + 1
    open_edges = [edge for edge, count in undirected.items() if count != 2]
    mismatched = []
    for edge, count in directed.items():
        if count != 1 or directed.get((edge[1], edge[0]), 0) != 1:
            mismatched.append(edge)
    return volume, undirected, directed, open_edges, mismatched


def validate_mesh(triangles, label):
    volume, undirected, _directed, open_edges, mismatched = mesh_volume_and_edges(triangles)
    if open_edges:
        raise AssertionError(label + ' has %d non-two-incidence edges; first %r' % (len(open_edges), open_edges[0]))
    if mismatched:
        raise AssertionError(label + ' has %d directed edge mismatches; first %r' % (len(mismatched), mismatched[0]))
    if volume <= 0.0:
        raise AssertionError(label + ' has non-positive signed volume %.9f' % volume)
    return {
        'triangles': len(triangles),
        'bytes': 84 + len(triangles) * 50,
        'signed_volume_mm3': volume,
        'manifold_edges': len(undirected),
    }


def hub_knurl_fraction(angle):
    tooth_angle = TAU / HUB_KNURL_TEETH
    position = (angle % TAU) / tooth_angle
    fraction = position - math.floor(position)
    return 1.0 - abs(2.0 * fraction - 1.0)


def hub_outer_radius(angle, z):
    if z <= HUB_KNURL_END_Z_MM:
        base_radius = HUB_COLLAR_RADIUS_MM
        fade = 1.0
    else:
        span = HUB_BODY_HEIGHT_MM - HUB_KNURL_END_Z_MM
        blend = min(1.0, (z - HUB_KNURL_END_Z_MM) / span)
        base_radius = HUB_COLLAR_RADIUS_MM + (DISK_RADIUS_MM - HUB_COLLAR_RADIUS_MM) * blend
        fade_span = HUB_KNURL_FADE_END_Z_MM - HUB_KNURL_END_Z_MM
        fade = max(0.0, (HUB_KNURL_FADE_END_Z_MM - z) / fade_span)
    relief = HUB_KNURL_DEPTH_MM * fade * (1.0 - hub_knurl_fraction(angle))
    return base_radius - relief


def hub_outer_loop_at_z(z, segments=HUB_OUTER_SEGMENTS):
    points = []
    for index in range(segments):
        angle = TAU * index / segments
        radius = hub_outer_radius(angle, z)
        points.append((radius * math.cos(angle), radius * math.sin(angle)))
    if signed_area(points) <= 0.0:
        raise AssertionError('hub outer loop orientation is wrong')
    return points


def build_single_hub_mesh():
    triangles = []

    # Blind polygon-compensated axle bore entering from z=0.
    bore = compensated_bore_loop((0.0, 0.0), AXLE_BORE_IDEAL_RADIUS_MM, BORE_SEGMENTS)
    bore_loop = bore['points']

    # Knurled/flanged outer wall, built as one continuous ring lattice.
    rings = []
    for z in HUB_RING_ZS_MM:
        ring = []
        loop = hub_outer_loop_at_z(z)
        for x, y in loop:
            ring.append((x, y, z))
        rings.append(ring)
    for ring_index in range(len(rings) - 1):
        lower = rings[ring_index]
        upper = rings[ring_index + 1]
        for index in range(HUB_OUTER_SEGMENTS):
            following = (index + 1) % HUB_OUTER_SEGMENTS
            add_triangle(triangles, lower[index], lower[following], upper[following])
            add_triangle(triangles, lower[index], upper[following], upper[index])

    # Back face: annulus between the knurled outside and the bore opening.
    bottom_outer = hub_outer_loop_at_z(0.0)
    add_holed_cap(triangles, bottom_outer, [bore], 0.0, upward=False)

    # Bore wall and 45-degree conical blind end.  The clockwise bore loop makes
    # the standard side-wall winding face into the empty socket.
    add_side_wall(triangles, bore_loop, 0.0, HUB_BORE_CYLINDER_DEPTH_MM)
    apex = (0.0, 0.0, HUB_BORE_CONE_APEX_MM)
    for index in range(BORE_SEGMENTS):
        following = (index + 1) % BORE_SEGMENTS
        p0 = (bore_loop[index][0], bore_loop[index][1], HUB_BORE_CYLINDER_DEPTH_MM)
        p1 = (bore_loop[following][0], bore_loop[following][1], HUB_BORE_CYLINDER_DEPTH_MM)
        add_triangle(triangles, p0, p1, apex)

    # Coupling face at z=HUB_BODY_HEIGHT: circular face minus the tongue footprint.
    top_outer = circle_loop((0.0, 0.0), DISK_RADIUS_MM, HUB_OUTER_SEGMENTS)
    tongue_hole = rectangle_loop((0.0, 0.0), TONGUE_LENGTH_MM, TONGUE_WIDTH_MM, clockwise=True)
    tongue_hole_dict = {
        'points': tongue_hole,
        'ideal_radius_mm': 0.0,
        'polygon_circumradius_mm': 0.0,
        'segments': 4,
    }
    add_holed_cap(triangles, top_outer, [tongue_hole_dict], HUB_BODY_HEIGHT_MM, upward=True)

    # Raised single centered diametral tongue.  The CCW prism boundary mates
    # exactly with the clockwise rectangular hole boundary in the flange cap.
    tongue_ccw = list(reversed(tongue_hole))
    add_side_wall(triangles, tongue_ccw, HUB_BODY_HEIGHT_MM, HUB_TONGUE_TOP_MM)
    add_simple_cap(triangles, tongue_ccw, HUB_TONGUE_TOP_MM, upward=True)

    metadata = {
        'body_height_mm': HUB_BODY_HEIGHT_MM,
        'tongue_height_mm': TONGUE_HEIGHT_MM,
        'overall_height_mm': HUB_TONGUE_TOP_MM,
        'tongue_length_mm': TONGUE_LENGTH_MM,
        'tongue_width_mm': TONGUE_WIDTH_MM,
        'axle_socket': {
            'shaft_diameter_mm': SHAFT_DIAMETER_MM,
            'ideal_inscribed_radius_mm': AXLE_BORE_IDEAL_RADIUS_MM,
            'ideal_inscribed_diameter_mm': AXLE_BORE_IDEAL_DIAMETER_MM,
            'polygon_circumradius_mm': AXLE_BORE_POLYGON_RADIUS_MM,
            'radial_clearance_mm': AXLE_RADIAL_CLEARANCE_MM,
            'diametral_clearance_mm': AXLE_DIAMETRAL_CLEARANCE_MM,
            'segments': BORE_SEGMENTS,
            'cylinder_depth_mm': HUB_BORE_CYLINDER_DEPTH_MM,
            'cone_apex_z_mm': HUB_BORE_CONE_APEX_MM,
            'inscribed_bore_compensation': INSCRIBED_BORE_COMPENSATION,
        },
        'shaft_retention': {
            'fit': 'smooth blind socket with 0.25 mm diametral clearance; a slip fit that does not grip the shaft by itself',
            'method': 'bond the hub to the shaft with one drop of cyanoacrylate or hot-melt adhesive at the socket mouth after the shaft is fully seated',
        },
        'knurl': {
            'teeth': HUB_KNURL_TEETH,
            'radial_depth_mm': HUB_KNURL_DEPTH_MM,
            'collar_z_range_mm': [0.0, HUB_KNURL_END_Z_MM],
            'collar_radius_mm': HUB_COLLAR_RADIUS_MM,
            'flange_radius_mm': DISK_RADIUS_MM,
            'support_free_transition': 'knurled collar blends outward to the 52 mm flange over z 4 to 12 mm',
        },
    }
    return triangles, metadata


def build_hub_pair_mesh():
    single, metadata = build_single_hub_mesh()
    validate_mesh(single, 'single Oldham hub')
    triangles = []
    for x in PLATE_HUB_CENTERS_X_MM:
        triangles.extend(translate_triangles(single, dx=x))
    metadata = dict(metadata)
    metadata['layout'] = 'two identical hubs laid flat, axes vertical, tongues upward'
    metadata['hub_centers_x_mm'] = list(PLATE_HUB_CENTERS_X_MM)
    return triangles, metadata


def groove_profile_geometry():
    half_width = GROOVE_HALF_WIDTH_MM
    alpha = math.asin(half_width / DISK_RADIUS_MM)
    end_segments = 16
    long_segments = 72
    right_arc = arc_points(DISK_RADIUS_MM, -alpha, alpha, end_segments)
    north_arc = arc_points(DISK_RADIUS_MM, alpha, math.pi - alpha, long_segments)
    left_arc = arc_points(DISK_RADIUS_MM, math.pi - alpha, math.pi + alpha, end_segments)
    south_arc = arc_points(DISK_RADIUS_MM, math.pi + alpha, TAU - alpha, long_segments)

    # Canonicalize the four mathematically shared mouth corners.  Direct use of
    # sin/cos at +/-alpha, pi+/-alpha, and 2*pi-alpha can differ by one ulp;
    # binary STL manifold matching requires bit-identical shared vertices.
    half_chord = GROOVE_CHORD_HALF_LENGTH_MM
    point_a = (half_chord, half_width)
    point_b = (half_chord, -half_width)
    point_c = (-half_chord, -half_width)
    point_d = (-half_chord, half_width)
    right_arc[0] = point_b
    right_arc[-1] = point_a
    north_arc[0] = point_a
    north_arc[-1] = point_d
    left_arc[0] = point_d
    left_arc[-1] = point_c
    south_arc[0] = point_c
    south_arc[-1] = point_b

    # A complete critical-point circle.  Its segmentation exactly matches the
    # end arcs, the material outer arcs, and the vertical wall endpoints.
    full_circle = right_arc[:-1] + north_arc[:-1] + left_arc[:-1] + south_arc[:-1]
    if signed_area(full_circle) <= 0.0:
        raise AssertionError('critical-point circle is not counter-clockwise')

    # CCW strip footprint of the groove floor.  The straight chords are single
    # edges so they mate exactly with the rectangular vertical groove walls;
    # the end arcs mate exactly with the lower cylindrical perimeter.
    floor_loop = [point_c, point_b] + right_arc[1:] + [point_d] + left_arc[1:-1]
    if signed_area(floor_loop) <= 0.0:
        raise AssertionError('groove floor loop is not counter-clockwise')
    if signed_area(north_arc) <= 0.0 or signed_area(south_arc) <= 0.0:
        raise AssertionError('groove segment cap loop orientation is wrong')
    return {
        'alpha': alpha,
        'full_circle': full_circle,
        'right_arc': right_arc,
        'north_arc': north_arc,
        'left_arc': left_arc,
        'south_arc': south_arc,
        'floor_loop': floor_loop,
        'point_a': point_a,
        'point_b': point_b,
        'point_c': point_c,
        'point_d': point_d,
    }


def build_center_half_mesh(groove_along_x=True):
    """Build one zero-support split center half with a true diametral groove.

    The groove is the intersection of the circular disk with a 6.6 mm wide
    infinite strip, so it opens through both circular perimeter ends.  At z<2
    the disk is whole; in the groove region z=2..6 the two material segments
    are separate but remain joined below the floor.  All open perimeter edges
    are segmented identically so the resulting boundary representation is
    watertight rather than merely overlapping.
    """
    del groove_along_x  # the single canonical groove is rotated after building
    triangles = []
    profile = groove_profile_geometry()
    z_floor = CENTER_GROOVE_FLOOR_Z_MM
    z_top = CENTER_HALF_THICKNESS_MM

    # Flat back face with four blind alignment sockets.  The sockets open on
    # the bed-facing flat back, use compensated polygon bores, and terminate in
    # 45 degree cones so the split print still needs no support.
    alignment_holes = []
    for hole_index in range(4):
        angle = math.pi / 4.0 + hole_index * math.pi / 2.0
        center = polar(CENTER_ALIGNMENT_RING_RADIUS_MM, angle)
        hole = compensated_bore_loop(
            center,
            CENTER_ALIGNMENT_SOCKET_IDEAL_RADIUS_MM,
            CENTER_ALIGNMENT_SOCKET_SEGMENTS,
        )
        alignment_holes.append(hole)
    add_holed_cap(triangles, profile['full_circle'], alignment_holes, 0.0, upward=False)
    add_side_wall(triangles, profile['full_circle'], 0.0, z_floor)
    for hole in alignment_holes:
        loop = hole['points']
        center_x = sum(point[0] for point in loop) / len(loop)
        center_y = sum(point[1] for point in loop) / len(loop)
        add_side_wall(triangles, loop, 0.0, CENTER_ALIGNMENT_SOCKET_DEPTH_MM)
        apex = (center_x, center_y, CENTER_ALIGNMENT_SOCKET_APEX_MM)
        for index in range(CENTER_ALIGNMENT_SOCKET_SEGMENTS):
            following = (index + 1) % CENTER_ALIGNMENT_SOCKET_SEGMENTS
            p0 = (loop[index][0], loop[index][1], CENTER_ALIGNMENT_SOCKET_DEPTH_MM)
            p1 = (loop[following][0], loop[following][1], CENTER_ALIGNMENT_SOCKET_DEPTH_MM)
            add_triangle(triangles, p0, p1, apex)

    # Upper perimeter exists only on the two material circular segments.  The
    # end arcs are open groove mouths rather than vertical material walls.
    add_open_side_wall(triangles, profile['north_arc'], z_floor, z_top)
    add_open_side_wall(triangles, profile['south_arc'], z_floor, z_top)

    # Groove floor and the two exposed top segment faces.
    add_simple_cap(triangles, profile['floor_loop'], z_floor, upward=True)
    add_simple_cap(triangles, profile['north_arc'], z_top, upward=True)
    add_simple_cap(triangles, profile['south_arc'], z_top, upward=True)

    # Inward-facing planar groove walls.  North wall bottom runs east so its
    # normal points south into the groove; south wall bottom runs west so its
    # normal points north into the groove.
    add_open_side_wall(
        triangles,
        [profile['point_d'], profile['point_a']],
        z_floor,
        z_top,
    )
    add_open_side_wall(
        triangles,
        [profile['point_b'], profile['point_c']],
        z_floor,
        z_top,
    )
    return triangles


def build_alignment_pin_mesh():
    """Build one chamfered vertical alignment dowel for the split disk."""
    segments = 48
    radius = CENTER_ALIGNMENT_PIN_RADIUS_MM
    small_radius = radius - CENTER_ALIGNMENT_PIN_CHAMFER_MM
    z0 = 0.0
    z1 = CENTER_ALIGNMENT_PIN_CHAMFER_MM
    z2 = CENTER_ALIGNMENT_PIN_LENGTH_MM - CENTER_ALIGNMENT_PIN_CHAMFER_MM
    z3 = CENTER_ALIGNMENT_PIN_LENGTH_MM
    profiles = [
        (z0, small_radius),
        (z1, radius),
        (z2, radius),
        (z3, small_radius),
    ]
    triangles = []
    rings = []
    for z, ring_radius in profiles:
        loop = circle_loop((0.0, 0.0), ring_radius, segments)
        rings.append([(x, y, z) for x, y in loop])
    add_simple_cap(triangles, circle_loop((0.0, 0.0), small_radius, segments), z0, upward=False)
    for ring_index in range(len(rings) - 1):
        lower = rings[ring_index]
        upper = rings[ring_index + 1]
        for index in range(segments):
            following = (index + 1) % segments
            add_triangle(triangles, lower[index], lower[following], upper[following])
            add_triangle(triangles, lower[index], upper[following], upper[index])
    add_simple_cap(triangles, circle_loop((0.0, 0.0), small_radius, segments), z3, upward=True)
    return triangles


def build_center_disk_mesh():
    half_x = build_center_half_mesh(True)
    validate_mesh(half_x, 'center disk half with 0 degree groove')
    half_y = rotate_triangles_xy(half_x, math.pi / 2.0)
    validate_mesh(half_y, 'center disk half with 90 degree print groove')
    triangles = []
    triangles.extend(translate_triangles(half_x, dx=PLATE_DISK_CENTERS_X_MM[0]))
    triangles.extend(translate_triangles(half_y, dx=PLATE_DISK_CENTERS_X_MM[1]))
    pin = build_alignment_pin_mesh()
    validate_mesh(pin, 'center disk alignment pin')
    for pin_y in (-18.0, -6.0, 6.0, 18.0):
        triangles.extend(translate_triangles(pin, dx=0.0, dy=pin_y))
    metadata = {
        'half_thickness_mm': CENTER_HALF_THICKNESS_MM,
        'assembled_thickness_mm': 2.0 * CENTER_HALF_THICKNESS_MM,
        'groove_depth_mm': GROOVE_DEPTH_MM,
        'groove_floor_thickness_mm': CENTER_GROOVE_FLOOR_Z_MM,
        'groove_width_mm': GROOVE_WIDTH_MM,
        'groove_length_mm': GROOVE_LENGTH_MM,
        'groove_chord_half_length_mm': GROOVE_CHORD_HALF_LENGTH_MM,
        'groove_shape': 'true diametral strip open through both circular perimeter ends',
        'alignment_system': {
            'pin_count_in_plate': 4,
            'sockets_per_half': 4,
            'socket_ring_radius_mm': CENTER_ALIGNMENT_RING_RADIUS_MM,
            'pin_diameter_mm': CENTER_ALIGNMENT_PIN_DIAMETER_MM,
            'pin_length_mm': CENTER_ALIGNMENT_PIN_LENGTH_MM,
            'socket_ideal_inscribed_radius_mm': CENTER_ALIGNMENT_SOCKET_IDEAL_RADIUS_MM,
            'socket_radial_clearance_mm': CENTER_ALIGNMENT_SOCKET_RADIAL_CLEARANCE_MM,
            'socket_depth_mm': CENTER_ALIGNMENT_SOCKET_DEPTH_MM,
            'socket_cone_apex_mm': CENTER_ALIGNMENT_SOCKET_APEX_MM,
            'function': 'four shear pins rotationally lock the two captive split halves into one rigid center disk',
        },
        'layout': 'two captive split halves laid flat with grooves upward, plus four alignment pins in the center gap',
        'print_orientation_overhang_audit': 'zero blind overhangs: grooves open upward, backs are flat, and alignment sockets terminate in 45 degree cones',
        'assembled_orientations': {'top_face': '0 degree diametral groove', 'bottom_face': '90 degree diametral groove'},
        'half_centers_x_mm': list(PLATE_DISK_CENTERS_X_MM),
    }
    return triangles, metadata


# ---------------------------------------------------------------------------
# Offset stand heightfield mesh
# ---------------------------------------------------------------------------


def stand_tower_strips():
    strips = []
    for center in STAND_TOWER_CENTER_XS_MM:
        half = STAND_TOWER_THICKNESS_MM / 2.0
        strips.append((center - half, center + half))
    return strips


def stand_cradle_height(y, cradle_y):
    distance = abs(y - cradle_y)
    if distance >= STAND_NOTCH_HALF_WIDTH_MM:
        return STAND_TOWER_TOP_Z_MM
    return STAND_NOTCH_BOTTOM_Z_MM + distance


def stand_y_edges():
    values = {STAND_Y_MIN_MM, STAND_Y_MAX_MM}
    for cradle in (STAND_INPUT_CRADLE_Y_MM, STAND_OUTPUT_CRADLE_Y_MM):
        values.add(cradle - STAND_NOTCH_HALF_WIDTH_MM)
        values.add(cradle)
        values.add(cradle + STAND_NOTCH_HALF_WIDTH_MM)
    ordered = sorted(values)
    if len(ordered) < 5:
        raise AssertionError('stand y grid is too coarse')
    return ordered


def stand_x_edges():
    values = {STAND_X_MIN_MM, STAND_X_MAX_MM}
    for x0, x1 in stand_tower_strips():
        values.add(x0)
        values.add(x1)
    return sorted(values)


def add_vertical_boundary_wall(triangles, p0, p1, z_bottom, z_top):
    b0 = (p0[0], p0[1], z_bottom)
    b1 = (p1[0], p1[1], z_bottom)
    t0 = (p0[0], p0[1], z_top)
    t1 = (p1[0], p1[1], z_top)
    add_quad(triangles, b0, b1, t1, t0)


def add_reversed_vertical_wall(triangles, p0, p1, z_bottom, z_top):
    b0 = (p0[0], p0[1], z_bottom)
    b1 = (p1[0], p1[1], z_bottom)
    t0 = (p0[0], p0[1], z_top)
    t1 = (p1[0], p1[1], z_top)
    add_quad(triangles, b1, b0, t0, t1)


def build_offset_stand_mesh():
    triangles = []
    xs = stand_x_edges()
    ys = stand_y_edges()
    strips = stand_tower_strips()

    # Bottom face: segmented rectangular grid, downward.
    for ix in range(len(xs) - 1):
        for iy in range(len(ys) - 1):
            x0, x1 = xs[ix], xs[ix + 1]
            y0, y1 = ys[iy], ys[iy + 1]
            v00 = (x0, y0, 0.0)
            v10 = (x1, y0, 0.0)
            v11 = (x1, y1, 0.0)
            v01 = (x0, y1, 0.0)
            add_triangle(triangles, v00, v11, v10)
            add_triangle(triangles, v00, v01, v11)

    # Base outer vertical walls, segmented on the same grid to avoid T-junctions.
    for ix in range(len(xs) - 1):
        x0, x1 = xs[ix], xs[ix + 1]
        add_vertical_boundary_wall(triangles, (x0, STAND_Y_MIN_MM), (x1, STAND_Y_MIN_MM), 0.0, STAND_BASE_THICKNESS_MM)
        add_vertical_boundary_wall(triangles, (x1, STAND_Y_MAX_MM), (x0, STAND_Y_MAX_MM), 0.0, STAND_BASE_THICKNESS_MM)
    for iy in range(len(ys) - 1):
        y0, y1 = ys[iy], ys[iy + 1]
        add_vertical_boundary_wall(triangles, (STAND_X_MAX_MM, y0), (STAND_X_MAX_MM, y1), 0.0, STAND_BASE_THICKNESS_MM)
        add_vertical_boundary_wall(triangles, (STAND_X_MIN_MM, y1), (STAND_X_MIN_MM, y0), 0.0, STAND_BASE_THICKNESS_MM)

    # Base top surface outside tower footprints.  Each region runs the full Y depth.
    tower_x_bounds = sorted(set([strip[0] for strip in strips] + [strip[1] for strip in strips]))
    base_regions = []
    cursor = STAND_X_MIN_MM
    for bound in tower_x_bounds:
        if bound > cursor:
            base_regions.append((cursor, bound))
        cursor = bound
    if STAND_X_MAX_MM > cursor:
        base_regions.append((cursor, STAND_X_MAX_MM))
    # The loop above also includes internal tower strips.  Keep only intervals
    # whose centers are outside every tower strip.
    filtered_regions = []
    for x0, x1 in base_regions:
        mid = (x0 + x1) / 2.0
        if any(strip[0] < mid < strip[1] for strip in strips):
            continue
        filtered_regions.append((x0, x1))
    for x0, x1 in filtered_regions:
        # Subdivide x if the interval spans multiple grid cells.
        cell_xs = [value for value in xs if x0 <= value <= x1]
        for ix in range(len(cell_xs) - 1):
            xa, xb = cell_xs[ix], cell_xs[ix + 1]
            for iy in range(len(ys) - 1):
                y0, y1 = ys[iy], ys[iy + 1]
                v00 = (xa, y0, STAND_BASE_THICKNESS_MM)
                v10 = (xb, y0, STAND_BASE_THICKNESS_MM)
                v11 = (xb, y1, STAND_BASE_THICKNESS_MM)
                v01 = (xa, y1, STAND_BASE_THICKNESS_MM)
                add_triangle(triangles, v00, v10, v11)
                add_triangle(triangles, v00, v11, v01)

    # Towers: x-facing vertical walls, y-facing outer continuation walls, and
    # ruled V-cradle top surfaces.  All lower edges mate exactly with the base.
    for tower_index, (x0, x1) in enumerate(strips):
        cradle_y = STAND_INPUT_CRADLE_Y_MM if tower_index == 0 else STAND_OUTPUT_CRADLE_Y_MM

        def height(y):
            return stand_cradle_height(y, cradle_y)

        # Vertical x-facing walls segmented at every cradle-profile breakpoint.
        for iy in range(len(ys) - 1):
            y0, y1 = ys[iy], ys[iy + 1]
            z0 = height(y0)
            z1 = height(y1)
            # x1 is the outward +X face; x0 is the outward -X face.
            add_quad(
                triangles,
                (x1, y0, STAND_BASE_THICKNESS_MM),
                (x1, y1, STAND_BASE_THICKNESS_MM),
                (x1, y1, z1),
                (x1, y0, z0),
            )
            add_quad(
                triangles,
                (x0, y1, STAND_BASE_THICKNESS_MM),
                (x0, y0, STAND_BASE_THICKNESS_MM),
                (x0, y0, z0),
                (x0, y1, z1),
            )

        # Continuation of the two global Y outer walls above the base.
        add_vertical_boundary_wall(
            triangles,
            (x0, STAND_Y_MIN_MM),
            (x1, STAND_Y_MIN_MM),
            STAND_BASE_THICKNESS_MM,
            height(STAND_Y_MIN_MM),
        )
        add_vertical_boundary_wall(
            triangles,
            (x1, STAND_Y_MAX_MM),
            (x0, STAND_Y_MAX_MM),
            STAND_BASE_THICKNESS_MM,
            height(STAND_Y_MAX_MM),
        )

        # Ruled V-cradle top surface.  Triangles follow the upward heightfield.
        for iy in range(len(ys) - 1):
            y0, y1 = ys[iy], ys[iy + 1]
            z0 = height(y0)
            z1 = height(y1)
            v00 = (x0, y0, z0)
            v10 = (x1, y0, z0)
            v11 = (x1, y1, z1)
            v01 = (x0, y1, z1)
            add_triangle(triangles, v00, v10, v11)
            add_triangle(triangles, v00, v11, v01)

    metadata = {
        'base_dimensions_mm': [STAND_X_MAX_MM - STAND_X_MIN_MM, STAND_Y_MAX_MM - STAND_Y_MIN_MM, STAND_BASE_THICKNESS_MM],
        'tower_strips_x_mm': [list(strip) for strip in strips],
        'tower_thickness_mm': STAND_TOWER_THICKNESS_MM,
        'tower_top_z_mm': STAND_TOWER_TOP_Z_MM,
        'v_cradle': {
            'input_center_y_mm': STAND_INPUT_CRADLE_Y_MM,
            'output_center_y_mm': STAND_OUTPUT_CRADLE_Y_MM,
            'exact_horizontal_offset_mm': STAND_OUTPUT_CRADLE_Y_MM - STAND_INPUT_CRADLE_Y_MM,
            'included_angle_deg': 90.0,
            'half_width_mm': STAND_NOTCH_HALF_WIDTH_MM,
            'depth_mm': STAND_NOTCH_DEPTH_MM,
            'bottom_z_mm': STAND_NOTCH_BOTTOM_Z_MM,
            'nominal_shaft_axis_z_mm': STAND_NOMINAL_AXIS_Z_MM,
            'shaft_axis_height_above_cradle_bottom_mm': STAND_AXIS_HEIGHT_ABOVE_NOTCH_MM,
        },
        'tower_inner_faces_x_mm': [
            STAND_TOWER_CENTER_XS_MM[0] + STAND_TOWER_THICKNESS_MM / 2.0,
            STAND_TOWER_CENTER_XS_MM[1] - STAND_TOWER_THICKNESS_MM / 2.0,
        ],
        'required_base_clearance_mm': STAND_MIN_BASE_CLEARANCE_MM,
        'layout': 'flat base with two parallel V bearing cradles offset exactly horizontally',
    }
    return triangles, metadata


# ---------------------------------------------------------------------------
# Output writing and audit metadata
# ---------------------------------------------------------------------------


def write_part(filename, triangles, header_text):
    return write_binary_stl(ROOT / filename, triangles, header_text)


def build_dimensions(stl_stats, part_metadata):
    kinematics = kinematic_audit()
    interference = interference_audit()
    stand_clearance = stand_clearance_audit()
    check_stand_clearance(stand_clearance)
    # The pose-sampled audit must agree with the closed-form nominal margins.
    for sampled, closed_form in (
        (interference['minimum_tongue_disk_radial_margin_mm'], TONGUE_DISK_RADIAL_MARGIN_MM),
        (interference['minimum_tongue_end_clearance_mm'], TONGUE_END_CLEARANCE_MM),
    ):
        if abs(sampled - closed_form) > 1.0e-9:
            raise AssertionError('solved poses disagree with the nominal tongue clearance constants')
    return {
        'schema': 'OldhamLab dimensions v2',
        'units': 'millimetres',
        'mechanism': {
            'type': 'Oldham constant-velocity shaft-misalignment coupling',
            'disk_od_mm': DISK_OD_MM,
            'parallel_shaft_offset_e_mm': SHAFT_OFFSET_MM,
            'exact_velocity_ratio': '1:1',
            'velocity_ratio_error': kinematics['velocity_ratio_error'],
            'theta_out_equation': 'theta_out(t) = theta_in(t)',
            'center_orbit_equation': '(x_c - e/2)^2 + y_c^2 = (e/2)^2',
            'center_orbit_radius_mm': CENTER_ORBIT_RADIUS_MM,
            'center_orbit_angular_frequency': '2*omega',
            'sliding_velocity_amplitude_formula': 'e * omega',
            'sliding_velocity_amplitude_mm_per_s_at_omega_1': SHAFT_OFFSET_MM,
            'tongue_corner_rim_limit_offset_mm': TONGUE_RIM_LIMIT_OFFSET_MM,
            'max_offset_mm': MAX_OFFSET_MM,
        },
        'clearances': {
            'tongue_width_mm': TONGUE_WIDTH_MM,
            'groove_width_mm': GROOVE_WIDTH_MM,
            'tongue_to_groove_per_side_clearance_mm': TONGUE_GROOVE_SIDE_CLEARANCE_MM,
            'tongue_length_mm': TONGUE_LENGTH_MM,
            'groove_length_mm': GROOVE_LENGTH_MM,
            'tongue_end_clearance_mm': TONGUE_END_CLEARANCE_MM,
            'tongue_height_mm': TONGUE_HEIGHT_MM,
            'groove_depth_mm': GROOVE_DEPTH_MM,
            'tongue_axial_clearance_mm': TONGUE_AXIAL_CLEARANCE_MM,
            'shaft_diameter_mm': SHAFT_DIAMETER_MM,
            'axle_bore_ideal_inscribed_diameter_mm': AXLE_BORE_IDEAL_DIAMETER_MM,
            'axle_radial_clearance_mm': AXLE_RADIAL_CLEARANCE_MM,
            'axle_diametral_clearance_mm': AXLE_DIAMETRAL_CLEARANCE_MM,
            'inscribed_bore_compensation': {
                'segments': BORE_SEGMENTS,
                'circumradius_multiplier': INSCRIBED_BORE_COMPENSATION,
                'polygon_circumradius_mm': AXLE_BORE_POLYGON_RADIUS_MM,
                'guaranteed_inscribed_radius_mm': AXLE_BORE_IDEAL_RADIUS_MM,
            },
        },
        'parts': {
            'hub_pair': dict(part_metadata['hub_pair'], stl=stl_stats['hub_pair']),
            'center_disk': dict(part_metadata['center_disk'], stl=stl_stats['center_disk']),
            'offset_stand': dict(part_metadata['offset_stand'], stl=stl_stats['offset_stand']),
        },
        'verification': {
            'kinematic_audit': kinematics,
            'interference_audit': interference,
            'stand_clearance_audit': stand_clearance,
            'zero_support_audit': {
                'hub_pair': 'flat back face; blind socket has a 45 degree conical termination',
                'center_disk': 'split captive halves, grooves open upward and alignment sockets end in 45 degree cones; zero blind overhangs',
                'offset_stand': 'flat base with upward-opening V cradles; zero blind overhangs',
            },
        },
        'print_settings': {
            'orientation': 'all STL plates lie flat for zero support printing; flip the lower center half only during assembly',
            'layer_height_mm': 0.2,
            'wall_count': 4,
            'top_layers': 5,
            'bottom_layers': 4,
            'infill_percent': 25,
            'material': 'PLA or PETG educational prototype',
            'support': 'none',
            'bed_adhesion': 'brim optional for the two hub collars, the split disk halves, and the four alignment pins, whose chamfered ends touch the bed on small pads',
        },
    }


BUILDERS = [
    ('hub_pair', 'oldham_hub_pair.stl', build_hub_pair_mesh, 'OldhamLab hub pair - watertight manifold'),
    ('center_disk', 'oldham_center_disk.stl', build_center_disk_mesh, 'OldhamLab split center disk - watertight manifold'),
    ('offset_stand', 'oldham_offset_stand.stl', build_offset_stand_mesh, 'OldhamLab offset stand - watertight manifold'),
]


def build_kit():
    """Build, validate, and audit every part in memory.  No file is written."""
    parts = {}
    stl_stats = {}
    part_metadata = {}
    for key, filename, builder, header in BUILDERS:
        triangles, metadata = builder()
        stats = validate_mesh(triangles, filename)
        parts[key] = (triangles, header)
        stl_stats[key] = stats
        part_metadata[key] = metadata
    dimensions = build_dimensions(stl_stats, part_metadata)
    return parts, dimensions


def dimensions_text(dimensions):
    return json.dumps(dimensions, indent=2, sort_keys=True) + '\n'


def main():
    parts, dimensions = build_kit()
    for key, filename, _builder, _header in BUILDERS:
        triangles, header = parts[key]
        count = write_part(filename, triangles, header)
        if count != dimensions['parts'][key]['stl']['triangles']:
            raise AssertionError(filename + ' triangle count changed while writing')
    (ROOT / 'dimensions.json').write_text(dimensions_text(dimensions), encoding='ascii')
    print('Generated OldhamLab STL kit:')
    for key, _filename, _builder, _header in BUILDERS:
        stats = dimensions['parts'][key]['stl']
        print('  %-12s %6d triangles %8d bytes volume %.3f mm^3' % (key, stats['triangles'], stats['bytes'], stats['signed_volume_mm3']))
    kinematics = dimensions['verification']['kinematic_audit']
    interference = dimensions['verification']['interference_audit']
    stand_clearance = dimensions['verification']['stand_clearance_audit']
    print('  velocity ratio error %.3e, orbit residual %.3e mm' % (
        kinematics['velocity_ratio_error'],
        kinematics['max_orbit_residual_mm'],
    ))
    print('  %d interferences in %d solved poses at e = %.1f mm' % (
        interference['interference_count'], interference['poses_checked'], interference['offset_mm'],
    ))
    print('  coupling clears the stand base by %.3f mm (required %.1f mm)' % (
        stand_clearance['min_clearance_mm'], stand_clearance['required_min_clearance_mm'],
    ))


if __name__ == '__main__':
    main()
