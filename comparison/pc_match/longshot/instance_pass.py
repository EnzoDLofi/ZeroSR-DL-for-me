"""Collect actual per-input primitive instances from the same committed renderer and pass."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import turbine


def run(args):
    folder = Path(args[0])
    if args[3] != '0' or args[5] != '0':
        raise ValueError('only the low-resolution pass')
    original = turbine.verify
    with (folder / 'input_index.u32').open('xb') as indices:
        def witness(mill, frame, dx, dy, channels, classes, motion, audit):
            original(mill, frame, dx, dy, channels, classes, motion, audit)
            labels = channels['Object Index.X']
            if indices.tell() != frame*labels.size*4:
                raise ValueError('nonconsecutive inputs')
            turbine.write(indices, labels.astype('<u4'))
        turbine.verify = witness
        turbine.main(*args)


if __name__ == '__main__':
    run(sys.argv[sys.argv.index('--')+1:])
