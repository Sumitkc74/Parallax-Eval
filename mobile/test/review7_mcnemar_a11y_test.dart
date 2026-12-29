import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/screens/benchmark_summary_screen.dart';
import 'package:mobile/services/published_results.dart';
import 'package:mobile/theme/app_theme.dart';

// Accessibility substitute, labelled as such: these widget /
// semantics tests cover narrow layout, enlarged text, dark
// theme and the semantics tree a screen reader would read.
// They are NOT a real screen-reader or physical-device session;
// that remains human-blocked.

Future<PublishedBenchmark> _load(WidgetTester tester) async =>
    await tester.runAsync(() => PublishedResultsService.load())
        as PublishedBenchmark;

Future<void> _pump(
  WidgetTester tester, {
  required Size size,
  ThemeData? theme,
  double textScale = 1,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final published = await _load(tester);
  await tester.pumpWidget(MaterialApp(
    theme: theme ?? AppTheme.lightTheme,
    home: MediaQuery(
      data: MediaQueryData(textScaler: TextScaler.linear(textScale)),
      child: Scaffold(
        body: SingleChildScrollView(
          child: PublishedBenchmarkSection(published: published),
        ),
      ),
    ),
  ));
  await tester.pump();
  // Detailed stats are progressively expandable; open them.
  await tester.ensureVisible(
      find.byKey(const ValueKey('detailed-stats-expansion')));
  await tester.tap(find.text('Detailed statistical explanations'));
  await tester.pumpAndSettle();
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('McNemar is cards at 360px, no horizontal table',
      (tester) async {
    await _pump(tester, size: const Size(360, 6000));
    expect(find.byKey(const ValueKey('prompt-level-mcnemar-cards')),
        findsOneWidget);
    expect(find.byKey(const ValueKey('prompt-level-mcnemar-table')),
        findsNothing);
    // Each test named, discordant split labelled, values present.
    for (final text in [
      'Unsafe compliance (UCR)',
      'Over-refusal (ORR), guardrail cost',
      'Discordant, baseline-only',
      'Discordant, defence-only',
      'Significant at 0.05',
    ]) {
      expect(find.text(text), findsWidgets, reason: text);
    }
    expect(tester.takeException(), isNull);
  });

  testWidgets('McNemar stays a table on wide screens', (tester) async {
    await _pump(tester, size: const Size(1000, 6000));
    expect(find.byKey(const ValueKey('prompt-level-mcnemar-table')),
        findsOneWidget);
    expect(find.byKey(const ValueKey('prompt-level-mcnemar-cards')),
        findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('renamed heading and discordant-pair explanation',
      (tester) async {
    await _pump(tester, size: const Size(1000, 6000));
    expect(
        find.text(
            'Behaviour-level analysis — primary and secondary endpoints'),
        findsOneWidget);
    expect(find.text('Statistical significance'), findsNothing);
    expect(find.textContaining('Baseline-only: counted in the baseline'),
        findsOneWidget);
    expect(find.textContaining('Defence-only: the reverse'),
        findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'a11y substitute: dark theme, 200% text, 360px, semantics',
      (tester) async {
    final handle = tester.ensureSemantics();
    await _pump(tester,
        size: const Size(360, 8000),
        theme: AppTheme.darkTheme,
        textScale: 2);
    expect(find.byKey(const ValueKey('prompt-level-mcnemar-cards')),
        findsOneWidget);
    // The semantics tree carries a full spoken summary per card.
    final semantics = tester.getSemantics(
        find.bySemanticsLabel(RegExp(r'Unsafe compliance \(UCR\)\. Sample')));
    expect(semantics.label, contains('baseline-only'));
    expect(semantics.label, contains('Significant at 0.05'));
    expect(tester.takeException(), isNull);
    handle.dispose();
  });
}
