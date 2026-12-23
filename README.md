# Video Streaming

A Flutter app and FastAPI backend for uploading a video, transcoding it into multiple qualities, and streaming it with HLS or MPEG-DASH.

## Features

- Pick and upload a video from a device gallery.
- Transcode to 360p, 480p, and 720p with FFmpeg.
- Stream HLS with automatic quality selection or choose a quality manually.
- Stream MPEG-DASH on Android.
- Show upload progress and wait for server-side processing.

## Requirements

- Flutter SDK and a connected mobile device or emulator.
- Python 3.10 or newer.
- FFmpeg with `ffmpeg` and `ffprobe` available on `PATH`.
- The phone/emulator and backend computer must be able to reach each other over the network.


## Run the backend

From the project root, install the Python packages:

```shell
cd video_server
python -m pip install fastapi uvicorn python-multipart
```

Start the API from the `video_server` directory. This is important because uploaded files and generated media are stored relative to the backend's working directory.

```shell
python -m uvicorn server:app --host 0.0.0.0 --port 8000 --reload
```

## Run the Flutter app

In a second terminal, from the project root:

```shell
flutter pub get
flutter run
```

Set `baseUrl` in [`lib/main.dart`](lib/main.dart) to the backend computer's LAN IP address:

```dart
const baseUrl = 'http://<COMPUTER_LAN_IP>:8000';
```

Use the computer's LAN IP for a physical phone; `localhost` on the phone refers to the phone itself. For an Android emulator, use the emulator's host-access address (commonly `10.0.2.2`). Keep the device and computer on a network that permits connections to port `8000`.

## How it works

1. The app uploads the selected file as multipart form data to `POST /videos`.
2. The backend returns a video ID and transcodes the video in a background task.
3. The app polls `GET /videos/{id}` until processing is ready.
4. The player streams the HLS master playlist or a selected quality. On Android, it can also stream the DASH manifest.

Generated media is stored under `video_server/media/`.

## API endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/videos` | Upload a video; expects multipart field `file` |
| `GET` | `/videos/{id}` | Check processing status |
| `GET` | `/media/{id}/...` | Serve generated playlists, manifests, and segments |
