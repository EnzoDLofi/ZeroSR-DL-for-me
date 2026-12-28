"""Original moving machinery. Run only from a factory-startup Blender subprocess."""

import json
import math
import sys
from contextlib import ExitStack
from pathlib import Path

import bpy
import numpy as np
import OpenEXR
from mathutils import Vector

PI = math.pi
HUB = (-1.15, 0.17, -7.4)
# Exhaustive sRGB encode lookup for half floats on [0, 1].
lut = np.arange(0x3C01, dtype='u2').view('f2').astype('f8')
lut = np.rint(255 * np.where(lut <= 0.0031308, 12.92 * lut, 1.055 * lut ** (1 / 2.4) - 0.055)).astype(
    'u1'
)


def position(t, view):
    # Identity rotation looking down world -Z. World Y points upwards.
    if view == 'pan':
        return (0.044 * t, 0.018 * math.cos(0.2 * t), 0.0)
    if view == 'walk':
        return (-0.069 * t, 0.052 * math.sin(0.28 * t), -0.045 * t)
    if view == 'rest':
        return (0.0, 0.0, 0.0)
    raise ValueError('unknown turbine camera')


def angle(t, view):
    return 0.29 if view == 'rest' else 0.29 + (0.029 if view == 'pan' else 0.068) * t + 0.00047 * t * t


def travel(t, view):
    return 0.64 if view == 'rest' else 1.29 * math.sin(0.192 * t + 0.34)


class Mill:
    def __init__(self, scene, view, frames, seed, fps):
        self.scene = scene
        self.view = view
        self.frames = frames
        self.fps = fps
        self.tick = lambda i: (i - (frames - 1) / 2) * 30.0 / fps
        self.seq = 0
        self.materials = {}
        self.boxes = {}
        camera = bpy.data.cameras.new('Horizontal gate')
        camera.sensor_fit = 'HORIZONTAL'
        camera.sensor_width = 36
        camera.lens = 36 * (9 / 16) / (2 * math.tan(0.5))
        camera.clip_start = 0.05
        camera.clip_end = 120
        cam = self.create('Camera', camera)
        self.camera = cam
        scene.camera = cam
        self.rotor = self.create('Rotor', None)
        self.rotor.location = HUB
        self.slide = self.create('Tool head', None)
        self.layout(seed)
        for i in range(-1, frames + 1):
            t = self.tick(i)
            cam.location = position(t, view)
            cam.keyframe_insert(data_path='location', frame=i + 1)
            self.rotor.rotation_euler[2] = angle(t, view)
            self.rotor.keyframe_insert(data_path='rotation_euler', frame=i + 1)
            self.slide.location = (travel(t, view), 0, 0)
            self.slide.keyframe_insert(data_path='location', frame=i + 1)

    def create(self, name, data):
        obj = bpy.data.objects.new(name, data)
        self.scene.collection.objects.link(obj)
        return obj

    def material(self, color):
        if color in self.materials:
            return self.materials[color]
        # Deterministic normal lighting. No Monte Carlo direct-light noise,
        # stochastic textures, external assets, light transport or denoising.
        mat = bpy.data.materials.new('Enamel')
        if not mat.node_tree:
            mat.use_nodes = True
        nodes = mat.node_tree.nodes
        links = mat.node_tree.links
        nodes.clear()
        normal = nodes.new('ShaderNodeNewGeometry')
        dot = nodes.new('ShaderNodeVectorMath')
        dot.operation = 'DOT_PRODUCT'
        dot.inputs[1].default_value = (-0.44, 0.64, 0.63)
        links.new(normal.outputs['Normal'], dot.inputs[0])
        shade = nodes.new('ShaderNodeMath')
        shade.operation = 'MULTIPLY_ADD'
        shade.inputs[1].default_value = 0.62
        shade.inputs[2].default_value = 0.38
        shade.use_clamp = True
        links.new(dot.outputs['Value'], shade.inputs[0])
        light = nodes.new('ShaderNodeEmission')
        light.inputs['Color'].default_value = (*color, 1)
        links.new(shade.outputs[0], light.inputs['Strength'])
        links.new(light.outputs[0], nodes.new('ShaderNodeOutputMaterial').inputs['Surface'])
        self.materials[color] = mat
        return mat

    def mesh(self, points, faces, color, kind):
        mesh = bpy.data.meshes.new('Fixture')
        mesh.from_pydata(points, [], faces)
        mesh.materials.append(self.material(color))
        return self.instance(mesh, kind)

    def instance(self, mesh, kind):
        self.seq += 1
        obj = self.create('Part', mesh)
        obj.pass_index = (self.seq << 3) | kind
        if kind in (4, 5):
            obj.parent = self.rotor if kind == 4 else self.slide
        return obj

    def extrude(self, outline, z, depth, color, kind=1):
        n = len(outline)
        v = [(x, y, z + side * depth / 2) for side in (-1, 1) for x, y in outline]
        faces = [list(reversed(range(n))), list(range(n, 2 * n))]
        for i in range(n):
            j = (i + 1) % n
            faces.append((i, j, j + n, i + n))
        return self.mesh(v, faces, color, kind)

    def bar(self, x, y, z, w, h, d, color, kind=1, roll=0.0):
        # Keep slender triangles in a unit box and instance it with local
        # transforms. This improves Cycles hit precision on very thin rails.
        if color not in self.boxes:
            obj = self.extrude(
                [(-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)], 0.0, 1.0, color, kind
            )
            self.boxes[color] = obj.data
        else:
            obj = self.instance(self.boxes[color], kind)
        obj.scale = (w, h, d)
        obj.location = (x, y, z)
        obj.rotation_euler[2] = roll

    def disk(self, x, y, z, r, d, color, kind=1, n=64):
        self.extrude(
            [(x + r * math.cos(i * 2 * PI / n), y + r * math.sin(i * 2 * PI / n)) for i in range(n)],
            z,
            d,
            color,
            kind,
        )

    def layout(self, seed):
        rng = np.random.default_rng(seed)
        ink, iron, steel = (0.012, 0.023, 0.042), (0.054, 0.104, 0.154), (0.28, 0.39, 0.43)
        clay, blue, cloud = (0.71, 0.125, 0.049), (0.13, 0.38, 0.54), (0.76, 0.85, 0.77)
        yellow, mint = (0.98, 0.62, 0.08), (0.22, 0.96, 0.67)
        # Service hall, individual backlit panes and deep jambs.
        self.bar(0, 0, -15, 40, 24, 0.22, iron)
        for i in range(-9, 10):
            x = 1.74 * i
            self.bar(x, 0, -14.38, 0.115, 18, 0.82, ink)
            for j in range(4):
                pane = (0.64, 0.77, 0.82) if rng.uniform() > 0.31 else (0.36, 0.49, 0.63)
                self.bar(x + 0.87, 2.51 + 1.35 * j, -14.77, 1.58, 1.24, 0.095, pane)
                self.bar(x + 0.87, 2.51 + 1.35 * j, -14.46, 0.026, 1.25, 0.45, iron, 3)
            if i % 3 == 1:
                self.bar(x + 0.44, -0.54, -14.18, 0.36, 4.25, 0.72, steel)
        self.bar(0, 2.2, -12.85, 31, 0.46, 0.92, iron)
        self.bar(0, 1.94, -12.31, 31, 0.07, 0.16, clay)
        for x in range(-12, 13, 2):
            self.bar(x, 2.14, -12.31, 1.34, 0.095, 0.14, cloud)
            self.bar(x, -1.28, -13.72, 0.026, 4.52, 0.23, steel, 3, 0.26)
        # Upper catwalk, safety signs and narrow cable tray.
        self.bar(0, 3.73, -9.8, 23, 0.23, 0.64, ink)
        self.bar(0, 3.84, -9.38, 23, 0.086, 0.11, yellow)
        for x in np.arange(-9.0, 9.1, 0.29):
            self.bar(x, 3.36, -9.83, 0.044, 0.57, 0.28, iron, 3, 0.37)
        self.bar(0, 3.09, -9.83, 23, 0.054, 0.25, ink, 3)
        for i in range(3):
            self.bar(-4.8, 0.28 + i * 0.16, -11.54, 14, 0.033, 0.04, ink, 3, -0.38)
        for i in range(5):
            self.bar(6.1 + i * 0.42, -0.71, -10.92, 0.29, 8.5, 0.44, clay if i == 1 else steel)
            for y in (-2.8, -0.6, 1.6):
                self.bar(6.1 + i * 0.42, y, -10.75, 0.33, 0.16, 0.51, iron)
        # Main cast housing. The impeller is a genuinely rotating mesh
        # with independent depth and per-blade object identities.
        x, y, z = HUB
        self.bar(x, -2.72, z - 1.38, 5.6, 0.82, 1.4, iron)
        for radius, depth, color in (
            (3.04, -0.96, ink),
            (2.94, -0.86, steel),
            (2.77, -0.77, clay),
            (2.714, -0.72, cloud),
            (2.66, -0.67, ink),
            (2.49, -0.62, iron),
        ):
            self.disk(x, y, z + depth, radius, 0.04, color, n=96)
        for i in range(54):
            t = i * PI / 27
            self.bar(
                x + 2.86 * math.cos(t), y + 2.86 * math.sin(t), z - 0.47, 0.088, 0.026, 0.065, ink, 3, t
            )
        # Keep blade vertices in one shared local frame. Baking each angle
        # into the vertices loses hit precision on near-tangent side faces.
        blades = {}
        for i in range(13):
            t = i * 2 * PI / 13

            def turn(a, b, t=t):
                return (a * math.cos(t) - b * math.sin(t), a * math.sin(t) + b * math.cos(t))

            shape = (
                (0.52, -0.08),
                (1.48, -0.37),
                (2.36, -0.16),
                (2.43, 0.34),
                (1.44, 0.08),
                (0.51, 0.13),
            )
            blade_color = blue if i % 4 else cloud
            if blade_color not in blades:
                blade = self.extrude(shape, 0, 0.33, blade_color, 4)
                blades[blade_color] = blade.data
            else:
                blade = self.instance(blades[blade_color], 4)
            blade.rotation_euler[2] = t
            self.bar(*turn(2.18, 0.036), 0.18, 0.075, 0.42, 0.018, yellow, 4, t + 0.06)
            self.bar(*turn(1.54, -0.14), 0.18, 0.93, 0.031, 0.021, iron, 4, t + 0.17)
        self.disk(0, 0, 0.29, 0.76, 0.61, ink, 4)
        self.disk(0, 0, 0.64, 0.685, 0.12, clay, 4)
        self.disk(0, 0, 0.78, 0.38, 0.18, yellow, 4)
        self.disk(0, 0, 0.92, 0.237, 0.17, ink, 4, n=6)
        for i in range(10):
            t = i * PI / 5
            self.disk(0.54 * math.cos(t), 0.54 * math.sin(t), 0.758, 0.049, 0.061, cloud, 4, n=6)
        # A bank of small controls behind an independent traversing head.
        self.bar(3.68, 0.12, -8.42, 3.16, 3.95, 0.77, ink)
        self.bar(3.68, 0.16, -7.99, 2.94, 3.68, 0.22, steel)
        self.bar(3.71, 0.95, -7.79, 2.58, 1.46, 0.28, ink)
        for i in range(30):
            height = 0.03 + 0.74 * abs(math.sin(1.6 + 0.234 * i) * math.cos(0.43 * i))
            self.bar(
                2.61 + 0.076 * i,
                0.58 + height * 0.5,
                -7.59,
                0.043,
                height,
                0.068,
                mint if i < 22 else yellow,
            )
        for j in range(13):
            self.bar(3.68, -0.23 - j * 0.097, -7.72, 2.57, 0.046, 0.18, iron, 3)
        for i in range(4):
            self.bar(2.79 + 0.62 * i, 0.33, -7.54, 0.43, 0.034, 0.08, cloud, 3)
        self.bar(3.58, -1.23, -6.86, 7.66, 0.14, 0.22, ink)
        self.bar(3.58, -1.51, -6.86, 7.66, 0.075, 0.22, steel, 3)
        self.bar(2.95, -1.26, -6.38, 1.06, 0.68, 0.34, clay, 5)
        self.bar(2.95, -1.19, -6.16, 0.72, 0.19, 0.12, ink, 5)
        self.bar(2.89, -1.19, -6.08, 0.43, 0.061, 0.03, mint, 5)
        self.disk(2.95, -1.72, -6.48, 0.27, 0.46, iron, 5, n=24)
        # Floor, inspection grating and foreground guards.
        self.bar(0, -3.57, -7.35, 20, 0.24, 15.5, iron)
        for i in range(35):
            self.bar(i * 0.5 - 8.5, -3.42, -7.39, 0.022, 0.045, 14.8, steel, 3)
        for i in range(5):
            self.bar(0, -3.36, -6.62 - i * 0.36, 16, 0.05, 0.075, yellow if i in (0, 4) else steel, 3)
        self.bar(-5.6, -0.12, -5.9, 1.62, 8.85, 0.46, ink)
        for i in range(9):
            self.bar(-5.14 + i * 0.089, 0.3, -5.56, 0.023, 7.65, 0.092, steel, 3)
        self.bar(0, -1.59, -4.14, 12, 0.064, 0.14, yellow, 3)
        self.bar(0, -1.97, -4.14, 12, 0.042, 0.14, ink, 3)
        for i in range(17):
            self.bar(i * 0.57 - 4.88, -1.93, -4.21, 0.042, 0.85, 0.085, ink, 3)
            self.bar(i * 0.57 - 4.61, -1.79, -4.24, 0.014, 0.61, 0.06, steel, 3, 0.925)
        for i in range(4):
            self.bar(2.8, 0.84 + 0.096 * i, -5.48, 5.36, 0.015, 0.025, ink, 3, -0.738)


def write(f, data):
    f.write(np.ascontiguousarray(data).tobytes())


def setup():
    OpenEXR.set_global_thread_count(1)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.render.engine = 'CYCLES'
    s.cycles.device = 'CPU'
    s.cycles.samples = 1
    s.cycles.max_bounces = 0
    s.cycles.use_denoising = False
    s.cycles.use_adaptive_sampling = False
    s.cycles.seed = 0
    s.cycles.use_animated_seed = False
    s.cycles.pixel_filter_type = 'BLACKMAN_HARRIS'
    s.render.filter_size = 0.01
    s.render.threads_mode = 'FIXED'
    s.render.threads = 1
    s.render.use_motion_blur = False
    s.render.resolution_percentage = 100
    s.render.image_settings.media_type = 'MULTI_LAYER_IMAGE'
    s.render.image_settings.file_format = 'OPEN_EXR_MULTILAYER'
    s.render.image_settings.color_depth = '32'
    s.render.image_settings.exr_codec = 'NONE'
    s.view_settings.view_transform = 'Standard'
    s.render.use_persistent_data = True
    return s


def render_stage(mill, folder, w, h, labels, mode, side, audit):
    # Separate the regular AA grid from the output center used for flow and IDs.
    s = mill.scene
    camera = mill.camera.data
    layer = s.view_layers[0]
    for key in ('use_pass_z', 'use_pass_vector', 'use_pass_position', 'use_pass_object_index'):
        setattr(layer, key, mode != 'aa')
    s.render.resolution_x = w * side
    s.render.resolution_y = h * side
    exr = folder / 'surface.exr'
    s.render.filepath = str(exr)
    names = {
        'input': ('in.rgba', 'depth.r32f', 'motion.rg16f', 'reactive.r8'),
        'centers': ('flow.bin', 'id.bin', 'instance.u32', 'coverage.r8'),
        'aa': ('truth.rgba', 'truth.rgb16f'),
    }[mode]
    with ExitStack() as files:
        outputs = [files.enter_context((folder / name).open('xb')) for name in names]
        for i, (dx, dy, reset) in enumerate(labels):
            if mode != 'input':
                dx, dy = 0.0, 0.0
            camera.shift_x = -dx / (w * side)
            camera.shift_y = dy / (w * side)
            s.frame_set(i + 1)
            # Check actual film shift independently of mesh intersection accuracy.
            projection = mill.camera.calc_matrix_camera(
                bpy.context.evaluated_depsgraph_get(), x=w * side, y=h * side, scale_x=1.0, scale_y=1.0
            )
            mid = projection @ Vector((0.0, 0.0, -1.0, 1.0))
            actual = mid.x / mid.w * w * side * 0.5, -mid.y / mid.w * h * side * 0.5
            distance = max(abs(actual[0] - dx), abs(actual[1] - dy))
            audit['lens_shift_error'] = max(distance, audit.get('lens_shift_error', 0.0))
            if not distance < 0.00035:
                raise ValueError(f'camera projection {actual} differs from label {(dx, dy)}')
            bpy.ops.render.render(write_still=True)
            result = OpenEXR.File(str(exr), separate_channels=True)
            channels = {
                k.removeprefix('ViewLayer.'): v.pixels
                for p in result.parts
                for k, v in p.channels.items()
            }
            exr.unlink()
            if mode != 'centers':
                rgb = np.empty((h, w, 3), dtype='<f2')
                for j, key in enumerate('RGB'):
                    color = channels['Combined.' + key]
                    if color.shape != (h * side, w * side) or not 0 <= color.min() <= color.max() <= 1:
                        raise ValueError('invalid linear EXR color')
                    rgb[..., j] = color.reshape(h, side, w, side).mean(axis=(1, 3)) if side > 1 else color
                rgba = np.full((h, w, 4), 255, dtype='u1')
                rgba[..., :3] = lut[rgb.view('<u2')]
                write(outputs[0], rgba)
                if mode == 'aa':
                    write(outputs[1], rgb)
                del rgba, color, rgb
            if mode != 'aa':
                index = channels['Object Index.X'].astype('<u4')
                ids = index >> 3
                classes = (index & 7).astype('u1')
                depth = channels['Depth.Z']
                if ids.min() < 1 or not 0.05 < depth.min() <= depth.max() < 120:
                    raise ValueError('uncovered or invalid surface')
                motion = np.stack((channels['Vector.X'], -channels['Vector.Y']), axis=-1)
                verify(mill, i, dx, dy, channels, classes, motion, audit)
                if reset:
                    motion.fill(0.0)
                flow = motion.astype('<f2')
                zero = np.zeros((h, w), 'u1')
                if mode == 'input':
                    write(outputs[1], (0.05 / depth).astype('<f4'))
                    write(outputs[2], flow)
                    write(outputs[3], zero)
                else:
                    for stream, values in zip(outputs, (flow, classes, ids, zero), strict=True):
                        write(stream, values)
                del index, ids, depth, classes, motion, flow
            del result, channels


def verify(mill, frame, dx, dy, channels, classes, motion, audit):
    # Independent projection of the renderer's world positions into the
    # current and previous cameras. This calculation never supplies vectors.
    h, w = classes.shape
    focal = w * mill.camera.data.lens / mill.camera.data.sensor_width
    t, old_t = mill.tick(frame), mill.tick(frame - 1)
    x, y, z = (channels['Position.' + axis] for axis in 'XYZ')
    cx, cy, cz = position(t, mill.view)
    px, py, pz = position(old_t, mill.view)
    u = w / 2 + (x - cx) * focal / (cz - z)
    v = h / 2 - (y - cy) * focal / (cz - z)
    rotor, carriage = classes == 4, classes == 5
    a = angle(old_t, mill.view) - angle(t, mill.view)
    co, si = math.cos(a), math.sin(a)
    prior_x, prior_y = x.copy(), y.copy()
    prior_x[rotor] = (x[rotor] - HUB[0]) * co - (y[rotor] - HUB[1]) * si + HUB[0]
    prior_y[rotor] = (x[rotor] - HUB[0]) * si + (y[rotor] - HUB[1]) * co + HUB[1]
    prior_x[carriage] += travel(old_t, mill.view) - travel(t, mill.view)
    du = w / 2 + (prior_x - px) * focal / (pz - z) - u
    dv = h / 2 - (prior_y - py) * focal / (pz - z) - v
    samples = {
        'label_x': (u - (np.arange(w) + 0.5 - dx), 0.08),
        'label_y': (v - (np.arange(h)[:, None] + 0.5 - dy), 0.08),
        'view_depth': (channels['Depth.Z'] - (cz - z), 0.0001),
        'motion_x': (motion[..., 0] - du, 0.01),
        'motion_y': (motion[..., 1] - dv, 0.01),
    }
    for name, (error, limit) in samples.items():
        if name.startswith('label_'):
            p50, p99 = map(float, np.percentile(np.abs(error), [50, 99]))
            for tag, value in [('_p50', p50), ('_p99', p99)]:
                audit[name + tag] = max(audit.get(name + tag, 0.0), value)
            if not (p50 < 0.0015 and p99 < 0.01):
                raise ValueError(f'{name} ray error p50={p50}, p99={p99}')
        maximum = float(np.max(np.abs(error)))
        audit[name] = max(audit.get(name, 0.0), maximum)
        if not maximum <= limit:
            idx = np.unravel_index(np.argmax(np.abs(error)), error.shape)
            raise ValueError(f'{name} error {maximum} at frame {frame} {idx}, class {int(classes[idx])}')


def main(directory, view, seed, truth, side, native):
    folder = Path(directory)
    header, *body = (folder / 'source.txt').read_text().splitlines()
    magic, iw, ih, ow, oh, count, fps = header.split()
    iw, ih, ow, oh, count, side = map(int, (iw, ih, ow, oh, count, side))
    if magic != 'ZERO_PC_1' or len(body) != count or iw * 9 != ih * 16 or ow * 9 != oh * 16:
        raise ValueError('invalid camera gate')
    if side not in (2, 4) or ow * oh * side * side > 18000000:
        raise ValueError('unsupported supersample dimensions')
    labels = []
    for i, row in enumerate(body):
        number, dx, dy, reset = row.split()
        if int(number) != i or reset not in ('0', '1'):
            raise ValueError('invalid input label')
        labels.append((float(dx), float(dy), bool(int(reset))))
    scene = setup()
    scene.render.fps = round(float(fps))
    mill = Mill(scene, view, count, int(seed), float(fps))
    audit = {
        'version': bpy.app.version_string,
        'engine': scene.render.engine,
        'mesh_objects': mill.seq,
        'build': bpy.app.build_hash.decode(),
        'device': scene.cycles.device,
        'frames': count,
    }
    if not int(native):
        render_stage(mill, folder, iw, ih, labels, 'input', 1, audit)
    if int(truth):
        render_stage(mill, folder, ow, oh, labels, 'centers', 1, audit)
        render_stage(mill, folder, ow, oh, labels, 'aa', side, audit)
    (folder / 'engine-witness.json').write_text(json.dumps(audit, sort_keys=True) + '\n')


if __name__ == '__main__':
    main(*sys.argv[sys.argv.index('--') + 1 :])
