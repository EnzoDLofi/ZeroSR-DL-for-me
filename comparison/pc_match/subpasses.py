"""Render a linear 4x4 truth grid as four interleaved 2x2 passes with bounded RAM."""
import sys
from itertools import product
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np
import turbine


def read_color(path, width, height):
    image = turbine.OpenEXR.File(str(path), separate_channels=True)
    channels = {k: v.pixels for part in image.parts for k, v in part.channels.items()}
    path.unlink()
    rgb = np.empty((height, width, 3), dtype='<f4')
    for j, key in enumerate('RGB'):
        c = channels['ViewLayer.Combined.' + key]
        if c.shape != (2*height, 2*width) or not 0 <= c.min() <= c.max() <= 1:
            raise ValueError('invalid subpass radiance')
        rgb[..., j] = c.reshape(height, 2, width, 2).mean(axis=(1, 3))
    return rgb


def capture(mill, folder, w, h, labels, audit):
    s, camera = mill.scene, mill.camera
    for name in ('use_pass_z', 'use_pass_vector', 'use_pass_position', 'use_pass_object_index'):
        setattr(s.view_layers[0], name, False)
    s.render.resolution_x, s.render.resolution_y = 2*w, 2*h
    exr = folder / 'subpass.exr'
    s.render.filepath = str(exr)
    with (folder / 'truth.rgb16f').open('xb') as linear, (folder / 'truth.rgba').open('xb') as display:
        for i in range(len(labels)):
            s.frame_set(i + 1)
            combined = np.zeros((h, w, 3), dtype='<f4')
            # 2x film centers at 1/4 and 3/4 pixel, each offset +/-1/8
            # display pixel. Verify the projection after each shift.
            for dx, dy in product((-.25, .25), repeat=2):
                camera.data.shift_x = -dx/(w*2)
                camera.data.shift_y = dy/(w*2)
                projection = camera.calc_matrix_camera(
                    turbine.bpy.context.evaluated_depsgraph_get(), x=w*2, y=h*2, scale_x=1., scale_y=1.)
                mid = projection @ turbine.Vector((0., 0., -1., 1.))
                err = max(abs(mid.x / mid.w * w - dx), abs(-mid.y / mid.w * h - dy))
                if not err < .00035:
                    raise ValueError('incorrect 2x film displacement')
                audit['lens_shift_error'] = max(audit['lens_shift_error'], err)
                turbine.bpy.ops.render.render(write_still=True)
                combined += read_color(exr, w, h)
            rgb = (combined * .25).astype('<f2')
            rgba = np.full((h, w, 4), 255, dtype='u1')
            rgba[..., :3] = turbine.lut[rgb.view('<u2')]
            turbine.write(linear, rgb)
            turbine.write(display, rgba)
    audit['subpasses'] = len(labels)*4
    audit['film'] = [w*2, h*2]


def run(args):
    folder, camera, seed, truth, side, native = args
    if (truth, side, native) != ('1', '4', '0'):
        raise ValueError('only for sixteen-sample reference generation')
    normal = turbine.render_stage

    def stage(mill, folder, w, h, labels, mode, side, audit):
        if mode == 'aa':
            if side != 2:
                raise ValueError('unsupported film layout')
            capture(mill, folder, w, h, labels, audit)
        else:
            normal(mill, folder, w, h, labels, mode, side, audit)

    turbine.render_stage = stage
    turbine.main(folder, camera, seed, truth, '2', native)


if __name__ == '__main__':
    run(sys.argv[sys.argv.index('--')+1:])
