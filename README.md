# CCTV Kiosk z go2rtc i sterowaniem PTZ

Lekki setup dedykowanego komputera CCTV: podglad live na monitorze HDMI w siatce 2x2
z plynnym obrazem H264 (MSE), sterowanie kamerami PTZ z klawiatury numerycznej,
automatyczne przywracanie pozycji kamer po restarcie.

**Bez Dockera, bez Frigate, bez transkodowania.** Jeden binary Go (go2rtc)
przekazuje H264 z kamer do przegladarki — dekodowanie sprzetowe po stronie GPU.

## Porownanie z setupem Frigate

| Cecha | Frigate + JPEG | go2rtc + MSE |
|-------|---------------|--------------|
| CPU idle (1 kamera) | ~45-55% | ~22% |
| RAM | ~20% | ~9% |
| FPS na ekranie | ~2 (JPEG refresh) | 15 (natywny H264) |
| Docker | tak | nie |
| Nagrywanie | tak (Frigate) | nie (wymaga ffmpeg) |
| Detekcja ruchu/AI | tak (Frigate) | nie |
| Zlozonosc | wysoka | niska |

Wybierz Frigate jesli potrzebujesz nagrywania lub detekcji.
Wybierz go2rtc jesli wystarczy podglad live.

## Wymagania

- Debian 12 (bookworm), czysta instalacja
- Intel Alder Lake-N (N100/N150/N200) lub inny CPU z GPU Intel
- Monitor HDMI
- Kamery IP z RTSP (testowane: TP-Link Tapo C200/C210)
- Klawiatura numeryczna USB

## Architektura

```
Kamery RTSP ──> go2rtc (:1984 API, :8554 RTSP)
                   |
                   | WebSocket / MSE (H264 passthrough)
                   |
              go2rtc stream.html (w iframe)
                   |
              cctv.html ──> stats-server.py (:8080)
                               |       |       |
                            /stats  /ptz    /snap
                               |
              Chromium kiosk (user cctv, tty1)
```

PTZ: numpad -> cctv.html -> stats-server.py -> ONVIF -> kamera

## Sterowanie (klawiatura numeryczna)

| Klawisz       | Akcja                                     |
|---------------|-------------------------------------------|
| 8 / strzalka  | tilt gora (przytrzymaj)                   |
| 2 / strzalka  | tilt dol (przytrzymaj)                    |
| 4 / strzalka  | pan lewo (przytrzymaj)                    |
| 6 / strzalka  | pan prawo (przytrzymaj)                   |
| 5             | wroc do ostatniej zapisanej pozycji       |
| +             | nastepna kamera                           |
| -             | poprzednia kamera                         |
| Enter / Space | cyklicznie: siatka -> cam1 -> ... -> cam4 |
| 0 / Esc       | siatka 2x2                                |

PTZ dziala tylko w widoku fullscreen danej kamery.
Pozycja kamery zapisuje sie automatycznie po kazdym ruchu.

## Instalacja krok po kroku

### 1. Kernel i firmware (Alder Lake-N)

Kernel 6.1 z Debiana 12 nie obsluguje GPU Intel Alder Lake-N.

```bash
echo "deb http://deb.debian.org/debian bookworm-backports main non-free-firmware" \
  | sudo tee /etc/apt/sources.list.d/backports.list
sudo apt-get update
sudo apt-get install -y -t bookworm-backports linux-image-amd64 firmware-misc-nonfree
```

### 2. Xorg — modesetting driver

```bash
sudo mkdir -p /etc/X11/xorg.conf.d
sudo cp xorg/20-intel.conf /etc/X11/xorg.conf.d/
```

### 3. Pakiety systemowe

```bash
sudo apt-get install -y \
  xorg openbox chromium unclutter xdotool \
  python3-pip python3-aiohttp
sudo pip3 install --break-system-packages onvif-zeep
sudo ln -sf /usr/local/lib/python3.11/site-packages/wsdl \
            /usr/local/lib/python3.11/dist-packages/wsdl
```

### 4. go2rtc

```bash
wget -q https://github.com/AlexxIT/go2rtc/releases/download/v1.9.10/go2rtc_linux_amd64 \
  -O /tmp/go2rtc
sudo mv /tmp/go2rtc /usr/local/bin/go2rtc
sudo chmod +x /usr/local/bin/go2rtc
```

### 5. Katalog aplikacji

```bash
sudo mkdir -p /opt/frigate
cp go2rtc.yaml cctv.html stats-server.py ptz.py ptz-restore.sh /opt/frigate/
chmod +x /opt/frigate/ptz.py /opt/frigate/ptz-restore.sh
```

Uwaga: katalog nazywa sie `/opt/frigate` z przyczyn historycznych.
Mozna zmienic na `/opt/cctv` — wtedy zaktualizuj sciezki w serwisach.

### 6. User cctv

```bash
sudo useradd -m -s /bin/bash cctv
sudo mkdir -p /home/cctv/.config/openbox
sudo cp cctv-user/openbox-autostart /home/cctv/.config/openbox/autostart
sudo cp cctv-user/.bash_profile /home/cctv/.bash_profile
sudo cp cctv-user/.xinitrc /home/cctv/.xinitrc
sudo chown -R cctv:cctv /home/cctv
```

### 7. Autologin na tty1

```bash
sudo mkdir -p /etc/systemd/system/getty@tty1.service.d
sudo cp systemd/getty-autologin.conf \
  /etc/systemd/system/getty@tty1.service.d/override.conf
```

### 8. Serwisy systemd

```bash
sudo cp systemd/go2rtc.service /etc/systemd/system/
sudo cp systemd/cctv-dashboard.service /etc/systemd/system/
sudo cp systemd/ptz-restore.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable go2rtc cctv-dashboard ptz-restore
```

### 9. Reboot

```bash
sudo reboot
```

## Konfiguracja kamer

### go2rtc.yaml — dodanie kamer

```yaml
streams:
  tapo_1:
    - "rtsp://user:pass@10.32.0.101/stream2"
  tapo_2:
    - "rtsp://user:pass@10.32.0.102/stream2"
  tapo_3:
    - "rtsp://user:pass@10.32.0.103/stream2"
  tapo_4:
    - "rtsp://user:pass@10.32.0.104/stream2"
```

Uzywamy stream2 (720p) — wystarczy do siatki 2x2, mniejszy CPU.
Stream1 (1080p) mozna dodac jesli potrzeba lepszej jakosci w fullscreen.

### stats-server.py — dodanie kamer PTZ

```python
CAMERAS = {
    'tapo_1': {'ip': '10.32.0.101', 'port': 2020, 'user': 'admin', 'pass': 'pass'},
    'tapo_2': {'ip': '10.32.0.102', 'port': 2020, 'user': 'admin', 'pass': 'pass'},
    # ...
}
```

### cctv.html — dodanie kamer do siatki

W HTML: dodaj iframe z `src="http://localhost:1984/stream.html?src=tapo_N&mode=mse"`
W JS: dodaj kamere do tablicy `cameras`

### Odwrocony montaz (sufit)

Uzyj opcji "Flip" w ustawieniach kamery (aplikacja Tapo).

## Pliki

| Plik              | Rola                                              |
|-------------------|---------------------------------------------------|
| go2rtc.yaml       | Konfiguracja go2rtc (streamy kamer)                |
| cctv.html         | Frontend: siatka 2x2, iframe go2rtc, numpad       |
| stats-server.py   | Dashboard: statystyki, PTZ, watchdog, snapshot     |
| ptz.py            | CLI do sterowania PTZ (debug)                      |
| ptz-restore.sh    | Przywracanie pozycji kamer po boot                 |
| ptz-presets.json   | Zapisane pozycje kamer (auto-generowane)           |

| Serwis systemd         | Rola                                         |
|------------------------|----------------------------------------------|
| go2rtc.service         | Streamer RTSP/MSE na :1984 i :8554           |
| cctv-dashboard.service | stats-server.py na :8080                     |
| ptz-restore.service    | Jednorazowe przywrocenie pozycji po boot     |
| getty@tty1 override    | Autologin usera cctv                         |

## Automatyczne przywracanie pozycji kamer

Trzy mechanizmy:

1. **Po kazdym ruchu PTZ** — stats-server zapisuje pozycje do ptz-presets.json
2. **Po reboot systemu** — ptz-restore.service wysyla kamery na zapisana pozycje
3. **Watchdog** — stats-server co 15s sprawdza kamery; jesli kamera wrocila
   po zaniku pradu, automatycznie przywraca jej pozycje

## Znane problemy (gotchas)

1. **Kernel 6.1 nie obsluguje Alder Lake-N GPU** — kernel z backports (6.12+)
   + firmware-misc-nonfree.

2. **Xorg fallback 800x600** — wymaga modesetting w xorg.conf.d.

3. **MESA warning 0x46d4** — Chromium loguje ostrzezenie ale MSE dziala.

4. **Chromium przywraca sesje** — przy zmianie URL usunac ~/.config/chromium.

5. **onvif-zeep WSDL** — wymaga symlinku site-packages -> dist-packages.

6. **iframe kradnie focus** — rozwiazane: pointer-events:none + tabindex=-1
   + window event listeners w capture phase.

7. **go2rtc player widoczny w fullscreen** — kontrolki go2rtc stream.html
   sa widoczne na gorze iframe. Nie przeszkadza w uzyciu, znikaja po chwili.

## Opcjonalne: nagrywanie bez Frigate

go2rtc nie nagrywa, ale mozna dodac prosty skrypt ffmpeg:

```bash
ffmpeg -rtsp_transport tcp -i rtsp://localhost:8554/tapo_1 \
  -c copy -f segment -segment_time 3600 \
  -strftime 1 /storage/tapo_1_%Y%m%d_%H%M%S.mp4
```

To kopiuje H264 bez transkodowania (zero CPU). Mozna opakow w systemd service
z logrotate na starsze pliki.
