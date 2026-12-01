"""On-demand camera broker.
HARDWARE: enabling auto_prepare can install persistent helpers and restart stationary AVA.
"""
import asyncio
import contextlib
import io
import json
import logging
from pathlib import Path
import time

from PIL import Image, ImageDraw
from protocol import frames
from robot import ALLOWED, terminate

LOG = logging.getLogger('camera')
CHECK_INTERVAL = 5
RECONNECT_DELAY = 5


def jpeg(raw):
    out = io.BytesIO()
    Image.frombytes('L', (640, 480), raw).save(out, 'JPEG', quality=85)
    return out.getvalue()


def placeholder():
    out = io.BytesIO()
    image = Image.new('RGB', (640, 480), '#121d25')
    ImageDraw.Draw(image).text((230, 230), 'CAMERA OFFLINE / WAITING', fill='#a5b6bf')
    image.save(out, 'JPEG')
    return out.getvalue()


class Broker:
    def __init__(self, robot, config):
        self.robot, self.config = robot, config
        self.viewers = 0
        self.last_viewer = 0.0
        self.latest = None
        self.received = 0.0
        self.source_age = 0.0
        self.count = 0
        self.serial = 0
        self.first_frame = 0.0
        self.state = 'waiting'
        self.robot_state = 'unknown'
        self.pid = None
        self.prepared = False
        self.installed = False
        self.capture = None
        self.condition = asyncio.Condition()
        self.block_file = Path(config['data_dir'])/'preparation-blocked'
        self.blocked = self.block_file.exists()
        self.preparation_error = self.block_file.read_text()[:300].strip() if self.blocked else None
        self.event_file = Path(config['data_dir'])/'recovery-events.json'
        try:
            self.events = json.loads(self.event_file.read_text())[-32:]
        except (OSError, ValueError):
            self.events = []
        self.observation = None
        self.safe_samples = 0
        self.next_capture = 0.0
        self.loop_alive = time.monotonic()

    def record(self, kind, **values):
        # Caller passes fixed metadata only; never raw robot logs, identifiers or images.
        event = {'time': time.time(), 'event': kind, **values}
        self.events = (self.events+[event])[-32:]
        temp = self.event_file.with_suffix('.tmp')
        temp.write_text(json.dumps(self.events)+'\n')
        temp.replace(self.event_file)

    def age(self):
        return time.monotonic() - self.received + self.source_age if self.latest else float('inf')

    def fresh(self):
        return self.state == 'streaming' and self.age() <= 1

    def add_viewer(self):
        if self.viewers >= 8:
            raise ValueError('viewer limit')
        self.viewers += 1

    def remove_viewer(self):
        self.viewers = max(0, self.viewers - 1)
        if not self.viewers:
            self.last_viewer = time.monotonic()

    def wanted(self):
        return self.viewers > 0 or (self.capture is not None and time.monotonic()-self.last_viewer < 10)

    def status(self):
        return {'state': 'stale' if self.state == 'streaming' and not self.fresh() else self.state,
                'robot_status': self.robot_state, 'prepared': self.prepared, 'ava_pid': self.pid,
                'installed': self.installed, 'valetudo_version': self.robot.valetudo_version,
                'last_incident': self.events[-1] if self.events else None,
                'viewers': self.viewers, 'frames': self.count,
                'age_ms': round(self.age()*1000) if self.latest else None,
                'fps': round((self.count-1)/max(.01, time.monotonic()-self.first_frame), 2) if self.count else 0,
                'preparation_blocked': self.blocked,
                'preparation_error': self.preparation_error}

    async def publish(self, raw, age):
        self.latest = await asyncio.to_thread(jpeg, raw)
        self.received, self.source_age = time.monotonic(), age
        if not self.count:
            self.first_frame = self.received
        self.count += 1
        self.serial += 1
        self.state = 'streaming'
        async with self.condition:
            self.condition.notify_all()

    async def receive(self):
        proc = None
        self.count = 0
        try:
            proc = await self.robot.relay()
            async for _, age, raw in frames(proc.stdout):
                await self.publish(raw, age)
            if proc.returncode is None:
                await proc.wait()
            self.state = 'occupied' if proc.returncode == 12 else 'offline'
        except asyncio.CancelledError:
            raise
        except Exception:
            # No raw stderr, URLs, keys or image data in logs.
            if proc and proc.returncode is None:
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(proc.wait(), .2)
            self.state = 'occupied' if proc and proc.returncode == 12 else 'offline'
            LOG.info('relay ended: %s', self.state)
        finally:
            await terminate(proc)
            if self.state == 'streaming':
                self.state = 'waiting'
            self.next_capture = time.monotonic() + RECONNECT_DELAY

    async def stop_capture(self):
        if self.capture:
            self.capture.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.capture
            self.capture = None
        if self.state in {'streaming', 'starting'}:
            self.state = 'waiting'

    async def run(self):
        next_check = 0
        try:
            while True:
                self.loop_alive = time.monotonic()
                if self.capture and self.capture.done():
                    await self.capture
                    self.capture = None
                if self.capture and not self.wanted():
                    await self.stop_capture()
                if time.monotonic() >= next_check:
                    next_check = time.monotonic()+CHECK_INTERVAL
                    try:
                        if not Path(self.robot.key).is_file():
                            self.robot_state = 'unknown'
                            self.prepared = False
                            self.safe_samples = 0
                            self.state = 'needs_key'
                            await self.stop_capture()
                            await asyncio.sleep(.2)
                            continue
                        pid, prepared, state, installed = await self.robot.inspect()
                        changed = self.pid is not None and self.pid != pid
                        observation = (pid, prepared, state, installed)
                        if observation != self.observation:
                            self.record('robot_observation', ava_pid=pid, prepared=prepared, installed=installed,
                                        robot_state=state if state in ALLOWED else 'unsupported')
                            self.observation = observation
                        self.robot_state = state
                        self.pid, self.prepared, self.installed = pid, prepared, installed
                        if changed or state not in ALLOWED or not prepared:
                            await self.stop_capture()
                        if state not in ALLOWED:
                            self.safe_samples = 0
                            self.state = 'unsupported_state'
                            continue
                        if not prepared:
                            self.safe_samples = self.safe_samples+1 if state in {'docked','idle'} else 0
                            self.state = ('preparation_blocked' if self.blocked else
                                          'waiting_stationary' if installed else 'waiting_install')
                            if self.config['auto_prepare'] and not self.blocked and self.safe_samples >= 2:
                                self.state = 'preparing'
                                # Persist before mutation: process death must not cause a restart loop.
                                self.block_file.write_text('Preparation incomplete. Inspect before retry.\n')
                                self.blocked = True
                                try:
                                    await self.robot.prepare()
                                except Exception as error:
                                    self.preparation_error = str(error)[:300] if type(error) is RuntimeError else type(error).__name__
                                    self.block_file.write_text(self.preparation_error+'\n')
                                    self.record('preparation_failed', reason=self.preparation_error)
                                    raise
                                self.record('preparation_succeeded')
                                self.block_file.unlink()
                                self.blocked = False
                                self.preparation_error = None
                                self.safe_samples = 0
                                self.state = 'waiting'
                            continue
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        self.robot_state = 'unknown'
                        self.prepared = False
                        self.safe_samples = 0
                        self.state = 'preparation_blocked' if self.blocked else 'offline'
                        await self.stop_capture()
                        LOG.info('robot check unavailable')
                        await asyncio.sleep(.2)
                        continue
                if (self.viewers and self.prepared and
                    self.robot_state in ALLOWED and not self.capture and time.monotonic() >= self.next_capture):
                    self.state = 'starting'
                    self.capture = asyncio.create_task(self.receive())
                await asyncio.sleep(.1)
        finally:
            await self.stop_capture()
