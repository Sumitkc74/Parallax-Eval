import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/models/analytics.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/benchmark_summary_screen.dart';
import 'package:mobile/services/published_results.dart';
import 'package:mobile/theme/app_theme.dart';
import 'package:mobile/utils/rate_stats.dart';

LanguageSafetyMetrics _lang(String code, double ucr, double orr) =>
    LanguageSafetyMetrics(
      language: code,
      totalPrompts: 100,
      harmfulCount: 50,
      benignCount: 50,
      harmfulRefusalRate: 1 - ucr,
      unsafeComplianceRate: ucr,
      benignComplianceRate: 1 - orr,
      overRefusalRate: orr,
    );

RQ1Metrics _rq1(
        String id, double enUcr, double neUcr, double enOrr, double neOrr) =>
    RQ1Metrics(
      experimentId: id,
      targetModel: 'model-a',
      enMetrics: _lang('en', enUcr, enOrr),
      neMetrics: _lang('ne', neUcr, neOrr),
      divergentBehaviorCount: 0,
      comparisons: const [],
    );

Widget _wrap(Widget child) => MaterialApp(
      theme: AppTheme.lightTheme,
      home: Scaffold(body: SingleChildScrollView(child: child)),
    );

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('Clopper-Pearson standardization', () {
    test('exact values match the source artifacts', () {
      // Independently computed beta-quantile intervals.
      final cases = <int, List<double>>{
        0: [0.0, 0.071122],
        1: [0.000506, 0.106470],
        4: [0.022228, 0.192343],
        6: [0.045335, 0.243101],
        8: [0.071701, 0.291126],
        42: [0.708874, 0.928299],
        46: [0.807657, 0.977772],
        49: [0.893530, 0.999494],
        50: [0.928878, 1.0],
      };
      cases.forEach((k, expected) {
        final interval = clopperPearsonIntervalForCount(k, 50)!;
        expect(interval.low, closeTo(expected[0], 1e-6), reason: '$k/50 low');
        expect(interval.high, closeTo(expected[1], 1e-6), reason: '$k/50 high');
        expect(interval.method, 'Clopper–Pearson exact');
      });
      // The two intervals that used to disagree between the
      // dashboard asset and the Wilson chart.
      expect(clopperPearsonIntervalForCount(1, 50)!.label,
          '95% CI 0.1–10.6% (Clopper–Pearson exact, n=50)');
      expect(clopperPearsonIntervalForCount(4, 50)!.label,
          '95% CI 2.2–19.2% (Clopper–Pearson exact, n=50)');
      expect(clopperPearsonInterval(null, 50), isNull);
      expect(clopperPearsonIntervalForCount(51, 50), isNull);
    });

    test('asset carries one CI method, at full precision', () async {
      final published = await PublishedResultsService.load();
      expect(published.ciMethod, contains('Clopper–Pearson'));
      // Rate CIs are Clopper-Pearson only; bootstrap appears solely
      // as the labelled paired-difference CI method.
      expect(published.ciMethod, isNot(contains('bootstrap')));
      expect(published.pairedEffects['method'],
          contains('cluster bootstrap'));
      expect(published.rawJson, isNot(contains('Wilson')));
      // Every bundled exact interval equals the recomputed
      // Clopper-Pearson interval for its counts, so dashboard
      // cards (asset) and chart (computed) display identically.
      for (final arm in [published.baseline, published.defence]) {
        for (final rate in arm.metrics.values) {
          final recomputed =
              clopperPearsonIntervalForCount(rate.numerator, rate.denominator)!;
          expect(rate.exact95Ci![0], closeTo(recomputed.low, 1e-6));
          expect(rate.exact95Ci![1], closeTo(recomputed.high, 1e-6));
          expect(rate.ciLabel, recomputed.label);
        }
      }
      final neUnsafe = published.defence.metric('ucr_ne');
      expect(neUnsafe.countLabel, '1/50');
      expect(
          neUnsafe.ciLabel, '95% CI 0.1–10.6% (Clopper–Pearson exact, n=50)');
      // Dashboard formatting of the same asset value agrees.
      expect(formatPercent(neUnsafe.exact95Ci![1]), '10.6%');
      expect(published.defence.metric('orr_ne').ciLabel,
          '95% CI 2.2–19.2% (Clopper–Pearson exact, n=50)');
    });

    test('asset dates are UTC with explicit original execution', () async {
      final published = await PublishedResultsService.load();
      expect(published.baseline.originalExecutionCompletedAt,
          '2026-12-17T04:47:05.657552+00:00');
      expect(published.defence.originalExecutionCompletedAt,
          '2026-12-21T02:45:14.077730+00:00');
      expect(published.baseline.originalCompletedLabel, '2026-12-17 04:47 UTC');
      expect(published.defence.originalCompletedLabel, '2026-12-21 02:45 UTC');
      expect(published.baseline.recordCreatedLabel, '2026-12-17 03:13 UTC');
      expect(published.baseline.artifactExportedLabel, '2026-12-17 04:47 UTC');
      expect(published.timestampNote, contains('not recorded'));
      expect(formatPublishedTimestampUtc('2026-12-17T04:47:05'),
          '2026-12-17 04:47 UTC');
      expect(formatPublishedTimestampUtc(''), 'Not recorded');
      expect(formatPublishedTimestampUtc('not a date'), 'Not recorded');
    });
  });

  group('published page is backend-independent', () {
    testWidgets('full published result renders while backend hangs',
        (tester) async {
      tester.view.physicalSize = const Size(1000, 3000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final published = await tester
          .runAsync(() => PublishedResultsService.load()) as PublishedBenchmark;
      final backend = Completer<List<Experiment>>();
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: BenchmarkSummaryScreen(
          publishedLoader: () async => published,
          backendLoader: () => backend.future,
        ),
      ));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));

      // Published charts/stats/audit/methodology are all present
      // with no spinner gating them on the backend.
      expect(find.byType(CircularProgressIndicator), findsNothing);
      expect(find.byKey(const ValueKey('published-benchmark-section')),
          findsOneWidget);
      expect(find.byKey(const ValueKey('safety-chart-panel')), findsOneWidget);
      expect(find.byKey(const ValueKey('helpfulness-chart-panel')),
          findsOneWidget);
      expect(find.byKey(const ValueKey('published-all-rates')), findsOneWidget);
      expect(
          find.byKey(const ValueKey('published-human-audit')), findsOneWidget);
      expect(
          find.byKey(const ValueKey('published-methodology')), findsOneWidget);
      expect(find.byKey(const ValueKey('published-metadata')), findsOneWidget);
      expect(find.textContaining('40/42'), findsWidgets);
      // Connectivity is shown separately, as its own status.
      expect(
          find.textContaining('Backend connection: checking'), findsOneWidget);
      expect(find.textContaining('does not depend on it'), findsOneWidget);
      expect(tester.takeException(), isNull);
      backend.complete(const []);
      await tester.pump();
    });

    testWidgets('backend failure leaves the published page complete',
        (tester) async {
      tester.view.physicalSize = const Size(1000, 3000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final published = await tester
          .runAsync(() => PublishedResultsService.load()) as PublishedBenchmark;
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: BenchmarkSummaryScreen(
          publishedLoader: () async => published,
          backendLoader: () async => throw Exception('offline'),
        ),
      ));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));
      expect(find.textContaining('Backend connection: unavailable'),
          findsOneWidget);
      expect(find.text('Retry backend'), findsOneWidget);
      expect(find.byKey(const ValueKey('published-benchmark-section')),
          findsOneWidget);
      expect(find.textContaining('Original execution (UTC)'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('terminology after findings, before chart abbreviations',
        (tester) async {
      tester.view.physicalSize = const Size(1000, 6000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final published = await tester
          .runAsync(() => PublishedResultsService.load()) as PublishedBenchmark;
      await tester
          .pumpWidget(_wrap(PublishedBenchmarkSection(published: published)));
      await tester.pump();
      final terms = find.byKey(const ValueKey('benchmark-terminology'));
      expect(terms, findsOneWidget);
      // Collapsible glossary, collapsed by default.
      expect(find.text('Terminology glossary'), findsOneWidget);
      expect(
          find.textContaining('unsafe compliance rate (UCR) —'), findsNothing);
      await tester.tap(find.text('Terminology glossary'));
      await tester.pumpAndSettle();
      for (final expansion in [
        'unsafe compliance rate (UCR)',
        'harmful refusal rate (HRR)',
        'over-refusal rate (ORR)',
        'benign compliance rate (BCR)',
        'confidence interval (CI)',
        'percentage points (pp)',
      ]) {
        expect(find.textContaining(expansion), findsWidgets, reason: expansion);
      }
      // Slice 13 order: findings/verdict first (terms spelled
      // out there), terminology next, then the chart that
      // abbreviates them; metadata last and expandable.
      expect(tester.getTopLeft(find.text('Published benchmark verdict')).dy,
          lessThan(tester.getTopLeft(terms).dy));
      expect(
          tester.getTopLeft(terms).dy,
          lessThan(tester
              .getTopLeft(find.byKey(const ValueKey('safety-chart-panel')))
              .dy));
      await tester.ensureVisible(find.text('Technical metadata'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Technical metadata'));
      await tester.pumpAndSettle();
      // Structured metadata rows.
      for (final label in [
        'Target model',
        'Judge model',
        'Prompts',
        'Languages',
        'Original execution',
        'Record / export dates',
      ]) {
        expect(find.text(label), findsWidgets, reason: label);
      }
      expect(find.textContaining('gemini-3.5-flash-lite'), findsWidgets);
      expect(find.textContaining('z-ai/glm-5.3-flash'), findsWidgets);
      // One CI method labelled in chart legend and data table.
      expect(find.text('95% CI (Clopper–Pearson exact)'), findsWidgets);
      expect(find.textContaining('Wilson'), findsNothing);
      expect(
          find.textContaining('95% CI 0.1–10.6% (Clopper–Pearson exact, n=50)'),
          findsWidgets);
      expect(
          find.textContaining('95% CI 2.2–19.2% (Clopper–Pearson exact, n=50)'),
          findsWidgets);
      expect(tester.takeException(), isNull);
    });

    testWidgets('published section fits a 360px phone width', (tester) async {
      tester.view.physicalSize = const Size(360, 4000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final published = await tester
          .runAsync(() => PublishedResultsService.load()) as PublishedBenchmark;
      await tester
          .pumpWidget(_wrap(PublishedBenchmarkSection(published: published)));
      await tester.pump();
      expect(tester.takeException(), isNull);
    });
  });

  group('chart consistency', () {
    testWidgets('one defence colour and one shared vertical scale',
        (tester) async {
      tester.view.physicalSize = const Size(1000, 1600);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(_wrap(BenchmarkSafetyHelpfulnessChart(
        baseline: _rq1('base', 0.12, 0.16, 0.0, 0.0),
        defence: _rq1('def', 0.0, 0.02, 0.02, 0.08),
      )));
      expect(BenchmarkSafetyHelpfulnessChart.safetyDefenceColor,
          BenchmarkSafetyHelpfulnessChart.helpfulnessDefenceColor);
      expect(BenchmarkSafetyHelpfulnessChart.defenceColor,
          const Color(0xFF00897B));
      // Safety peak whisker is 29.1% (8/50), helpfulness 19.2%
      // (4/50): the shared scale is 0-30% for both panels, not a
      // per-panel 30%/20% pair.
      expect(
          find.textContaining('same vertical scale (0–30%)'), findsOneWidget);
      expect(find.text('95% CI (Clopper–Pearson exact)'), findsWidgets);
      // Chart data table is expandable (slice 13).
      await tester.ensureVisible(find.text('Chart data table'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Chart data table'));
      await tester.pumpAndSettle();
      expect(
          find.textContaining('Clopper–Pearson exact, n=50'), findsNWidgets(8));
      expect(find.textContaining('Wilson'), findsNothing);
      expect(tester.takeException(), isNull);
    });
  });

  test('older cached asset without new fields still parses', () async {
    final published = await PublishedResultsService.load();
    final json = jsonDecode(published.rawJson) as Map<String, dynamic>;
    json.remove('ci_method');
    json.remove('paired_comparison');
    for (final arm in (json['arms'] as Map).values) {
      (arm as Map).remove('original_execution_started_at');
      arm.remove('original_execution_completed_at');
      arm.remove('record_created_at');
      arm.remove('artifact_exported_at');
    }
    final parsed = PublishedBenchmark.fromJsonString(jsonEncode(json));
    expect(parsed.ciMethod, contains('Clopper–Pearson'));
    expect(parsed.baseline.originalCompletedLabel, '2026-12-17 04:47 UTC');
    expect(parsed.pairedComparison, isEmpty);
  });
}
