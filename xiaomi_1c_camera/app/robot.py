"""AUTHORIZED HARDWARE ACCESS: SSH capture, stationary AVA preparation and read-only Valetudo status.
No direct V4L2, firmware, calibration, boot-script or microphone operations.
"""
import asyncio
import json
from pathlib import Path
import sys

INSTALL = '/data/xiaomi_1c_camera'
RUNTIME = '/tmp/xiaomi_1c_camera_runtime'
ALLOWED = {'docked', 'idle', 'cleaning', 'paused', 'returning', 'manual_control'}


async def terminate(proc):
    if proc and proc.returncode is None:
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), 3)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()


class Robot:
    def __init__(self, http, config):
        self.http, self.config = http, config
        self.base = 'http://' + config['robot_host']
        self.key = str(Path(config['data_dir']) / 'robot.id_rsa')
        self.known_hosts = str(Path(config['data_dir']) / 'known_hosts')
        self.assets = Path(__file__).resolve().parent.parent / 'assets'
        self.valetudo_version = None
        self._version_pid = None
        self.ssh = ['ssh', '-i', self.key, '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes',
                    '-o', 'ConnectTimeout=8', '-o', 'StrictHostKeyChecking=accept-new',
                    '-o', 'UserKnownHostsFile=' + self.known_hosts, '-o', 'LogLevel=ERROR',
                    '-o', 'ServerAliveInterval=5', '-o', 'ServerAliveCountMax=2',
                    'root@' + config['robot_host']]

    async def api(self, path):
        async with self.http.get(self.base + path, timeout=2) as response:
            response.raise_for_status()
            return await response.json()

    async def command(self, command, timeout=12):
        proc = await asyncio.create_subprocess_exec(*self.ssh, command,
                 stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=32768)
        try:
            data, _ = await asyncio.wait_for(proc.communicate(), timeout)
            if proc.returncode:
                raise RuntimeError('SSH query failed')
            return data.decode().strip()
        finally:
            await terminate(proc)

    async def inspect(self):
        attrs = await self.api('/api/v2/robot/state/attributes')
        state = next((a.get('value') for a in attrs if a.get('__class') == 'StatusStateAttribute'), 'unknown')
        result = await self.command('p=$(pidof ava); case "$p" in ""|*[!0-9]*) exit 1;; esac; '
            'echo "$p"; if grep -q '+INSTALL+'/probe.so /proc/$p/maps; then echo prepared; else echo original; fi; '
            'if test -x '+INSTALL+'/relay -a -f '+INSTALL+'/probe.so -a -x '+INSTALL+'/supervisor.sh; then echo installed; else echo missing; fi')
        pid, preparation, installation = result.splitlines()
        pid = int(pid)
        if pid != self._version_pid:
            self._version_pid = pid
            try:
                version = await self.api('/api/v2/valetudo/version')
                self.valetudo_version = version.get('release')
            except Exception:
                # Version is diagnostic metadata. Capture depends on the observed robot state.
                self.valetudo_version = None
        return pid, preparation == 'prepared', state, installation == 'installed'

    async def prepare(self):
        # Existing version/calibration/executable checks and backup run in session.py.
        proc = await asyncio.create_subprocess_exec(sys.executable, str(self.assets/'session.py'),
            'prepare', '--stationary-only', '--host', self.config['robot_host'], '--key', self.key,
            '--known-hosts', self.known_hosts,
            '--backup-dir', str(Path(self.config['data_dir'])/'private-backup'),
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE, limit=8192)
        try:
            _, error = await asyncio.wait_for(proc.communicate(), 120)
            if proc.returncode:
                try:
                    detail = json.loads(error.decode().splitlines()[-1])
                    reason = str(detail.get('stage','unknown'))+': '+str(detail.get('reason','failed'))
                except (ValueError, IndexError):
                    reason = 'preparation subprocess failed'
                raise RuntimeError(reason[:300])
        finally:
            await terminate(proc)

    async def relay(self):
        return await asyncio.create_subprocess_exec(*self.ssh, INSTALL+'/relay 3600',
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=32768)
