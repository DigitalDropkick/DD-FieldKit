"""Recompose the checked-in art from the original plates in a source checkout."""
from pathlib import Path
import subprocess

if __name__ == '__main__':
    renderer=Path(__file__).resolve().parents[2]/'celestial/render.cjs'
    if not renderer.is_file():
        raise SystemExit('The private source bundle ships finished artwork. Recompose in the full FieldStation512 checkout.')
    subprocess.run(['node',str(renderer)],check=True)
