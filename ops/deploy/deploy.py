# [2026-09-30] 部署打包（照 HANDOFF 4.2，新增 pyproject.toml 随包同步版本号）
import tarfile, os
root = r'D:\Downloads\xlly-diag\src\xlly-harness'
out = r'D:\Downloads\xlly-diag\pkg.tar'

def filt(ti):
    return None if ('__pycache__' in ti.name or ti.name.endswith('.pyc')) else ti

with tarfile.open(out, 'w') as t:
    t.add(os.path.join(root, 'xlly_harness'), arcname='xlly_harness', filter=filt)
    t.add(os.path.join(root, 'tests'), arcname='tests', filter=filt)
    t.add(os.path.join(root, 'run_tests.sh'), arcname='run_tests.sh', filter=filt)
    t.add(os.path.join(root, 'pyproject.toml'), arcname='pyproject.toml', filter=filt)
print('packed:', out, os.path.getsize(out), 'bytes')
