"""Complete verification suite for OldhamLab.

The suite uses only the Python standard library.  It verifies generated binary
STL geometry, exact Oldham kinematics and collision behavior, the fit of the
coupling on its offset stand, byte-identical regeneration, real headless-Chrome
behavior, and static offline/privacy hygiene.
"""

from __future__ import print_function

import ast
import base64
import functools
import hashlib
import http.server
import importlib.util
import json
import math
import os
import re
import socket
import socketserver
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CAD = ROOT / 'cad'
CHROME_DEFAULT = Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
TAU = math.pi * 2.0


# ---------------------------------------------------------------------------
# Binary STL helpers
# ---------------------------------------------------------------------------


def read_binary_stl(path):
    data = path.read_bytes()
    if len(data) < 84 or (len(data) - 84) % 50 != 0:
        raise AssertionError(path.name + ' has an invalid binary STL byte length')
    declared = struct.unpack('<I', data[80:84])[0]
    if declared != (len(data) - 84) // 50:
        raise AssertionError(path.name + ' triangle count does not match byte length')
    triangles = []
    offset = 84
    for _ in range(declared):
        normal = struct.unpack_from('<3f', data, offset)
        offset += 12
        vertices = []
        for _vertex in range(3):
            vertices.append(struct.unpack_from('<3f', data, offset))
            offset += 12
        attribute = struct.unpack_from('<H', data, offset)[0]
        offset += 2
        triangles.append({'normal': normal, 'vertices': vertices, 'attribute': attribute})
    if offset != len(data):
        raise AssertionError(path.name + ' has trailing bytes')
    return {'data': data, 'count': declared, 'triangles': triangles}


def sub3(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def cross3(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def norm3(v):
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def signed_volume(vertices):
    a, b, c = vertices
    return (
        a[0] * (b[1] * c[2] - b[2] * c[1])
        - a[1] * (b[0] * c[2] - b[2] * c[0])
        + a[2] * (b[0] * c[1] - b[1] * c[0])
    ) / 6.0


# ---------------------------------------------------------------------------
# Minimal Chrome DevTools Protocol harness, stdlib only
# ---------------------------------------------------------------------------


def chrome_executable():
    configured = Path(os.environ.get('CHROME_PATH', str(CHROME_DEFAULT)))
    if not configured.is_file():
        raise unittest.SkipTest('Chrome is unavailable for browser smoke tests')
    return configured


class WebSocketConnection(object):
    """Minimal RFC 6455 client sufficient for loopback Chrome DevTools messages."""

    def __init__(self, url, timeout=5.0):
        prefix = 'ws' + '://'
        if not url.startswith(prefix):
            raise ValueError('only websocket URLs are supported')
        rest = url[len(prefix):]
        hostport, _slash, path = rest.partition('/')
        host, _colon, port_text = hostport.partition(':')
        if host not in ('127.0.0.1', 'localhost'):
            raise ValueError('only loopback websocket URLs are supported')
        self.sock = socket.create_connection((host, int(port_text)), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode('ascii')
        request = (
            'GET /' + path + ' HTTP/1.1\r\n'
            'Host: ' + hostport + '\r\n'
            'Upgrade: websocket\r\n'
            'Connection: Upgrade\r\n'
            'Sec-WebSocket-Key: ' + key + '\r\n'
            'Sec-WebSocket-Version: 13\r\n\r\n'
        )
        self.sock.sendall(request.encode('ascii'))
        response = self._read_http_headers()
        status = response.split(b'\r\n', 1)[0]
        if b' 101' not in status:
            raise ConnectionError('websocket upgrade failed: ' + status.decode('latin1', 'replace'))

    def _read_http_headers(self):
        data = b''
        while b'\r\n\r\n' not in data:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError('websocket closed during upgrade')
            data += chunk
            if len(data) > 16384:
                raise ConnectionError('websocket upgrade response too large')
        return data

    def _read_exactly(self, count):
        data = b''
        while len(data) < count:
            chunk = self.sock.recv(count - len(data))
            if not chunk:
                raise ConnectionError('websocket closed unexpectedly')
            data += chunk
        return data

    def _send_frame(self, opcode, payload):
        length = len(payload)
        if length < 126:
            header = bytes(bytearray([0x80 | opcode, 0x80 | length]))
        elif length < 65536:
            header = bytes(bytearray([0x80 | opcode, 0x80 | 126])) + struct.pack('!H', length)
        else:
            header = bytes(bytearray([0x80 | opcode, 0x80 | 127])) + struct.pack('!Q', length)
        mask = os.urandom(4)
        masked = bytes(bytearray([value ^ mask[index % 4] for index, value in enumerate(bytearray(payload))]))
        self.sock.sendall(header + mask + masked)

    def send_json(self, value):
        self._send_frame(1, json.dumps(value, separators=(',', ':')).encode('utf-8'))

    def recv_json(self):
        fragments = b''
        started = False
        while True:
            first, second = self._read_exactly(2)
            final = bool(first & 0x80)
            opcode = first & 0x0f
            masked = bool(second & 0x80)
            length = second & 0x7f
            if length == 126:
                length = struct.unpack('!H', self._read_exactly(2))[0]
            elif length == 127:
                length = struct.unpack('!Q', self._read_exactly(8))[0]
            mask = self._read_exactly(4) if masked else b''
            payload = self._read_exactly(length)
            if masked:
                payload = bytes(bytearray([value ^ mask[index % 4] for index, value in enumerate(bytearray(payload))]))
            if opcode == 8:
                raise ConnectionError('websocket close frame received')
            if opcode == 9:
                self._send_frame(10, payload)
                continue
            if opcode == 10:
                continue
            if opcode in (1, 2):
                fragments = payload
                started = True
            elif opcode == 0 and started:
                fragments += payload
            else:
                continue
            if final:
                return json.loads(fragments.decode('utf-8'))

    def settimeout(self, timeout):
        self.sock.settimeout(timeout)

    def close(self):
        try:
            self._send_frame(8, b'')
        except Exception:
            pass
        self.sock.close()


class CDPSession(object):
    def __init__(self, websocket_url):
        self.connection = WebSocketConnection(websocket_url)
        self.next_id = 0
        self.events = []

    def call(self, method, params=None, timeout=10.0):
        self.next_id += 1
        message_id = self.next_id
        self.connection.send_json({'id': message_id, 'method': method, 'params': params or {}})
        deadline = time.monotonic() + timeout
        self.connection.settimeout(timeout)
        while time.monotonic() < deadline:
            try:
                message = self.connection.recv_json()
            except socket.timeout:
                continue
            if message.get('id') == message_id:
                if 'error' in message:
                    raise AssertionError(method + ' failed: ' + json.dumps(message['error']))
                return dict(message.get('result', {}))
            self.events.append(message)
        raise TimeoutError('timed out waiting for ' + method)

    def pump_events(self, duration):
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            self.connection.settimeout(min(0.2, max(0.01, remaining)))
            try:
                self.events.append(self.connection.recv_json())
            except socket.timeout:
                pass
            except ConnectionError:
                raise

    def evaluate(self, expression, timeout=10.0):
        result = self.call('Runtime.evaluate', {
            'expression': expression,
            'returnByValue': True,
            'awaitPromise': True,
        }, timeout=timeout)
        if 'exceptionDetails' in result:
            details = result['exceptionDetails']
            text = details.get('text', 'evaluation exception')
            exception = details.get('exception', {})
            raise AssertionError(text + ': ' + str(exception.get('description', exception.get('value', ''))))
        return result.get('result', {}).get('value')

    def navigate(self, url):
        self.call('Page.navigate', {'url': url})

    def wait_until(self, expression, timeout=10.0, interval=0.1):
        deadline = time.monotonic() + timeout
        last_error = ''
        while time.monotonic() < deadline:
            try:
                value = self.evaluate(expression, timeout=2.0)
                if value:
                    return value
            except Exception as exc:
                last_error = str(exc)
            self.pump_events(interval)
        raise TimeoutError('condition did not become true: ' + expression + ('; last error ' + last_error if last_error else ''))

    def close(self):
        self.connection.close()


@contextmanager
def headless_chrome():
    chrome = chrome_executable()
    with tempfile.TemporaryDirectory(prefix='oldham-cdp-') as profile:
        command = [
            str(chrome), '--headless=new', '--disable-gpu', '--no-first-run',
            '--no-default-browser-check', '--disable-dev-shm-usage', '--mute-audio',
            '--disable-background-networking', '--disable-component-update', '--disable-sync',
            '--metrics-recording-only', '--deny-permission-prompts',
            '--user-data-dir=' + profile, '--remote-debugging-port=0', 'about:blank',
        ]
        proc = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        session = None
        try:
            port_file = Path(profile) / 'DevToolsActivePort'
            deadline = time.monotonic() + 8.0
            while not port_file.is_file() and time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise AssertionError('Chrome exited before opening DevTools')
                time.sleep(0.05)
            if not port_file.is_file():
                raise AssertionError('Chrome did not write DevToolsActivePort')
            port = port_file.read_text(encoding='utf-8').splitlines()[0].strip()
            endpoint = 'http' + '://127.0.0.1:' + port + '/json/list'
            targets = None
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline:
                try:
                    targets = json.loads(urllib.request.urlopen(endpoint, timeout=1).read().decode('utf-8'))
                    break
                except Exception:
                    time.sleep(0.05)
            if targets is None:
                raise AssertionError('Chrome DevTools target list unavailable')
            pages = [target for target in targets if target.get('type') == 'page' and target.get('url') == 'about:blank']
            if not pages:
                raise AssertionError('Chrome page target unavailable')
            session = CDPSession(pages[0]['webSocketDebuggerUrl'])
            session.call('Runtime.enable')
            session.call('Page.enable')
            session.call('Log.enable')
            session.call('Network.enable')
            yield session
        finally:
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=4)


class QuietRequestHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format_string, *args):
        del format_string, args


class ReusableTCPServer(socketserver.TCPServer):
    allow_reuse_address = True


@contextmanager
def local_static_server():
    handler = functools.partial(QuietRequestHandler, directory=str(ROOT))
    server = ReusableTCPServer(('127.0.0.1', 0), handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.daemon = True
    thread.start()
    try:
        yield 'http' + '://127.0.0.1:' + str(server.server_address[1]) + '/index.html'
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def browser_error_messages(events):
    errors = []
    for event in events:
        method = event.get('method')
        params = event.get('params', {})
        if method == 'Runtime.exceptionThrown':
            details = params.get('exceptionDetails', {})
            exception = details.get('exception', {})
            errors.append(details.get('text', 'exception') + ' ' + str(exception.get('description', exception.get('value', ''))))
        elif method == 'Runtime.consoleAPICalled' and params.get('type') in ('error', 'assert'):
            parts = []
            for argument in params.get('args', []):
                parts.append(str(argument.get('value', argument.get('description', ''))))
            errors.append('console ' + str(params.get('type')) + ': ' + ' '.join(parts))
        elif method == 'Log.entryAdded':
            entry = params.get('entry', {})
            if entry.get('level') == 'error':
                errors.append(str(entry.get('source', 'log')) + ': ' + str(entry.get('text', '')))
    return errors


def external_network_requests(events):
    external = []
    for event in events:
        if event.get('method') != 'Network.requestWillBeSent':
            continue
        url = event.get('params', {}).get('request', {}).get('url', '')
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme in ('http', 'https') and parsed.hostname not in ('127.0.0.1', 'localhost'):
            external.append(url)
    return external


def demo_state_script():
    return """({
      startDisabled: document.getElementById('judge-demo').disabled,
      cancelDisabled: document.getElementById('cancel-demo').disabled,
      startText: document.getElementById('judge-demo').textContent,
      status: document.getElementById('demo-status').textContent,
      countdown: document.getElementById('demo-countdown').textContent,
      progress: document.getElementById('demo-progress').style.width,
      digest: document.getElementById('combined-digest').textContent,
      designDigest: document.getElementById('design-digest').textContent
    })"""





# ---------------------------------------------------------------------------
# Independent Oldham kinematics, fit, and interference helpers
# ---------------------------------------------------------------------------

E_MM = 6.0
TONGUE_WIDTH_MM = 6.0
GROOVE_WIDTH_MM = 6.6
TONGUE_LENGTH_MM = 36.0
GROOVE_LENGTH_MM = 2.0 * math.sqrt(26.0 * 26.0 - 3.3 * 3.3)
TONGUE_HEIGHT_MM = 3.8
GROOVE_DEPTH_MM = 4.0
SHAFT_DIAMETER_MM = 6.0
AXLE_DIAMETRAL_CLEARANCE_MM = 0.25
AXLE_RADIAL_CLEARANCE_MM = AXLE_DIAMETRAL_CLEARANCE_MM / 2.0
EPSILON = 1.0e-12


def normalize_angle(angle):
    return (angle + math.pi) % TAU - math.pi


def independent_oldham_pose(theta, offset=E_MM, omega=1.0):
    """Independently solve the two straight-line sliding constraints."""
    ux = math.cos(theta)
    uy = math.sin(theta)
    wx = -uy
    wy = ux
    # c = s u for the input joint and c = (e,0) + t w for the output joint.
    slide_input = offset * math.cos(theta)
    slide_output = offset * math.sin(theta)
    center_x = slide_input * ux
    center_y = slide_input * uy
    output_line_x = offset + slide_output * wx
    output_line_y = slide_output * wy
    center_disk_angle = theta
    bottom_groove_angle = center_disk_angle + math.pi / 2.0
    output_shaft_angle = bottom_groove_angle - math.pi / 2.0
    return {
        'center': (center_x, center_y),
        'output_line_point': (output_line_x, output_line_y),
        'theta_in': theta,
        'theta_out': output_shaft_angle,
        'angle_error': normalize_angle(output_shaft_angle - theta),
        'slide_input': slide_input,
        'slide_output': slide_output,
        'slide_input_velocity': -offset * omega * math.sin(theta),
        'slide_output_velocity': offset * omega * math.cos(theta),
        'orbit_frequency_error_x': center_x - offset / 2.0 - (offset / 2.0) * math.cos(2.0 * theta),
        'orbit_frequency_error_y': center_y - (offset / 2.0) * math.sin(2.0 * theta),
    }


def oldham_kinematic_audit(poses=360):
    max_angle_error = 0.0
    max_orbit_residual = 0.0
    max_frequency_error = 0.0
    max_constraint_error = 0.0
    max_speed_error = 0.0
    max_slide_input = 0.0
    max_slide_output = 0.0
    for index in range(poses):
        theta = TAU * index / poses
        state = independent_oldham_pose(theta)
        x, y = state['center']
        orbit_radius = math.hypot(x - E_MM / 2.0, y)
        max_angle_error = max(max_angle_error, abs(state['angle_error']))
        max_orbit_residual = max(max_orbit_residual, abs(orbit_radius - E_MM / 2.0))
        max_frequency_error = max(
            max_frequency_error,
            abs(state['orbit_frequency_error_x']),
            abs(state['orbit_frequency_error_y']),
        )
        max_constraint_error = max(
            max_constraint_error,
            abs(state['center'][0] - state['output_line_point'][0]),
            abs(state['center'][1] - state['output_line_point'][1]),
        )
        speed_resultant = math.hypot(state['slide_input_velocity'], state['slide_output_velocity'])
        max_speed_error = max(max_speed_error, abs(speed_resultant - E_MM))
        max_slide_input = max(max_slide_input, abs(state['slide_input_velocity']))
        max_slide_output = max(max_slide_output, abs(state['slide_output_velocity']))
    return {
        'poses': poses,
        'max_angle_error': max_angle_error,
        'max_orbit_residual': max_orbit_residual,
        'max_frequency_error': max_frequency_error,
        'max_constraint_error': max_constraint_error,
        'max_speed_error': max_speed_error,
        'max_slide_input_velocity': max_slide_input,
        'max_slide_output_velocity': max_slide_output,
    }


def tongue_fit_audit(poses=360):
    centered_end_clearance = (GROOVE_LENGTH_MM - TONGUE_LENGTH_MM) / 2.0
    minimum_dynamic_end = float('inf')
    minimum_side = float('inf')
    minimum_axial = GROOVE_DEPTH_MM - TONGUE_HEIGHT_MM
    minimum_radial_margin = 26.0 - math.sqrt((TONGUE_LENGTH_MM / 2.0 + E_MM) ** 2 + (TONGUE_WIDTH_MM / 2.0) ** 2)
    interference_count = 0
    for index in range(poses):
        theta = TAU * index / poses
        for slide in (E_MM * math.cos(theta), E_MM * math.sin(theta)):
            dynamic_end = centered_end_clearance - abs(slide)
            minimum_dynamic_end = min(minimum_dynamic_end, dynamic_end)
            side = (GROOVE_WIDTH_MM - TONGUE_WIDTH_MM) / 2.0
            minimum_side = min(minimum_side, side)
            if dynamic_end <= 0.0 or side <= 0.0 or minimum_axial <= 0.0:
                interference_count += 1
    return {
        'poses': poses,
        'minimum_dynamic_end_clearance': minimum_dynamic_end,
        'minimum_side_clearance': minimum_side,
        'minimum_axial_clearance': minimum_axial,
        'minimum_radial_margin': minimum_radial_margin,
        'interference_count': interference_count,
    }


def axial_interference_audit():
    # Assembly axis coordinates in millimetres.  Flange bodies overlap strongly
    # in the transverse plane because the shafts are only 6 mm apart, but they
    # occupy disjoint axial intervals with the 12 mm center disk between them.
    input_flange = (-18.0, -6.0)
    center_disk = (-6.0, 6.0)
    output_flange = (6.0, 18.0)
    input_shaft = (-60.0, -7.0)
    output_shaft = (7.0, 60.0)

    def overlap(a, b):
        return min(a[1], b[1]) - max(a[0], b[0])

    shaft_overlap = overlap(input_shaft, output_shaft)
    flange_overlap = overlap(input_flange, output_flange)
    disk_input_overlap = overlap(center_disk, input_flange)
    disk_output_overlap = overlap(center_disk, output_flange)
    return {
        'shaft_axial_overlap': shaft_overlap,
        'flange_axial_overlap': flange_overlap,
        'disk_input_axial_overlap': disk_input_overlap,
        'disk_output_axial_overlap': disk_output_overlap,
        'shaft_axial_gap': -shaft_overlap,
        'cradle_center_distance': E_MM,
    }


def point_segment_distance2(a, b, p):
    vx = b[0] - a[0]
    vy = b[1] - a[1]
    length2 = vx * vx + vy * vy
    if length2 <= EPSILON:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    amount = ((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / length2
    amount = max(0.0, min(1.0, amount))
    x = a[0] + vx * amount
    y = a[1] + vy * amount
    return math.hypot(p[0] - x, p[1] - y)


# ---------------------------------------------------------------------------
# Coupling-versus-stand placement helpers
# ---------------------------------------------------------------------------

# Minimum gap every rotating part must keep above the stand base top surface.
REQUIRED_BASE_CLEARANCE_MM = 4.0
# Shaft axis height of the withdrawn stand, whose cradle bottom sat at 21.0 mm.
# Its 26 mm disk and hub flanges reached below the base top surface.
WITHDRAWN_AXIS_Z_MM = 21.0 + SHAFT_DIAMETER_MM / 2.0 * math.sqrt(2.0)


def plate_part_triangles(mesh, x_low, x_high):
    """Return the triangles of one printed part, chosen by its plate x window."""
    return [
        triangle for triangle in mesh['triangles']
        if all(x_low < vertex[0] < x_high for vertex in triangle['vertices'])
    ]


def unique_points(triangles):
    """Return the sorted distinct vertices of a triangle list."""
    points = set()
    for triangle in triangles:
        for vertex in triangle['vertices']:
            points.add(vertex)
    return sorted(points)


def translated_points(points, dx=0.0, dy=0.0, dz=0.0):
    return [(x + dx, y + dy, z + dz) for x, y, z in points]


def place_printed_part(points, axial_base, axial_direction, axis_y, axis_z, angle, offset_y=0.0, offset_z=0.0):
    """Move a part printed with its axis along +Z onto a shaft axis.

    Print coordinates have the part axis along +Z and its back face at z = 0.
    Stand coordinates run X along the shafts, Y along the cradle offset, and Z
    up.  The print x/y plane is rotated by `angle` about the shaft axis.
    """
    cos_angle = math.cos(angle)
    sin_angle = math.sin(angle)
    center_y = axis_y + offset_y
    center_z = axis_z + offset_z
    placed = []
    for x, y, z in points:
        placed.append((
            axial_base + axial_direction * z,
            center_y + x * cos_angle - y * sin_angle,
            center_z + x * sin_angle + y * cos_angle,
        ))
    return placed


class StandSolid(object):
    """The stand solid rebuilt from the recorded CAD dimensions.

    The stand is a heightfield.  Every point of the rectangular footprint is
    solid from the bed up to the base top, and each tower strip continues up to
    its V-cradle surface height.
    """

    def __init__(self, recorded):
        stand = recorded['parts']['offset_stand']
        base_x, base_y, self.base_top_z = stand['base_dimensions_mm']
        self.x_min = -base_x / 2.0
        self.x_max = base_x / 2.0
        self.y_min = -base_y / 2.0
        self.y_max = base_y / 2.0
        cradle = stand['v_cradle']
        self.towers = [
            (tuple(strip), center, cradle['bottom_z_mm'], cradle['half_width_mm'], stand['tower_top_z_mm'])
            for strip, center in zip(
                stand['tower_strips_x_mm'],
                (cradle['input_center_y_mm'], cradle['output_center_y_mm']),
            )
        ]
        self.tower_top_z = stand['tower_top_z_mm']
        self.axis_z = cradle['nominal_shaft_axis_z_mm']
        self.tower_inner_faces_x = sorted(stand['tower_inner_faces_x_mm'])

    def contains(self, point):
        """True when a point lies strictly inside the solid.  Face contact is not entry."""
        x, y, z = point
        if z >= self.tower_top_z or z <= 0.0:
            return False
        if not self.y_min < y < self.y_max:
            return False
        if self.x_min < x < self.x_max and z < self.base_top_z:
            return True
        for (x_low, x_high), center, bottom_z, half_width, top_z in self.towers:
            if x_low < x < x_high:
                distance = abs(y - center)
                return z < (bottom_z + distance if distance < half_width else top_z)
        return False


def assemble_coupling_on_stand(parts, stand, recorded, theta, axis_z):
    """Place the printed hub and center-disk geometry on the stand shaft axes.

    The input hub back face rests against the left tower's inner face.  The two
    disk halves sit flat-back to flat-back between the hubs, each groove facing
    the hub whose tongue engages it.  The disk center orbits e/2 about the
    midpoint between the shaft axes, exactly as the kinematics solve it.
    """
    offset = recorded['mechanism']['parallel_shaft_offset_e_mm']
    hub_height = recorded['parts']['hub_pair']['body_height_mm']
    half_thickness = recorded['parts']['center_disk']['half_thickness_mm']
    alignment = recorded['parts']['center_disk']['alignment_system']
    left_face = min(stand.tower_inner_faces_x)
    disk_input_face = left_face + hub_height
    disk_mid = disk_input_face + half_thickness
    output_back = disk_mid + half_thickness
    cos_theta = math.cos(theta)
    sin_theta = math.sin(theta)
    disk_center_y = offset * cos_theta * cos_theta
    disk_center_z = offset * sin_theta * cos_theta
    placed = {
        'input_hub': place_printed_part(parts['hub'], left_face, 1, 0.0, axis_z, theta),
        'disk_input_half': place_printed_part(
            parts['disk_half'], disk_mid, -1, 0.0, axis_z, theta, disk_center_y, disk_center_z),
        'disk_output_half': place_printed_part(
            parts['disk_half'], disk_mid, 1, 0.0, axis_z, theta + math.pi / 2.0, disk_center_y, disk_center_z),
        'output_hub': place_printed_part(
            parts['hub'], output_back, 1, offset, axis_z, theta + math.pi / 2.0),
    }
    pins = []
    for index in range(4):
        angle = theta + math.pi / 4.0 + index * math.pi / 2.0
        pins.extend(place_printed_part(
            parts['pin'], disk_mid - alignment['pin_length_mm'] / 2.0, 1, 0.0, axis_z, angle,
            disk_center_y + alignment['socket_ring_radius_mm'] * math.cos(angle),
            disk_center_z + alignment['socket_ring_radius_mm'] * math.sin(angle),
        ))
    placed['alignment_pins'] = pins
    return placed


def audit_coupling_on_stand(stand, recorded, parts, poses, axis_z=None):
    """Solve `poses` shaft angles and measure how the placed coupling meets the stand."""
    if axis_z is None:
        axis_z = stand.axis_z
    lowest_by_part = {}
    contained_vertices = 0
    vertices_below_bed = 0
    x_lowest = float('inf')
    x_highest = float('-inf')
    for index in range(poses):
        theta = TAU * index / poses
        placed = assemble_coupling_on_stand(parts, stand, recorded, theta, axis_z)
        for name, points in placed.items():
            for point in points:
                x, _y, z = point
                x_lowest = min(x_lowest, x)
                x_highest = max(x_highest, x)
                lowest_by_part[name] = min(lowest_by_part.get(name, float('inf')), z)
                if z < 0.0:
                    vertices_below_bed += 1
                elif stand.contains(point):
                    contained_vertices += 1
    return {
        'poses': poses,
        'axis_z': axis_z,
        'lowest_z_by_part': lowest_by_part,
        'lowest_z': min(lowest_by_part.values()),
        'contained_vertices': contained_vertices,
        'vertices_below_bed': vertices_below_bed,
        'x_min': x_lowest,
        'x_max': x_highest,
    }


def load_generator():
    """Import cad/generate_oldham.py in memory without writing bytecode or files."""
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec = importlib.util.spec_from_file_location('oldham_generator', CAD / 'generate_oldham.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


# ---------------------------------------------------------------------------
# STL geometry tests
# ---------------------------------------------------------------------------


class StlGeometryTests(unittest.TestCase):
    FILES = {
        'hub_pair': 'oldham_hub_pair.stl',
        'center_disk': 'oldham_center_disk.stl',
        'offset_stand': 'oldham_offset_stand.stl',
    }
    EXPECTED_TRIANGLES = {
        'hub_pair': 4380,
        'center_disk': 4544,
        'offset_stand': 252,
    }
    EXPECTED_BYTES = {
        key: 84 + count * 50 for key, count in EXPECTED_TRIANGLES.items()
    }

    @classmethod
    def setUpClass(cls):
        cls.files = {key: CAD / name for key, name in cls.FILES.items()}
        cls.meshes = {}
        for key, path in cls.files.items():
            if not path.is_file():
                raise unittest.SkipTest('missing generated STL ' + path.name + '; run cad/generate_oldham.py')
            cls.meshes[key] = read_binary_stl(path)
        cls.dimensions = json.loads((CAD / 'dimensions.json').read_text(encoding='ascii'))

    def test_binary_stl_exact_byte_length_and_structure(self):
        for key, mesh in self.meshes.items():
            with self.subTest(mesh=key):
                self.assertEqual(self.EXPECTED_TRIANGLES[key], mesh['count'])
                self.assertEqual(self.EXPECTED_BYTES[key], len(mesh['data']))
                self.assertEqual(84 + mesh['count'] * 50, len(mesh['data']))
                self.assertGreater(mesh['count'], 200)
                self.assertEqual(80, len(mesh['data'][:80]))
                for triangle in mesh['triangles']:
                    self.assertEqual(0, triangle['attribute'])
                    self.assertEqual(3, len(triangle['vertices']))

    def test_zero_degenerate_triangles_and_consistent_outward_normals(self):
        for key, mesh in self.meshes.items():
            with self.subTest(mesh=key):
                worst_error = 0.0
                for triangle in mesh['triangles']:
                    a, b, c = triangle['vertices']
                    cross = cross3(sub3(b, a), sub3(c, a))
                    length = norm3(cross)
                    self.assertGreater(length, 1.0e-10, 'degenerate triangle in ' + key)
                    geometric = (cross[0] / length, cross[1] / length, cross[2] / length)
                    stored = triangle['normal']
                    error = max(abs(geometric[index] - stored[index]) for index in range(3))
                    worst_error = max(worst_error, error)
                    self.assertLess(error, 5.0e-5, 'stored normal inconsistent with triangle winding')
                self.assertGreater(worst_error, 0.0, 'test did not inspect real normal rounding')

    def test_watertight_manifold_edges_exactly_two_triangles(self):
        for key, mesh in self.meshes.items():
            with self.subTest(mesh=key):
                undirected = {}
                directed = {}
                for triangle in mesh['triangles']:
                    vertices = triangle['vertices']
                    for edge_index in range(3):
                        a = vertices[edge_index]
                        b = vertices[(edge_index + 1) % 3]
                        directed[(a, b)] = directed.get((a, b), 0) + 1
                        undirected_key = (a, b) if a <= b else (b, a)
                        undirected[undirected_key] = undirected.get(undirected_key, 0) + 1
                bad_undirected = [edge for edge, count in undirected.items() if count != 2]
                bad_directed = []
                for edge, count in directed.items():
                    reverse = (edge[1], edge[0])
                    if count != 1 or directed.get(reverse, 0) != 1:
                        bad_directed.append(edge)
                self.assertEqual([], bad_undirected, 'non-manifold undirected edges')
                self.assertEqual([], bad_directed, 'oriented edge mismatch')
                self.assertEqual(mesh['count'] * 3 // 2, len(undirected))

    def test_positive_signed_volume_matches_dimensions_and_triangle_counts(self):
        for key, mesh in self.meshes.items():
            with self.subTest(mesh=key):
                expected = self.dimensions['parts'][key]['stl']
                volume = sum(signed_volume(triangle['vertices']) for triangle in mesh['triangles'])
                self.assertGreater(volume, 0.0)
                self.assertEqual(expected['triangles'], mesh['count'])
                self.assertEqual(expected['bytes'], len(mesh['data']))
                self.assertAlmostEqual(expected['signed_volume_mm3'], volume, delta=max(0.02, abs(volume) * 1.0e-5))

    def test_exact_coupling_dimensions_clearances_and_print_settings(self):
        data = self.dimensions
        mechanism = data['mechanism']
        self.assertEqual(52.0, mechanism['disk_od_mm'])
        self.assertEqual(6.0, mechanism['parallel_shaft_offset_e_mm'])
        self.assertEqual('1:1', mechanism['exact_velocity_ratio'])
        self.assertEqual('theta_out(t) = theta_in(t)', mechanism['theta_out_equation'])
        self.assertEqual('(x_c - e/2)^2 + y_c^2 = (e/2)^2', mechanism['center_orbit_equation'])
        self.assertEqual(3.0, mechanism['center_orbit_radius_mm'])
        self.assertEqual('2*omega', mechanism['center_orbit_angular_frequency'])
        self.assertEqual('e * omega', mechanism['sliding_velocity_amplitude_formula'])
        self.assertEqual(6.0, mechanism['sliding_velocity_amplitude_mm_per_s_at_omega_1'])
        clearances = data['clearances']
        self.assertEqual(6.0, clearances['tongue_width_mm'])
        self.assertEqual(6.6, clearances['groove_width_mm'])
        self.assertAlmostEqual(0.30, clearances['tongue_to_groove_per_side_clearance_mm'], places=12)
        self.assertEqual(0.25, clearances['axle_diametral_clearance_mm'])
        self.assertEqual(0.125, clearances['axle_radial_clearance_mm'])
        self.assertEqual(96, clearances['inscribed_bore_compensation']['segments'])
        self.assertGreater(clearances['inscribed_bore_compensation']['circumradius_multiplier'], 1.0)
        self.assertIn('zero support', data['print_settings']['orientation'])
        self.assertEqual('none', data['print_settings']['support'])

    def test_hub_tongue_dimensions_and_inscribed_bore_compensation_are_present_in_stl(self):
        mesh = self.meshes['hub_pair']
        top_vertices = set()
        bore_points = set()
        left_center = (-32.0, 0.0)
        for triangle in mesh['triangles']:
            for vertex in triangle['vertices']:
                if abs(vertex[2] - 15.8) < 2.0e-5:
                    top_vertices.add((vertex[0], vertex[1]))
                if abs(vertex[2]) < 2.0e-5:
                    radius = math.hypot(vertex[0] - left_center[0], vertex[1] - left_center[1])
                    if 3.05 <= radius <= 3.20:
                        bore_points.add((vertex[0], vertex[1]))
        self.assertEqual(8, len(top_vertices), 'two rectangular tongue caps should expose eight unique corners')
        for hub_x in (-32.0, 32.0):
            xs = [point[0] for point in top_vertices if abs(point[0] - hub_x) < 20.0]
            ys = [point[1] for point in top_vertices if abs(point[0] - hub_x) < 20.0]
            self.assertAlmostEqual(36.0, max(xs) - min(xs), delta=2.0e-5)
            self.assertAlmostEqual(6.0, max(ys) - min(ys), delta=2.0e-5)
        self.assertEqual(96, len(bore_points), 'the left hub bore should expose one 96-sided boundary')
        ordered = sorted(bore_points, key=lambda point: math.atan2(point[1] - left_center[1], point[0] - left_center[0]) % TAU)
        inscribed = []
        for index, a in enumerate(ordered):
            b = ordered[(index + 1) % len(ordered)]
            inscribed.append(point_segment_distance2(a, b, left_center))
        self.assertAlmostEqual(3.125, min(inscribed), delta=2.0e-5)
        self.assertGreaterEqual(min(inscribed), 3.12499)

    def test_center_disk_groove_and_stand_cradle_features_are_present_in_stl(self):
        center_mesh = self.meshes['center_disk']
        z2_vertices = set()
        for triangle in center_mesh['triangles']:
            for vertex in triangle['vertices']:
                if abs(vertex[2] - 2.0) < 2.0e-5:
                    z2_vertices.add((vertex[0], vertex[1]))

        # Each split half has a true strip-shaped diametral groove floor.  In
        # local coordinates the x-groove half spans the full circular chord at
        # y = +/-3.3 mm; the rotated second half swaps x and y.
        x_half = [(x + 32.0, y) for x, y in z2_vertices if -58.1 < x < -5.9]
        y_half = [(x - 32.0, y) for x, y in z2_vertices if 5.9 < x < 58.1]
        self.assertGreaterEqual(len(x_half), 30)
        self.assertGreaterEqual(len(y_half), 30)
        x_floor = [point for point in x_half if abs(point[1]) <= 3.3001]
        y_floor = [point for point in y_half if abs(point[0]) <= 3.3001]
        self.assertGreaterEqual(len(x_floor), 30)
        self.assertGreaterEqual(len(y_floor), 30)
        expected_chord = GROOVE_LENGTH_MM
        self.assertAlmostEqual(52.0, max(point[0] for point in x_floor) - min(point[0] for point in x_floor), delta=2.0e-5)
        self.assertAlmostEqual(52.0, max(point[1] for point in y_floor) - min(point[1] for point in y_floor), delta=2.0e-5)
        x_wall_xs = [point[0] for point in x_floor if abs(abs(point[1]) - 3.3) < 2.0e-4]
        y_wall_ys = [point[1] for point in y_floor if abs(abs(point[0]) - 3.3) < 2.0e-4]
        self.assertAlmostEqual(expected_chord, max(x_wall_xs) - min(x_wall_xs), delta=2.0e-5)
        self.assertAlmostEqual(expected_chord, max(y_wall_ys) - min(y_wall_ys), delta=2.0e-5)
        self.assertAlmostEqual(GROOVE_WIDTH_MM, max(point[1] for point in x_floor) - min(point[1] for point in x_floor), delta=2.0e-5)
        self.assertAlmostEqual(GROOVE_WIDTH_MM, max(point[0] for point in y_floor) - min(point[0] for point in y_floor), delta=2.0e-5)

        # Four compensated blind sockets appear in each half, and four separate
        # chamfered alignment pins occupy the central print-plate gap.
        alignment = self.dimensions['parts']['center_disk']['alignment_system']
        self.assertEqual(4, alignment['pin_count_in_plate'])
        self.assertEqual(4, alignment['sockets_per_half'])
        socket_center = (-32.0 - 17.0 / math.sqrt(2.0), -17.0 / math.sqrt(2.0))
        socket_points = set()
        pin_top_points = set()
        for triangle in center_mesh['triangles']:
            for vertex in triangle['vertices']:
                if abs(vertex[2]) < 2.0e-5:
                    radius = math.hypot(vertex[0] - socket_center[0], vertex[1] - socket_center[1])
                    if 1.8 <= radius <= 2.0:
                        socket_points.add((vertex[0], vertex[1]))
                if abs(vertex[2] - 6.4) < 2.0e-5 and abs(vertex[0]) < 2.0:
                    pin_top_points.add((vertex[0], vertex[1]))
        self.assertEqual(32, len(socket_points), 'one alignment socket should expose a compensated 32-sided boundary')
        self.assertEqual(4 * 48, len(pin_top_points), 'four 48-sided pin top rims should be present')

        stand_mesh = self.meshes['offset_stand']
        stand = self.dimensions['parts']['offset_stand']
        v_cradle = stand['v_cradle']
        self.assertEqual(34.0, v_cradle['bottom_z_mm'])
        self.assertEqual(42.0, stand['tower_top_z_mm'])
        cradle_bottom_ys = set()
        for triangle in stand_mesh['triangles']:
            for vertex in triangle['vertices']:
                if abs(vertex[2] - v_cradle['bottom_z_mm']) < 2.0e-5:
                    cradle_bottom_ys.add(round(vertex[1], 6))
        self.assertEqual({0.0, 6.0}, cradle_bottom_ys)
        self.assertEqual(6.0, v_cradle['exact_horizontal_offset_mm'])
        self.assertEqual(0.0, v_cradle['input_center_y_mm'])
        self.assertEqual(6.0, v_cradle['output_center_y_mm'])
        self.assertAlmostEqual(
            v_cradle['bottom_z_mm'] + SHAFT_DIAMETER_MM / 2.0 * math.sqrt(2.0),
            v_cradle['nominal_shaft_axis_z_mm'], places=12,
        )


# ---------------------------------------------------------------------------
# Exact kinematics, clearance, and interference tests
# ---------------------------------------------------------------------------


class OldhamKinematicsClearanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dimensions = json.loads((CAD / 'dimensions.json').read_text(encoding='ascii'))
        cls.kinematics = oldham_kinematic_audit(360)
        cls.tongue_fit = tongue_fit_audit(360)
        cls.axial_fit = axial_interference_audit()

    def test_exact_one_to_one_velocity_ratio_across_360_shaft_angles(self):
        self.assertLess(self.kinematics['max_angle_error'], 1.0e-12)
        self.assertEqual(360, self.kinematics['poses'])
        recorded = self.dimensions['verification']['kinematic_audit']
        self.assertEqual('1:1', recorded['exact_velocity_ratio'])
        self.assertLess(recorded['velocity_ratio_error'], 1.0e-12)
        self.assertEqual(720, recorded['poses_checked'])

    def test_center_disk_exact_circle_and_two_omega_frequency_across_360_poses(self):
        self.assertLess(self.kinematics['max_orbit_residual'], 1.0e-12)
        self.assertLess(self.kinematics['max_frequency_error'], 1.0e-12)
        self.assertLess(self.kinematics['max_constraint_error'], 1.0e-12)
        recorded = self.dimensions['verification']['kinematic_audit']
        self.assertEqual(3.0, recorded['center_orbit_radius_mm'])
        self.assertEqual('2*omega', recorded['center_orbit_angular_frequency'])
        self.assertLess(recorded['max_orbit_residual_mm'], 1.0e-12)

    def test_sliding_velocity_amplitude_is_exactly_e_times_omega(self):
        self.assertLess(self.kinematics['max_speed_error'], 1.0e-12)
        self.assertAlmostEqual(E_MM, self.kinematics['max_slide_input_velocity'], delta=1.0e-12)
        self.assertAlmostEqual(E_MM, self.kinematics['max_slide_output_velocity'], delta=1.0e-12)
        recorded = self.dimensions['verification']['kinematic_audit']
        self.assertEqual('e * omega', recorded['sliding_velocity_amplitude_formula'])
        self.assertEqual(6.0, recorded['sliding_velocity_amplitude_mm_per_s_at_omega_1'])

    def test_positive_tongue_groove_and_axle_clearances(self):
        self.assertAlmostEqual(0.30, self.tongue_fit['minimum_side_clearance'], places=12)
        self.assertAlmostEqual((GROOVE_LENGTH_MM - TONGUE_LENGTH_MM) / 2.0 - E_MM, self.tongue_fit['minimum_dynamic_end_clearance'], places=12)
        self.assertAlmostEqual(0.2, self.tongue_fit['minimum_axial_clearance'], places=12)
        self.assertEqual(0.25, AXLE_DIAMETRAL_CLEARANCE_MM)
        self.assertEqual(0.125, AXLE_RADIAL_CLEARANCE_MM)
        clearances = self.dimensions['clearances']
        self.assertGreaterEqual(clearances['tongue_to_groove_per_side_clearance_mm'], 0.30 - 1.0e-12)
        self.assertGreaterEqual(clearances['axle_diametral_clearance_mm'], 0.25)

    def test_zero_tongue_groove_and_stand_interference_across_full_rotation(self):
        self.assertEqual(0, self.tongue_fit['interference_count'])
        self.assertGreater(self.tongue_fit['minimum_dynamic_end_clearance'], 0.0)
        self.assertGreater(self.tongue_fit['minimum_radial_margin'], 1.8)
        self.assertLessEqual(self.axial_fit['shaft_axial_overlap'], 0.0)
        self.assertLessEqual(self.axial_fit['flange_axial_overlap'], 0.0)
        self.assertLessEqual(self.axial_fit['disk_input_axial_overlap'], 0.0)
        self.assertLessEqual(self.axial_fit['disk_output_axial_overlap'], 0.0)
        self.assertGreater(self.axial_fit['shaft_axial_gap'], 0.0)
        recorded = self.dimensions['verification']['interference_audit']
        self.assertEqual(0, recorded['interference_count'])
        self.assertEqual(0, recorded['tongue_groove_lateral_interference_count'])
        self.assertEqual(0, recorded['tongue_axial_interference_count'])
        self.assertEqual(0, recorded['input_tongue_rim_interference_count'])
        self.assertEqual(0, recorded['output_tongue_rim_interference_count'])
        self.assertEqual(-1, recorded['first_interference_pose'])
        self.assertEqual(360, recorded['poses_checked'])
        self.assertEqual(6.0, recorded['offset_mm'])
        self.assertEqual(6.0, recorded['minimum_stand_cradle_center_distance_mm'])
        self.assertGreater(recorded['minimum_tongue_disk_radial_margin_mm'], 1.8)
        # Independent closed-form values for the solved poses.
        centered_end = (GROOVE_LENGTH_MM - TONGUE_LENGTH_MM) / 2.0
        self.assertAlmostEqual(centered_end - E_MM, recorded['minimum_tongue_end_clearance_mm'], places=12)
        corner_radius = math.sqrt((TONGUE_LENGTH_MM / 2.0 + E_MM) ** 2 + (TONGUE_WIDTH_MM / 2.0) ** 2)
        self.assertAlmostEqual(26.0 - corner_radius, recorded['minimum_tongue_corner_margin_mm'], places=12)
        self.assertAlmostEqual(0.2, recorded['minimum_tongue_axial_clearance_mm'], places=12)
        self.assertEqual(0.125, recorded['minimum_axle_radial_clearance_mm'])
        mechanism = self.dimensions['mechanism']
        rim_limit = math.sqrt(26.0 * 26.0 - (TONGUE_WIDTH_MM / 2.0) ** 2) - TONGUE_LENGTH_MM / 2.0
        self.assertAlmostEqual(rim_limit, mechanism['tongue_corner_rim_limit_offset_mm'], places=12)
        self.assertEqual(7.8, mechanism['max_offset_mm'])
        self.assertLess(mechanism['max_offset_mm'], rim_limit)
        self.assertGreater(mechanism['max_offset_mm'] + 0.1, rim_limit)


class CouplingStandClearanceTests(unittest.TestCase):
    """Place the printed hub and center-disk geometry on the stand and measure the fit."""

    POSES = 360

    @classmethod
    def setUpClass(cls):
        names = ('oldham_hub_pair.stl', 'oldham_center_disk.stl', 'oldham_offset_stand.stl')
        for name in names:
            if not (CAD / name).is_file():
                raise unittest.SkipTest('missing generated STL ' + name + '; run cad/generate_oldham.py')
        cls.recorded = json.loads((CAD / 'dimensions.json').read_text(encoding='ascii'))
        cls.stand = StandSolid(cls.recorded)
        hub_triangles = plate_part_triangles(read_binary_stl(CAD / 'oldham_hub_pair.stl'), -60.0, -5.0)
        disk_mesh = read_binary_stl(CAD / 'oldham_center_disk.stl')
        half_triangles = plate_part_triangles(disk_mesh, -60.0, -5.0)
        pin_triangles = [triangle for triangle in plate_part_triangles(disk_mesh, -5.0, 5.0)
                         if all(vertex[1] < -12.0 for vertex in triangle['vertices'])]
        if len(hub_triangles) != 2190 or len(pin_triangles) != 380:
            raise AssertionError('plate layout changed; update the part selection windows')
        cls.parts = {
            'hub': translated_points(unique_points(hub_triangles), dx=32.0),
            'disk_half': translated_points(unique_points(half_triangles), dx=32.0),
            'pin': translated_points(unique_points(pin_triangles), dy=18.0),
        }
        cls.result = audit_coupling_on_stand(cls.stand, cls.recorded, cls.parts, cls.POSES)

    def test_every_rotating_part_clears_the_base_top_by_the_required_margin(self):
        base_top = self.stand.base_top_z
        for name, lowest in self.result['lowest_z_by_part'].items():
            self.assertGreaterEqual(
                lowest - base_top, REQUIRED_BASE_CLEARANCE_MM,
                name + ' clears the stand base top by less than 4.0 mm',
            )

    def test_mesh_clearance_matches_the_independent_closed_form_envelope(self):
        axis_z = self.stand.axis_z
        offset = self.recorded['mechanism']['parallel_shaft_offset_e_mm']
        disk_radius = self.recorded['mechanism']['disk_od_mm'] / 2.0
        # The polygonal rim has no vertex exactly at the bottom of the true
        # circle, so the mesh lowest point sits up to about 0.02 mm above the
        # closed form.  Float32 STL storage can also move a rim vertex about
        # 2e-6 mm outward, so the comparison has to allow both directions.
        disk_closed_form = axis_z - offset / 2.0 - disk_radius
        disk_mesh = min(self.result['lowest_z_by_part']['disk_input_half'],
                        self.result['lowest_z_by_part']['disk_output_half'])
        self.assertAlmostEqual(disk_mesh, disk_closed_form, delta=0.02)
        hub_closed_form = axis_z - disk_radius
        hub_mesh = min(self.result['lowest_z_by_part']['input_hub'],
                       self.result['lowest_z_by_part']['output_hub'])
        self.assertAlmostEqual(hub_mesh, hub_closed_form, delta=0.02)
        # The orbiting disk, not the fixed hubs, is the limiting part.
        self.assertAlmostEqual(hub_closed_form - disk_closed_form, offset / 2.0, places=9)

    def test_no_placed_coupling_vertex_enters_the_stand_solid(self):
        self.assertEqual(0, self.result['contained_vertices'])
        self.assertEqual(0, self.result['vertices_below_bed'])
        self.assertEqual(360, self.result['poses'])

    def test_no_coupling_triangle_can_reach_the_base_slab_or_a_tower(self):
        # A triangle is planar.  It cannot enter the base slab unless one of its
        # vertices is at or below the base top, and it cannot enter a tower
        # unless one of its vertices is outside the gap between the tower faces.
        left_face, right_face = self.stand.tower_inner_faces_x
        self.assertGreaterEqual(self.result['x_min'], left_face - 1.0e-6)
        self.assertLessEqual(self.result['x_max'], right_face + 1.0e-6)
        self.assertGreaterEqual(self.result['lowest_z'] - self.stand.base_top_z, REQUIRED_BASE_CLEARANCE_MM)

    def test_recorded_stand_audit_agrees_with_the_placed_mesh(self):
        audit = self.recorded['verification']['stand_clearance_audit']
        self.assertEqual(REQUIRED_BASE_CLEARANCE_MM, audit['required_min_clearance_mm'])
        self.assertEqual(0, audit['collision_count'])
        self.assertGreaterEqual(audit['min_clearance_mm'], REQUIRED_BASE_CLEARANCE_MM)
        self.assertEqual(self.stand.base_top_z, audit['base_top_z_mm'])
        self.assertEqual(self.stand.axis_z, audit['shaft_axis_z_mm'])
        disk_mesh = min(self.result['lowest_z_by_part']['disk_input_half'],
                        self.result['lowest_z_by_part']['disk_output_half'])
        self.assertAlmostEqual(disk_mesh - self.stand.base_top_z, audit['center_disk_clearance_mm'], delta=0.02)
        hub_mesh = min(self.result['lowest_z_by_part']['input_hub'],
                       self.result['lowest_z_by_part']['output_hub'])
        self.assertAlmostEqual(hub_mesh - self.stand.base_top_z, audit['hub_flange_clearance_mm'], delta=0.02)

    def test_fit_checker_detects_the_withdrawn_low_stand(self):
        # Planted defect.  The stand shipped before this fix held the shaft axis
        # at 25.24 mm.  The same placement and checker must report that collision.
        defective = audit_coupling_on_stand(
            self.stand, self.recorded, self.parts, 72, axis_z=WITHDRAWN_AXIS_Z_MM)
        self.assertGreater(defective['vertices_below_bed'], 0)
        self.assertGreater(defective['contained_vertices'], 0)
        self.assertLess(defective['lowest_z'], self.stand.base_top_z)
        self.assertLess(
            defective['lowest_z'] - self.stand.base_top_z, REQUIRED_BASE_CLEARANCE_MM)


class GeneratorAuditTests(unittest.TestCase):
    """Import the generator in memory and prove its audits compute real results."""

    @classmethod
    def setUpClass(cls):
        if not (CAD / 'generate_oldham.py').is_file():
            raise unittest.SkipTest('cad/generate_oldham.py is missing')
        cls.generator = load_generator()

    def test_regenerated_kit_is_byte_identical_to_the_committed_files(self):
        parts, dimensions = self.generator.build_kit()
        for key, filename, _builder, _header in self.generator.BUILDERS:
            committed = (CAD / filename).read_bytes()
            regenerated = self.generator.serialize_binary_stl(parts[key][0], parts[key][1])
            self.assertEqual(committed, regenerated, filename + ' does not regenerate byte for byte')
        committed_text = (CAD / 'dimensions.json').read_bytes()
        self.assertEqual(committed_text, self.generator.dimensions_text(dimensions).encode('ascii'))

    def test_interference_audit_counts_contacts_from_solved_poses(self):
        generator = self.generator
        nominal = generator.interference_audit(6.0, 360)
        self.assertEqual(0, nominal['interference_count'])
        at_slider_max = generator.interference_audit(generator.MAX_OFFSET_MM, 360)
        self.assertEqual(0, at_slider_max['interference_count'])
        self.assertGreater(at_slider_max['minimum_tongue_corner_margin_mm'], 0.0)
        # One slider step past the maximum drives the tongue corners into the rim.
        over = generator.interference_audit(generator.MAX_OFFSET_MM + 0.1, 360)
        self.assertGreater(over['interference_count'], 0)
        self.assertGreater(over['input_tongue_rim_interference_count'], 0)
        self.assertGreater(over['output_tongue_rim_interference_count'], 0)
        self.assertEqual(0, over['tongue_groove_lateral_interference_count'])
        self.assertEqual(0, over['tongue_axial_interference_count'])
        self.assertGreaterEqual(over['first_interference_pose'], 0)
        self.assertLess(over['minimum_tongue_corner_margin_mm'], 0.0)
        # The count must grow with the offset; a hard-coded constant could not.
        farther = generator.interference_audit(9.5, 360)
        self.assertGreater(farther['interference_count'], over['interference_count'])

    def test_pose_interference_reasons_are_specific(self):
        generator = self.generator
        self.assertEqual([], generator.pose_interferences(6.0, 0.0))
        self.assertEqual(['input-tongue-rim'], generator.pose_interferences(8.5, 0.0))
        self.assertEqual(['output-tongue-rim'], generator.pose_interferences(8.5, math.pi / 2.0))
        # At 45 degrees each tongue slides only offset * 0.707, so a larger
        # offset is needed before both tongues reach the rim in the same pose.
        both = generator.pose_interferences(12.0, math.pi / 4.0)
        self.assertEqual(['input-tongue-rim', 'output-tongue-rim'], both)

    def test_kinematic_residuals_are_computed_and_bounded(self):
        generator = self.generator
        audit = generator.kinematic_audit(6.0, 1.0, 720)
        self.assertEqual(720, audit['poses_checked'])
        for key in ('max_angle_error_rad', 'max_orbit_residual_mm', 'max_constraint_residual_mm',
                    'max_slide_residual_mm', 'max_speed_resultant_residual_mm_per_s'):
            self.assertLess(audit[key], 1.0e-12, key)
        self.assertEqual(generator.RESIDUAL_DECIMALS, audit['residual_decimal_places'])
        # theta_out is recovered from the solved pose rather than copied, and it
        # must still land on theta_in.
        for index in range(24):
            theta = TAU * index / 24.0 + 0.013
            state = generator.oldham_state(theta, 6.0)
            self.assertLess(state['angle_error_rad'], 1.0e-12)
            self.assertLess(abs((state['theta_out_rad'] - theta + math.pi) % TAU - math.pi), 1.0e-12)
            self.assertLess(state['input_constraint_residual_mm'], 1.0e-12)
            self.assertLess(state['output_constraint_residual_mm'], 1.0e-12)

    def test_stand_clearance_audit_rejects_a_lowered_shaft_axis(self):
        generator = self.generator
        audit = generator.stand_clearance_audit(6.0, 360)
        generator.check_stand_clearance(audit)
        self.assertGreaterEqual(audit['min_clearance_mm'], generator.STAND_MIN_BASE_CLEARANCE_MM)
        self.assertEqual(0.0, audit['tower_gap_margin_mm'] - 16.0)
        self.addCleanup(setattr, generator, 'STAND_NOMINAL_AXIS_Z_MM', generator.STAND_NOMINAL_AXIS_Z_MM)
        generator.STAND_NOMINAL_AXIS_Z_MM = WITHDRAWN_AXIS_Z_MM
        lowered = generator.stand_clearance_audit(6.0, 360)
        self.assertGreaterEqual(lowered['collision_count'], 1)
        self.assertLess(lowered['center_disk_clearance_mm'], 0.0)
        with self.assertRaises(AssertionError):
            generator.check_stand_clearance(lowered)


# ---------------------------------------------------------------------------
# Real headless-Chrome browser tests
# ---------------------------------------------------------------------------


class BrowserSmokeTests(unittest.TestCase):
    def assert_clean_browser(self, browser):
        browser.pump_events(0.2)
        errors = browser_error_messages(browser.events)
        external = external_network_requests(browser.events)
        self.assertEqual([], errors, 'browser console/page errors')
        self.assertEqual([], external, 'external network requests')

    def test_offline_canvas_studio_loads_and_updates_digest_without_errors(self):
        with local_static_server() as url, headless_chrome() as browser:
            browser.navigate(url)
            browser.wait_until("document.readyState === 'complete' && document.getElementById('status-line').textContent.includes('Design checks ready')", timeout=12)
            initial = browser.evaluate("""({
              ready: document.readyState,
              status: document.getElementById('status-line').textContent,
              digest: document.getElementById('design-digest').textContent,
              ratio: document.getElementById('ratio-output').textContent,
              orbit: document.getElementById('orbit-output').textContent,
              canvasWidth: document.getElementById('oldham-canvas').width,
              canvasHeight: document.getElementById('oldham-canvas').height,
              shaAbc: OldhamMath.sha256Hex('abc'),
              pose: OldhamMath.pose({offset: 6}, Math.PI / 3, 1),
              checks: {
                geometry: document.getElementById('geometry-status').textContent,
                clearance: document.getElementById('clearance-status').textContent,
                clearanceClass: document.getElementById('clearance-status').className,
                interference: document.getElementById('interference-output').textContent,
                sliderMax: document.getElementById('shaft-offset').max,
                sliderLabel: document.querySelector('label[for="shaft-offset"]').textContent,
                defaultButton: document.getElementById('default-design').textContent
              },
              audits: (() => {
                const phases = ['orbit', 'velocity', 'clearance'];
                const beyondSlider = OldhamMath.normalizeDesign({offset: 6});
                beyondSlider.offset = 9.5;
                let rejected = '';
                try {
                  OldhamMath.normalizeDesign({offset: 7.9});
                } catch (error) {
                  rejected = error.name;
                }
                return {
                  nominal: OldhamMath.interferenceAudit({offset: 6}, 360),
                  atMax: OldhamMath.interferenceAudit({offset: 7.8}, 360),
                  beyondSlider: OldhamMath.auditDesign(beyondSlider, 360),
                  rejected: rejected,
                  maxOffset: OldhamMath.MAX_OFFSET_MM,
                  rimLimit: OldhamMath.TONGUE_RIM_LIMIT_OFFSET_MM,
                  demoDigest: OldhamMath.demoRunDigest({offset: 6}, phases),
                  guardDigest: OldhamMath.demoRunDigest({offset: 7.8}, phases)
                };
              })(),
              pixelAudit: (() => {
                const canvas = document.getElementById('oldham-canvas');
                const ctx = canvas.getContext('2d');
                const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
                let colored = 0;
                let alpha = 0;
                const buckets = new Set();
                for (let index = 0; index < data.length; index += 397 * 4) {
                  if (data[index + 3] > 0) {
                    alpha += 1;
                  }
                  if (data[index] !== data[index + 1] || data[index + 1] !== data[index + 2]) {
                    colored += 1;
                  }
                  buckets.add((data[index] >> 5) + '-' + (data[index + 1] >> 5) + '-' + (data[index + 2] >> 5));
                }
                return {colored: colored, alpha: alpha, buckets: buckets.size};
              })(),
              externalOldhamType: typeof OldhamMath
            })""")
            self.assertEqual('complete', initial['ready'])
            self.assertEqual('object', initial['externalOldhamType'])
            self.assertRegex(initial['digest'], r'^[0-9a-f]{64}$')
            self.assertEqual('e5122e8c32856b55588bb2e177162458c8790ffbcc906bd7198a00d2c2d90acf', initial['digest'])
            self.assertEqual('ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad', initial['shaAbc'])
            self.assertGreater(initial['pixelAudit']['alpha'], 100)
            self.assertGreater(initial['pixelAudit']['colored'], 40)
            self.assertGreater(initial['pixelAudit']['buckets'], 12)
            self.assertIn('1:1', initial['ratio'])
            self.assertIn('3 mm', initial['orbit'])
            self.assertGreaterEqual(initial['canvasWidth'], 360)
            self.assertGreaterEqual(initial['canvasHeight'], 430)
            self.assertLess(abs(initial['pose']['orbitResidual']), 1.0e-12)
            self.assertLess(abs(initial['pose']['inputAngle'] - initial['pose']['outputAngle']), 1.0e-12)
            self.assertLess(initial['pose']['angleError'], 1.0e-12)
            self.assertLess(initial['pose']['outputConstraintResidual'], 1.0e-12)

            checks = initial['checks']
            self.assertEqual('7.8', checks['sliderMax'])
            self.assertIn('0 to 7.8 mm', checks['sliderLabel'])
            self.assertEqual('Load nominal CAD coupling', checks['defaultButton'])
            self.assertTrue(checks['geometry'].startswith('PASS:'), checks['geometry'])
            self.assertTrue(checks['clearance'].startswith('PASS:'), checks['clearance'])
            self.assertEqual('0 interferences in 360 solved poses', checks['interference'])

            audits = initial['audits']
            self.assertEqual(7.8, audits['maxOffset'])
            self.assertGreater(audits['rimLimit'], 7.8)
            self.assertLess(audits['rimLimit'], 7.9)
            self.assertEqual(0, audits['nominal']['interferenceCount'])
            self.assertEqual(0, audits['atMax']['interferenceCount'])
            self.assertGreater(audits['atMax']['minimumTongueMargin'], 0.0)
            # The count is solved from pose geometry.  A design beyond the slider
            # limit reports real contacts instead of a constant zero.
            self.assertGreater(audits['beyondSlider']['interferenceCount'], 0)
            self.assertEqual(['input-tongue-rim', 'output-tongue-rim'], audits['beyondSlider']['interferenceKinds'])
            self.assertEqual(0, audits['beyondSlider']['firstInterferencePose'])
            self.assertEqual('RangeError', audits['rejected'])
            self.assertNotEqual(audits['demoDigest'], audits['guardDigest'])

            before_digest = initial['digest']
            browser.evaluate("""(() => {
              const slider = document.getElementById('shaft-offset');
              slider.value = '7';
              slider.dispatchEvent(new Event('input', {bubbles: true}));
              return true;
            })()""")
            browser.wait_until("document.getElementById('orbit-output').textContent.includes('3.5')", timeout=4)
            updated = browser.evaluate("""({
              digest: document.getElementById('design-digest').textContent,
              orbit: document.getElementById('orbit-output').textContent,
              offsetLabel: document.getElementById('shaft-offset-value').textContent,
              clearance: document.getElementById('clearance-status').textContent,
              interference: document.getElementById('interference-output').textContent,
              apiState: OldhamLabApp.getState()
            })""")
            self.assertIn('7 mm', updated['offsetLabel'])
            self.assertIn('3.5 mm', updated['orbit'])
            self.assertTrue(updated['clearance'].startswith('PASS:'), updated['clearance'])
            self.assertEqual('0 interferences in 360 solved poses', updated['interference'])
            self.assertNotEqual(before_digest, updated['digest'])
            self.assertEqual(updated['digest'], updated['apiState']['digest'])
            self.assertRegex(updated['digest'], r'^[0-9a-f]{64}$')

            # The slider maximum is a real limit.  At the cap the checker warns
            # that the print-fit margin is too small while the tongue still
            # stays inside the rim, and one step past the cap is rejected.
            guarded = browser.evaluate("""(() => {
              const slider = document.getElementById('shaft-offset');
              slider.value = '7.8';
              slider.dispatchEvent(new Event('input', {bubbles: true}));
              return {
                clearance: document.getElementById('clearance-status').textContent,
                className: document.getElementById('clearance-status').className,
                interference: document.getElementById('interference-output').textContent,
                label: document.getElementById('shaft-offset-value').textContent
              };
            })()""")
            self.assertIn('7.8 mm', guarded['label'])
            self.assertTrue(guarded['clearance'].startswith('GUARD:'), guarded['clearance'])
            self.assertIn('tongue corner-to-rim margin at full travel', guarded['clearance'])
            self.assertIn('minimum 0.5', guarded['clearance'])
            self.assertIn('warn', guarded['className'])
            self.assertEqual('0 interferences in 360 solved poses', guarded['interference'])
            self.assert_clean_browser(browser)

    def test_realtime_judge_demo_early_cancel_and_full_completion_are_clean(self):
        with local_static_server() as url, headless_chrome() as browser:
            browser.navigate(url)
            browser.wait_until("document.readyState === 'complete' && document.getElementById('status-line').textContent.includes('Design checks ready')", timeout=12)

            browser.evaluate("document.getElementById('judge-demo').click(); true")
            time.sleep(1.35)
            browser.pump_events(0.05)
            running = browser.evaluate(demo_state_script())
            self.assertTrue(running['startDisabled'], 'start button should be disabled while the demo runs')
            self.assertFalse(running['cancelDisabled'], 'cancel control should be enabled while the demo runs')
            self.assertIn('Phase 1 of 3', running['status'])
            self.assertIn('Circular Orbit Geometry', running['status'])
            self.assertRegex(running['countdown'], r'^2[0-9]\.[0-9] s$')

            browser.evaluate("document.getElementById('cancel-demo').click(); true")
            browser.pump_events(0.15)
            cancelled = browser.evaluate(demo_state_script())
            self.assertFalse(cancelled['startDisabled'], 'cancel should re-enable demo start')
            self.assertTrue(cancelled['cancelDisabled'], 'cancel should disable itself after use')
            self.assertIn('cancelled', cancelled['status'].lower())
            self.assertIn('No demo completion digest was emitted', cancelled['status'])
            self.assertNotRegex(cancelled['status'], r'demo completion digest [0-9a-f]{8}')
            cancelled_status = cancelled['status']
            time.sleep(0.7)
            browser.pump_events(0.05)
            after_cancel = browser.evaluate(demo_state_script())
            self.assertEqual(cancelled_status, after_cancel['status'], 'cancelled demo interval continued running')
            self.assertNotIn('Judge demo complete', after_cancel['status'])
            self.assertEqual('not emitted', after_cancel['digest'])

            browser.evaluate("document.getElementById('judge-demo').click(); true")
            browser.wait_until("document.getElementById('demo-status').textContent.includes('Phase 2 of 3')", timeout=13)
            phase_two = browser.evaluate(demo_state_script())
            self.assertIn('Exact 1:1 Constant Velocity', phase_two['status'])
            browser.wait_until("document.getElementById('demo-status').textContent.includes('Phase 3 of 3')", timeout=12)
            phase_three = browser.evaluate(demo_state_script())
            self.assertIn('Clearance and Print Audit', phase_three['status'])
            browser.wait_until("document.getElementById('demo-status').textContent.includes('Judge demo complete')", timeout=13)
            browser.pump_events(0.1)
            finished = browser.evaluate(demo_state_script())
            self.assertEqual('Done', finished['countdown'])
            self.assertEqual('100%', finished['progress'])
            self.assertEqual('Replay 30-second Judge Demo', finished['startText'])
            self.assertFalse(finished['startDisabled'])
            self.assertTrue(finished['cancelDisabled'], 'cancel should be disabled after natural completion')
            self.assertRegex(finished['digest'], r'^[0-9a-f]{64}$')
            self.assertIn('Orbit, constant-velocity, and clearance checks closed', finished['status'])
            self.assertIn('demo completion digest ' + finished['digest'][:16], finished['status'])
            completion = browser.evaluate("""(() => ({
              heading: document.getElementById('combined-digest').closest('section').querySelector('h4').textContent,
              apiDigest: OldhamLabApp.getState().demoDigest,
              expected: OldhamMath.demoRunDigest({offset: 6}, ['orbit', 'velocity', 'clearance']),
              offset: document.getElementById('shaft-offset').value
            }))()""")
            self.assertEqual('Demo completion digest', completion['heading'])
            self.assertEqual(finished['digest'], completion['apiDigest'])
            self.assertEqual(completion['expected'], completion['apiDigest'])
            self.assertEqual('6', completion['offset'])

            self.assert_clean_browser(browser)


# ---------------------------------------------------------------------------
# Static privacy, offline, documentation, and repository hygiene tests
# ---------------------------------------------------------------------------


def read_text(relative):
    return (ROOT / relative).read_text(encoding='utf-8')


def repo_files():
    ignored_parts = {'.git', '__pycache__'}
    result = []
    for path in ROOT.rglob('*'):
        if not path.is_file():
            continue
        if ignored_parts.intersection(path.parts):
            continue
        if path.name == '.DS_Store':
            continue
        result.append(path)
    return result


class StaticHygieneTests(unittest.TestCase):
    def test_required_deliverable_files_present(self):
        required = [
            'index.html', 'styles.css', 'src/oldham-math.js', 'src/app.js',
            'cad/generate_oldham.py', 'cad/oldham_hub_pair.stl',
            'cad/oldham_center_disk.stl', 'cad/oldham_offset_stand.stl', 'cad/dimensions.json',
            'README.md', 'INSTRUCTABLES_WORKSHEET.md', 'tests/test_suite.py',
            'LICENSE', 'THIRD_PARTY_NOTICES.md', '.gitignore', 'favicon.svg'
        ]
        missing = [name for name in required if not (ROOT / name).is_file()]
        self.assertEqual([], missing, 'missing required deliverables')

    def test_docs_are_ascii_only(self):
        for relative in ('README.md', 'INSTRUCTABLES_WORKSHEET.md', 'LICENSE', 'THIRD_PARTY_NOTICES.md'):
            read_text(relative).encode('ascii')

    def test_html_asset_references_are_local_and_exist(self):
        html = read_text('index.html')
        refs = re.findall(r'\b(?:src|href)=["\']([^"\']+)["\']', html)
        self.assertGreaterEqual(len(refs), 6)
        bad = []
        for ref in refs:
            if ref.startswith('#'):
                continue
            if not ref.startswith('./'):
                bad.append(ref)
                continue
            self.assertTrue((ROOT / ref[2:]).is_file(), 'missing referenced asset ' + ref)
        self.assertEqual([], bad, 'non-local HTML references')

    def test_content_security_policy_blocks_network_embedding(self):
        html = read_text('index.html')
        self.assertIn('Content-Security-Policy', html)
        for token in ("connect-src 'none'", "object-src 'none'", "base-uri 'none'", "form-action 'none'", "script-src 'self'", "style-src 'self'"):
            self.assertIn(token, html)

    def test_scripts_are_local_deferred_and_plain(self):
        html = read_text('index.html')
        math_pos = html.index('<script src="./src/oldham-math.js" defer>')
        app_pos = html.index('<script src="./src/app.js" defer>')
        self.assertLess(math_pos, app_pos)
        self.assertNotIn('type="module"', html)
        for relative in ('src/oldham-math.js', 'src/app.js'):
            text = read_text(relative)
            self.assertNotIn('import ', text)
            self.assertNotIn('require(', text)
            self.assertNotIn('fetch(', text)

    def test_every_dom_id_requested_by_app_exists(self):
        html = read_text('index.html')
        app = read_text('src/app.js')
        requested = re.findall(r"byId\('([^']+)'\)", app)
        self.assertGreaterEqual(len(requested), 20)
        missing = [element_id for element_id in requested if 'id="' + element_id + '"' not in html]
        self.assertEqual([], missing, 'missing DOM ids')

    def test_oldham_math_contract_is_present(self):
        html = read_text('index.html')
        math_js = read_text('src/oldham-math.js')
        app = read_text('src/app.js')
        for phrase in (
            'theta_out(t) = theta_in(t)',
            '(x_c - e/2)^2 + y_c^2 = (e/2)^2',
            'x_c = e/2 + (e/2) cos(2 theta)',
            'e omega sin(theta)',
            '+0.30 mm sliding clearance per side'
        ):
            self.assertIn(phrase, html)
        for phrase in (
            'centerDiskCenter', 'slidingPhasePoints', 'interferenceAudit',
            'clearanceAudit', 'sha256Hex', 'canonicalDesign', 'designDigest'
        ):
            self.assertIn(phrase, math_js)
        self.assertIn('sliding-velocity phase plot', app)

    def test_judge_demo_contract_is_thirty_seconds_and_cancellable(self):
        html = read_text('index.html')
        app = read_text('src/app.js')
        self.assertIn('Start 30-second Judge Demo', html)
        self.assertIn('var DEMO_SECONDS = 30;', app)
        self.assertIn('var DEMO_PHASE_SECONDS = 10;', app)
        self.assertIn('setInterval(updateDemoClock, 100)', app)
        self.assertIn('Replay 30-second Judge Demo', app)
        self.assertIn('cancelJudgeDemo', app)
        self.assertIn('No demo completion digest was emitted', app)
        for phrase in ('Circular Orbit Geometry', 'Exact 1:1 Constant Velocity', 'Clearance and Print Audit'):
            self.assertIn(phrase, app)

    def test_python_generator_imports_only_standard_library(self):
        tree = ast.parse(read_text('cad/generate_oldham.py'))
        allowed = {'json', 'math', 'struct', 'pathlib'}
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split('.')[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split('.')[0])
        self.assertEqual(allowed, imported)

    def test_no_external_urls_or_cdn_references(self):
        external_pattern = re.compile('https?' + '://')
        namespace_uri = 'http' + '://www.w3.org/2000/svg'
        # index.html may carry absolute URLs only in its own first-party social preview meta tags.
        social_meta_pattern = re.compile(
            r'<meta (?:property|name)="(?:og:url|og:image|twitter:image)" content="https'
            + '://aariv\.xyz/oldham-coupling-lab/[^"]*">')
        cdn_needles = [('c'+'dn'+'.'), ('un'+'pkg'), ('js'+'delivr'), ('cloud'+'flare')]
        hits = []
        for path in repo_files():
            try:
                text = path.read_text(encoding='utf-8')
            except (UnicodeDecodeError, UnicodeError):
                continue
            scrubbed = text.replace(namespace_uri, '')
            if path == ROOT / 'index.html':
                scrubbed = social_meta_pattern.sub('', scrubbed)
            if external_pattern.search(scrubbed):
                hits.append(str(path.relative_to(ROOT)) + ':url')
            lowered = scrubbed.lower()
            for needle in cdn_needles:
                if needle in lowered:
                    hits.append(str(path.relative_to(ROOT)) + ':cdn')
        self.assertEqual([], hits, 'external URL or CDN references found')

    def test_no_personal_paths_emails_or_secret_material(self):
        personal_markers = [('/' + 'Users' + '/'), ('/' + 'home' + '/'), ('C:' + '\\' + 'Users' + '\\')]
        email_pattern = re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b')
        private_key = '-----BEGIN ' + 'PRIVATE KEY-----'
        hits = []
        for path in repo_files():
            try:
                text = path.read_text(encoding='utf-8')
            except (UnicodeDecodeError, UnicodeError):
                continue
            relative = str(path.relative_to(ROOT))
            if any(marker in text for marker in personal_markers):
                hits.append(relative + ':personal-path')
            if email_pattern.search(text):
                hits.append(relative + ':email')
            if private_key in text or ('AK'+'IA') in text or ('gh'+'p_') in text:
                hits.append(relative + ':secret-like')
        self.assertEqual([], hits, 'personal paths, emails, or secret-like material found')

    def test_no_runtime_package_dependencies_or_network_calls(self):
        self.assertFalse((ROOT / 'package.json').exists(), 'package.json should not be required')
        self.assertFalse((ROOT / 'node_modules').exists(), 'node_modules should not exist')
        for relative in ('src/oldham-math.js', 'src/app.js'):
            text = read_text(relative)
            self.assertNotIn('XMLHttpRequest', text)
            self.assertNotIn('navigator.sendBeacon', text)
            self.assertNotIn('WebSocket', text)

    def test_readme_documents_offline_math_tests_and_scope(self):
        readme = read_text('README.md')
        for phrase in (
            'offline-first', 'theta_out(t) = theta_in(t)', 'e * omega',
            'python3 cad/generate_oldham.py', 'python3 -m unittest discover -s tests -v',
            'Nothing in this repository submits', 'not load-rated machine components',
            'inscribed-bore compensation', '360 shaft angles', '+0.25 mm',
            '## Nominal CAD dimensions', '0 to 7.8 mm', '4.24 mm', 'cyanoacrylate',
            'demo completion digest', 'THIRD_PARTY_NOTICES.md', 'AI coding assistance',
        ):
            self.assertIn(phrase, readme)

    def test_instructables_worksheet_is_prompt_based_with_real_photo_placeholders(self):
        text = read_text('INSTRUCTABLES_WORKSHEET.md')
        self.assertIn('student-authored planning worksheet', text)
        self.assertIn('Student prompt bullets:', text)
        self.assertIn('parent-consent requirements checked', text)
        self.assertIn('Every blank completed in the student', text)
        for number in (1, 2, 3):
            self.assertIn('[INSERT REAL PRINTED OLDHAM COUPLING PHOTO ' + str(number) + ']', text)
        self.assertNotRegex(text, r'!\[[^\]]*\]\([^)]+\)', 'worksheet contains an embedded image claim')
        self.assertNotIn('stock photo here', text.lower())
        self.assertNotIn('generated image here', text.lower())

    def test_git_history_carries_no_real_email_or_local_hostname(self):
        # Commit identities are matched by pattern.  No specific author is
        # required, so later commits by the student or a reviewer cannot fail it.
        git_dir = ROOT / '.git'
        if not git_dir.is_dir():
            self.skipTest('git repository has not been initialized yet')
        output = subprocess.check_output(
            ['git', '-C', str(ROOT), 'log', '--format=%an%x09%ae%x09%cn%x09%ce'],
            text=True,
        )
        self.assertTrue(output.strip(), 'git history is empty')
        self.assertNotIn('.local', output)
        noreply = re.compile(r'^[^@\s]+@users\.noreply\.github\.com$')
        entries = 0
        for line in output.splitlines():
            fields = line.split('\t')
            if len(fields) != 4:
                continue
            entries += 1
            for address in (fields[1], fields[3]):
                self.assertRegex(address, noreply, 'commit address is not a GitHub noreply address: ' + address)
        self.assertGreater(entries, 0, 'no commit identities were read')

    def test_third_party_notice_carries_the_isc_terms(self):
        text = read_text('THIRD_PARTY_NOTICES.md')
        for phrase in (
            'ISC License', 'Mapbox', 'Permission to use, copy, modify, and/or distribute',
            'appear in all copies', 'THE SOFTWARE IS PROVIDED "AS IS"',
        ):
            self.assertIn(phrase, text)
        for relative in ('LICENSE', 'README.md', 'cad/generate_oldham.py'):
            self.assertIn('THIRD_PARTY_NOTICES.md', read_text(relative), relative + ' does not point at the notice')

    def test_ui_and_docs_do_not_claim_physical_measurement(self):
        # Every dimension is a CAD nominal.  Nothing has been printed or measured.
        for relative in ('index.html', 'src/app.js', 'README.md', 'cad/generate_oldham.py'):
            lowered = read_text(relative).lower()
            for phrase in ('measured dimensions', 'verified print', 'verified printable', 'verified oldham'):
                self.assertNotIn(phrase, lowered, relative + ' still claims ' + phrase)
        self.assertIn('Nominal CAD dimensions JSON', read_text('index.html'))
        self.assertIn('## Nominal CAD dimensions', read_text('README.md'))
        self.assertIn('Load nominal CAD coupling', read_text('index.html'))

    def test_offset_slider_and_audits_use_the_computed_rim_limit(self):
        html = read_text('index.html')
        math_js = read_text('src/oldham-math.js')
        generator = read_text('cad/generate_oldham.py')
        self.assertIn('id="shaft-offset" type="range" min="0" max="7.8" step="0.1"', html)
        self.assertNotIn('offset <= 10', math_js)
        self.assertIn('MAX_OFFSET_MM', math_js)
        # Interference counts are solved pose by pose, never written as constants.
        self.assertNotRegex(math_js, r'interferenceCount\s*:\s*0\b')
        self.assertNotRegex(generator, r"'interference_count'\s*:\s*0\b")
        self.assertNotRegex(generator, r"'poses_checked'\s*:\s*\d+\b")
        self.assertNotIn('Meshing audit ready', read_text('src/app.js'))

    def test_license_is_mit_and_neutral(self):
        text = read_text('LICENSE')
        self.assertIn('MIT License', text)
        self.assertIn('OldhamLab contributors', text)
        self.assertIn('THE SOFTWARE IS PROVIDED "AS IS"', text)


if __name__ == '__main__':
    unittest.main()
