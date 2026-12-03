import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import '../models/assistant_models.dart';

class ApiException implements Exception {
  ApiException(this.message, {this.statusCode});

  final String message;
  final int? statusCode;

  @override
  String toString() => message;
}

class ApiService {
  static const String defaultEmulatorUrl = 'http://10.0.2.2:8000';
  static const String _prefsUrlKey = 'agrivyaan_backend_url';
  static const String _prefsLangKey = 'agrivyaan_language';

  String _baseUrl = defaultEmulatorUrl;

  String get baseUrl => _baseUrl;

  Future<void> loadSettings() async {
    final prefs = await SharedPreferences.getInstance();
    final savedUrl = prefs.getString(_prefsUrlKey);
    if (savedUrl != null && savedUrl.trim().isNotEmpty) {
      _baseUrl = _normalizeUrl(savedUrl);
    }
  }

  Future<void> setBaseUrl(String rawUrl) async {
    final normalized = _normalizeUrl(rawUrl);
    _baseUrl = normalized;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_prefsUrlKey, normalized);
  }

  Future<AssistantLanguage> loadLanguage() async {
    final prefs = await SharedPreferences.getInstance();
    return AssistantLanguage.fromApiCode(prefs.getString(_prefsLangKey));
  }

  Future<void> saveLanguage(AssistantLanguage language) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_prefsLangKey, language.apiCode);
  }

  String _normalizeUrl(String url) {
    var trimmed = url.trim();
    if (!trimmed.startsWith('http://') && !trimmed.startsWith('https://')) {
      trimmed = 'http://$trimmed';
    }
    while (trimmed.endsWith('/')) {
      trimmed = trimmed.substring(0, trimmed.length - 1);
    }
    return trimmed;
  }

  Uri _uri(String path) => Uri.parse('$_baseUrl$path');

  Future<Map<String, dynamic>> checkHealth() async {
    try {
      final resp = await http
          .get(_uri('/health'))
          .timeout(const Duration(seconds: 6));
      if (resp.statusCode >= 400) {
        throw ApiException(
          'Server responded with status ${resp.statusCode}.',
          statusCode: resp.statusCode,
        );
      }
      return jsonDecode(resp.body) as Map<String, dynamic>;
    } on TimeoutException {
      throw ApiException(
        'Cannot reach the server at $_baseUrl (timed out). Check that the backend is running.',
      );
    } on SocketException {
      throw ApiException(
        'Unable to connect to $_baseUrl. Make sure the FastAPI server is running and your phone/emulator can reach it.',
      );
    } catch (e) {
      if (e is ApiException) rethrow;
      throw ApiException('Connection error: $e');
    }
  }

  Future<AssistantResponseModel> sendVoiceCommand({
    required File audioFile,
    required String language,
    required String sessionId,
  }) async {
    try {
      final request = http.MultipartRequest('POST', _uri('/voice'));
      request.fields['language'] = language;
      request.fields['session_id'] = sessionId;
      request.fields['generate_audio'] = 'true';
      request.files.add(
        await http.MultipartFile.fromPath('file', audioFile.path),
      );

      final streamed = await request.send().timeout(const Duration(seconds: 40));
      final resp = await http.Response.fromStream(streamed);
      return _parseAssistantResponse(resp);
    } on TimeoutException {
      throw ApiException(
        'Voice processing took too long. Please check your internet and server connection.',
      );
    } on SocketException {
      throw ApiException(
        'Server unavailable at $_baseUrl. Please start the backend or update the Backend URL in Settings.',
      );
    } catch (e) {
      if (e is ApiException) rethrow;
      throw ApiException('Could not send voice recording: $e');
    }
  }

  Future<AssistantResponseModel> sendTextCommand({
    required String text,
    required String language,
    required String sessionId,
    bool generateAudio = true,
  }) async {
    try {
      final resp = await http
          .post(
            _uri('/command'),
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({
              'text': text,
              'language': language,
              'session_id': sessionId,
              'generate_audio': generateAudio,
            }),
          )
          .timeout(const Duration(seconds: 30));
      return _parseAssistantResponse(resp);
    } on TimeoutException {
      throw ApiException('Server took too long to reply. Please try again.');
    } on SocketException {
      throw ApiException(
        'Server unavailable at $_baseUrl. Please check the Backend URL in Settings.',
      );
    } catch (e) {
      if (e is ApiException) rethrow;
      throw ApiException('Could not send message: $e');
    }
  }

  Future<void> resetConversation(String sessionId) async {
    try {
      await http
          .post(
            _uri('/conversation/reset'),
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({'session_id': sessionId}),
          )
          .timeout(const Duration(seconds: 6));
    } catch (_) {
      // Safe best-effort reset when clearing local chat
    }
  }

  Future<List<FieldModel>> getFields() async {
    try {
      final resp = await http
          .get(_uri('/fields'))
          .timeout(const Duration(seconds: 8));
      if (resp.statusCode >= 400) {
        throw ApiException('Failed to load fields (${resp.statusCode}).');
      }
      final list = jsonDecode(resp.body) as List<dynamic>;
      return list
          .map((item) => FieldModel.fromJson(item as Map<String, dynamic>))
          .toList();
    } on SocketException {
      throw ApiException('Server unavailable at $_baseUrl.');
    }
  }

  Future<List<BookingModel>> getBookings() async {
    try {
      final resp = await http
          .get(_uri('/bookings'))
          .timeout(const Duration(seconds: 8));
      if (resp.statusCode >= 400) {
        throw ApiException('Failed to load bookings (${resp.statusCode}).');
      }
      final list = jsonDecode(resp.body) as List<dynamic>;
      return list
          .map((item) => BookingModel.fromJson(item as Map<String, dynamic>))
          .toList();
    } on SocketException {
      throw ApiException('Server unavailable at $_baseUrl.');
    }
  }

  AssistantResponseModel _parseAssistantResponse(http.Response resp) {
    final bodyStr = utf8.decode(resp.bodyBytes);
    if (resp.statusCode >= 400) {
      var detail = 'Server error (${resp.statusCode}).';
      try {
        final errJson = jsonDecode(bodyStr);
        if (errJson is Map && errJson['detail'] != null) {
          detail = errJson['detail'].toString();
        }
      } catch (_) {}
      throw ApiException(detail, statusCode: resp.statusCode);
    }
    final data = jsonDecode(bodyStr) as Map<String, dynamic>;
    return AssistantResponseModel.fromJson(data);
  }
}
