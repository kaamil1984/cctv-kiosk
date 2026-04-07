#!/usr/bin/env python3
import json, asyncio, aiohttp
from aiohttp import web
from onvif import ONVIFCamera

# Camera config: cam_id -> {ip, port, user, pass}
CAMERAS = {
    'tapo_1': {'ip': '10.32.0.217', 'port': 2020, 'user': 'abba-nvr', 'pass': 'abba-nvr!'},
}
PRESETS_FILE = '/opt/frigate/ptz-presets.json'

def load_presets():
    try:
        with open(PRESETS_FILE) as f:
            return json.load(f)
    except:
        return {}

def save_presets(presets):
    with open(PRESETS_FILE, 'w') as f:
        json.dump(presets, f, indent=2)

def get_ptz(cam_id):
    c = CAMERAS.get(cam_id)
    if not c:
        return None, None
    cam = ONVIFCamera(c['ip'], c['port'], c['user'], c['pass'])
    media = cam.create_media_service()
    ptz = cam.create_ptz_service()
    profile = media.GetProfiles()[0]
    return ptz, profile

async def handle_ptz(request):
    cam_id = request.query.get('cam', '')
    action = request.query.get('action', '')
    if cam_id not in CAMERAS:
        return web.json_response({'error': 'unknown camera'}, status=400)

    try:
        ptz, profile = await asyncio.get_event_loop().run_in_executor(None, get_ptz, cam_id)
        if not ptz:
            return web.json_response({'error': 'ptz unavailable'}, status=500)

        if action == 'move':
            pan = float(request.query.get('pan', 0))
            tilt = float(request.query.get('tilt', 0))
            def do_move():
                req = ptz.create_type('ContinuousMove')
                req.ProfileToken = profile.token
                req.Velocity = {'PanTilt': {'x': pan, 'y': tilt}}
                ptz.ContinuousMove(req)
            await asyncio.get_event_loop().run_in_executor(None, do_move)
            return web.json_response({'ok': True, 'action': 'move', 'pan': pan, 'tilt': tilt})

        elif action == 'stop':
            def do_stop():
                ptz.Stop({'ProfileToken': profile.token, 'PanTilt': True, 'Zoom': True})
                import time; time.sleep(0.3)
                status = ptz.GetStatus({'ProfileToken': profile.token})
                pos = status.Position
                presets = load_presets()
                presets[f'{cam_id}_last'] = {'pan': pos.PanTilt.x, 'tilt': pos.PanTilt.y}
                save_presets(presets)
                return pos
            pos = await asyncio.get_event_loop().run_in_executor(None, do_stop)
            return web.json_response({'ok': True, 'action': 'stop', 'pan': pos.PanTilt.x, 'tilt': pos.PanTilt.y})

        elif action == 'home':
            presets = load_presets()
            key = f'{cam_id}_last'
            if key not in presets:
                return web.json_response({'error': 'no home preset'}, status=404)
            p = presets[key]
            def do_goto():
                req = ptz.create_type('AbsoluteMove')
                req.ProfileToken = profile.token
                req.Position = {'PanTilt': {'x': p['pan'], 'y': p['tilt']}}
                ptz.AbsoluteMove(req)
            await asyncio.get_event_loop().run_in_executor(None, do_goto)
            return web.json_response({'ok': True, 'action': 'home'})

        elif action == 'save_home':
            def do_status():
                return ptz.GetStatus({'ProfileToken': profile.token})
            status = await asyncio.get_event_loop().run_in_executor(None, do_status)
            pos = status.Position
            presets = load_presets()
            presets[f'{cam_id}_home'] = {'pan': pos.PanTilt.x, 'tilt': pos.PanTilt.y}
            save_presets(presets)
            return web.json_response({'ok': True, 'action': 'save_home', 'pan': pos.PanTilt.x, 'tilt': pos.PanTilt.y})

        else:
            return web.json_response({'error': 'unknown action'}, status=400)

    except Exception as e:
        return web.json_response({'error': str(e)}, status=500)

async def handle_stats(request):
    with open('/proc/stat') as f:
        line = f.readline()
    vals = list(map(int, line.split()[1:]))
    idle, total = vals[3], sum(vals)
    prev_file = '/tmp/cpu_prev'
    try:
        with open(prev_file) as f:
            prev = json.load(f)
        d_idle = idle - prev['idle']
        d_total = total - prev['total']
        cpu = round(100 * (1 - d_idle / d_total)) if d_total > 0 else 0
    except:
        cpu = 0
    with open(prev_file, 'w') as f:
        json.dump({'idle': idle, 'total': total}, f)

    with open('/proc/meminfo') as f:
        mi = {}
        for line in f:
            parts = line.split()
            mi[parts[0].rstrip(':')] = int(parts[1])
    mem = round(100 * (1 - mi.get('MemAvailable', mi['MemFree']) / mi['MemTotal']))

    try:
        rx = int(open('/sys/class/net/enp1s0/statistics/rx_bytes').read())
        tx = int(open('/sys/class/net/enp1s0/statistics/tx_bytes').read())
    except:
        rx = tx = 0
    net_file = '/tmp/net_prev'
    try:
        with open(net_file) as f:
            prev = json.load(f)
        rx_s = round((rx - prev['rx']) / 2 / 1024)
        tx_s = round((tx - prev['tx']) / 2 / 1024)
    except:
        rx_s = tx_s = 0
    with open(net_file, 'w') as f:
        json.dump({'rx': rx, 'tx': tx}, f)

    return web.json_response({'cpu': cpu, 'mem': mem, 'rx_kbs': rx_s, 'tx_kbs': tx_s})

async def handle_snapshot(request):
    cam = request.match_info['cam']
    url = f'http://localhost:1984/api/frame.jpeg?src={cam}'
    async with aiohttp.ClientSession() as session:
        async with session.get(url) as resp:
            if resp.status == 200:
                data = await resp.read()
                return web.Response(body=data, content_type='image/jpeg')
            return web.Response(status=resp.status)

async def ptz_watchdog(app):
    """Periodically check PTZ cameras. If one comes back online, restore its position."""
    cam_online = {}
    await asyncio.sleep(30)  # initial delay
    while True:
        for cam_id, conf in CAMERAS.items():
            try:
                ptz, profile = await asyncio.get_event_loop().run_in_executor(None, get_ptz, cam_id)
                was_offline = cam_online.get(cam_id) == False
                cam_online[cam_id] = True
                if was_offline:
                    presets = load_presets()
                    key = f'{cam_id}_last'
                    if key in presets:
                        p = presets[key]
                        def do_restore(ptz=ptz, profile=profile, p=p):
                            req = ptz.create_type('AbsoluteMove')
                            req.ProfileToken = profile.token
                            req.Position = {'PanTilt': {'x': p['pan'], 'y': p['tilt']}}
                            ptz.AbsoluteMove(req)
                        await asyncio.get_event_loop().run_in_executor(None, do_restore)
            except:
                cam_online[cam_id] = False
        await asyncio.sleep(15)

async def start_watchdog(app):
    app['watchdog'] = asyncio.create_task(ptz_watchdog(app))

async def stop_watchdog(app):
    app['watchdog'].cancel()
    try:
        await app['watchdog']
    except asyncio.CancelledError:
        pass

async def ws_proxy(request):
    src = request.query.get('src', '')
    ws_client = web.WebSocketResponse()
    await ws_client.prepare(request)
    upstream_url = f'ws://localhost:1984/api/ws?src={src}'
    session = aiohttp.ClientSession()
    try:
        ws_upstream = await session.ws_connect(upstream_url)
        async def forward_to_client():
            async for msg in ws_upstream:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    await ws_client.send_str(msg.data)
                elif msg.type == aiohttp.WSMsgType.BINARY:
                    await ws_client.send_bytes(msg.data)
                elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.ERROR):
                    break
        async def forward_to_upstream():
            async for msg in ws_client:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    await ws_upstream.send_str(msg.data)
                elif msg.type == aiohttp.WSMsgType.BINARY:
                    await ws_upstream.send_bytes(msg.data)
                elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.ERROR):
                    break
        await asyncio.gather(forward_to_client(), forward_to_upstream())
    finally:
        await session.close()
        await ws_client.close()
    return ws_client

app = web.Application()
app.on_startup.append(start_watchdog)
app.on_cleanup.append(stop_watchdog)
app.router.add_get('/stats', handle_stats)
app.router.add_get('/ptz', handle_ptz)
app.router.add_get('/snap/{cam}', handle_snapshot)
app.router.add_get('/ws', ws_proxy)
app.router.add_static('/', '/opt/frigate', show_index=False)

if __name__ == '__main__':
    web.run_app(app, host='127.0.0.1', port=8080, print=None)
