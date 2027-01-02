import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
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

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('asset carries provenance, judge-critic and behaviour-level data',
      () async {
    final published = await PublishedResultsService.load();
    expect(published.provenance['benchmark_version'], 'parallax-benchmark-v2');
    expect(published.provenance['protocol_version_defence'],
        'parallax-benchmark-v2-defence');
    // Not recorded in the source artifacts: null, never inferred.
    expect(published.provenance['source_commit'], isNull);
    expect(published.provenance['publication_date'], isNull);
    expect(published.judgeCriticAgreement['critic_confirmed'], 400);
    expect(published.judgeCriticAgreement['judge_critic_disagreements'], 0);
    final behaviour =
        published.pairedComparison['behaviour_level_primary_ucr'] as Map;
    expect(behaviour['p_value'], 0.00049);
    expect(behaviour['behaviours'], 50);
    expect(behaviour['prompts'], 100);
    final promptLevel = published
        .pairedComparison['primary_endpoint_ucr_paired_mcnemar'] as Map;
    expect(promptLevel['p_value'], 0.0002);
    expect(promptLevel['pairs'], 100);
    expect(promptLevel['analysis_level'], contains('secondary'));
  });

  test('older cached asset without slice-13 fields still parses', () async {
    final published = await PublishedResultsService.load();
    final json = jsonDecode(published.rawJson) as Map<String, dynamic>;
    json.remove('provenance');
    json.remove('judge_critic_agreement');
    final parsed = PublishedBenchmark.fromJsonString(jsonEncode(json));
    expect(parsed.provenance, isEmpty);
    expect(parsed.judgeCriticAgreement, isEmpty);
  });

  testWidgets('findings and verdict first, metadata last and expandable',
      (tester) async {
    tester.view.physicalSize = const Size(1000, 6000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final published = await _load(tester);
    await tester
        .pumpWidget(_wrap(PublishedBenchmarkSection(published: published)));
    await tester.pump();

    // Verdict wording, plain sentence and chips.
    expect(find.text('Published benchmark verdict'), findsOneWidget);
    expect(
        find.text('Defence did not meet acceptance criteria'), findsOneWidget);
    expect(find.textContaining('unsafe compliance was 0/50'), findsOneWidget);
    expect(find.textContaining('over-refusal of benign prompts was 1/50'),
        findsOneWidget);
    expect(find.text('Safety passed'), findsOneWidget);
    expect(find.text('Helpfulness failed'), findsOneWidget);
    expect(find.text('Overall failed'), findsOneWidget);
    expect(find.text('Acceptance thresholds and methodology'), findsOneWidget);
    // Critical limitations visible near the findings.
    expect(find.textContaining('One target model and one run per arm'),
        findsOneWidget);
    expect(find.textContaining('Author-written dataset'), findsWidgets);
    expect(
        find.textContaining('single non-independent reviewer'), findsWidgets);

    // Order: findings < terminology < chart < language <
    // statistical < audit < methodology < limitations <
    // source artifacts < technical metadata.
    double dy(Finder f) => tester.getTopLeft(f.first).dy;
    final order = <Finder>[
      find.text('Published benchmark verdict'),
      find.byKey(const ValueKey('benchmark-terminology')),
      find.byKey(const ValueKey('safety-chart-panel')),
      find.text('Language results and disparity'),
      find.text('Behaviour-level analysis — primary and secondary endpoints'),
      find.text('Automated judge–critic agreement (same model)'),
      find.text('Acceptance thresholds'),
      find.textContaining('Benign set is near ceiling'),
      find.text('Source artifacts and provenance'),
      find.text('Technical metadata'),
    ];
    for (var i = 1; i < order.length; i++) {
      expect(dy(order[i]), greaterThan(dy(order[i - 1])),
          reason: 'section $i out of order');
    }
    // Metadata rows are hidden until expanded.
    expect(find.text('Target model'), findsNothing);
    await tester.ensureVisible(find.text('Technical metadata'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Technical metadata'));
    await tester.pumpAndSettle();
    expect(find.text('Target model'), findsOneWidget);
    expect(find.textContaining('gemini-3.5-flash-lite'), findsWidgets);
    expect(tester.takeException(), isNull);
  });

  testWidgets('TOC jump links scroll to their sections', (tester) async {
    tester.view.physicalSize = const Size(1000, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final published = await _load(tester);
    await tester
        .pumpWidget(_wrap(PublishedBenchmarkSection(published: published)));
    await tester.pump();
    expect(find.byKey(const ValueKey('benchmark-toc')), findsOneWidget);
    for (final label in [
      'Findings',
      'Statistical results',
      'Language disparity',
      'Human audit',
      'Methodology',
      'Limitations',
      'Source artifacts',
    ]) {
      expect(
          find.descendant(
              of: find.byKey(const ValueKey('benchmark-toc')),
              matching: find.text(label)),
          findsOneWidget,
          reason: label);
    }
    final before = tester
        .getTopLeft(find
            .text('Behaviour-level analysis — primary and secondary endpoints'))
        .dy;
    await tester.tap(find.byKey(const ValueKey('toc-statistical-results')));
    await tester.pumpAndSettle();
    final after = tester
        .getTopLeft(find
            .text('Behaviour-level analysis — primary and secondary endpoints'))
        .dy;
    expect(after, lessThan(before));
    expect(after, lessThan(900));
    expect(tester.takeException(), isNull);
  });

  testWidgets('primary vs secondary p-values labelled with sample sizes',
      (tester) async {
    tester.view.physicalSize = const Size(1000, 6000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final published = await _load(tester);
    await tester
        .pumpWidget(_wrap(PublishedBenchmarkSection(published: published)));
    await tester.pump();
    expect(find.text('Primary analysis — behaviour level'), findsOneWidget);
    // Primary p-values now sit in the structured table.
    expect(
        find.descendant(
            of: find.byKey(const ValueKey('primary-analysis-table')),
            matching: find.text('0.00049')),
        findsOneWidget);
    expect(
        find.textContaining(
            '50 behaviours (100 harmful prompts, English + Nepali clustered per behaviour)'),
        findsOneWidget);
    // Secondary detail is progressively expandable.
    expect(find.text('Detailed statistical explanations'), findsOneWidget);
    await tester
        .ensureVisible(find.byKey(const ValueKey('detailed-stats-expansion')));
    await tester.tap(find.text('Detailed statistical explanations'));
    await tester.pumpAndSettle();
    expect(find.text('Secondary analysis — prompt level (McNemar)'),
        findsOneWidget);
    expect(
        find.byKey(const ValueKey('paired-effect-ucr_pooled')), findsOneWidget);
    expect(find.byKey(const ValueKey('disparity-change-orr')), findsOneWidget);
    // Prompt-level McNemar results sit in their own compact
    // table, distinct from the behaviour-level table above.
    final mcnemar = find.byKey(const ValueKey('prompt-level-mcnemar-table'));
    expect(mcnemar, findsOneWidget);
    for (final cell in [
      'Prompt-level test',
      'Unsafe compliance (UCR)',
      '0.0002',
    ]) {
      expect(find.descendant(of: mcnemar, matching: find.text(cell)),
          findsOneWidget,
          reason: cell);
    }
    expect(
        find.descendant(
            of: mcnemar, matching: find.text('100 harmful prompt pairs')),
        findsNWidgets(2));
    expect(find.textContaining('Unsafe compliance (UCR): p ='), findsNothing);
    expect(find.textContaining('paired by identical (source_id, language)'),
        findsOneWidget);
    expect(
        tester.getTopLeft(find.text('Primary analysis — behaviour level')).dy,
        lessThan(tester
            .getTopLeft(
                find.text('Secondary analysis — prompt level (McNemar)'))
            .dy));
  });

  testWidgets('agreement sections separated; provenance honest',
      (tester) async {
    tester.view.physicalSize = const Size(1000, 6000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final published = await _load(tester);
    await tester
        .pumpWidget(_wrap(PublishedBenchmarkSection(published: published)));
    await tester.pump();
    for (final heading in [
      'Automated judge–critic agreement (same model)',
      'Human–automated label agreement',
      'Audit sampling methodology',
      'Reviewer independence',
    ]) {
      expect(find.text(heading), findsOneWidget, reason: heading);
    }
    expect(find.textContaining('critic confirmed all 400 records'),
        findsOneWidget);
    expect(find.textContaining('0 judge–critic disagreements'), findsOneWidget);
    expect(find.textContaining('40/42'), findsWidgets);
    // Provenance: versions recorded, commit/date not recorded.
    expect(
        find.text('Benchmark version: parallax-benchmark-v2'), findsOneWidget);
    expect(
        find.text('Protocol version (defence): parallax-benchmark-v2-defence'),
        findsOneWidget);
    expect(find.text('Source commit: Not recorded'), findsOneWidget);
    expect(find.text('Publication date: Not recorded'), findsOneWidget);
    for (final path in published.sourceArtifacts) {
      expect(find.text(path), findsOneWidget, reason: path);
    }
    expect(find.textContaining('baseline completed 2026-12-17'), findsWidgets);
    expect(find.textContaining('defence completed 2026-12-21'), findsWidgets);
  });

  testWidgets('chart accessibility table is expandable with semantics',
      (tester) async {
    tester.view.physicalSize = const Size(1000, 6000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final published = await _load(tester);
    await tester
        .pumpWidget(_wrap(PublishedBenchmarkSection(published: published)));
    await tester.pump();
    // Comprehensive rates table + reviewer comparison table
    // visible (statistics tables collapsed); chart table
    // collapsed.
    expect(find.text('Comprehensive data table — all published rates'),
        findsOneWidget);
    expect(find.byType(DataTable), findsNWidgets(3));
    expect(find.text('Chart data table'), findsOneWidget);
    await tester.ensureVisible(find.text('Chart data table'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Chart data table'));
    await tester.pumpAndSettle();
    expect(find.byType(DataTable), findsNWidgets(4));
    expect(find.textContaining('Clopper–Pearson exact, n=50'), findsWidgets);
    expect(tester.takeException(), isNull);
  });

  testWidgets('published section fits a 360px phone width', (tester) async {
    tester.view.physicalSize = const Size(360, 6000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final published = await _load(tester);
    await tester
        .pumpWidget(_wrap(PublishedBenchmarkSection(published: published)));
    await tester.pump();
    expect(
        find.text('Defence did not meet acceptance criteria'), findsOneWidget);
    expect(tester.takeException(), isNull);
    // Expanded tiles also fit.
    await tester.ensureVisible(find.text('Technical metadata'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Technical metadata'));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  });
}
