# python3 slice.py <scale> <x,y>: the postcards with maps.txt (python -m plot colors ... | python3 maps.py > maps.txt)
import subprocess, sys
P = str(__import__('pathlib').Path(__file__).parent)
maps = [m for m in open(f'{P}/maps.txt').read().split('\n') if m]
scale, at = sys.argv[1], sys.argv[2]
cmd = ['uv', 'run', 'python', '-m', 'plot', 'slice', 'plot-data/uploads/Postcard_Stack_Color_01.svg', *maps,
       '--fill', 'concentric', '--scale', scale, '--at', at, '--machine', 'limn-loadcell',
       '--tools', 'tools-loadcell', '-o', f'{P}/postcards.gcode', '--preview', f'{P}/postcards-preview.svg',
       '--save-job', f'{P}/postcards-job.json']
sys.exit(subprocess.run(cmd, cwd=__import__('pathlib').Path(__file__).resolve().parents[2]).returncode)
