"""Bounded parser for the existing ARM relay; no hardware access."""
import asyncio
import re
import time
import zlib

PIXELS = 640 * 480
HEADER = re.compile(rb'P5\n# (\d{1,10}) (\d{1,12}) (\d{1,9})\n640 480\n255\n')


def decode_frame(payload):
    if not 1 <= len(payload) <= 311000:
        raise ValueError('compressed size')
    decoder = zlib.decompressobj()
    data = decoder.decompress(payload, 307400)
    if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        raise ValueError('invalid compressed frame')
    match = HEADER.match(data)
    if not match or len(data) - match.end() != PIXELS:
        raise ValueError('invalid PGM')
    seq, sec, ns = map(int, match.groups())
    if ns >= 1000000000:
        raise ValueError('invalid timestamp')
    return seq, sec + ns / 1e9, data[match.end():]


async def line(reader, maximum=100):
    result = await asyncio.wait_for(reader.readline(), 15)
    if not result or len(result) > maximum:
        raise ValueError('invalid relay header')
    return result


async def frames(reader):
    clock = re.fullmatch(rb'ZCLOCK (\d{1,12}) (\d{1,9})\n', await line(reader))
    if not clock or int(clock[2]) >= 1000000000:
        raise ValueError('invalid relay clock')
    offset = time.monotonic() - int(clock[1]) - int(clock[2]) / 1e9
    previous = -1
    while True:
        header = await line(reader)
        match = re.fullmatch(rb'ZFRAME (\d{1,6})\n', header)
        if not match or not 1 <= int(match[1]) <= 311000:
            raise ValueError('invalid frame length')
        payload = await asyncio.wait_for(reader.readexactly(int(match[1])), 15)
        seq, stamp, raw = decode_frame(payload)
        if seq <= previous:
            raise ValueError('non-increasing sequence')
        previous = seq
        age = max(0, time.monotonic() - (stamp + offset))
        yield seq, age, raw
