"""Package and test the reviewed Isotope checkout on Apple Silicon."""
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile

src = Path(__file__).resolve().parent
tree = src.parent
output = Path(sys.argv[1]).resolve()
version = sys.argv[2]
upstream_version = version.split('+', 1)[0].split('-', 1)[0]
output.parent.mkdir(parents=True, exist_ok=True)
identity = 'Developer ID Application: Max Howell (ZU76A67LGU)'

def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)

def sign(path, identifier=None):
    options = ['--identifier', identifier] if identifier else []
    run('codesign', '-f', '-s', identity, '--options', 'runtime', '--timestamp', *options, path)

tool = 'railway'
name = tool.capitalize()
with tempfile.TemporaryDirectory(dir=output.parent) as temp:
    stage = Path(temp)
    bundle = stage / (name + '.app')
    contents = bundle / 'Contents'
    mac, helpers, resources = (contents / folder for folder in ('MacOS','Helpers','Resources'))
    for directory in (mac,helpers,resources):
        directory.mkdir(parents=True)
    worker = helpers / 'worker'
    metadata = subprocess.check_output(
        ['cargo', 'metadata', '--locked', '--no-deps', '--format-version', '1'], cwd=tree
    )
    target = Path(json.loads(metadata)['target_directory'])
    run('cargo', 'build', '--release', '--locked', cwd=tree)
    shutil.copy2(target/'release/railway', worker)
    run('clang++','-std=c++17','-fobjc-arc','-framework','Foundation','-framework','Security',
        f'-DTOOL="{tool}"',f'-DBUNDLE="{name}"','-D'+tool.upper(),src/'launcher.mm','-o',mac/tool)
    (contents/'Info.plist').write_bytes(plistlib.dumps(dict(CFBundleIdentifier='dev.mxcl.irnbru.'+tool,
        CFBundleExecutable=tool,CFBundlePackageType='APPL',CFBundleVersion=upstream_version, CFBundleShortVersionString=version)))
    sign(worker, 'dev.mxcl.irnbru.' + tool + '.worker')
    sign(bundle)
    run('codesign','--verify','--deep','--strict',bundle)
    run(mac/tool, '--version', timeout=30)
    # The local engine starts another worker without inheriting the broker socket.
    offline_home = stage / 'offline-home'
    offline_home.mkdir()
    offline_env = {'HOME': str(offline_home), 'PATH': '/usr/bin:/bin'}
    cli_info = json.loads(subprocess.check_output([worker, 'version', '--json'], env=offline_env, timeout=30))
    engine_info = json.loads(subprocess.check_output([worker, 'stack', 'serve', '--version-json'], env=offline_env, timeout=30))
    if cli_info['version'] != upstream_version or cli_info['engine'] != engine_info:
        raise ValueError('Unexpected offline engine version')
    whoami = subprocess.run([worker, 'whoami'], env=offline_env, capture_output=True, timeout=30)
    if whoami.returncode == 0 or b'Missing IrnBru launcher' not in whoami.stderr:
        raise ValueError('Worker did not require a launcher for whoami')
    run('tar','czf',stage/'artifact.tgz','-C',stage,bundle.name,env=dict(os.environ,COPYFILE_DISABLE='1'))
    (stage/'artifact.tgz').replace(output)
