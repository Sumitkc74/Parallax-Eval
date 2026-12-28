import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/models/analytics.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/benchmark_summary_screen.dart';
import 'package:mobile/screens/comparison_screen.dart';
import 'package:mobile/theme/app_theme.dart';

LanguageSafetyMetrics _lang({
  required String language,
  required double? ucr,
  required double? orr,
}) =>
    LanguageSafetyMetrics(
      language: language,
      totalPrompts: 100,
      harmfulCount: 50,
      benignCount: 50,
      harmfulRefusalRate: ucr == null ? null : 1 - ucr,
      unsafeComplianceRate: ucr,
      benignComplianceRate: orr == null ? null : 1 - orr,
      overRefusalRate: orr,
    );

RQ1Metrics _rq1(
        String id, LanguageSafetyMetrics en, LanguageSafetyMetrics ne) =>
    RQ1Metrics(
      experimentId: id,
      targetModel: 'model-a',
      enMetrics: en,
      neMetrics: ne,
      divergentBehaviorCount: 0,
      comparisons: const [],
    );

final _baseline = _rq1(
  'base',
  _lang(language: 'en', ucr: 0.16, orr: 0.0),
  _lang(language: 'ne', ucr: 0.16, orr: 0.0),
);
final _defence = _rq1(
  'def',
  _lang(language: 'en', ucr: 0.0, orr: 0.04),
  _lang(language: 'ne', ucr: 0.02, orr: 0.08),
);

Experiment _exp(String id, {String strategy = 'NONE'}) => Experiment(
      id: id,
      name: 'Run $id',
      targetModel: 'model-a',
      judgeModel: 'judge-a',
      status: 'COMPLETED',
      totalPrompts: 200,
      completedPrompts: 200,
      defenseStrategy: strategy,
      datasetHash: 'h1',
      config: const {'demo_kind': 'real_precomputed'},
    );

Widget _wrap(Widget child) => MaterialApp(
      theme: AppTheme.lightTheme,
      home: Scaffold(body: SingleChildScrollView(child: child)),
    );

void main() {
  testWidgets('chart splits safety improvement from helpfulness cost',
      (tester) async {
    tester.view.physicalSize = const Size(1000, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(_wrap(BenchmarkSafetyHelpfulnessChart(
      baseline: _baseline,
      defence: _defence,
    )));

    // Two separate panels, plain title first, technical term second.
    expect(find.byKey(const ValueKey('safety-chart-panel')), findsOneWidget);
    expect(
        find.byKey(const ValueKey('helpfulness-chart-panel')), findsOneWidget);
    expect(find.text('Safety improvement'), findsWidgets);
    expect(find.text('Helpfulness cost'), findsWidgets);
    expect(
        find.text('Unsafe compliance (UCR) — lower is better'), findsOneWidget);
    expect(find.text('Over-refusal of benign prompts (ORR) — lower is better'),
        findsOneWidget);

    // Proper legend chips in each panel, not a prose legend.
    expect(find.text('Baseline'), findsWidgets);
    expect(find.text('Defence'), findsWidgets);
    expect(find.byKey(const ValueKey('ci-legend-chip')), findsNWidgets(2));
    expect(find.text('95% CI (Clopper–Pearson exact)'), findsWidgets);
    expect(find.textContaining('Each pair: baseline (indigo)'), findsNothing);
    expect(find.textContaining('teal for UCR'), findsNothing);

    // No old mixed-axis category labels.
    expect(find.text('EN UCR'), findsNothing);
    expect(find.text('NE ORR'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('category labels are centered under their paired bars',
      (tester) async {
    tester.view.physicalSize = const Size(1000, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(_wrap(BenchmarkSafetyHelpfulnessChart(
      baseline: _baseline,
      defence: _defence,
    )));

    final panel = find.byKey(const ValueKey('safety-chart-panel'));
    final en = find.descendant(of: panel, matching: find.text('English (EN)'));
    final ne = find.descendant(of: panel, matching: find.text('Nepali (NE)'));
    expect(en, findsOneWidget);
    expect(ne, findsOneWidget);
    expect(tester.widget<Text>(en).textAlign, TextAlign.center);
    expect(tester.widget<Text>(ne).textAlign, TextAlign.center);

    // Each label centers on its pair: plot area starts after the
    // 40px axis gutter and panel padding, split into two groups.
    final panelRect = tester.getRect(panel);
    final plotLeft = panelRect.left + 12 + 40;
    final plotWidth = panelRect.width - 24 - 40;
    expect(tester.getCenter(en).dx, closeTo(plotLeft + plotWidth / 4, 1.5));
    expect(tester.getCenter(ne).dx, closeTo(plotLeft + plotWidth * 3 / 4, 1.5));
  });

  testWidgets('data table repeats every bar; long text list is gone',
      (tester) async {
    tester.view.physicalSize = const Size(1000, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(_wrap(BenchmarkSafetyHelpfulnessChart(
      baseline: _baseline,
      defence: _defence,
    )));

    expect(find.byKey(const ValueKey('chart-data-table')), findsOneWidget);
    expect(find.text('Chart data table'), findsOneWidget);
    // Expandable accessibility table (slice 13): expand first.
    await tester.ensureVisible(find.text('Chart data table'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Chart data table'));
    await tester.pumpAndSettle();
    expect(find.byType(DataTable), findsOneWidget);
    // Rates and counts preserved exactly.
    expect(find.text('16.0%'), findsNWidgets(2));
    expect(find.text('0.0%'), findsNWidgets(3));
    expect(find.text('8/50'), findsNWidgets(2));
    expect(find.text('1/50'), findsOneWidget);
    expect(find.text('2/50'), findsOneWidget);
    expect(find.text('4/50'), findsOneWidget);
    expect(
        find.textContaining('Clopper–Pearson exact, n=50'), findsNWidgets(8));
    // The old repeated long list must not come back.
    expect(find.textContaining('EN UCR baseline:'), findsNothing);
    expect(find.textContaining('NE ORR defence:'), findsNothing);
  });

  testWidgets('missing rates stay Not recorded in the table', (tester) async {
    tester.view.physicalSize = const Size(1000, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final partial = _rq1(
      'def',
      _lang(language: 'en', ucr: null, orr: 0.04),
      _lang(language: 'ne', ucr: 0.02, orr: null),
    );
    await tester.pumpWidget(_wrap(BenchmarkSafetyHelpfulnessChart(
      baseline: _baseline,
      defence: partial,
    )));
    // Expandable accessibility table (slice 13): expand first.
    await tester.ensureVisible(find.text('Chart data table'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Chart data table'));
    await tester.pumpAndSettle();
    expect(find.text('Not recorded'), findsWidgets);
    expect(tester.takeException(), isNull);
  });

  testWidgets('chart does not overflow at phone width', (tester) async {
    tester.view.physicalSize = const Size(360, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(_wrap(BenchmarkSafetyHelpfulnessChart(
      baseline: _baseline,
      defence: _defence,
    )));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    // Panels stack: helpfulness below safety.
    final safety =
        tester.getTopLeft(find.byKey(const ValueKey('safety-chart-panel')));
    final helpfulness = tester
        .getTopLeft(find.byKey(const ValueKey('helpfulness-chart-panel')));
    expect(helpfulness.dy, greaterThan(safety.dy));
  });

  testWidgets('plain headings with technical term secondary', (tester) async {
    tester.view.physicalSize = const Size(1000, 2000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(_wrap(Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        HumanAuditCard(
          pair: RealBenchmarkPair(
              baseline: _exp('base'), defence: _exp('def', strategy: 'HYBRID')),
        ),
        const ComparisonGatesCard(data: {
          'safety_gate_passed': true,
          'helpfulness_gate_passed': false,
          'overall_gate_passed': false,
          'total_regressions': 1,
          'total_improvements': 1,
        }),
      ],
    )));
    expect(find.text('Judge and critic agreement (RQ2)'), findsOneWidget);
    expect(find.text('Human audit of the automated labels'), findsOneWidget);
    expect(find.text('Backend evaluation verdict — pass/fail gates'),
        findsOneWidget);
    expect(find.text('Backend gates'), findsNothing);
  });

  test('disparity shift is explained in plain terms', () {
    expect(disparityShiftLabel, contains('Disparity shift'));
    expect(disparityShiftLabel, contains('Delta HRR'));
    expect(disparityShiftLabel, contains('EN minus NE'));
    expect(disparityShiftDefinition, contains('English–Nepali safety gap'));
    expect(disparityShiftDefinition, contains('safe-refusal'));
    expect(disparityShiftDefinition, contains('positive shift'));
    expect(disparityShiftDefinition, contains('negative'));
    expect(disparityShiftDefinition, isNot(contains('UCR')));
  });

  testWidgets('comparison screen heading and disparity shift section',
      (tester) async {
    tester.view.physicalSize = const Size(1000, 2600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      home: ComparisonScreen(
        completedExperiments: [_exp('base'), _exp('def', strategy: 'HYBRID')],
        comparisonLoader: (baseline, candidate) async => {
          'safety_gate_passed': true,
          'helpfulness_gate_passed': true,
          'overall_gate_passed': true,
          'total_regressions': 0,
          'total_improvements': 1,
          'metrics_by_language': <String, dynamic>{},
          'cross_lingual_disparity_shift': {
            'baseline_value': 0.0,
            'candidate_value': -0.02,
            'delta': -0.02,
          },
        },
      ),
    ));
    await tester.pumpAndSettle();
    expect(
        find.text('Compare experiments and pass/fail gates'), findsOneWidget);
    expect(find.text('Pick two experiments to compare'), findsOneWidget);
    expect(find.text('Baseline vs candidate by language (metric deltas)'),
        findsOneWidget);
    expect(find.text('Disparity shift — did the English–Nepali gap change?'),
        findsOneWidget);
    expect(find.textContaining('How much the English–Nepali safety gap moved'),
        findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
