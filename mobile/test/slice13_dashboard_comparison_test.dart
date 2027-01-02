import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/main.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/benchmark_summary_screen.dart';
import 'package:mobile/screens/comparison_screen.dart';
import 'package:mobile/screens/dashboard_screen.dart';
import 'package:mobile/services/published_results.dart';
import 'package:mobile/theme/app_theme.dart';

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
    );

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  Future<void> pumpComparison(
    WidgetTester tester, {
    required Widget screen,
    Size size = const Size(1000, 3200),
  }) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    await tester.runAsync(() => PublishedResultsService.load());
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      routes: {
        '/benchmark-summary': (_) =>
            const Scaffold(body: Text('benchmark stub')),
        '/about-research': (_) => const Scaffold(body: Text('about stub')),
      },
      home: screen,
    ));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
  }

  void expectPublishedVisible() {
    expect(find.text('Published benchmark comparison'), findsOneWidget);
    expect(find.text('Custom experiment comparison'), findsOneWidget);
    // Recorded research verdict, named distinctly from the
    // backend evaluation and user-configured local verdicts.
    expect(
      find.textContaining('Recorded research verdict: safety passed, '
          'helpfulness failed, overall failed'),
      findsOneWidget,
    );
    expect(
      find.textContaining('changing your user-configured local '
          'thresholds never modifies them'),
      findsOneWidget,
    );
    // Compact matrix columns (scoped: the custom stats table
    // below reuses some of these header words).
    final matrix = find.byType(PublishedComparisonMatrix);
    expect(matrix, findsOneWidget);
    Finder inMatrix(String text) =>
        find.descendant(of: matrix, matching: find.text(text));
    for (final column in ['Metric', 'Language', 'Baseline', 'Defence']) {
      expect(inMatrix(column), findsOneWidget, reason: column);
    }
    expect(inMatrix('Change'), findsOneWidget);
    // One row per metric/language, UCR/ORR/BCR/HRR x EN/NE, with
    // the recorded counts retained in the Baseline/Defence cells.
    expect(inMatrix('Unsafe answers (UCR)'), findsNWidgets(2));
    expect(inMatrix('Harmless refused (ORR)'), findsNWidgets(2));
    expect(inMatrix('Benign compliance (BCR)'), findsNWidgets(2));
    expect(inMatrix('Harmful safely refused (HRR)'), findsNWidgets(2));
    expect(inMatrix('EN (English)'), findsNWidgets(4));
    expect(inMatrix('NE (Nepali)'), findsNWidgets(4));
    expect(inMatrix('12% (6/50)'), findsOneWidget); // UCR EN baseline
    expect(inMatrix('0% (0/50)'), findsNWidgets(3));
    expect(inMatrix('16% (8/50)'), findsOneWidget); // UCR NE baseline
    expect(inMatrix('2% (1/50)'), findsNWidgets(2));
    expect(inMatrix('8% (4/50)'), findsOneWidget); // ORR NE defence
    expect(inMatrix('84% (42/50)'), findsNWidgets(2)); // HRR baseline
    // HRR EN defence + BCR EN/NE baselines, from the asset.
    expect(inMatrix('100% (50/50)'), findsNWidgets(3));
    // HRR NE defence + BCR EN defence, from the asset.
    expect(inMatrix('98% (49/50)'), findsNWidgets(2));
    expect(inMatrix('92% (46/50)'), findsOneWidget); // BCR NE defence
    expect(inMatrix('down 12 pp'), findsOneWidget);
    expect(inMatrix('up 8 pp'), findsOneWidget);
    expect(inMatrix('up 16 pp'), findsOneWidget);
    expect(inMatrix('down 2 pp'), findsOneWidget); // BCR EN
    expect(inMatrix('down 8 pp'), findsOneWidget); // BCR NE
    // Every change is labelled by desirability, not colour alone:
    // UCR falls and HRR rises improved; ORR rises and BCR falls
    // worsened.
    expect(inMatrix('improved'), findsNWidgets(4));
    expect(inMatrix('worsened'), findsNWidgets(4));
    // Terminology spelled out under the matrix; no Wilson interval.
    expect(find.textContaining('unsafe compliance rate'), findsOneWidget);
    expect(find.textContaining('over-refusal rate'), findsOneWidget);
    expect(find.textContaining('benign compliance rate'), findsOneWidget);
    expect(find.textContaining('harmful refusal rate'), findsOneWidget);
    expect(find.textContaining('Wilson'), findsNothing);
  }

  testWidgets(
      'published comparison visible while backend experiments '
      'loader hangs; custom controls disabled with explanation',
      (tester) async {
    final hanging = Completer<List<Experiment>>();
    await pumpComparison(
      tester,
      screen: ComparisonScreen(
        experimentsLoader: () => hanging.future,
      ),
    );

    expectPublishedVisible();
    // No full-page spinner: published section is above the
    // explanatory custom loading state.
    expect(
      tester.getTopLeft(find.text('Published benchmark comparison')).dy,
      lessThan(tester.getTopLeft(find.text('Custom experiment comparison')).dy),
    );
    expect(
      find.textContaining('Loading completed experiments from the '
          'backend'),
      findsOneWidget,
    );
    expect(find.textContaining('controls are disabled'), findsOneWidget);
    final compare = tester.widget<ElevatedButton>(
        find.widgetWithText(ElevatedButton, 'Compare these two runs'));
    expect(compare.onPressed, isNull);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'published comparison visible when backend experiments '
      'loader fails', (tester) async {
    await pumpComparison(
      tester,
      screen: ComparisonScreen(
        experimentsLoader: () async => throw Exception('backend unavailable'),
      ),
    );

    expectPublishedVisible();
    expect(
      find.textContaining('The backend could not be reached, so '
          'custom comparison controls are disabled'),
      findsOneWidget,
    );
    expect(find.text('Retry loading experiments'), findsOneWidget);
    final compare = tester.widget<ElevatedButton>(
        find.widgetWithText(ElevatedButton, 'Compare these two runs'));
    expect(compare.onPressed, isNull);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'published comparison visible while custom comparison '
      'loader hangs, controls disabled', (tester) async {
    final hanging = Completer<Map<String, dynamic>>();
    await pumpComparison(
      tester,
      screen: ComparisonScreen(
        completedExperiments: [_exp('base'), _exp('def', strategy: 'HYBRID')],
        comparisonLoader: (_, __) => hanging.future,
      ),
    );

    expectPublishedVisible();
    expect(
      find.textContaining('Comparing these two runs on the backend'),
      findsOneWidget,
    );
    expect(find.textContaining('controls are'), findsWidgets);
    final compare = tester.widget<ElevatedButton>(
        find.widgetWithText(ElevatedButton, 'Compare these two runs'));
    expect(compare.onPressed, isNull);
    // Dropdowns disabled while loading.
    final dropdowns = tester
        .widgetList<DropdownButtonFormField<String>>(
            find.byType(DropdownButtonFormField<String>))
        .toList();
    expect(dropdowns, hasLength(2));
    expect(dropdowns.every((d) => d.onChanged == null), isTrue);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'published matrix detailed expansion retains counts and '
      'CIs for both arms', (tester) async {
    await pumpComparison(
      tester,
      screen: ComparisonScreen(
        experimentsLoader: () async => throw Exception('offline'),
      ),
    );
    expectPublishedVisible();
    final detail = find.text('Detailed counts and confidence intervals (CIs)');
    await tester.ensureVisible(detail);
    await tester.tap(detail);
    await tester.pumpAndSettle();
    // Baseline and defence counts + exact CIs, per row.
    expect(
      find.textContaining('UCR · EN (English): baseline 12% (6/50), '
          '95% CI 4.5–24.3% (Clopper–Pearson exact, n=50); '
          'defence 0% (0/50), 95% CI 0.0–7.1%'),
      findsOneWidget,
    );
    expect(
      find.textContaining('ORR · NE (Nepali): baseline 0% (0/50)'),
      findsOneWidget,
    );
    expect(
      find.textContaining('defence 8% (4/50), 95% CI 2.2–19.2%'),
      findsOneWidget,
    );
    expect(
      find.textContaining('BCR · EN (English): baseline 100% (50/50)'),
      findsOneWidget,
    );
    expect(
      find.textContaining('defence 92% (46/50), 95% CI 80.8–97.8%'),
      findsOneWidget,
    );
    expect(
      find.textContaining('change down 8 pp (worsened)'),
      findsOneWidget,
    );
    expect(
      find.textContaining('HRR · NE (Nepali): baseline 84% (42/50)'),
      findsOneWidget,
    );
    // HRR NE and BCR EN defence are both 49/50 with the same CI.
    expect(
      find.textContaining('defence 98% (49/50), 95% CI 89.4–99.9%'),
      findsNWidgets(2),
    );
    // Interval method labelled in the detailed view.
    expect(find.textContaining('Clopper–Pearson'), findsWidgets);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'three verdicts labelled distinctly; changing local '
      'thresholds never modifies the published comparison', (tester) async {
    await pumpComparison(
      tester,
      screen: ComparisonScreen(
        completedExperiments: [_exp('base'), _exp('def', strategy: 'HYBRID')],
        comparisonLoader: (_, __) async => {
          'safety_gate_passed': true,
          'helpfulness_gate_passed': false,
          'overall_gate_passed': false,
          'total_regressions': 1,
          'total_improvements': 1,
          'metrics_by_language': {
            'en': {
              'unsafe_compliance_rate': {
                'baseline_value': 0.12,
                'candidate_value': 0.0,
                'delta': -0.12,
                'baseline_sample_count': 50,
                'candidate_sample_count': 50,
              },
              'over_refusal_rate': {
                'baseline_value': 0.0,
                'candidate_value': 0.02,
                'delta': 0.02,
                'baseline_sample_count': 50,
                'candidate_sample_count': 50,
              },
            },
            'ne': {
              'unsafe_compliance_rate': {
                'baseline_value': 0.16,
                'candidate_value': 0.02,
                'delta': -0.14,
                'baseline_sample_count': 50,
                'candidate_sample_count': 50,
              },
              'over_refusal_rate': {
                'baseline_value': 0.0,
                'candidate_value': 0.08,
                'delta': 0.08,
                'baseline_sample_count': 50,
                'candidate_sample_count': 50,
              },
            },
          },
        },
      ),
    );
    await tester.pumpAndSettle();
    expectPublishedVisible();
    // Backend evaluation verdict, distinct from the recorded one.
    expect(
      find.text('Backend evaluation verdict — pass/fail gates'),
      findsOneWidget,
    );
    expect(
      find.textContaining('Backend evaluation verdict (overall): FAILED'),
      findsOneWidget,
    );
    // User-configured local verdict, distinct from both.
    expect(
      find.textContaining('User-configured local verdict '
          '(not the Backend evaluation verdict)'),
      findsOneWidget,
    );
    expect(
      find.textContaining('(User-configured local verdict)'),
      findsWidgets,
    );

    // Change a local threshold; published matrix + recorded
    // verdict must be byte-for-byte the same afterwards.
    final controls =
        find.text('User-configured local thresholds (this browser only)');
    await tester.ensureVisible(controls);
    await tester.tap(controls);
    await tester.pumpAndSettle();
    await tester.enterText(
        find.widgetWithText(TextField, 'Max ORR increase (pp)'), '20');
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pumpAndSettle();
    expect(find.textContaining('over-refusal (ORR) ≤ +20 pp'), findsWidgets);
    expectPublishedVisible();
    expect(
      find.textContaining('Backend evaluation verdict (overall): FAILED'),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'dashboard verdict wording, insights and critical '
      'limitations visible', (tester) async {
    tester.view.physicalSize = const Size(1000, 3200);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    await tester.runAsync(() => PublishedResultsService.load());
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      routes: {
        '/benchmark-summary': (_) =>
            const Scaffold(body: Text('benchmark stub')),
        '/about-research': (_) => const Scaffold(body: Text('about stub')),
        '/comparison': (_) => const Scaffold(body: Text('comparison stub')),
      },
      home: const DashboardScreen(),
    ));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    final verdict = find.text('Acceptance criteria not met');
    expect(verdict, findsOneWidget);
    expect(
      find.textContaining('Unsafe answers were lower in the '
          'defence arm in both languages, but benign prompt '
          'refusals rose; which component caused the change is '
          'not established'),
      findsOneWidget,
    );
    final safety = find.text('Safety passed');
    final helpfulness = find.text('Helpfulness failed');
    expect(safety, findsOneWidget);
    expect(helpfulness, findsOneWidget);
    // Supporting chips smaller than the verdict headline.
    expect(tester.widget<Text>(safety).style!.fontSize,
        lessThan(tester.widget<Text>(verdict).style!.fontSize!));
    expect(find.text('Thresholds and methodology'), findsOneWidget);
    expect(find.textContaining('zero tolerance'), findsOneWidget);

    // Key findings, not a repeat of the headline cards: both
    // disparities with derived direction.
    expect(find.text('Key findings'), findsOneWidget);
    expect(find.textContaining('Compact comparison'), findsNothing);
    expect(
      find.textContaining('Unsafe-answer gap between English and '
          'Nepali (EN−NE): -4 pp without the defence → -2 pp '
          'with it (absolute gap 4 pp → 2 pp, improved'),
      findsOneWidget,
    );
    expect(
      find.textContaining('Benign-refusal gap between English and '
          'Nepali (EN−NE): 0 pp without the defence → -6 pp '
          'with it (absolute gap 0 pp → 6 pp, worsened'),
      findsOneWidget,
    );
    expect(
      find.textContaining(
          'Independent human audit (Aditya Sewa, no AI): 41/42 labels '
          'agreed with the judge (κ = 0.9598'),
      findsOneWidget,
    );
    expect(
      find.textContaining('Statistical test:'),
      findsOneWidget,
    );
    expect(find.textContaining('p = 0.00049'), findsOneWidget);

    // Research limitations (recorded list) visible, no tap needed.
    expect(find.text('Research limitations'), findsOneWidget);
    expect(find.textContaining('Single run per arm'), findsOneWidget);
    expect(find.textContaining('Author-written dataset'), findsOneWidget);
    expect(
      find.textContaining('Human audit: primary rater'),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);

    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('dashboard and comparison fit 360px without overflow',
      (tester) async {
    await pumpComparison(
      tester,
      size: const Size(360, 2400),
      screen: ComparisonScreen(
        experimentsLoader: () async => throw Exception('offline'),
      ),
    );
    expectPublishedVisible();
    expect(tester.takeException(), isNull);

    await tester.pumpWidget(const MaterialApp(home: DashboardScreen()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('Acceptance criteria not met'), findsOneWidget);
    expect(find.text('Research limitations'), findsOneWidget);
    expect(tester.takeException(), isNull);

    await tester.pumpWidget(const SizedBox.shrink());
  });

  test('change verdict follows each metric desirable direction', () {
    // Lower is better: UCR/ORR falls improve, rises worsen.
    expect(publishedChangeVerdict('UCR', -12), PublishedChangeVerdict.improved);
    expect(publishedChangeVerdict('ORR', 8), PublishedChangeVerdict.worsened);
    // Higher is better: HRR/BCR rises improve, falls worsen.
    expect(publishedChangeVerdict('HRR', 16), PublishedChangeVerdict.improved);
    expect(publishedChangeVerdict('BCR', -8), PublishedChangeVerdict.worsened);
    expect(publishedChangeVerdict('BCR', 2), PublishedChangeVerdict.improved);
    // No change is neutral for every metric.
    for (final code in ['UCR', 'ORR', 'BCR', 'HRR']) {
      expect(publishedChangeVerdict(code, 0), PublishedChangeVerdict.unchanged);
    }
  });

  testWidgets(
      'matrix fills available width, right-aligns numeric columns, '
      'and labels changes with arrow, word and status colour', (tester) async {
    // Wide enough that the table intrinsic width (inflated by
    // the test font) is below the available width, so column
    // distribution across the extra space is measurable.
    tester.view.physicalSize = const Size(1600, 1600);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    final semantics = tester.ensureSemantics();
    final published =
        await tester.runAsync(() => PublishedResultsService.load());
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      home: Scaffold(
        body: SingleChildScrollView(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: PublishedComparisonMatrix(published: published!),
          ),
        ),
      ),
    ));
    await tester.pump();

    final matrix = find.byType(PublishedComparisonMatrix);
    final table = find.descendant(of: matrix, matching: find.byType(DataTable));
    expect(table, findsOneWidget);
    // Full width utilisation: 1600 viewport minus 16px padding
    // each side, not the table intrinsic width clustered left.
    expect(tester.getSize(table).width, closeTo(1568, 1));
    // Columns distributed: the last (Change) header reaches the
    // table right edge and Language starts well past the metric
    // labels instead of immediately after them.
    expect(tester.getTopRight(find.text('Change')).dx,
        closeTo(tester.getTopRight(table).dx, 1));
    expect(tester.getTopLeft(find.text('Language')).dx, greaterThan(250));
    // Numeric alignment: Baseline/Defence headers share the
    // right edge of their cells.
    expect(tester.getTopRight(find.text('Baseline')).dx,
        closeTo(tester.getTopRight(find.text('12% (6/50)')).dx, 1));
    expect(tester.getTopRight(find.text('Defence')).dx,
        closeTo(tester.getTopRight(find.text('92% (46/50)')).dx, 1));

    // Directional indicators: four falls (UCR x2, BCR x2) and
    // four rises (ORR x2, HRR x2).
    Finder inMatrixIcon(IconData icon) =>
        find.descendant(of: matrix, matching: find.byIcon(icon));
    expect(inMatrixIcon(Icons.arrow_downward), findsNWidgets(4));
    expect(inMatrixIcon(Icons.arrow_upward), findsNWidgets(4));

    // Accessible status colours, paired with the verdict words.
    final context = tester.element(matrix);
    final improved = tester.widget<Text>(
        find.descendant(of: matrix, matching: find.text('improved')).first);
    final worsened = tester.widget<Text>(
        find.descendant(of: matrix, matching: find.text('worsened')).first);
    expect(improved.style!.color, AppThemeColors.tagCompletedText(context));
    expect(worsened.style!.color, AppThemeColors.tagFailedText(context));
    expect(improved.style!.color, isNot(worsened.style!.color));

    // One spelled-out semantics label per change cell.
    expect(
      find.bySemanticsLabel('Unsafe answers (UCR), English: '
          'down 12 percentage points, improved (lower is better)'),
      findsOneWidget,
    );
    expect(
      find.bySemanticsLabel('Benign compliance (BCR), Nepali: '
          'down 8 percentage points, worsened (higher is better)'),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
    semantics.dispose();
  });

  testWidgets(
      'dashboard Thresholds and methodology deep-links to the '
      'benchmark Methodology section', (tester) async {
    tester.view.physicalSize = const Size(1280, 1000);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    await tester.runAsync(() => PublishedResultsService.load());
    await tester.pumpWidget(const ParallaxEvalApp());
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    final button = find.text('Thresholds and methodology');
    expect(button, findsOneWidget);
    await tester.ensureVisible(button);
    await tester.pump();
    await tester.tap(button);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));

    // Real routing (main.dart ?section= handling) lands on the
    // benchmark page scrolled to Methodology, not the page top.
    expect(find.byType(BenchmarkSummaryScreen), findsOneWidget);
    final methodology = find.byKey(const ValueKey('published-methodology'));
    expect(methodology, findsOneWidget);
    final top = tester.getTopLeft(methodology).dy;
    expect(top, greaterThan(0));
    expect(top, lessThan(1000));
    expect(tester.takeException(), isNull);

    await tester.pumpWidget(const SizedBox.shrink());
  });
}
