import 'package:flutter/material.dart';

import 'screens/home_screen.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const FarmerVoiceAssistantApp());
}

class FarmerVoiceAssistantApp extends StatelessWidget {
  const FarmerVoiceAssistantApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Farmer Voice Assistant',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        useMaterial3: true,
        colorScheme: ColorScheme.fromSeed(
          seedColor: const Color(0xFF2E7D32),
          surface: const Color(0xFFF7FAF5),
        ),
        scaffoldBackgroundColor: const Color(0xFFF7FAF5),
      ),
      home: const HomeScreen(),
    );
  }
}
