#!/bin/zsh
# Open this checkout on macOS. No downloads, external model requests or background service.
cd -- "${0:A:h}" || exit 1
portal_url=http://127.0.0.1:8765
portal_running() {
  /usr/bin/curl --noproxy '*' --max-time 1 --silent --fail --dump-header - --output /dev/null "$portal_url/status" |
    /usr/bin/grep -iq '^x-dike-portal: 1'
}
if portal_running; then
  /usr/bin/open "$portal_url/"
  exit $?
fi

runtime=''
for candidate in "$PWD/.venv/bin/python" "$HOME/miniforge3/envs/Charity/bin/python" python3.12 python3; do
  if "$candidate" -B -c 'import sys; assert sys.version_info >= (3,12); import uvicorn, dike.portal.web' 2>/dev/null; then
    runtime=$candidate
    break
  fi
done
if [[ -z $runtime ]]; then
  print '请先按 README.zh-CN.md 在 Python 3.12 虚拟环境安装应用依赖。'
  print 'Install the app first with Python 3.12 in a virtual environment, as described in README.md.'
  exit 1
fi

print '保持此窗口打开。按 Control-C 停止本机服务。'
print 'Keep this window open. Press Control-C to stop Dike.'
(
  for attempt in {1..45}; do
    if portal_running; then
      /usr/bin/open "$portal_url/"
      exit
    fi
    /bin/sleep 0.3
  done
) &
exec "$runtime" -B -m dike.portal
