"""Offline tests: synthetic frames and fake robot APIs only."""
import asyncio
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'xiaomi_1c_camera'/'app'))
from aiohttp import BasicAuth, FormData, WSServerHandshakeError, web
from aiohttp.test_utils import TestClient, TestServer
from protocol import decode_frame, frames
from service import Broker
from main import create_apps
from robot import Robot

RAW = bytes(range(256))*1200

def payload(seq=1):
    return zlib.compress(b'P5\n# '+str(seq).encode()+b' 100 0\n640 480\n255\n'+RAW)


class FakeRobot:
    def __init__(self):
        self.valetudo_version = None
        self.fail = False


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    def test_roundtrip(self):
        seq,stamp,raw=decode_frame(payload())
        self.assertEqual((seq,stamp,raw),(1,100,RAW))
    def test_bomb_and_trailing_and_shape(self):
        for p in [zlib.compress(b'x'*1000000), payload()+b'junk', zlib.compress(b'P5\n# 1 0 0\n1 1\n255\nx'), b'']:
            with self.assertRaises(ValueError):decode_frame(p)
    async def test_fragmented_frame(self):
        r=asyncio.StreamReader(limit=32768)
        r.feed_data(b'ZCLOCK 100 0\n')
        p=payload();packet=b'ZFRAME '+str(len(p)).encode()+b'\n'+p
        for i in range(0,len(packet),7):r.feed_data(packet[i:i+7])
        gen=frames(r);seq,age,raw=await anext(gen)
        self.assertEqual(seq,1);self.assertEqual(raw,RAW);await gen.aclose()
    async def test_repeated_sequence(self):
        r=asyncio.StreamReader();p=payload();r.feed_data(b'ZCLOCK 100 0\n'+(b'ZFRAME '+str(len(p)).encode()+b'\n'+p)*2)
        gen=frames(r);await anext(gen)
        with self.assertRaises(ValueError):await anext(gen)


class RobotApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_inspection_only_reads_status_and_version(self):
        calls = []

        async def firmware_api(request):
            calls.append((request.method, request.path))
            if request.path == '/api/v2/robot/state/attributes':
                return web.json_response([{'__class': 'StatusStateAttribute', 'value': 'docked'}])
            if request.path == '/api/v2/valetudo/version':
                return web.json_response({'release': '2026.05.0'})
            raise web.HTTPNotFound()

        api = web.Application()
        api.router.add_route('*', '/{path:.*}', firmware_api)
        async with TestClient(TestServer(api)) as client:
            robot = Robot(client.session, {'robot_host': '127.0.0.1', 'data_dir': '.'})
            robot.base = str(client.make_url('/')).rstrip('/')
            robot.command = AsyncMock(return_value='123\nprepared\ninstalled')
            self.assertEqual(await robot.inspect(), (123, True, 'docked', True))
            self.assertEqual(robot.valetudo_version, '2026.05.0')
        self.assertCountEqual(calls, [
            ('GET', '/api/v2/robot/state/attributes'),
            ('GET', '/api/v2/valetudo/version'),
        ])


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.robot = FakeRobot()
        self.config = {'data_dir': self.tmp.name, 'auto_prepare': False,
                       'camera_username': 'test', 'camera_password': 'test-pass', 'demo': True}
        self.auth = BasicAuth(self.config['camera_username'], self.config['camera_password'])
        self.b = Broker(self.robot, self.config)

    async def test_snapshot_and_grace_period(self):
        _, camera = create_apps(self.b, self.config)
        async with TestClient(TestServer(camera)) as client:
            self.assertEqual((await client.get('/snapshot.jpg')).status, 401)
            await self.b.publish(RAW, 0)
            response = await client.get('/snapshot.jpg', auth=self.auth)
            self.assertEqual(response.content_type, 'image/jpeg')
            self.assertEqual(await response.read(), self.b.latest)
            self.assertEqual(self.b.viewers, 0)
            self.assertIsNone(self.b.capture)

        self.b.add_viewer()
        self.b.remove_viewer()
        self.b.capture = object()
        self.assertTrue(self.b.wanted())
        self.b.last_viewer -= 11
        self.assertFalse(self.b.wanted())

    async def test_stale_snapshot_returns_placeholder(self):
        ui, _ = create_apps(self.b, self.config)
        async with TestClient(TestServer(ui)) as client:
            self.robot.valetudo_version = '2026.05.0'
            self.b.installed = True
            await self.b.publish(RAW, 2)
            status = await (await client.get('/status.json')).json()
            self.assertEqual(status['state'], 'stale')
            self.assertTrue(status['installed'])
            self.assertEqual(status['valetudo_version'], '2026.05.0')
            response = await client.get('/snapshot.jpg')
            self.assertEqual(response.headers['X-Frame-Id'], '0')
            self.assertNotEqual(await response.read(), self.b.latest)

    async def test_ingress_and_dashboard_receive_same_mjpeg_frame(self):
        relay = Mock()
        relay.stdout = asyncio.StreamReader()
        relay.returncode = None
        relay.wait = AsyncMock(return_value=0)
        self.robot.key = Path(self.tmp.name) / 'fixture.key'
        self.robot.key.write_text('synthetic')
        self.robot.inspect = AsyncMock(return_value=(123, True, 'docked', True))
        self.robot.relay = AsyncMock(return_value=relay)
        self.robot.manual = AsyncMock()
        broker = asyncio.create_task(self.b.run())

        async def stop_broker():
            broker.cancel()
            await asyncio.gather(broker, return_exceptions=True)

        self.addAsyncCleanup(stop_broker)
        ui, camera = create_apps(self.b, self.config)
        async with TestClient(TestServer(ui)) as ingress, TestClient(TestServer(camera)) as dashboard:
            self.assertEqual((await dashboard.get('/stream.mjpeg')).status, 401)
            for site in ('cross-site', 'same-site'):
                forbidden = await ingress.get('/stream.mjpeg', headers={'Sec-Fetch-Site': site})
                self.assertEqual(forbidden.status, 403)
            self.assertEqual(self.b.viewers, 0)

            async with ingress.get('/stream.mjpeg') as first, dashboard.get('/stream.mjpeg', auth=self.auth) as second:
                self.assertEqual(self.b.viewers, 2)
                frame = payload()
                relay.stdout.feed_data(b'ZCLOCK 100 0\nZFRAME ' + str(len(frame)).encode() + b'\n' + frame)

                async def read_frame(response):
                    self.assertEqual(response.content_type, 'multipart/x-mixed-replace')
                    while True:
                        part = await response.content.readuntil(b'\r\n\r\n')
                        self.assertTrue(part.startswith(b'--frame\r\nContent-Type: image/jpeg\r\n'))
                        length = int(part.split(b'Content-Length: ', 1)[1].split(b'\r\n', 1)[0])
                        jpeg = await response.content.readexactly(length)
                        self.assertEqual(await response.content.readexactly(2), b'\r\n')
                        if jpeg == self.b.latest:
                            return jpeg

                actual = await asyncio.wait_for(asyncio.gather(read_frame(first), read_frame(second)), 3)
                self.assertEqual(actual, [self.b.latest, self.b.latest])
        self.assertEqual(self.b.viewers, 0)
        self.robot.relay.assert_awaited_once()
        self.robot.manual.assert_not_awaited()

    async def test_old_control_socket_is_unavailable_on_both_ports(self):
        ui, camera = create_apps(self.b, self.config)
        async with TestClient(TestServer(ui)) as ingress, TestClient(TestServer(camera)) as dashboard:
            for client, auth in ((ingress, None), (dashboard, self.auth)):
                with self.assertRaises(WSServerHandshakeError) as exc:
                    await client.ws_connect('/control', auth=auth)
                self.assertEqual(exc.exception.status, 404)
            for path in ('/session', '/', '/setup/ssh-key'):
                self.assertEqual((await dashboard.get(path, auth=self.auth)).status, 404)
            self.assertEqual(self.b.viewers, 0)

    async def test_private_key_upload_is_csrf_protected_and_stored_once(self):
        config={**self.config,'demo':False}
        ui,_=create_apps(self.b,config)
        async with TestClient(TestServer(ui)) as client:
            self.assertEqual((await client.get('/session')).status, 403)
            token=await (await client.get('/session',headers={'X-Preview-UI':'1'})).json()
            denied=FormData();denied.add_field('key',b'test-private-key',filename='id_test')
            self.assertEqual((await client.post('/setup/ssh-key',data=denied,
                headers={'X-Preview-UI':'1','X-CSRF-Token':'wrong'})).status,403)
            form=FormData();form.add_field('key',b'test-private-key',filename='id_test')
            with patch('main.validate_private_key',new=AsyncMock(return_value={
                    'type':'ssh-ed25519','fingerprint':'SHA256:test'})):
                response=await client.post('/setup/ssh-key',data=form,
                    headers={'X-Preview-UI':'1','X-CSRF-Token':token['csrf']})
            self.assertEqual(response.status,200)
            key=Path(self.tmp.name)/'robot.id_rsa'
            self.assertEqual(key.read_bytes(),b'test-private-key')
            self.assertEqual(os.stat(key).st_mode & 0o777,0o600)
            session=await (await client.get('/session',headers={'X-Preview-UI':'1'})).json()
            self.assertTrue(session['key_configured'])
            again=FormData();again.add_field('key',b'another',filename='id_other')
            self.assertEqual((await client.post('/setup/ssh-key',data=again,
                headers={'X-Preview-UI':'1','X-CSRF-Token':token['csrf']})).status,409)

class RecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from unittest.mock import patch
        self.patch=patch('service.CHECK_INTERVAL', .05);self.patch.start()
        self.retry_patch=patch('service.RECONNECT_DELAY', .05);self.retry_patch.start()
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)
        self.robot=FakeRobot();self.robot.key=str(self.path/'key');Path(self.robot.key).write_text('fake')
        self.robot.samples=[];self.robot.preparations=0;self.robot.prepared=False;self.robot.state='cleaning'
        async def inspect():
            self.robot.samples.append(self.robot.state)
            return 123,self.robot.prepared,self.robot.state,True
        async def prepare():
            self.robot.preparations+=1
            if self.robot.fail:raise OSError('fake preparation error')
            self.robot.prepared=True
        self.robot.inspect=inspect;self.robot.prepare=prepare
        self.b=Broker(self.robot,{'data_dir':self.tmp.name,'auto_prepare':True})
        self.task=asyncio.create_task(self.b.run())
    async def asyncTearDown(self):
        self.task.cancel();await asyncio.gather(self.task,return_exceptions=True)
        self.patch.stop();self.retry_patch.stop();self.tmp.cleanup()
    async def test_active_waits_then_two_safe_checks(self):
        await asyncio.sleep(.25);self.assertEqual(self.robot.preparations,0)
        self.robot.state='docked';await asyncio.sleep(.35)
        self.assertEqual(self.robot.preparations,1);self.assertTrue(self.robot.prepared)
        self.assertGreaterEqual(self.robot.samples.count('docked'),2)
        self.assertFalse(self.b.block_file.exists());self.assertIsNone(self.b.capture)
    async def test_failed_prepare_latched_across_restart(self):
        self.robot.fail=True;self.robot.state='idle';await asyncio.sleep(.6)
        self.assertEqual(self.robot.preparations,1);self.assertTrue(self.b.block_file.exists())
        await asyncio.sleep(.3);self.assertEqual(self.robot.preparations,1)
        second=Broker(self.robot,{'data_dir':self.tmp.name,'auto_prepare':True})
        self.assertTrue(second.blocked)

    async def test_lost_inspection_invalidates_prepared_camera(self):
        started, stopped = asyncio.Event(), asyncio.Event()

        async def relay():
            started.set()
            try:
                await asyncio.Future()
            finally:
                stopped.set()

        self.robot.relay = relay
        self.robot.prepared = True
        self.robot.state = 'docked'
        self.b.add_viewer()
        await asyncio.wait_for(started.wait(), 2)
        self.robot.inspect = AsyncMock(side_effect=ConnectionError('synthetic disconnect'))
        await asyncio.wait_for(stopped.wait(), 2)
        self.assertEqual(self.b.robot_state, 'unknown')
        self.assertFalse(self.b.prepared)
        self.assertEqual(self.b.state, 'offline')

    async def test_viewer_reconnects_after_relay_eof(self):
        class EndedRelay:
            def __init__(self):
                self.stdout=asyncio.StreamReader();self.stdout.feed_eof();self.returncode=1
            async def wait(self):return self.returncode
        self.robot.prepared=True;self.robot.state='docked';self.robot.relay_calls=0
        async def relay():
            self.robot.relay_calls+=1
            return EndedRelay()
        self.robot.relay=relay;self.b.add_viewer()
        await asyncio.sleep(.4)
        self.assertGreaterEqual(self.robot.relay_calls,2)


if __name__=='__main__':
    unittest.main()
