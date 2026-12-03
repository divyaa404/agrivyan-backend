import 'dart:async';
import 'dart:io';

import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/material.dart';
import 'package:permission_handler/permission_handler.dart';

import '../models/assistant_models.dart';
import '../services/api_service.dart';
import '../services/voice_service.dart';

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key, this.apiService, this.voiceService});

  final ApiService? apiService;
  final VoiceService? voiceService;

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  late final ApiService _apiService;
  late final VoiceService _voiceService;
  final TextEditingController _textController = TextEditingController();
  final ScrollController _scrollController = ScrollController();

  final List<ChatMessage> _messages = [];
  AssistantLanguage _selectedLanguage = AssistantLanguage.hindi;
  VoiceFlowState _flowState = VoiceFlowState.idle;

  String _sessionId = 'farmer_${DateTime.now().millisecondsSinceEpoch}';
  String? _errorMessage;
  bool _permissionPermanentlyDenied = false;
  bool _backendHealthy = false;
  bool _sarvamConfigured = false;
  bool _isPlayingAudio = false;
  List<String> _quickSuggestions = [];

  StreamSubscription<PlayerState>? _playerSub;

  @override
  void initState() {
    super.initState();
    _apiService = widget.apiService ?? ApiService();
    _voiceService = widget.voiceService ?? VoiceService();
    _playerSub = _voiceService.playerStateStream.listen((playerState) {
      if (!mounted) return;
      setState(() {
        _isPlayingAudio = playerState == PlayerState.playing;
      });
    });
    _initialize();
  }

  Future<void> _initialize() async {
    await _apiService.loadSettings();
    final savedLang = await _apiService.loadLanguage();
    if (!mounted) return;
    setState(() {
      _selectedLanguage = savedLang;
      _quickSuggestions = _defaultSuggestions(savedLang);
    });
    await _checkServerHealth(silent: true);
  }

  @override
  void dispose() {
    _playerSub?.cancel();
    _textController.dispose();
    _scrollController.dispose();
    _voiceService.dispose();
    super.dispose();
  }

  List<String> _defaultSuggestions(AssistantLanguage lang) {
    switch (lang) {
      case AssistantLanguage.hindi:
        return [
          'मेरे खेत के लिए ड्रोन बुक कर दो',
          'मेरी बुकिंग का स्टेटस बताओ',
          'मेरे कितने खेत हैं?',
        ];
      case AssistantLanguage.hinglish:
        return [
          'Mere khet ke liye drone book kar do',
          'Meri drone booking ka status batao',
          'Mere kitne khet hain?',
        ];
      case AssistantLanguage.english:
        return [
          'Book a drone for my farm',
          'Check my booking status',
          'List my fields',
        ];
    }
  }

  Future<void> _checkServerHealth({bool silent = false}) async {
    try {
      final health = await _apiService.checkHealth();
      if (!mounted) return;
      setState(() {
        _backendHealthy = health['status'] == 'healthy';
        _sarvamConfigured = health['sarvam_configured'] == true;
        if (!silent) {
          _errorMessage = null;
        }
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _backendHealthy = false;
        if (!silent) {
          _errorMessage = e.message;
          _flowState = VoiceFlowState.error;
        }
      });
    }
  }

  void _setLanguage(AssistantLanguage lang) {
    setState(() {
      _selectedLanguage = lang;
      if (_messages.isEmpty) {
        _quickSuggestions = _defaultSuggestions(lang);
      }
    });
    _apiService.saveLanguage(lang);
  }

  Future<void> _startListening() async {
    if (_flowState == VoiceFlowState.recording ||
        _flowState == VoiceFlowState.processing ||
        _flowState == VoiceFlowState.executingAction) {
      return;
    }

    setState(() {
      _errorMessage = null;
      _permissionPermanentlyDenied = false;
    });

    try {
      await _voiceService.startRecording();
      if (!mounted) return;
      setState(() {
        _flowState = VoiceFlowState.recording;
      });
    } on VoiceException catch (e) {
      if (!mounted) return;
      setState(() {
        _flowState = VoiceFlowState.error;
        _errorMessage = e.message;
        _permissionPermanentlyDenied = e.isPermissionPermanentlyDenied;
      });
    }
  }

  Future<void> _stopListeningAndSend() async {
    if (_flowState != VoiceFlowState.recording) return;

    File? audioFile;
    setState(() {
      _flowState = VoiceFlowState.processing;
      _errorMessage = null;
    });

    try {
      audioFile = await _voiceService.stopRecording();
      final response = await _apiService.sendVoiceCommand(
        audioFile: audioFile,
        language: _selectedLanguage.apiCode,
        sessionId: _sessionId,
      );
      await _handleBackendResponse(
        userText: response.transcript ?? '(Voice message)',
        response: response,
      );
    } on VoiceException catch (e) {
      if (!mounted) return;
      setState(() {
        _flowState = VoiceFlowState.error;
        _errorMessage = e.message;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _flowState = VoiceFlowState.error;
        _errorMessage = e.message;
      });
    } finally {
      if (audioFile != null && await audioFile.exists()) {
        try {
          await audioFile.delete();
        } catch (_) {}
      }
    }
  }

  Future<void> _sendTextCommand([String? presetText]) async {
    final text = (presetText ?? _textController.text).trim();
    if (text.isEmpty) return;

    if (presetText == null) {
      _textController.clear();
    }

    setState(() {
      _errorMessage = null;
      _flowState = VoiceFlowState.processing;
      _messages.add(
        ChatMessage(
          id: 'u_${DateTime.now().millisecondsSinceEpoch}',
          isUser: true,
          text: text,
          timestamp: DateTime.now(),
        ),
      );
    });
    _scrollToBottom();

    try {
      final response = await _apiService.sendTextCommand(
        text: text,
        language: _selectedLanguage.apiCode,
        sessionId: _sessionId,
        generateAudio: true,
      );
      await _handleBackendResponse(
        userText: text,
        response: response,
        userMessageAlreadyAdded: true,
      );
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _flowState = VoiceFlowState.error;
        _errorMessage = e.message;
      });
    }
  }

  Future<void> _handleBackendResponse({
    required String userText,
    required AssistantResponseModel response,
    bool userMessageAlreadyAdded = false,
  }) async {
    if (!mounted) return;

    setState(() {
      _backendHealthy = true;
      _flowState = VoiceFlowState.executingAction;
      if (!userMessageAlreadyAdded) {
        _messages.add(
          ChatMessage(
            id: 'u_${DateTime.now().millisecondsSinceEpoch}',
            isUser: true,
            text: userText,
            timestamp: DateTime.now(),
          ),
        );
      }
    });

    await Future<void>.delayed(const Duration(milliseconds: 120));
    if (!mounted) return;

    final nextState = _mapBackendState(response);
    final assistantMsg = ChatMessage(
      id: 'a_${DateTime.now().millisecondsSinceEpoch}',
      isUser: false,
      text: response.responseText,
      timestamp: DateTime.now(),
      intent: response.intent,
      action: response.action,
      actionResult: response.actionResult,
      audioBase64: response.audioBase64,
      audioFormat: response.audioFormat ?? 'wav',
      needsConfirmation: response.needsConfirmation,
    );

    setState(() {
      _messages.add(assistantMsg);
      _flowState = nextState;
      _quickSuggestions = response.suggestions.isNotEmpty
          ? response.suggestions
          : _defaultSuggestions(_selectedLanguage);
      if (response.ttsError != null && response.ttsError!.isNotEmpty) {
        _errorMessage =
            'Reply shown in text (voice playback unavailable: ${response.ttsError})';
      }
    });
    _scrollToBottom();

    if (assistantMsg.hasAudio) {
      try {
        await _voiceService.playBase64Audio(
          assistantMsg.audioBase64!,
          format: assistantMsg.audioFormat ?? 'wav',
        );
      } on VoiceException catch (e) {
        if (!mounted) return;
        setState(() {
          _errorMessage = e.message;
        });
      }
    }
  }

  VoiceFlowState _mapBackendState(AssistantResponseModel response) {
    if (response.needsConfirmation ||
        response.state == 'waiting_for_confirmation') {
      return VoiceFlowState.waitingForConfirmation;
    }
    if (response.state == 'waiting_for_field' ||
        response.state == 'waiting_for_date') {
      return VoiceFlowState.idle;
    }
    if (response.state == 'completed') {
      return VoiceFlowState.completed;
    }
    return VoiceFlowState.idle;
  }

  Future<void> _clearConversation() async {
    await _voiceService.stopPlayback();
    await _voiceService.cancelRecording();
    final oldSession = _sessionId;
    final newSession = 'farmer_${DateTime.now().millisecondsSinceEpoch}';
    setState(() {
      _messages.clear();
      _sessionId = newSession;
      _flowState = VoiceFlowState.idle;
      _errorMessage = null;
      _quickSuggestions = _defaultSuggestions(_selectedLanguage);
    });
    await _apiService.resetConversation(oldSession);
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollController.hasClients) {
        _scrollController.animateTo(
          _scrollController.position.maxScrollExtent + 120,
          duration: const Duration(milliseconds: 250),
          curve: Curves.easeOut,
        );
      }
    });
  }

  Future<void> _openSettingsDialog() async {
    final controller = TextEditingController(text: _apiService.baseUrl);
    String? testMessage;
    bool testing = false;

    await showDialog<void>(
      context: context,
      builder: (dialogContext) {
        return StatefulBuilder(
          builder: (context, setDialogState) {
            return AlertDialog(
              title: const Text('Backend Server URL'),
              content: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'Use 10.0.2.2:8000 for Android Emulator, or your computer LAN IP (e.g. http://192.168.1.10:8000) for a physical phone.',
                      style: TextStyle(fontSize: 13),
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      controller: controller,
                      decoration: const InputDecoration(
                        labelText: 'Server URL',
                        hintText: 'http://192.168.1.10:8000',
                        border: OutlineInputBorder(),
                      ),
                      keyboardType: TextInputType.url,
                    ),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 8,
                      children: [
                        ActionChip(
                          label: const Text('Emulator (10.0.2.2)'),
                          onPressed: () {
                            controller.text = ApiService.defaultEmulatorUrl;
                          },
                        ),
                      ],
                    ),
                    if (testMessage != null) ...[
                      const SizedBox(height: 10),
                      Text(
                        testMessage!,
                        style: TextStyle(
                          fontSize: 13,
                          color: testMessage!.startsWith('Connected')
                              ? Colors.green.shade800
                              : Colors.red.shade700,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ],
                  ],
                ),
              ),
              actions: [
                TextButton(
                  onPressed: testing
                      ? null
                      : () async {
                          setDialogState(() {
                            testing = true;
                            testMessage = null;
                          });
                          await _apiService.setBaseUrl(controller.text);
                          try {
                            final h = await _apiService.checkHealth();
                            setDialogState(() {
                              testing = false;
                              testMessage =
                                  'Connected! Fields: ${h['fields_count']}, Sarvam: ${h['sarvam_configured'] == true ? 'Ready' : 'Key missing'}';
                            });
                          } on ApiException catch (e) {
                            setDialogState(() {
                              testing = false;
                              testMessage = e.message;
                            });
                          }
                        },
                  child: testing
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Text('Test'),
                ),
                TextButton(
                  onPressed: () => Navigator.of(dialogContext).pop(),
                  child: const Text('Cancel'),
                ),
                FilledButton(
                  onPressed: () async {
                    await _apiService.setBaseUrl(controller.text);
                    if (dialogContext.mounted) {
                      Navigator.of(dialogContext).pop();
                    }
                    await _checkServerHealth();
                  },
                  child: const Text('Save'),
                ),
              ],
            );
          },
        );
      },
    );
  }

  Future<void> _openFarmRecordsSheet() async {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (sheetContext) {
        return FutureBuilder<List<dynamic>>(
          future: Future.wait([
            _apiService.getFields(),
            _apiService.getBookings(),
          ]),
          builder: (context, snapshot) {
            if (snapshot.connectionState == ConnectionState.waiting) {
              return const Padding(
                padding: EdgeInsets.all(32),
                child: Center(child: CircularProgressIndicator()),
              );
            }
            if (snapshot.hasError) {
              return Padding(
                padding: const EdgeInsets.all(24),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const Icon(Icons.cloud_off, size: 40, color: Colors.red),
                    const SizedBox(height: 12),
                    Text(
                      snapshot.error.toString(),
                      textAlign: TextAlign.center,
                      style: const TextStyle(fontSize: 16),
                    ),
                  ],
                ),
              );
            }

            final fields = snapshot.data![0] as List<FieldModel>;
            final bookings = snapshot.data![1] as List<BookingModel>;

            return DraggableScrollableSheet(
              expand: false,
              initialChildSize: 0.65,
              maxChildSize: 0.9,
              builder: (context, scrollCtrl) {
                return ListView(
                  controller: scrollCtrl,
                  padding: const EdgeInsets.fromLTRB(20, 8, 20, 24),
                  children: [
                    Text(
                      'My Fields (${fields.length})',
                      style: Theme.of(context).textTheme.titleLarge?.copyWith(
                            fontWeight: FontWeight.bold,
                          ),
                    ),
                    const SizedBox(height: 8),
                    for (final f in fields)
                      Card(
                        child: ListTile(
                          leading: const CircleAvatar(
                            backgroundColor: Color(0xFFE8F5E9),
                            child: Icon(Icons.grass, color: Color(0xFF2E7D32)),
                          ),
                          title: Text(
                            f.name,
                            style: const TextStyle(fontWeight: FontWeight.w600),
                          ),
                          subtitle: Text(
                            '${f.sizeAcres} acres • ${f.cropType} • ${f.location}',
                          ),
                        ),
                      ),
                    const SizedBox(height: 16),
                    Text(
                      'Drone Bookings (${bookings.length})',
                      style: Theme.of(context).textTheme.titleLarge?.copyWith(
                            fontWeight: FontWeight.bold,
                          ),
                    ),
                    const SizedBox(height: 8),
                    if (bookings.isEmpty)
                      const Card(
                        child: Padding(
                          padding: EdgeInsets.all(16),
                          child: Text(
                            'No drone bookings yet. Press the mic and say "Book a drone for my farm".',
                          ),
                        ),
                      )
                    else
                      for (final b in bookings)
                        Card(
                          child: ListTile(
                            leading: CircleAvatar(
                              backgroundColor: b.status.contains('Confirmed')
                                  ? const Color(0xFFE8F5E9)
                                  : const Color(0xFFFFF3E0),
                              child: Icon(
                                Icons.airplanemode_active_rounded,
                                color: b.status.contains('Confirmed')
                                    ? const Color(0xFF2E7D32)
                                    : Colors.orange.shade800,
                              ),
                            ),
                            title: Text(
                              '${b.bookingCode} • ${b.fieldName}',
                              style:
                                  const TextStyle(fontWeight: FontWeight.w600),
                            ),
                            subtitle: Text(
                              '${b.scheduledDate} (${b.scheduledTime})\nStatus: ${b.status}',
                            ),
                            isThreeLine: true,
                            trailing: b.isSimulated
                                ? const Chip(
                                    label: Text(
                                      'Simulated',
                                      style: TextStyle(fontSize: 11),
                                    ),
                                  )
                                : null,
                          ),
                        ),
                  ],
                );
              },
            );
          },
        );
      },
    );
  }

  Color _stateColor(VoiceFlowState state) {
    switch (state) {
      case VoiceFlowState.recording:
        return Colors.red.shade700;
      case VoiceFlowState.processing:
      case VoiceFlowState.executingAction:
        return Colors.amber.shade800;
      case VoiceFlowState.waitingForConfirmation:
        return Colors.deepOrange.shade700;
      case VoiceFlowState.completed:
        return const Color(0xFF2E7D32);
      case VoiceFlowState.error:
        return Colors.red.shade800;
      case VoiceFlowState.idle:
        return const Color(0xFF1B5E20);
    }
  }

  @override
  Widget build(BuildContext context) {
    final isBusy = _flowState == VoiceFlowState.processing ||
        _flowState == VoiceFlowState.executingAction;
    final isRecording = _flowState == VoiceFlowState.recording;

    return Scaffold(
      appBar: AppBar(
        backgroundColor: const Color(0xFF1B5E20),
        foregroundColor: Colors.white,
        titleSpacing: 12,
        title: const Row(
          children: [
            Icon(Icons.agriculture_rounded, size: 28),
            SizedBox(width: 10),
            Expanded(
              child: Text(
                'Farmer Voice Assistant',
                style: TextStyle(fontSize: 19, fontWeight: FontWeight.bold),
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ],
        ),
        actions: [
          IconButton(
            tooltip: 'My Fields & Bookings',
            onPressed: _openFarmRecordsSheet,
            icon: const Icon(Icons.assignment_outlined),
          ),
          IconButton(
            tooltip: 'Clear Conversation',
            onPressed: _clearConversation,
            icon: const Icon(Icons.delete_sweep_rounded),
          ),
          IconButton(
            tooltip: 'Backend URL Settings',
            onPressed: _openSettingsDialog,
            icon: const Icon(Icons.settings_rounded),
          ),
        ],
      ),
      body: SafeArea(
        child: Column(
          children: [
            _buildTopBar(),
            if (_errorMessage != null) _buildErrorBanner(),
            Expanded(
              child: _messages.isEmpty
                  ? _buildWelcomeEmptyState()
                  : ListView.builder(
                      controller: _scrollController,
                      padding: const EdgeInsets.symmetric(
                        horizontal: 14,
                        vertical: 10,
                      ),
                      itemCount: _messages.length,
                      itemBuilder: (context, index) =>
                          _buildMessageBubble(_messages[index]),
                    ),
            ),
            if (_quickSuggestions.isNotEmpty && !isRecording && !isBusy)
              _buildSuggestionChips(),
            _buildBottomControls(isRecording: isRecording, isBusy: isBusy),
          ],
        ),
      ),
    );
  }

  Widget _buildTopBar() {
    final stateColor = _stateColor(_flowState);
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.fromLTRB(12, 10, 12, 10),
      decoration: BoxDecoration(
        color: Colors.white,
        border: Border(bottom: BorderSide(color: Colors.grey.shade200)),
      ),
      child: Column(
        children: [
          Row(
            children: [
              for (final lang in AssistantLanguage.values)
                Expanded(
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 4),
                    child: ChoiceChip(
                      label: SizedBox(
                        width: double.infinity,
                        child: Text(
                          lang.shortLabel,
                          textAlign: TextAlign.center,
                          style: TextStyle(
                            fontSize: 15,
                            fontWeight: FontWeight.w600,
                            color: _selectedLanguage == lang
                                ? Colors.white
                                : const Color(0xFF1B5E20),
                          ),
                        ),
                      ),
                      selected: _selectedLanguage == lang,
                      selectedColor: const Color(0xFF2E7D32),
                      backgroundColor: const Color(0xFFE8F5E9),
                      showCheckmark: false,
                      onSelected: (_) => _setLanguage(lang),
                    ),
                  ),
                ),
            ],
          ),
          const SizedBox(height: 8),
          Container(
            width: double.infinity,
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            decoration: BoxDecoration(
              color: stateColor.withValues(alpha: 0.09),
              borderRadius: BorderRadius.circular(10),
              border: Border.all(color: stateColor.withValues(alpha: 0.28)),
            ),
            child: Row(
              children: [
                if (_flowState == VoiceFlowState.processing ||
                    _flowState == VoiceFlowState.executingAction)
                  SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(
                      strokeWidth: 2.4,
                      color: stateColor,
                    ),
                  )
                else
                  Icon(_flowState.icon, size: 20, color: stateColor),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    '${_flowState.label}: ${_flowState.hint}',
                    style: TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.w600,
                      color: stateColor,
                    ),
                  ),
                ),
                InkWell(
                  onTap: () => _checkServerHealth(silent: false),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(
                        Icons.circle,
                        size: 10,
                        color: _backendHealthy
                            ? Colors.green.shade600
                            : Colors.grey.shade500,
                      ),
                      const SizedBox(width: 4),
                      Text(
                        _backendHealthy ? 'Online' : 'Offline',
                        style: TextStyle(
                          fontSize: 12,
                          color: Colors.grey.shade700,
                          fontWeight: FontWeight.w500,
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildErrorBanner() {
    return Container(
      width: double.infinity,
      color: Colors.red.shade50,
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      child: Row(
        children: [
          Icon(Icons.warning_amber_rounded, color: Colors.red.shade700),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              _errorMessage!,
              style: TextStyle(
                color: Colors.red.shade900,
                fontSize: 14,
                fontWeight: FontWeight.w500,
              ),
            ),
          ),
          if (_permissionPermanentlyDenied)
            TextButton(
              onPressed: openAppSettings,
              child: const Text('Settings'),
            ),
          IconButton(
            onPressed: () {
              setState(() {
                _errorMessage = null;
                if (_flowState == VoiceFlowState.error) {
                  _flowState = VoiceFlowState.idle;
                }
              });
            },
            icon: const Icon(Icons.close, size: 20),
          ),
        ],
      ),
    );
  }

  Widget _buildWelcomeEmptyState() {
    final greeting = switch (_selectedLanguage) {
      AssistantLanguage.hindi => 'नमस्ते किसान भाई! माइक बटन दबाएं और बोलें:',
      AssistantLanguage.hinglish =>
        'Namaste! Mic button dabayein aur apna sawaal bolein:',
      AssistantLanguage.english =>
        'Hello! Tap the microphone button and speak naturally:',
    };

    return SingleChildScrollView(
      padding: const EdgeInsets.all(20),
      child: Column(
        children: [
          const SizedBox(height: 12),
          CircleAvatar(
            radius: 38,
            backgroundColor: const Color(0xFFE8F5E9),
            child: Icon(
              Icons.agriculture_rounded,
              size: 44,
              color: Colors.green.shade800,
            ),
          ),
          const SizedBox(height: 14),
          Text(
            greeting,
            textAlign: TextAlign.center,
            style: const TextStyle(
              fontSize: 19,
              fontWeight: FontWeight.bold,
              color: Color(0xFF1B5E20),
            ),
          ),
          const SizedBox(height: 12),
          Card(
            color: Colors.white,
            elevation: 0,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(14),
              side: BorderSide(color: Colors.green.shade100),
            ),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  _exampleRow(
                    Icons.airplanemode_active_rounded,
                    '"Mere khet ke liye drone book kar do"',
                  ),
                  const SizedBox(height: 10),
                  _exampleRow(
                    Icons.calendar_today_rounded,
                    '"Book drone for my two-acre field"',
                  ),
                  const SizedBox(height: 10),
                  _exampleRow(
                    Icons.fact_check_rounded,
                    '"Meri drone booking ka status batao"',
                  ),
                  const SizedBox(height: 10),
                  _exampleRow(
                    Icons.landscape_rounded,
                    '"Mere kitne khet hain?"',
                  ),
                ],
              ),
            ),
          ),
          if (!_sarvamConfigured && _backendHealthy) ...[
            const SizedBox(height: 12),
            Text(
              'Note: Sarvam API key is not set on the server. Text commands work; add SARVAM_API_KEY in backend .env for voice.',
              textAlign: TextAlign.center,
              style: TextStyle(fontSize: 13, color: Colors.orange.shade900),
            ),
          ],
        ],
      ),
    );
  }

  Widget _exampleRow(IconData icon, String text) {
    return Row(
      children: [
        Icon(icon, size: 20, color: const Color(0xFF2E7D32)),
        const SizedBox(width: 10),
        Expanded(
          child: Text(
            text,
            style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w500),
          ),
        ),
      ],
    );
  }

  Widget _buildMessageBubble(ChatMessage msg) {
    final isUser = msg.isUser;
    final booking = msg.actionResult?['booking'] as Map<String, dynamic>?;
    final draft = msg.actionResult?['draft_booking'] as Map<String, dynamic>?;

    return Align(
      alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        constraints: BoxConstraints(
          maxWidth: MediaQuery.of(context).size.width * 0.85,
        ),
        margin: const EdgeInsets.symmetric(vertical: 6),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: isUser ? const Color(0xFF2E7D32) : Colors.white,
          borderRadius: BorderRadius.only(
            topLeft: const Radius.circular(16),
            topRight: const Radius.circular(16),
            bottomLeft: Radius.circular(isUser ? 16 : 4),
            bottomRight: Radius.circular(isUser ? 4 : 16),
          ),
          border: isUser ? null : Border.all(color: Colors.green.shade100),
          boxShadow: [
            BoxShadow(
              color: Colors.black.withValues(alpha: 0.04),
              blurRadius: 4,
              offset: const Offset(0, 2),
            ),
          ],
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              msg.text,
              style: TextStyle(
                fontSize: 17,
                height: 1.35,
                color: isUser ? Colors.white : Colors.grey.shade900,
              ),
            ),
            if (!isUser && (booking != null || draft != null)) ...[
              const SizedBox(height: 10),
              _buildBookingSummaryBox(booking ?? draft!, isDraft: draft != null),
            ],
            if (!isUser && msg.needsConfirmation) ...[
              const SizedBox(height: 10),
              Row(
                children: [
                  Expanded(
                    child: FilledButton.icon(
                      style: FilledButton.styleFrom(
                        backgroundColor: const Color(0xFF2E7D32),
                        padding: const EdgeInsets.symmetric(vertical: 12),
                      ),
                      onPressed: () => _sendTextCommand(
                        _selectedLanguage == AssistantLanguage.english
                            ? 'Yes, confirm'
                            : 'Haan',
                      ),
                      icon: const Icon(Icons.check_rounded),
                      label: Text(
                        _selectedLanguage == AssistantLanguage.english
                            ? 'Yes, Confirm'
                            : 'Haan (Confirm)',
                        style: const TextStyle(fontSize: 15),
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: OutlinedButton.icon(
                      style: OutlinedButton.styleFrom(
                        foregroundColor: Colors.red.shade700,
                        padding: const EdgeInsets.symmetric(vertical: 12),
                      ),
                      onPressed: () => _sendTextCommand(
                        _selectedLanguage == AssistantLanguage.english
                            ? 'No'
                            : 'Nahi',
                      ),
                      icon: const Icon(Icons.close_rounded),
                      label: Text(
                        _selectedLanguage == AssistantLanguage.english
                            ? 'No'
                            : 'Nahi',
                        style: const TextStyle(fontSize: 15),
                      ),
                    ),
                  ),
                ],
              ),
            ],
            if (!isUser && msg.hasAudio) ...[
              const SizedBox(height: 8),
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  TextButton.icon(
                    onPressed: () => _voiceService.playBase64Audio(
                      msg.audioBase64!,
                      format: msg.audioFormat ?? 'wav',
                    ),
                    icon: const Icon(Icons.volume_up_rounded, size: 20),
                    label: const Text('Play Voice'),
                  ),
                  if (_isPlayingAudio)
                    TextButton.icon(
                      onPressed: _voiceService.stopPlayback,
                      icon: const Icon(Icons.stop_circle_outlined, size: 20),
                      label: const Text('Stop'),
                    ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildBookingSummaryBox(
    Map<String, dynamic> data, {
    required bool isDraft,
  }) {
    final code = data['booking_code']?.toString();
    final field = data['field_name']?.toString() ?? '-';
    final size = data['field_size_acres']?.toString() ?? '-';
    final date = data['scheduled_date']?.toString() ?? '-';
    final time = data['scheduled_time']?.toString() ?? '-';
    final status = data['status']?.toString() ?? '-';

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: isDraft ? const Color(0xFFFFF8E1) : const Color(0xFFE8F5E9),
        borderRadius: BorderRadius.circular(10),
        border: Border.all(
          color: isDraft ? Colors.orange.shade200 : Colors.green.shade200,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            code != null ? 'Booking ID: $code' : 'Booking Preview',
            style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 15),
          ),
          const SizedBox(height: 4),
          Text('Field: $field ($size acres)'),
          Text('Date: $date • $time'),
          Text('Status: $status'),
        ],
      ),
    );
  }

  Widget _buildSuggestionChips() {
    return SizedBox(
      height: 46,
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        padding: const EdgeInsets.symmetric(horizontal: 12),
        itemCount: _quickSuggestions.length,
        separatorBuilder: (_, _) => const SizedBox(width: 8),
        itemBuilder: (context, index) {
          final suggestion = _quickSuggestions[index];
          return ActionChip(
            backgroundColor: const Color(0xFFE8F5E9),
            label: Text(
              suggestion,
              style: const TextStyle(
                fontSize: 14,
                color: Color(0xFF1B5E20),
                fontWeight: FontWeight.w500,
              ),
            ),
            onPressed: () => _sendTextCommand(suggestion),
          );
        },
      ),
    );
  }

  Widget _buildBottomControls({
    required bool isRecording,
    required bool isBusy,
  }) {
    return Container(
      padding: const EdgeInsets.fromLTRB(14, 10, 14, 14),
      decoration: BoxDecoration(
        color: Colors.white,
        border: Border(top: BorderSide(color: Colors.grey.shade200)),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          SizedBox(
            width: double.infinity,
            height: 62,
            child: isRecording
                ? FilledButton.icon(
                    style: FilledButton.styleFrom(
                      backgroundColor: Colors.red.shade600,
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(18),
                      ),
                    ),
                    onPressed: _stopListeningAndSend,
                    icon: const Icon(Icons.stop_rounded, size: 32),
                    label: const Text(
                      'Stop Listening & Send',
                      style: TextStyle(
                        fontSize: 18,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  )
                : FilledButton.icon(
                    style: FilledButton.styleFrom(
                      backgroundColor: const Color(0xFF2E7D32),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(18),
                      ),
                    ),
                    onPressed: isBusy ? null : _startListening,
                    icon: isBusy
                        ? const SizedBox(
                            width: 24,
                            height: 24,
                            child: CircularProgressIndicator(
                              strokeWidth: 2.6,
                              color: Colors.white,
                            ),
                          )
                        : const Icon(Icons.mic_rounded, size: 32),
                    label: Text(
                      isBusy ? 'Processing...' : 'Tap Mic & Speak',
                      style: const TextStyle(
                        fontSize: 19,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  ),
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _textController,
                  enabled: !isRecording && !isBusy,
                  textInputAction: TextInputAction.send,
                  onSubmitted: (_) => _sendTextCommand(),
                  decoration: InputDecoration(
                    hintText: _selectedLanguage == AssistantLanguage.english
                        ? 'Or type your request here...'
                        : 'Ya yahan likhein (fallback)...',
                    filled: true,
                    fillColor: const Color(0xFFF5F7F4),
                    contentPadding: const EdgeInsets.symmetric(
                      horizontal: 14,
                      vertical: 12,
                    ),
                    border: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(14),
                      borderSide: BorderSide(color: Colors.grey.shade300),
                    ),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              IconButton.filled(
                style: IconButton.styleFrom(
                  backgroundColor: const Color(0xFF1B5E20),
                  minimumSize: const Size(50, 50),
                ),
                onPressed:
                    (!isRecording && !isBusy) ? () => _sendTextCommand() : null,
                icon: const Icon(Icons.send_rounded, color: Colors.white),
                tooltip: 'Send Text',
              ),
            ],
          ),
        ],
      ),
    );
  }
}
