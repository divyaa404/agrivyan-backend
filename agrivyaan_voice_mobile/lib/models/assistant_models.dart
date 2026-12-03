import 'package:flutter/material.dart';

enum AssistantLanguage {
  hindi('hi-IN', 'हिंदी', 'Hindi'),
  hinglish('hinglish', 'Hinglish', 'Hinglish'),
  english('en-IN', 'English', 'English');

  const AssistantLanguage(this.apiCode, this.shortLabel, this.englishLabel);

  final String apiCode;
  final String shortLabel;
  final String englishLabel;

  static AssistantLanguage fromApiCode(String? code) {
    return AssistantLanguage.values.firstWhere(
      (lang) => lang.apiCode == code,
      orElse: () => AssistantLanguage.hindi,
    );
  }
}

enum VoiceFlowState {
  idle('Idle', 'Tap the mic and speak', Icons.mic_none_rounded),
  recording('Recording', 'Listening to your voice...', Icons.graphic_eq_rounded),
  processing('Processing', 'Understanding your request...', Icons.hourglass_top_rounded),
  waitingForConfirmation(
    'Waiting for confirmation',
    'Say Yes or No to confirm booking',
    Icons.help_outline_rounded,
  ),
  executingAction('Executing action', 'Updating your farm records...', Icons.sync_rounded),
  completed('Completed', 'Ready for next command', Icons.check_circle_outline_rounded),
  error('Error', 'Something went wrong', Icons.error_outline_rounded);

  const VoiceFlowState(this.label, this.hint, this.icon);

  final String label;
  final String hint;
  final IconData icon;
}

class ChatMessage {
  ChatMessage({
    required this.id,
    required this.isUser,
    required this.text,
    required this.timestamp,
    this.intent,
    this.action,
    this.actionResult,
    this.audioBase64,
    this.audioFormat,
    this.needsConfirmation = false,
  });

  final String id;
  final bool isUser;
  final String text;
  final DateTime timestamp;
  final String? intent;
  final String? action;
  final Map<String, dynamic>? actionResult;
  final String? audioBase64;
  final String? audioFormat;
  final bool needsConfirmation;

  bool get hasAudio => audioBase64 != null && audioBase64!.isNotEmpty;
}

class AssistantResponseModel {
  AssistantResponseModel({
    required this.sessionId,
    required this.intent,
    required this.state,
    required this.action,
    required this.responseText,
    required this.language,
    required this.needsConfirmation,
    required this.context,
    required this.suggestions,
    this.transcript,
    this.actionResult,
    this.audioBase64,
    this.audioFormat,
    this.ttsError,
  });

  final String sessionId;
  final String? transcript;
  final String intent;
  final String state;
  final String action;
  final Map<String, dynamic>? actionResult;
  final String responseText;
  final String language;
  final bool needsConfirmation;
  final String? audioBase64;
  final String? audioFormat;
  final String? ttsError;
  final Map<String, dynamic> context;
  final List<String> suggestions;

  factory AssistantResponseModel.fromJson(Map<String, dynamic> json) {
    final rawSuggestions = json['suggestions'] as List<dynamic>? ?? const [];
    return AssistantResponseModel(
      sessionId: (json['session_id'] ?? 'default').toString(),
      transcript: json['transcript']?.toString(),
      intent: (json['intent'] ?? 'UNKNOWN').toString(),
      state: (json['state'] ?? 'completed').toString(),
      action: (json['action'] ?? 'none').toString(),
      actionResult: json['action_result'] is Map<String, dynamic>
          ? json['action_result'] as Map<String, dynamic>
          : null,
      responseText:
          (json['response_text'] ?? json['response'] ?? '').toString(),
      language: (json['language'] ?? 'hi-IN').toString(),
      needsConfirmation: json['needs_confirmation'] == true,
      audioBase64: json['audio_base64']?.toString(),
      audioFormat: json['audio_format']?.toString(),
      ttsError: json['tts_error']?.toString(),
      context: json['context'] is Map<String, dynamic>
          ? json['context'] as Map<String, dynamic>
          : const {},
      suggestions: rawSuggestions.map((e) => e.toString()).toList(),
    );
  }
}

class FieldModel {
  FieldModel({
    required this.id,
    required this.name,
    required this.sizeAcres,
    required this.cropType,
    required this.location,
  });

  final int id;
  final String name;
  final double sizeAcres;
  final String cropType;
  final String location;

  factory FieldModel.fromJson(Map<String, dynamic> json) {
    return FieldModel(
      id: (json['id'] as num).toInt(),
      name: (json['name'] ?? '').toString(),
      sizeAcres: (json['size_acres'] as num).toDouble(),
      cropType: (json['crop_type'] ?? '').toString(),
      location: (json['location'] ?? '').toString(),
    );
  }
}

class BookingModel {
  BookingModel({
    required this.id,
    required this.bookingCode,
    required this.fieldName,
    required this.fieldSizeAcres,
    required this.scheduledDate,
    required this.scheduledTime,
    required this.status,
    required this.isSimulated,
  });

  final int id;
  final String bookingCode;
  final String fieldName;
  final double fieldSizeAcres;
  final String scheduledDate;
  final String scheduledTime;
  final String status;
  final bool isSimulated;

  factory BookingModel.fromJson(Map<String, dynamic> json) {
    return BookingModel(
      id: (json['id'] as num).toInt(),
      bookingCode: (json['booking_code'] ?? '').toString(),
      fieldName: (json['field_name'] ?? '').toString(),
      fieldSizeAcres: (json['field_size_acres'] as num).toDouble(),
      scheduledDate: (json['scheduled_date'] ?? '').toString(),
      scheduledTime: (json['scheduled_time'] ?? '').toString(),
      status: (json['status'] ?? '').toString(),
      isSimulated: json['is_simulated'] == true,
    );
  }
}
