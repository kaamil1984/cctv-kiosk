#!/usr/bin/env python3
"""PTZ control for Tapo cameras via ONVIF.

Usage:
  ptz.py status                  - show current position
  ptz.py move <pan> <tilt>       - relative move (-1.0 to 1.0)
  ptz.py goto <pan> <tilt>       - absolute move (0.0 to 1.0)
  ptz.py preset save <name>      - save current position as preset
  ptz.py preset goto <name>      - go to saved preset
  ptz.py preset list             - list presets
  ptz.py home                    - go to preset "home" (auto-position after boot)
"""

import sys, json, os
from onvif import ONVIFCamera

CAM_IP = '10.32.0.217'
CAM_PORT = 2020
CAM_USER = 'abba-nvr'
CAM_PASS = 'abba-nvr!'
PRESETS_FILE = '/opt/frigate/ptz-presets.json'

def get_ptz():
    cam = ONVIFCamera(CAM_IP, CAM_PORT, CAM_USER, CAM_PASS)
    media = cam.create_media_service()
    ptz = cam.create_ptz_service()
    profile = media.GetProfiles()[0]
    return ptz, profile

def load_presets():
    try:
        with open(PRESETS_FILE) as f:
            return json.load(f)
    except:
        return {}

def save_presets(presets):
    with open(PRESETS_FILE, 'w') as f:
        json.dump(presets, f, indent=2)

def get_status():
    ptz, profile = get_ptz()
    status = ptz.GetStatus({'ProfileToken': profile.token})
    pos = status.Position
    print(f"Pan:  {pos.PanTilt.x:.4f}")
    print(f"Tilt: {pos.PanTilt.y:.4f}")
    if hasattr(pos, 'Zoom') and pos.Zoom:
        print(f"Zoom: {pos.Zoom.x:.4f}")
    return pos

def absolute_move(pan, tilt):
    ptz, profile = get_ptz()
    req = ptz.create_type('AbsoluteMove')
    req.ProfileToken = profile.token
    req.Position = {'PanTilt': {'x': pan, 'y': tilt}}
    ptz.AbsoluteMove(req)
    print(f"Moving to pan={pan}, tilt={tilt}")

def relative_move(pan, tilt):
    ptz, profile = get_ptz()
    req = ptz.create_type('RelativeMove')
    req.ProfileToken = profile.token
    req.Translation = {'PanTilt': {'x': pan, 'y': tilt}}
    ptz.RelativeMove(req)
    print(f"Relative move pan={pan}, tilt={tilt}")

def preset_save(name):
    pos = get_status()
    presets = load_presets()
    presets[name] = {'pan': pos.PanTilt.x, 'tilt': pos.PanTilt.y}
    save_presets(presets)
    print(f"Preset '{name}' saved: pan={pos.PanTilt.x:.4f}, tilt={pos.PanTilt.y:.4f}")

def preset_goto(name):
    presets = load_presets()
    if name not in presets:
        print(f"Preset '{name}' not found. Available: {', '.join(presets.keys())}")
        sys.exit(1)
    p = presets[name]
    absolute_move(p['pan'], p['tilt'])
    print(f"Going to preset '{name}'")

def preset_list():
    presets = load_presets()
    if not presets:
        print("No presets saved.")
        return
    for name, pos in presets.items():
        print(f"  {name}: pan={pos['pan']:.4f}, tilt={pos['tilt']:.4f}")

if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    cmd = sys.argv[1]

    if cmd == 'status':
        get_status()
    elif cmd == 'move' and len(sys.argv) == 4:
        relative_move(float(sys.argv[2]), float(sys.argv[3]))
    elif cmd == 'goto' and len(sys.argv) == 4:
        absolute_move(float(sys.argv[2]), float(sys.argv[3]))
    elif cmd == 'preset':
        if len(sys.argv) < 3:
            print("Usage: ptz.py preset [save|goto|list] [name]")
            sys.exit(1)
        subcmd = sys.argv[2]
        if subcmd == 'save' and len(sys.argv) == 4:
            preset_save(sys.argv[3])
        elif subcmd == 'goto' and len(sys.argv) == 4:
            preset_goto(sys.argv[3])
        elif subcmd == 'list':
            preset_list()
        else:
            print("Usage: ptz.py preset [save|goto|list] [name]")
    elif cmd == 'home':
        preset_goto('home')
    else:
        print(__doc__)
        sys.exit(1)
