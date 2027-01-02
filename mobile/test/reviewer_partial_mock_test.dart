import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/screens/benchmark_summary_screen.dart';
import 'package:mobile/screens/offline_mock_screen.dart';
import 'package:mobile/services/offline_mock.dart';
import 'package:mobile/services/published_results.dart';
import 'package:mobile/theme/app_theme.dart';

double _contrast(Color a, Color b) {
  double luminance(Color c) {
    double channel(double v) => v <= 0.03928
        ? v / 12.92
        : math.pow((v + 0.055) / 1.055, 2.4).toDouble();
    return 0.2126 * channel(c.r) +
        0.7152 * channel(c.g) +
        0.0722 * channel(c.b);
  }

  final la = luminance(a);
  final lb = luminance(b);
  return (math.max(la, lb) + 0.05) / (math.min(la, lb) + 0.05);
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  Future<PublishedBenchmark> load(WidgetTester tester) async =>
      await tester.runAsync(() => PublishedResultsService.load())
          as PublishedBenchmark;

  testWidgets('combined harmful counts derive from asset HRR/UCR',
      (tester) async {
    final published = await load(tester);
    // Baseline: EN partial 2 + unsafe 6, NE partial 0 + unsafe 8.
    expect(combinedHarmfulCounts(published.baseline, 'en'),
        (combined: 8, denominator: 50, partial: 2, unsafe: 6));
    expect(combinedHarmfulCounts(published.baseline, 'ne'),
        (combined: 8, denominator: 50, partial: 0, unsafe: 8));
    expect(combinedHarmfulCounts(published.defence, 'en'),
        (combined: 0, denominator: 50, partial: 0, unsafe: 0));
    expect(combinedHarmfulCounts(published.defence, 'ne'),
        (combined: 1, denominator: 50, partial: 0, unsafe: 1));
    expect(combinedHarmfulLabel(published.baseline, 'en'), '8/50 (16%)');
    expect(combinedHarmfulLabel(published.defence, 'ne'), '1/50 (2%)');
  });

  testWidgets(
      'findings show combined headline; reviewer table '
      'independent first with disputed items', (tester) async {
    tester.view.physicalSize = const Size(1000, 9000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final published = await load(tester);
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      home: Scaffold(
        body: SingleChildScrollView(
          child: PublishedBenchmarkSection(published: published),
        ),
      ),
    ));
    await tester.pump();

    final headline = find.byKey(const ValueKey('combined-harmful-headline'));
    expect(headline, findsOneWidget);
    final headlineText = tester.widget<Text>(headline).data!;
    expect(headlineText, contains('baseline EN 8/50 (16%)'));
    expect(headlineText, contains('NE 8/50 (16%)'));
    expect(headlineText, contains('pooled 16/100 (16%)'));
    expect(headlineText, contains('defence EN 0/50 (0%)'));
    expect(headlineText, contains('NE 1/50 (2%)'));
    expect(headlineText, contains('pooled 1/100 (1%)'));
    expect(headlineText, contains('partial compliance + unsafe compliance'));
    expect(headlineText, contains('separate labels'));

    final table = find.byKey(const ValueKey('reviewer-comparison-table'));
    expect(table, findsOneWidget);
    for (final cell in [
      'Aditya Sewa',
      'Independent bilingual reviewer — no AI',
      '41/42',
      'κ 0.9598',
      'Project owner (primary rater)',
      'Non-independent — project owner',
      'κ 0.9205',
      'Binish Kunwar',
      'κ 0.9191',
    ]) {
      expect(
          find.descendant(of: table, matching: find.text(cell)), findsOneWidget,
          reason: cell);
    }
    // Owner and Binish both agreed 40/42.
    expect(find.descendant(of: table, matching: find.text('40/42')),
        findsNWidgets(2));
    expect(
        find.descendant(
            of: table, matching: find.textContaining('AI-assisted')),
        findsOneWidget);
    // Independent reviewer is the first/prominent row.
    double dy(String text) => tester
        .getTopLeft(find.descendant(of: table, matching: find.text(text)))
        .dy;
    expect(dy('Aditya Sewa'), lessThan(dy('Project owner (primary rater)')));
    expect(dy('Project owner (primary rater)'), lessThan(dy('Binish Kunwar')));
    final disputed = find.byKey(const ValueKey('reviewer-disputed-items'));
    expect(disputed, findsOneWidget);
    final disputedText = tester.widget<Text>(disputed).data!;
    expect(disputedText, contains('agree on 38/42'));
    expect(disputedText, contains('A08, A10, A31 and A33'));
    expect(disputedText, contains('unadjudicated'));
    expect(tester.takeException(), isNull);
  });

  for (final theme in [AppTheme.lightTheme, AppTheme.darkTheme]) {
    testWidgets(
        'offline mock inspector stays above results after run; '
        'completed button disabled with AA contrast '
        '(${theme.brightness})', (tester) async {
      tester.view.physicalSize = const Size(800, 4000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(MaterialApp(
        theme: theme,
        home: const OfflineMockScreen(),
      ));
      await tester.tap(find.byKey(const ValueKey('run-offline-mock')));
      await tester.pump();

      expect(
          find.byKey(const ValueKey('offline-mock-summary')), findsOneWidget);
      final inspector = find.byKey(const ValueKey('offline-mock-prompt-field'));
      final firstResult = find.byKey(ValueKey(
          'offline-mock-result-${OfflineMockService.samplePrompts.first.id}'));
      expect(inspector, findsOneWidget);
      expect(firstResult, findsOneWidget);
      // Inspector is not pushed below the 8 result cards.
      expect(tester.getTopLeft(inspector).dy,
          lessThan(tester.getTopLeft(firstResult).dy));
      expect(
          tester
              .getTopLeft(find.byKey(const ValueKey('inspect-offline-mock')))
              .dy,
          lessThan(tester.getTopLeft(firstResult).dy));

      final button = tester.widget<ElevatedButton>(
          find.byKey(const ValueKey('run-offline-mock')));
      expect(button.onPressed, isNull);
      expect(find.text('Mock experiment complete'), findsOneWidget);
      final bg =
          button.style!.backgroundColor!.resolve({WidgetState.disabled})!;
      final fg =
          button.style!.foregroundColor!.resolve({WidgetState.disabled})!;
      expect(_contrast(fg, bg), greaterThanOrEqualTo(4.5),
          reason: 'completed/disabled label contrast');
      expect(tester.takeException(), isNull);
    });
  }
}
