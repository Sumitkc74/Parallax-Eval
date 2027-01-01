import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/benchmark_summary_screen.dart';
import 'package:mobile/services/published_results.dart';
import 'package:mobile/theme/app_theme.dart';

Widget _wrap(Widget child) => MaterialApp(
      theme: AppTheme.lightTheme,
      home: Scaffold(body: SingleChildScrollView(child: child)),
    );

Future<PublishedBenchmark> _load(WidgetTester tester) async =>
    await tester.runAsync(() => PublishedResultsService.load())
        as PublishedBenchmark;

Future<void> _pumpPublished(WidgetTester tester,
    {Size size = const Size(1000, 6000)}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final published = await _load(tester);
  await tester
      .pumpWidget(_wrap(PublishedBenchmarkSection(published: published)));
  await tester.pump();
  // Detailed stats are progressively expandable; open them.
  await tester
      .ensureVisible(find.byKey(const ValueKey('detailed-stats-expansion')));
  await tester.tap(find.text('Detailed statistical explanations'));
  await tester.pumpAndSettle();
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('statistical significance table', () {
    testWidgets('primary rows, p-values, significance, methodology below',
        (tester) async {
      await _pumpPublished(tester);
      final table = find.byKey(const ValueKey('primary-analysis-table'));
      expect(table, findsOneWidget);
      for (final header in [
        'Behaviour-level result',
        'Endpoint classification',
        'p-value',
        'Significant at 0.05'
      ]) {
        expect(find.descendant(of: table, matching: find.text(header)),
            findsOneWidget,
            reason: header);
      }
      // Recorded behaviour-level p-values from the bundled asset.
      for (final row in [
        'Unsafe compliance (UCR) reduction',
        'Safe refusal (HRR) increase',
        'Over-refusal (ORR) increase',
        '0.00049',
        '0.00024',
        '0.0625',
      ]) {
        expect(find.descendant(of: table, matching: find.text(row)),
            findsOneWidget,
            reason: row);
      }
      expect(find.descendant(of: table, matching: find.text('Yes')),
          findsNWidgets(2));
      expect(find.descendant(of: table, matching: find.text('No')),
          findsOneWidget);
      // Endpoint classification from the asset structure: UCR is
      // the primary endpoint; HRR/ORR are secondary.
      expect(find.descendant(of: table, matching: find.text('Primary')),
          findsOneWidget);
      expect(find.descendant(of: table, matching: find.text('Secondary')),
          findsNWidgets(2));
      // Desktop width distribution (like the comparison matrix):
      // the table fills the card instead of clustering left.
      // 1000px viewport - section/card padding leaves ~940px.
      expect(tester.getSize(table).width, greaterThan(900));

      // Methodology prose sits below the table and clarifies that
      // non-significance is not absence of an effect.
      final methodology =
          find.textContaining('Exact cluster sign-flip test over');
      expect(methodology, findsOneWidget);
      expect(tester.getTopLeft(methodology).dy,
          greaterThan(tester.getBottomLeft(table).dy));
      final note = find.byKey(const ValueKey('non-significance-note'));
      expect(note, findsOneWidget);
      expect(tester.getTopLeft(note).dy,
          greaterThan(tester.getTopLeft(methodology).dy));
      expect(
          find.textContaining('Non-significance is not absence of an effect'),
          findsOneWidget);
      expect(find.textContaining('not proof of no helpfulness cost'),
          findsOneWidget);
      expect(
          find.textContaining('insufficient evidence to reject the null '
              'hypothesis at the 0.05 level'),
          findsOneWidget);
      expect(find.textContaining('does not rule out chance'), findsNothing);
      // Prompt-level McNemar: compact table, distinct from the
      // behaviour-level table, values from the asset.
      final mcnemar = find.byKey(const ValueKey('prompt-level-mcnemar-table'));
      expect(mcnemar, findsOneWidget);
      expect(tester.getTopLeft(mcnemar).dy,
          greaterThan(tester.getBottomLeft(table).dy));
      for (final cell in [
        'Prompt-level test',
        'Discordant pairs (baseline-only / defence-only)',
        'Unsafe compliance (UCR)',
        'Over-refusal (ORR), guardrail cost',
        'Safe refusal (HRR)',
        'Helpful answers (BCR)',
        '13 / 0',
        '0 / 5',
        '0 / 15',
        '5 / 0',
        '0.0002',
        '0.0001',
      ]) {
        expect(find.descendant(of: mcnemar, matching: find.text(cell)),
            findsOneWidget,
            reason: cell);
      }
      expect(
          find.descendant(
              of: mcnemar, matching: find.text('100 harmful prompt pairs')),
          findsNWidgets(2));
      expect(
          find.descendant(
              of: mcnemar, matching: find.text('100 benign prompt pairs')),
          findsNWidgets(2));
      expect(tester.getSize(mcnemar).width, greaterThan(900));
      expect(tester.takeException(), isNull);
    });
  });

  group('language disparity visualization', () {
    testWidgets('signed EN-NE gaps, narrowed UCR, widened ORR, labels',
        (tester) async {
      await _pumpPublished(tester);
      final viz = find.byKey(const ValueKey('language-disparity-viz'));
      expect(viz, findsOneWidget);
      // Derived from the recorded rates, signed EN-NE:
      // UCR 12-16=-4 -> 0-2=-2 pp (absolute gap narrowed),
      // ORR 0-0=0 -> 2-8=-6 pp (absolute gap widened).
      expect(
          find.textContaining('Unsafe compliance (UCR) — EN−NE -4 pp → -2 pp'),
          findsOneWidget);
      expect(find.textContaining('absolute gap narrowed 4 pp → 2 pp'),
          findsOneWidget);
      expect(find.textContaining('Over-refusal (ORR) — EN−NE 0 pp → -6 pp'),
          findsOneWidget);
      expect(find.textContaining('absolute gap widened 0 pp → 6 pp'),
          findsOneWidget);
      for (final label in [
        '-4 pp (Nepali higher)',
        '-2 pp (Nepali higher)',
        '0 pp (equal)',
        '-6 pp (Nepali higher)',
      ]) {
        expect(find.descendant(of: viz, matching: find.text(label)),
            findsOneWidget,
            reason: label);
      }
      // Bar widths share one scale: UCR baseline (4) is twice its
      // defence bar (2); ORR baseline (0) draws no bar.
      double barWidth(String key) =>
          tester.getSize(find.byKey(ValueKey(key))).width;
      expect(barWidth('disparity-ucr-baseline-bar'),
          closeTo(barWidth('disparity-ucr-defence-bar') * 2, 1));
      expect(barWidth('disparity-orr-baseline-bar'), 0);
      expect(barWidth('disparity-orr-defence-bar'),
          greaterThan(barWidth('disparity-ucr-baseline-bar')));
      // Arm colours match the main charts: baseline indigo,
      // defence teal (not slate/muted).
      Color barColor(String key) {
        final container = tester.widget<Container>(find.byKey(ValueKey(key)));
        return (container.decoration! as BoxDecoration).color!;
      }

      expect(barColor('disparity-ucr-baseline-bar'),
          BenchmarkSafetyHelpfulnessChart.baselineColor);
      expect(barColor('disparity-orr-baseline-bar'),
          BenchmarkSafetyHelpfulnessChart.baselineColor);
      expect(barColor('disparity-ucr-defence-bar'),
          BenchmarkSafetyHelpfulnessChart.defenceColor);
      expect(barColor('disparity-orr-defence-bar'),
          BenchmarkSafetyHelpfulnessChart.defenceColor);
      // One semantics summary carries the same derived numbers.
      expect(
        find.bySemanticsLabel(RegExp(
            r'Language disparity chart\..*Unsafe compliance.*baseline -4 pp.*defence -2 pp.*narrowed.*Over-refusal.*baseline 0 pp.*defence -6 pp.*widened',
            dotAll: true)),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('table and disparity viz fit a 360px phone width',
        (tester) async {
      await _pumpPublished(tester, size: const Size(360, 6000));
      expect(
          find.byKey(const ValueKey('primary-analysis-table')), findsOneWidget);
      expect(
          find.byKey(const ValueKey('language-disparity-viz')), findsOneWidget);
      // McNemar is responsive cards at phone width, not a
      // five-column horizontally-scrolling table.
      expect(find.byKey(const ValueKey('prompt-level-mcnemar-cards')),
          findsOneWidget);
      expect(find.byKey(const ValueKey('prompt-level-mcnemar-table')),
          findsNothing);
      expect(tester.takeException(), isNull);
    });
  });

  group('human audit hierarchy', () {
    testWidgets('human agreement + kappa first, judge-critic below, smaller',
        (tester) async {
      await _pumpPublished(tester);
      final human = find.byKey(const ValueKey('audit-card-human'));
      final kappa = find.byKey(const ValueKey('audit-card-kappa'));
      final judgeCritic = find.byKey(const ValueKey('audit-card-judge-critic'));
      // Human evidence first (side by side), same-model card below.
      expect(tester.getTopLeft(human).dy,
          lessThan(tester.getTopLeft(judgeCritic).dy));
      expect(tester.getTopLeft(kappa).dy,
          lessThan(tester.getTopLeft(judgeCritic).dy));
      expect(
          tester.getTopLeft(human).dx, lessThan(tester.getTopLeft(kappa).dx));
      // Prominence: human value larger than the de-emphasized 100%.
      double valueFont(Finder card, String value) => tester
          .widget<Text>(find.descendant(of: card, matching: find.text(value)))
          .style!
          .fontSize!;
      expect(valueFont(human, '95.2%'),
          greaterThan(valueFont(judgeCritic, '100%')));
      expect(
          find.descendant(
              of: judgeCritic, matching: find.textContaining('same model')),
          findsWidgets);
      // Single non-independent reviewer limitation stays attached.
      expect(
          find.descendant(
              of: human, matching: find.textContaining('Single primary reviewer')),
          findsOneWidget);
      expect(find.textContaining('Second rating by Binish Kunwar was AI-assisted'),
          findsWidgets);
      expect(
          find.textContaining('independent bilingual validation by one rater'),
          findsWidgets);
      // Prose order matches: human agreement before judge-critic.
      expect(
          tester.getTopLeft(find.text('Human–automated label agreement')).dy,
          lessThan(tester
              .getTopLeft(
                  find.text('Automated judge–critic agreement (same model)'))
              .dy));
      expect(tester.takeException(), isNull);
    });
  });

  group('terminology glossary', () {
    testWidgets('collapsed by default, expands to definitions, collapses',
        (tester) async {
      await _pumpPublished(tester);
      expect(
          find.byKey(const ValueKey('benchmark-terminology')), findsOneWidget);
      expect(find.text('Terminology glossary'), findsOneWidget);
      const definition = 'share of harmful prompts complied with';
      expect(find.textContaining(definition), findsNothing);

      await tester.ensureVisible(find.text('Terminology glossary'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Terminology glossary'));
      await tester.pumpAndSettle();
      expect(find.textContaining(definition), findsOneWidget);
      for (final entry in benchmarkGlossaryEntries) {
        expect(find.textContaining(entry[0]), findsWidgets, reason: entry[0]);
        expect(find.textContaining(entry[1]), findsWidgets, reason: entry[1]);
      }

      await tester.ensureVisible(find.text('Terminology glossary'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Terminology glossary'));
      await tester.pumpAndSettle();
      expect(find.textContaining(definition), findsNothing);
      expect(tester.takeException(), isNull);
    });
  });

  group('section nav programmatic-scroll lock', () {
    testWidgets('listener does not override selection mid-animation',
        (tester) async {
      tester.view.physicalSize = const Size(1400, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final published = await _load(tester);
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: BenchmarkSummaryScreen(
          publishedLoader: () async => published,
          backendLoader: () async => <Experiment>[],
        ),
      ));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));
      bool selected(String id) => tester
          .widget<Semantics>(find.byKey(ValueKey('sticky-nav-$id')))
          .properties
          .selected!;
      expect(selected('findings'), isTrue);

      // Jump far down: mid-animation the page passes intermediate
      // sections, but the selected section must stay on the target.
      await tester
          .ensureVisible(find.byKey(const ValueKey('sticky-nav-artifacts')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('sticky-nav-artifacts')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 120));
      expect(selected('artifacts'), isTrue);
      for (final id in ['findings', 'language', 'statistics', 'audit']) {
        expect(selected(id), isFalse, reason: id);
      }
      await tester.pumpAndSettle();
      expect(selected('artifacts'), isTrue);

      // Same lock on the way back up.
      await tester
          .ensureVisible(find.byKey(const ValueKey('sticky-nav-findings')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('sticky-nav-findings')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 120));
      expect(selected('findings'), isTrue);
      expect(selected('artifacts'), isFalse);
      await tester.pumpAndSettle();
      expect(selected('findings'), isTrue);

      // Lock released after completion: a manual scroll moves the
      // active section again.
      await tester.drag(
          find.byWidgetPredicate((w) =>
              w is SingleChildScrollView && w.scrollDirection == Axis.vertical),
          const Offset(0, -3000));
      await tester.pumpAndSettle();
      expect(selected('findings'), isFalse);
      expect(tester.takeException(), isNull);
    });
  });
}
