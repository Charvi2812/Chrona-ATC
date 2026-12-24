"""Bundle the checked onedir app and notices. Never include user configuration or credentials."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from importlib.metadata import distributions

root = Path(__file__).resolve().parent
bundle = root/'dist'/'ChronaAssistant'
assert (bundle/'ChronaAssistant.exe').exists()
archive = bundle.with_suffix('.zip')
with ZipFile(archive, 'w', ZIP_DEFLATED, compresslevel=3) as out:
    for part in bundle.rglob('*'):
        if part.is_file():
            if part.name.startswith('.env') or part.name=='preferences.json':
                raise RuntimeError('Unexpected local settings')
            out.write(part,part.relative_to(bundle.parent))
    names=[]
    for dist in distributions():
        name = dist.metadata['Name']
        names.append(f'{name}=={dist.version}')
        for entry in dist.files or []:
            if (entry.name.lower().startswith(('license','copying','notice')) and
                '.dist-info/' in entry.as_posix() and '..' not in entry.parts):
                src = Path(dist.locate_file(entry))
                if src.is_file():
                    out.write(src,'ChronaAssistant/notices/'+entry.as_posix())
    out.writestr('ChronaAssistant/notices/build-packages.txt','\n'.join(sorted(names)))
    for part in (root.parent/'page-extension').glob('*'):
        if part.suffix in ('.html','.js','.json'):
            out.write(part,'ChronaAssistant/page-extension/'+part.name)
    for part in ['Setup-Assistant.ps1','WINDOWS_ASSISTANT.md']:
        out.write(root.parent/part,'ChronaAssistant/'+part)
    for src in list(root.glob('*.py'))+[root/'requirements.txt',root/'wake.dict',root/'wake.list',root/'Build.ps1',root/'CHRONA.webp']:
        out.write(src,'ChronaAssistant/companion/'+src.name)
with ZipFile(archive) as check:
    assert check.testzip() is None
print(archive,archive.stat().st_size)
