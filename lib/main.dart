// Flow: pick video -> upload -> wait for FFmpeg -> stream HLS or DASH.
import 'dart:io';

import 'package:dio/dio.dart';
import 'package:material_ui/material_ui.dart';
import 'package:image_picker/image_picker.dart';
import 'package:video_player/video_player.dart';

const baseUrl = 'http://<COMPUTER_LAN_IP>:8000';

void main() {
  runApp(
    const MaterialApp(home: VideoPage(), debugShowCheckedModeBanner: false),
  );
}

class VideoPage extends StatefulWidget {
  const new({super.key});

  @override
  State<VideoPage> createState() => _VideoPageState();
}

class _VideoPageState extends State<VideoPage> {
  final dio = Dio(BaseOptions(baseUrl: baseUrl));
  VideoPlayerController? player;
  String? videoId;
  String message = 'Pick a video to upload';
  double? progress; // upload progress , 0..1
  String quality = 'Auto';
  bool busy = false;

  // 1. UPLOAD
  Future<void> pickAndUpload() async {
    final file = await ImagePicker().pickVideo(source: ImageSource.gallery);
    if (file == null) return;
    setState(() {
      busy = true;
      message = 'Uploading...';
    });
    try {
      // Multipart upload streams the file from disk.
      final res = await dio.post(
        '/videos',
        data: FormData.fromMap({
          'file': await MultipartFile.fromFile(file.path, filename: file.name),
        }),
        onSendProgress: (sent, total) {
          if (mounted && total > 0) setState(() => progress = sent / total);
        },
      );
      await waitForProcessing(res.data['id']);
    } on DioException catch (e) {
      if (mounted) setState(() => message = 'Network error: ${e.message}');
    } finally {
      if (mounted) {
        setState(() {
          busy = false;
          progress = null;
        });
      }
    }
  }

  // 2. PROCESSING: encoding is slow, so poll until the server is done.
  Future<void> waitForProcessing(String id) async {
    while (mounted) {
      setState(() {
        progress = null;
        message = 'Processing ...';
      });
      final status = (await dio.get('/videos/$id')).data['status'];
      if (!mounted) return;
      if (status == 'failed') {
        setState(() => message = 'Processing failed (check server logs)');
        return;
      }
      if (status == 'ready') {
        videoId = id;
        await play('Auto');
        return;
      }
      await Future.delayed(const Duration(seconds: 2));
    }
  }
  // 3. PLAYBACK
  // Auto = the master playlist: the NATIVE player (ExoPlayer / AVPlayer)
  // measures bandwidth and switches quality itself. That is adaptive bitrate.
  // 360p/480p/720p = open that quality's playlist directly (manual selection).

  Future<void> play(String choice) async {
    final dash = choice == 'DASH';
    final path = switch (choice) {
      'Auto' => 'hls/master.m3u8',
      'DASH' => 'dash/manifest.mpd',
      _ => 'hls/$choice/index.m3u8',
    };
    final old = player;
    final position = old?.value.position ?? Duration.zero;
    final next = VideoPlayerController.networkUrl(
      Uri.parse('$baseUrl/media/$videoId/$path'),
      formatHint: dash ? VideoFormat.dash : VideoFormat.hls,
    );
    try {
      await next.initialize();
      // Resume where we were (but start new uploads from zero).
      if (message == 'Ready') await next.seekTo(position);
      await next.play();
    } catch (e) {
      await next.dispose();
      if (mounted) setState(() => message = 'Playback error: $e');
      return;
    }
    if (!mounted) return next.dispose();
    setState(() {
      player = next;
      quality = choice;
      message = 'Ready';
    });
    // Dispose the old one after the UI has stopped using it.
    WidgetsBinding.instance.addPostFrameCallback((_) => old?.dispose());
  }

  @override
  void dispose() {
    player?.dispose(); // frees the hardware decoder
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = player;
    return Scaffold(
      appBar: AppBar(title: const Text('Video Streaming Lab')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (p != null) ...[
            AspectRatio(
              aspectRatio: p.value.aspectRatio,
              child: VideoPlayer(p),
            ),
            VideoProgressIndicator(p, key: ObjectKey(p), allowScrubbing: true),
            // Rebuilds the icon whenever the player state changes.
            ValueListenableBuilder(
              valueListenable: p,
              builder: (_, value, _) => IconButton(
                icon: Icon(value.isPlaying ? Icons.pause : Icons.play_arrow),
                onPressed: () => value.isPlaying ? p.pause() : p.play(),
              ),
            ),
            Wrap(
              spacing: 8,
              children: [
                // AVPlayer on iOS cannot play DASH, so only offer it on Android.
                for (final q in [
                  'Auto',
                  '360p',
                  '480p',
                  '720p',
                  if (Platform.isAndroid) 'DASH',
                ])
                  ChoiceChip(
                    label: Text(q),
                    selected: q == quality,
                    onSelected: (_) => play(q),
                  ),
              ],
            ),
          ],
          const SizedBox(height: 16),
          Text(message),
          if (busy) LinearProgressIndicator(value: progress),
          const SizedBox(height: 16),
          FilledButton(
            onPressed: busy ? null : pickAndUpload,
            child: const Text('Upload video'),
          ),
        ],
      ),
    );
  }
}
