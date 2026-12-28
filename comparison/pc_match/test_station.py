"""Offscreen station invariants. Pass a bin directory produced with --station."""
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest

import numpy as np

from build import digest
from clips import Clip, load_build
from run import INPUT, TRUTH, check_reference, render
from station import PRIMARY, CONTROLS, parser, schedule

BIN = None
W, H, N = 320, 180, 4


class ScheduleTests(unittest.TestCase):
    @staticmethod
    def commands(*flags):
        return dict(schedule(parser().parse_args(['bin', 'work', *flags])))

    def test_predeclared_wave(self):
        primary = self.commands('--dlss', 'd', '--fsr4', 'a', '--retain', 'station-pan')
        self.assertEqual(primary.keys(), PRIMARY.keys())
        self.assertEqual(list(primary)[-1], 'station-pan')
        self.assertEqual(sum('--retain' in params for params in primary.values()), 1)
        self.assertEqual(sum('--diagnostics' in params for params in primary.values()), 2)
        controls = self.commands('--dlss', 'd', '--fsr4', 'a', '--controls')
        self.assertEqual(controls.keys(), CONTROLS.keys())
        for cmd in controls.values():
            self.assertEqual(cmd[cmd.index('--seed') + 1], str(PRIMARY['station-pan'].seed))
            self.assertEqual(cmd[-3:], ['--patterns', 'rgss', 'off'])
        rerun = self.commands('--previous', 'last', '--wave', '1', '--retain', 'station-pan')
        for name, cmd in rerun.items():
            self.assertIn('--skip-native', cmd)
            self.assertNotIn('--dlss', cmd)
            self.assertNotIn('--fsr4', cmd)
            self.assertEqual(cmd[cmd.index('--seed') + 1], str(10007 + PRIMARY[name].seed))
            self.assertEqual(cmd[cmd.index('--previous') + 1], f'last/{name}/report.json')
        with self.assertRaisesRegex(ValueError, 'retain a scheduled'):
            self.commands('--previous', 'last', '--retain', 'pan-bare')


class StationTests(unittest.TestCase):
    def setUp(self):
        if BIN is None:
            self.skipTest("pass a local --station bin directory")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.count = 0

    def capture(self, camera="pan", pattern="rgss", hud="hidden", effect="base", bias="0", ratio=2):
        self.count += 1
        path = self.root / str(self.count)
        path.mkdir()
        clip = Clip(W,H,W*ratio,H*ratio,N,30,pattern)
        args = SimpleNamespace(bin=BIN, scene="station", camera=camera, effect=effect, hud=hud,
                               bias=bias, seed=91, frames=N, fps=30, spp=4, resize=None,
                               display=(clip.ow,clip.oh))
        render(args,clip,path,True)
        clip.inspect(path)
        check_reference(path,clip.ow*clip.oh*N)
        return path

    @staticmethod
    def same(a, b, names):
        for name in names:
            if digest(a / name) != digest(b / name):
                raise AssertionError(f"{name} changed")

    @staticmethod
    def sample(path, name, fmt, channels=1, sign=1):
        # At 4x, each RGSS sample coincides with an exact output pixel centre.
        # Positive labels mean *picture* movement. Sample from centre minus label.
        scene = np.memmap(path / name,fmt,mode="r",shape=(N,H*4,W*4,channels))
        clip = Clip(W,H,W*4,H*4,N,30,"rgss")
        result = []
        for f in range(N):
            x,y = clip.offset(f)
            left,top = int(1.5-4*sign*x),int(1.5-4*sign*y)
            result.append(scene[f,top::4,left::4,:])
        return np.asarray(result).squeeze()

    def test_pixel_centres(self):
        path = self.capture(camera="rest",ratio=4)
        z = np.fromfile(path/"depth.r32f","<f4").reshape(N,H,W)
        rail = abs(z - .05/2.7)<1e-6
        ids = self.sample(path,"instance.u32","<u4")
        np.testing.assert_array_equal(rail,ids==13)
        backwards = self.sample(path,"instance.u32","<u4",sign=-1)
        self.assertGreater(np.count_nonzero(rail != (backwards==13)), 1000)
        flow = np.fromfile(path/"motion.rg16f","<f2")
        self.assertLess(np.max(abs(flow)),.001)

    def test_previous_minus_current(self):
        path = self.capture(ratio=4)
        mv = np.fromfile(path/"motion.rg16f","<f2").reshape(N,H,W,2).astype(float)
        z = .05 / np.fromfile(path/"depth.r32f","<f4").reshape(N,H,W).astype(float)
        ids = self.sample(path,"id.bin","u1")
        flow = self.sample(path,"flow.bin","<f2",channels=2)
        np.testing.assert_allclose(mv, flow.astype(float)/4, atol=1e-3)
        self.assertFalse(mv[0].any())
        self.assertGreater(np.count_nonzero(ids==4), 1000)
        clip = Clip(W,H,W*4,H*4,N,30,"rgss")
        for f in range(1,N):
            dx,dy = clip.offset(f)
            x,y = np.meshgrid(np.arange(W)+.5-dx,np.arange(H)+.5-dy)
            rx,ry = (x*1920/W-960)/1230,(y*1080/H-522)/1230
            # Independent inverse of the two camera poses from input depth.
            # Translation of the car is 0.19 m per tick. Wind is nonrigid.
            c,s = np.cos(.0007*f),np.sin(.0007*f)
            wx = z[f]*(c*rx+s) + .011 - .19*(ids[f]==4)
            wz = z[f]*(c-s*rx)
            c,s = np.cos(.0007*(f-1)),np.sin(.0007*(f-1))
            prev = s*wx+c*wz
            px = (960+1230*(c*wx-s*wz)/prev)*W/1920
            py = (522+1230*ry*z[f]/prev)*H/1080
            expected = np.stack((px-x,py-y),axis=-1)
            rigid = ids[f]!=2
            np.testing.assert_allclose(mv[f][rigid],expected[rigid],atol=.008)

    def test_post_compositing(self):
        import subprocess
        hidden = self.capture()
        post = self.capture(hud="post")
        fixed = self.capture(hud="fixed")
        shifted = self.capture(hud="shifted")
        self.same(post,hidden,INPUT)
        self.same(post,fixed,TRUTH)
        self.same(post,shifted,TRUTH)
        self.assertNotEqual(digest(shifted/"in.rgba"),digest(fixed/"in.rgba"))
        target = self.root/"composite.rgba"
        subprocess.run([BIN/"station","overlay",hidden/"truth.rgba",target,
                        str(W*2),str(H*2),str(N)],check=True)
        a = np.fromfile(target,"u1").astype(int)
        b = np.fromfile(post/"truth.rgba","u1").astype(int)
        self.assertLessEqual(np.max(abs(a-b)),1)

    def test_render_controls(self):
        base = self.capture(camera="cut")
        self.same(base,self.capture(camera="cut"),(*INPUT,*TRUTH))
        for options in (dict(pattern="off"),dict(pattern="halton"),dict(effect="soft"),
                        dict(effect="grain"),dict(effect="taa"),dict(bias="amd")):
            changed = self.capture(camera="cut",**options)
            self.same(base,changed,TRUTH)
            self.assertNotEqual(digest(base/"in.rgba"),digest(changed/"in.rgba"))
            if options.get("effect")=="taa":
                for f in (0,N//2):
                    def sample(p):
                        return np.memmap(p/"in.rgba","u1",mode="r",shape=(N,H,W,4))[f]
                    np.testing.assert_array_equal(sample(base),sample(changed))
        for effect in ("glass","sparks"):
            changed = self.capture(camera="cut",effect=effect)
            self.same(base,changed,("motion.rg16f","depth.r32f","id.bin","flow.bin","instance.u32"))
            self.assertNotEqual(digest(base/"truth.rgba"),digest(changed/"truth.rgba"))
            self.assertNotEqual(digest(base/"reactive.r8"),digest(changed/"reactive.r8"))


if __name__=="__main__":
    BIN = Path(sys.argv.pop(1)).resolve()
    load_build(BIN)
    unittest.main()
