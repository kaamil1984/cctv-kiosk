#!/bin/bash
# Wait for dashboard to be up, then restore camera positions
PRESETS="/opt/frigate/ptz-presets.json"
sleep 20

for i in $(seq 1 10); do
    curl -sf http://localhost:8080/stats > /dev/null && break
    sleep 5
done

if [ -f "$PRESETS" ]; then
    for cam in $(python3 -c "import json; d=json.load(open('$PRESETS')); print(' '.join(set(k.rsplit('_',1)[0] for k in d if k.endswith('_last'))))"); do
        curl -sf "http://localhost:8080/ptz?cam=${cam}&action=home" && echo "Restored ${cam}"
    done
fi
