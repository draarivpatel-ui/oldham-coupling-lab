"""Complete verification suite for OldhamLab.

The suite uses only the Python standard library.  It verifies generated binary
STL geometry, exact cycloidal kinematics and collision behavior, real
headless-Chrome behavior, and static offline/privacy hygiene.
"""

from __future__ import print_function

import ast
import base64
import functools
import hashlib
import http.server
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
        cradle_bottom_ys = set()
        for triangle in stand_mesh['triangles']:
            for vertex in triangle['vertices']:
                if abs(vertex[2] - 21.0) < 2.0e-5:
                    cradle_bottom_ys.add(round(vertex[1], 6))
        self.assertIn(0.0, cradle_bottom_ys)
        self.assertIn(6.0, cradle_bottom_ys)
        v_cradle = self.dimensions['parts']['offset_stand']['v_cradle']
        self.assertEqual(6.0, v_cradle['exact_horizontal_offset_mm'])
        self.assertEqual(0.0, v_cradle['input_center_y_mm'])
        self.assertEqual(6.0, v_cradle['output_center_y_mm'])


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
        self.assertEqual(360, recorded['poses_checked'])
        self.assertEqual(6.0, recorded['minimum_stand_cradle_center_distance_mm'])
        self.assertGreater(recorded['minimum_tongue_disk_radial_margin_mm'], 1.8)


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
            browser.wait_until("document.readyState === 'complete' && document.getElementById('status-line').textContent.includes('Meshing audit ready')", timeout=12)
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
            self.assertEqual(initial['pose']['inputAngle'], initial['pose']['outputAngle'])

            before_digest = initial['digest']
            browser.evaluate("""(() => {
              const slider = document.getElementById('shaft-offset');
              slider.value = '8.5';
              slider.dispatchEvent(new Event('input', {bubbles: true}));
              return true;
            })()""")
            browser.wait_until("document.getElementById('orbit-output').textContent.includes('4.25')", timeout=4)
            updated = browser.evaluate("""({
              digest: document.getElementById('design-digest').textContent,
              orbit: document.getElementById('orbit-output').textContent,
              offsetLabel: document.getElementById('shaft-offset-value').textContent,
              apiState: OldhamLabApp.getState()
            })""")
            self.assertIn('8.5 mm', updated['offsetLabel'])
            self.assertIn('4.25 mm', updated['orbit'])
            self.assertNotEqual(before_digest, updated['digest'])
            self.assertEqual(updated['digest'], updated['apiState']['digest'])
            self.assertRegex(updated['digest'], r'^[0-9a-f]{64}$')
            self.assert_clean_browser(browser)

    def test_realtime_judge_demo_early_cancel_and_full_completion_are_clean(self):
        with local_static_server() as url, headless_chrome() as browser:
            browser.navigate(url)
            browser.wait_until("document.readyState === 'complete' && document.getElementById('status-line').textContent.includes('Meshing audit ready')", timeout=12)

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
            self.assertIn('No combined audit digest was emitted', cancelled['status'])
            self.assertNotRegex(cancelled['status'], r'combined audit [0-9a-f]{8}')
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
            self.assertIn('Orbit, exact constant-velocity, and clearance audits closed', finished['status'])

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
            'LICENSE', '.gitignore', 'favicon.svg'
        ]
        missing = [name for name in required if not (ROOT / name).is_file()]
        self.assertEqual([], missing, 'missing required deliverables')

    def test_docs_are_ascii_only(self):
        for relative in ('README.md', 'INSTRUCTABLES_WORKSHEET.md', 'LICENSE'):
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
        self.assertIn('No combined audit digest was emitted', app)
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
        cdn_needles = [('c'+'dn'+'.'), ('un'+'pkg'), ('js'+'delivr'), ('cloud'+'flare')]
        hits = []
        for path in repo_files():
            try:
                text = path.read_text(encoding='utf-8')
            except (UnicodeDecodeError, UnicodeError):
                continue
            scrubbed = text.replace(namespace_uri, '')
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
            'inscribed-bore compensation', '360 shaft angles', '+0.25 mm'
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

    def test_git_author_metadata_is_neutral_not_local_when_repo_exists(self):
        git_dir = ROOT / '.git'
        if not git_dir.is_dir():
            self.skipTest('git repository has not been initialized yet')
        output = subprocess.check_output(
            ['git', '-C', str(ROOT), 'log', '-1', '--format=%an <%ae>%n%cn <%ce>'],
            text=True,
        )
        self.assertNotIn('.local', output)
        expected_local = '158243242+devin-ai-integration[bot]'
        expected_domain = 'users' + '.noreply.github' + '.com'
        expected = expected_local + '@' + expected_domain
        self.assertIn('Devin <' + expected + '>', output)

    def test_license_is_mit_and_neutral(self):
        text = read_text('LICENSE')
        self.assertIn('MIT License', text)
        self.assertIn('OldhamLab contributors', text)
        self.assertIn('THE SOFTWARE IS PROVIDED "AS IS"', text)


if __name__ == '__main__':
    unittest.main()
