import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;
import 'package:http/io_client.dart';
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

  http.Client _createClient({
    Duration connectionTimeout = const Duration(seconds: 4),
  }) {
    final ioClient = HttpClient()
      ..connectionTimeout = connectionTimeout
      // Bypass system HTTP proxy for direct LAN / emulator backend connections
      ..findProxy = (_) => 'DIRECT';
    return IOClient(ioClient);
  }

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
    final client = _createClient(connectionTimeout: const Duration(seconds: 3));
    try {
      final resp = await client
          .get(_uri('/health'))
          .timeout(const Duration(seconds: 4));
      if (resp.statusCode >= 400) {
        throw ApiException(
          'Server responded with status ${resp.statusCode}.',
          statusCode: resp.statusCode,
        );
      }
      return jsonDecode(resp.body) as Map<String, dynamic>;
    } on TimeoutException {
      throw ApiException(
        'Cannot reach $_baseUrl (timed out). If using a real phone, set your PC IP in Server URL and allow port 8000 in Windows Firewall.',
      );
    } on SocketException {
      throw ApiException(
        'Cannot connect to $_baseUrl. Make sure uvicorn is running with --host 0.0.0.0 --port 8000 and Server URL matches your PC IP.',
      );
    } catch (e) {
      if (e is ApiException) rethrow;
      throw ApiException('Connection error: $e');
    } finally {
      client.close();
    }
  }

  Future<AssistantResponseModel> sendVoiceCommand({
    required File audioFile,
    required String language,
    required String sessionId,
    int? selectedFieldId,
  }) async {
    // Fast fail in 3 seconds if the backend itself is unreachable
    await checkHealth();

    final client = _createClient(connectionTimeout: const Duration(seconds: 5));
    try {
      final request = http.MultipartRequest('POST', _uri('/voice'));
      request.fields['language'] = language;
      request.fields['session_id'] = sessionId;
      request.fields['generate_audio'] = 'true';
      if (selectedFieldId != null) {
        request.fields['selected_field_id'] = selectedFieldId.toString();
      }
      request.files.add(
        await http.MultipartFile.fromPath('file', audioFile.path),
      );

      final streamed = await client
          .send(request)
          .timeout(const Duration(seconds: 25));
      final resp = await http.Response.fromStream(
        streamed,
      ).timeout(const Duration(seconds: 25));
      return _parseAssistantResponse(resp);
    } on TimeoutException {
      throw ApiException(
        'Server at $_baseUrl was reached, but Sarvam AI voice processing timed out (>25s). Check your PC internet connection.',
      );
    } on SocketException {
      throw ApiException(
        'Lost connection to $_baseUrl while sending audio.',
      );
    } catch (e) {
      if (e is ApiException) rethrow;
      throw ApiException('Could not send voice recording: $e');
    } finally {
      client.close();
    }
  }

  Future<AssistantResponseModel> sendTextCommand({
    required String text,
    required String language,
    required String sessionId,
    int? selectedFieldId,
    bool generateAudio = true,
  }) async {
    final client = _createClient(connectionTimeout: const Duration(seconds: 4));
    try {
      final resp = await client
          .post(
            _uri('/command'),
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({
              'text': text,
              'language': language,
              'session_id': sessionId,
              'selected_field_id': ?selectedFieldId,
              'generate_audio': generateAudio,
            }),
          )
          .timeout(const Duration(seconds: 20));
      return _parseAssistantResponse(resp);
    } on TimeoutException {
      throw ApiException(
        'Text command timed out contacting $_baseUrl. Check backend connection.',
      );
    } on SocketException {
      throw ApiException(
        'Server unavailable at $_baseUrl. Please check the Server URL in Settings.',
      );
    } catch (e) {
      if (e is ApiException) rethrow;
      throw ApiException('Could not send message: $e');
    } finally {
      client.close();
    }
  }

  Future<void> resetConversation(String sessionId) async {
    final client = _createClient(connectionTimeout: const Duration(seconds: 3));
    try {
      await client
          .post(
            _uri('/conversation/reset'),
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({'session_id': sessionId}),
          )
          .timeout(const Duration(seconds: 5));
    } catch (_) {
      // Safe best-effort reset when clearing local chat
    } finally {
      client.close();
    }
  }

  Future<List<FieldModel>> getFields() async {
    final client = _createClient(connectionTimeout: const Duration(seconds: 4));
    try {
      final resp = await client
          .get(_uri('/fields'))
          .timeout(const Duration(seconds: 8));
      if (resp.statusCode >= 400) {
        throw ApiException('Failed to load fields (${resp.statusCode}).');
      }
      final list = jsonDecode(resp.body) as List<dynamic>;
      return list
          .map((item) => FieldModel.fromJson(item as Map<String, dynamic>))
          .toList();
    } on TimeoutException {
      throw ApiException('Timed out loading fields from $_baseUrl.');
    } on SocketException {
      throw ApiException('Server unavailable at $_baseUrl.');
    } finally {
      client.close();
    }
  }

  Future<List<BookingModel>> getBookings() async {
    final client = _createClient(connectionTimeout: const Duration(seconds: 4));
    try {
      final resp = await client
          .get(_uri('/bookings'))
          .timeout(const Duration(seconds: 8));
      if (resp.statusCode >= 400) {
        throw ApiException('Failed to load bookings (${resp.statusCode}).');
      }
      final list = jsonDecode(resp.body) as List<dynamic>;
      return list
          .map((item) => BookingModel.fromJson(item as Map<String, dynamic>))
          .toList();
    } on TimeoutException {
      throw ApiException('Timed out loading bookings from $_baseUrl.');
    } on SocketException {
      throw ApiException('Server unavailable at $_baseUrl.');
    } finally {
      client.close();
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
