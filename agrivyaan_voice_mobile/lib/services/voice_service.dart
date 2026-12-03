import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:audioplayers/audioplayers.dart';
import 'package:path_provider/path_provider.dart';
import 'package:permission_handler/permission_handler.dart';
import 'package:record/record.dart';

class VoiceException implements Exception {
  VoiceException(this.message, {this.isPermissionPermanentlyDenied = false});

  final String message;
  final bool isPermissionPermanentlyDenied;

  @override
  String toString() => message;
}

class VoiceService {
  final AudioRecorder _recorder = AudioRecorder();
  final AudioPlayer _player = AudioPlayer();

  bool _isRecording = false;
  String? _currentRecordingPath;

  bool get isRecording => _isRecording;

  Stream<PlayerState> get playerStateStream => _player.onPlayerStateChanged;

  Future<bool> ensureMicrophonePermission() async {
    var status = await Permission.microphone.status;
    if (status.isGranted) {
      return true;
    }

    status = await Permission.microphone.request();
    if (status.isGranted) {
      return true;
    }

    if (status.isPermanentlyDenied) {
      throw VoiceException(
        'Microphone permission is permanently denied. Please allow microphone access in Android Settings.',
        isPermissionPermanentlyDenied: true,
      );
    }

    throw VoiceException(
      'Microphone permission is needed to listen to your voice.',
    );
  }

  Future<void> startRecording() async {
    await ensureMicrophonePermission();

    final hasRecorderPerm = await _recorder.hasPermission();
    if (!hasRecorderPerm) {
      throw VoiceException('Unable to access microphone.');
    }

    await stopPlayback();

    final tempDir = await getTemporaryDirectory();
    final fileName = 'farmer_voice_${DateTime.now().millisecondsSinceEpoch}.m4a';
    final path = '${tempDir.path}/$fileName';

    try {
      await _recorder.start(
        const RecordConfig(
          encoder: AudioEncoder.aacLc,
          sampleRate: 16000,
          bitRate: 64000,
          numChannels: 1,
        ),
        path: path,
      );
      _currentRecordingPath = path;
      _isRecording = true;
    } catch (e) {
      _isRecording = false;
      throw VoiceException('Could not start microphone recording: $e');
    }
  }

  Future<File> stopRecording() async {
    if (!_isRecording) {
      throw VoiceException('No active recording found.');
    }
    try {
      final path = await _recorder.stop().timeout(
        const Duration(seconds: 5),
        onTimeout: () => _currentRecordingPath,
      );
      _isRecording = false;
      final finalPath = path ?? _currentRecordingPath;
      if (finalPath == null) {
        throw VoiceException('Recording file was not created.');
      }
      final file = File(finalPath);
      if (!await file.exists() || await file.length() < 100) {
        throw VoiceException(
          'Recording was too short. Please press the mic and speak clearly.',
        );
      }
      return file;
    } catch (e) {
      _isRecording = false;
      if (e is VoiceException) rethrow;
      throw VoiceException('Could not save voice recording: $e');
    }
  }

  Future<void> cancelRecording() async {
    if (_isRecording) {
      try {
        await _recorder.cancel();
      } catch (_) {}
      _isRecording = false;
    }
  }

  Future<void> playBase64Audio(
    String base64Audio, {
    String format = 'wav',
  }) async {
    try {
      await _player.stop();
      final bytes = base64Decode(base64Audio);
      final tempDir = await getTemporaryDirectory();
      final file = File(
        '${tempDir.path}/assistant_reply_${DateTime.now().millisecondsSinceEpoch}.$format',
      );
      await file.writeAsBytes(bytes, flush: true);
      await _player.play(DeviceFileSource(file.path));
    } catch (e) {
      throw VoiceException('Could not play voice reply: $e');
    }
  }

  Future<void> stopPlayback() async {
    try {
      await _player.stop();
    } catch (_) {}
  }

  Future<void> dispose() async {
    await cancelRecording();
    await _recorder.dispose();
    await _player.dispose();
  }
}
