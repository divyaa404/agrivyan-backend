import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:agrivyaan_voice_mobile/main.dart';

void main() {
  testWidgets('Farmer Voice Assistant renders home screen controls', (
    WidgetTester tester,
  ) async {
    await tester.pumpWidget(const FarmerVoiceAssistantApp());
    await tester.pump();

    expect(find.text('Farmer Voice Assistant'), findsOneWidget);
    expect(find.text('Tap Mic & Speak'), findsOneWidget);
    expect(find.text('Hinglish'), findsOneWidget);
    expect(find.text('English'), findsOneWidget);
    expect(find.byIcon(Icons.agriculture_rounded), findsWidgets);
  });
}
