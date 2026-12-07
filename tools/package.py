from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED

root=Path(__file__).resolve().parents[1]
destination=root/'build'/'kawari-christmas-v0.1.zip'
with ZipFile(destination,'w',ZIP_DEFLATED,compresslevel=9) as archive:
    for path in sorted(root.rglob('*')):
        if not path.is_file() or path==destination or '__pycache__' in path.parts:
            continue
        archive.write(path,path.relative_to(root))
print(f'Packaged {destination.name}: {destination.stat().st_size:,} bytes.')
