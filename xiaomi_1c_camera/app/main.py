"""Authorized camera server. UI: HA Ingress only. Camera: authenticated read-only.
--demo is fully synthetic: no SSH, camera capture or robot commands.
"""
import argparse
import asyncio
import base64
import contextlib
import hashlib
import hmac
import ipaddress
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import secrets
import signal
import shutil
import time

from aiohttp import ClientSession, web
from robot import Robot
from service import Broker, placeholder

STATIC = Path(__file__).parent/'static'
OFFLINE = placeholder()
MAX_PRIVATE_KEY_BYTES = 16 * 1024


async def validate_private_key(path):
    """Return public metadata for an unencrypted OpenSSH-compatible private key."""
    proc = await asyncio.create_subprocess_exec(
        'ssh-keygen', '-y', '-f', str(path),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        limit=8192,
    )
    try:
        public, _ = await asyncio.wait_for(proc.communicate(), 5)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise ValueError('SSH private key validation timed out')
    parts = public.strip().split()
    if proc.returncode or len(parts) < 2 or not parts[0].startswith(b'ssh-'):
        raise ValueError('The selected file is not a supported unencrypted SSH private key')
    try:
        blob = base64.b64decode(parts[1], validate=True)
    except ValueError as error:
        raise ValueError('SSH public key encoding is invalid') from error
    fingerprint = base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip('=')
    return {'type': parts[0].decode(), 'fingerprint': 'SHA256:' + fingerprint}


def create_apps(broker, config):
    csrf = secrets.token_urlsafe(32)
    peers = {'127.0.0.1', '::1'} if config.get('demo') else {'172.30.32.2', '127.0.0.1', '::1'}
    key_path = Path(config['data_dir'])/'robot.id_rsa'

    @web.middleware
    async def ui_auth(request, handler):
        if request.remote not in peers:
            raise web.HTTPForbidden()
        return await handler(request)

    @web.middleware
    async def camera_auth(request, handler):
        expected = 'Basic '+base64.b64encode((config['camera_username']+':'+config['camera_password']).encode()).decode()
        if not hmac.compare_digest(request.headers.get('Authorization', ''), expected):
            raise web.HTTPUnauthorized(headers={'WWW-Authenticate':'Basic realm="1C Camera"'})
        return await handler(request)

    async def health(request):
        # Longest allowed preparation is bounded at 120 s.
        healthy = time.monotonic()-broker.loop_alive < 150
        return web.json_response({'ok': healthy}, status=200 if healthy else 503)

    async def page(request):
        return web.FileResponse(STATIC/'index.html', headers={'Cache-Control':'no-store'})

    async def script(request):
        return web.FileResponse(STATIC/'app.js')

    async def session(request):
        # Custom header makes cross-origin reads require a denied CORS preflight.
        if request.headers.get('X-Preview-UI') != '1':
            raise web.HTTPForbidden()
        return web.json_response({
            'csrf': csrf,
            'demo': bool(config.get('demo')),
            'key_configured': key_path.is_file(),
        }, headers={'Cache-Control':'no-store'})

    async def upload_ssh_key(request):
        if request.headers.get('X-Preview-UI') != '1' or not hmac.compare_digest(
                request.headers.get('X-CSRF-Token', ''), csrf):
            raise web.HTTPForbidden()
        if config.get('demo'):
            raise web.HTTPForbidden()
        if key_path.exists():
            raise web.HTTPConflict(text='An SSH key is already configured')
        try:
            reader = await request.multipart()
            field = await reader.next()
        except (AssertionError, ValueError):
            raise web.HTTPBadRequest(text='Expected a multipart key upload')
        if field is None or field.name != 'key' or not field.filename:
            raise web.HTTPBadRequest(text='Select an SSH private key file')
        data = await field.read(decode=False)
        if not data or len(data) > MAX_PRIVATE_KEY_BYTES or b'\x00' in data:
            raise web.HTTPBadRequest(text='SSH key file size or contents are invalid')

        temporary = key_path.with_name('.robot.id_rsa.upload-' + secrets.token_hex(8))
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            metadata = await validate_private_key(temporary)
            os.replace(temporary, key_path)
            key_path.chmod(0o600)
        except ValueError as error:
            temporary.unlink(missing_ok=True)
            raise web.HTTPBadRequest(text=str(error))
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
        return web.json_response({'ok': True, **metadata}, headers={'Cache-Control':'no-store'})

    async def diagnostics(request):
        return web.json_response({'events':broker.events}, headers={'Cache-Control':'no-store'})

    async def status(request):
        return web.json_response(broker.status(), headers={'Cache-Control':'no-store'})

    async def snapshot(request):
        return web.Response(body=broker.latest if broker.fresh() else OFFLINE, content_type='image/jpeg',
            headers={'Cache-Control':'no-store', 'X-Frame-Id':str(broker.serial if broker.fresh() else 0)})

    async def stream(request):
        try:
            broker.add_viewer()
        except ValueError:
            raise web.HTTPServiceUnavailable()
        response = web.StreamResponse(headers={'Content-Type':'multipart/x-mixed-replace; boundary=frame',
            'Cache-Control':'no-store','X-Accel-Buffering':'no'})
        try:
            await response.prepare(request)
            last = -1
            while request.transport and not request.transport.is_closing():
                current = broker.serial if broker.fresh() else 0
                if current != last or current == 0:
                    data = broker.latest if broker.fresh() else OFFLINE
                    part = b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: '+str(len(data)).encode()+b'\r\n\r\n'+data+b'\r\n'
                    await asyncio.wait_for(response.write(part), 2)
                    last = current
                # Also heartbeat placeholder frames to detect disconnected idle consumers.
                async with broker.condition:
                    with contextlib.suppress(asyncio.TimeoutError):
                        await asyncio.wait_for(broker.condition.wait(), .5)
        except (ConnectionError, asyncio.TimeoutError, RuntimeError):
            pass
        finally:
            broker.remove_viewer()
        return response

    async def preview(request):
        if request.headers.get('Sec-Fetch-Site') in {'cross-site', 'same-site'}:
            raise web.HTTPForbidden()
        return await stream(request)

    ui = web.Application(middlewares=[ui_auth], client_max_size=MAX_PRIVATE_KEY_BYTES + 4096)
    ui.add_routes([web.get('/',page), web.get('/app.js',script), web.get('/session',session),
                   web.post('/setup/ssh-key',upload_ssh_key),
                   web.get('/status.json',status), web.get('/snapshot.jpg',snapshot),
                   web.get('/stream.mjpeg',preview), web.get('/health',health)])
    camera = web.Application(middlewares=[camera_auth], client_max_size=4096)
    camera.add_routes([web.get('/stream.mjpeg',stream), web.get('/snapshot.jpg',snapshot), web.get('/status.json',status), web.get('/diagnostics.json',diagnostics)])
    return ui, camera


async def run(config):
    async with ClientSession() as http:
        robot = Robot(http, config)
        broker = Broker(robot, config)
        apps = create_apps(broker, config)
        runners = [web.AppRunner(app, access_log=None, shutdown_timeout=3) for app in apps]
        async def demo():
            while True:
                broker.loop_alive = time.monotonic()
                if broker.viewers:
                    await broker.publish(bytes([(int(time.monotonic()*10)%128)+64])*307200, 0)
                else:
                    broker.state = 'waiting'
                await asyncio.sleep(.1)
        capture_task = asyncio.create_task(demo() if config.get('demo') else broker.run())
        stop = asyncio.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            asyncio.get_running_loop().add_signal_handler(sig, stop.set)
        try:
            for runner, port in zip(runners, [config.get('ui_port',8099),config.get('camera_port',8098)]):
                await runner.setup()
                await web.TCPSite(runner, '127.0.0.1' if config.get('demo') else '0.0.0.0', port).start()
            await stop.wait()
        finally:
            for runner in runners:
                await runner.cleanup()
            capture_task.cancel()
            await asyncio.gather(capture_task, return_exceptions=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--options',type=Path,default=Path('/data/options.json'))
    parser.add_argument('--data-dir',type=Path,default=Path('/data'))
    parser.add_argument('--demo',action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    args.data_dir.mkdir(mode=0o700,parents=True,exist_ok=True)
    config = {'robot_host':'192.0.2.1','auto_prepare':False,'camera_username':'camera',
              'camera_password':secrets.token_urlsafe(32)} if args.demo else json.loads(args.options.read_text())
    config.update(data_dir=str(args.data_dir.resolve()),demo=args.demo)
    # Explicit monotonically increasing retry generation; restarting alone never clears failures.
    generation_file = args.data_dir/'recovery-generation'
    previous = int(generation_file.read_text()) if generation_file.exists() else 0
    generation = int(config.get('recovery_retry',0))
    if generation > previous:
        (args.data_dir/'preparation-blocked').unlink(missing_ok=True)
        generation_file.write_text(str(generation))
    ipaddress.IPv4Address(config['robot_host'])
    if not config.get('camera_password') or ':' in config['camera_username']:
        raise SystemExit('Set camera credentials before starting')
    key = args.data_dir/'robot.id_rsa'
    imported = Path('/config/robot.id_rsa')
    if not args.demo and not key.exists() and imported.is_file() and not imported.is_symlink():
        with key.open('xb') as target, imported.open('rb') as source:
            shutil.copyfileobj(source, target)
        key.chmod(0o600)
    if key.exists():
        if key.is_symlink():
            raise SystemExit('SSH key must be a regular private file')
        key.chmod(0o600)
    handler = RotatingFileHandler(args.data_dir/'service.log',maxBytes=1048576,backupCount=3)
    logging.basicConfig(handlers=[handler],level=logging.INFO,format='%(asctime)s %(message)s')
    asyncio.run(run(config))


if __name__ == '__main__':
    main()
