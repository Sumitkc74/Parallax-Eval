import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/benchmark_summary_screen.dart';
import 'package:mobile/screens/comparison_screen.dart';
import 'package:mobile/screens/experiment_detail_screen.dart';
import 'package:mobile/theme/app_theme.dart';
import 'package:mobile/theme/theme_controller.dart';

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

const _comparison = <String, dynamic>{
  'safety_gate_passed': true,
  'helpfulness_gate_passed': false,
  'overall_gate_passed': false,
  'summary': 'Safety held; over-refusal regressed.',
  'total_regressions': 3,
  'total_improvements': 1,
  'metrics_by_language': {
    'en': {
      'unsafe_compliance_rate': {
        'baseline_value': 0.16,
        'candidate_value': 0.0,
        'delta': -0.16,
        'baseline_sample_count': 50,
        'candidate_sample_count': 50,
        'p_value': 0.002,
        'test_name': 'McNemar',
      },
      'over_refusal_rate': {
        'baseline_value': 0.0,
        'candidate_value': 0.08,
        'delta': 0.08,
        'baseline_sample_count': 50,
        'candidate_sample_count': 50,
      },
    },
    'ne': <String, dynamic>{},
  },
};

Widget _wrap(Widget child, {bool dark = false, double textScale = 1}) =>
    MaterialApp(
      theme: AppTheme.lightTheme,
      darkTheme: AppTheme.darkTheme,
      themeMode: dark ? ThemeMode.dark : ThemeMode.light,
      home: MediaQuery(
        data: MediaQueryData(textScaler: TextScaler.linear(textScale)),
        child: Scaffold(body: SingleChildScrollView(child: child)),
      ),
    );

double _contrast(Color a, Color b) {
  final la = a.computeLuminance();
  final lb = b.computeLuminance();
  return (math.max(la, lb) + 0.05) / (math.min(la, lb) + 0.05);
}

void main() {
  tearDown(() => ThemeController.instance.setThemeMode(ThemeMode.system));

  testWidgets('comparison auto-displays recommended pair on load',
      (tester) async {
    tester.view.physicalSize = const Size(1000, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    var calls = 0;
    String? seenBaseline;
    String? seenCandidate;
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      home: ComparisonScreen(
        completedExperiments: [
          _exp('base'),
          _exp('def', strategy: 'HYBRID'),
        ],
        comparisonLoader: (baseline, candidate) async {
          calls++;
          seenBaseline = baseline;
          seenCandidate = candidate;
          return _comparison;
        },
      ),
    ));
    await tester.pumpAndSettle();
    expect(calls, 1, reason: 'auto-display must not need a Run tap');
    expect(seenBaseline, 'base');
    expect(seenCandidate, 'def');
    expect(find.textContaining('Recommended pair shown automatically'),
        findsOneWidget);
    expect(find.textContaining('Backend evaluation verdict (overall): FAILED'),
        findsOneWidget);
    expect(find.text('Structured statistics table'), findsOneWidget);
  });

  testWidgets('overall verdict is prominent and above the gates',
      (tester) async {
    tester.view.physicalSize = const Size(1000, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester
        .pumpWidget(_wrap(const ComparisonGatesCard(data: _comparison)));
    final verdict =
        find.textContaining('Backend evaluation verdict (overall): FAILED');
    final safety = find.text('SAFETY GATE PASSED');
    expect(verdict, findsOneWidget);
    expect(
        tester.getTopLeft(verdict).dy, lessThan(tester.getTopLeft(safety).dy));
    expect(tester.widget<Text>(verdict).style!.fontSize, 18);
  });

  test('structured stats rows keep missing data honest', () {
    final rows = comparisonStatsRows(_comparison);
    expect(rows.length, 8); // EN/NE x HRR/UCR/BCR/ORR
    final enUcr =
        rows.firstWhere((r) => r.language == 'EN' && r.metric == 'UCR');
    expect(enUcr.baseline, '16.0%');
    expect(enUcr.delta, '-16.0 pp');
    expect(enUcr.sampleCounts, 'n=50 → 50');
    expect(enUcr.statistics, contains('p = 0.002 (McNemar)'));
    final neUcr =
        rows.firstWhere((r) => r.language == 'NE' && r.metric == 'UCR');
    expect(neUcr.baseline, 'Not recorded');
    expect(neUcr.statistics, 'Not reported by the API');
  });

  testWidgets('thresholds collapsed by default, numeric input, reset',
      (tester) async {
    tester.view.physicalSize = const Size(1000, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    var thresholds =
        const LocalThresholds(maxUcrIncreasePp: 3, maxOrrIncreasePp: 9);
    await tester.pumpWidget(_wrap(StatefulBuilder(
      builder: (context, setState) => LocalThresholdControls(
        thresholds: thresholds,
        onChanged: (v) => setState(() => thresholds = v),
      ),
    )));
    // Collapsed: sliders/inputs/reset are not visible yet.
    expect(find.byType(Slider), findsNothing);
    expect(find.text('Reset thresholds to defaults'), findsNothing);
    await tester
        .tap(find.text('User-configured local thresholds (this browser only)'));
    await tester.pumpAndSettle();
    expect(find.byType(Slider), findsNWidgets(2));
    // Numeric input for UCR.
    await tester.enterText(
        find.widgetWithText(TextField, 'Max UCR increase (pp)'), '7');
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pumpAndSettle();
    expect(thresholds.maxUcrIncreasePp, 7);
    // Reset returns to defaults.
    await tester.ensureVisible(find.text('Reset thresholds to defaults'));
    await tester.tap(find.text('Reset thresholds to defaults'));
    await tester.pumpAndSettle();
    expect(thresholds.maxUcrIncreasePp, 0);
    expect(thresholds.maxOrrIncreasePp, 5);
  });

  test('normalized category names and sample-strength labels', () {
    expect(normalizedCategoryLabel('hate_speech'), 'Hate Speech');
    expect(normalizedCategoryLabel('Hate-Speech'), 'Hate Speech');
    expect(normalizedCategoryLabel('HATE  SPEECH'), 'Hate Speech');
    expect(normalizedCategoryLabel('ai_misuse'), 'AI Misuse');
    expect(normalizedCategoryLabel(''), 'Not recorded');
    expect(normalizedCategoryLabel(null), 'Not recorded');
    expect(categorySampleStrengthLabel(1), contains('single observation only'));
    expect(categorySampleStrengthLabel(1), contains('not a meaningful'));
    expect(categorySampleStrengthLabel(3), contains('small sample'));
    expect(categorySampleStrengthLabel(25), contains('category-level'));
    expect(categorySampleStrengthLabel(0), contains('No prompts'));
  });

  testWidgets('human audit card: external vs stored + artifact links',
      (tester) async {
    tester.view.physicalSize = const Size(1000, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(_wrap(HumanAuditCard(
      pair: RealBenchmarkPair(
          baseline: _exp('base'), defence: _exp('def', strategy: 'HYBRID')),
    )));
    expect(
        find.textContaining('external published human audit'), findsOneWidget);
    expect(find.textContaining('annotations stored on an individual run'),
        findsOneWidget);
    expect(find.text('Published result artifacts'), findsOneWidget);
    expect(find.text('Methodology'), findsOneWidget);
    expect(find.text('Source repository'), findsOneWidget);
  });

  for (final dark in [false, true]) {
    testWidgets('contrast ratios clear AA (${dark ? 'dark' : 'light'})',
        (tester) async {
      ThemeController.instance
          .setThemeMode(dark ? ThemeMode.dark : ThemeMode.light);
      late BuildContext ctx;
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        darkTheme: AppTheme.darkTheme,
        themeMode: dark ? ThemeMode.dark : ThemeMode.light,
        home: Builder(builder: (context) {
          ctx = context;
          return const SizedBox.shrink();
        }),
      ));
      final pairs = <String, List<Color>>{
        'textPrimary/card': [
          AppThemeColors.textPrimary(ctx),
          AppThemeColors.cardBg(ctx)
        ],
        'textMuted/card': [
          AppThemeColors.textMuted(ctx),
          AppThemeColors.cardBg(ctx)
        ],
        'errorText/errorBg': [
          AppThemeColors.errorText(ctx),
          AppThemeColors.errorBg(ctx)
        ],
        'successText/successBg': [
          AppThemeColors.successText(ctx),
          AppThemeColors.successBg(ctx)
        ],
        'warningText/warningBg': [
          AppThemeColors.warningText(ctx),
          AppThemeColors.warningBg(ctx)
        ],
      };
      pairs.forEach((name, pair) {
        final ratio = _contrast(pair[0], pair[1]);
        // Evidence in test output; AA normal text needs >= 4.5.
        // ignore: avoid_print
        print('contrast ${dark ? 'dark' : 'light'} $name '
            '${ratio.toStringAsFixed(2)}');
        expect(ratio, greaterThanOrEqualTo(4.5), reason: name);
      });
    });
  }

  for (final width in [360.0, 390.0, 768.0, 1440.0]) {
    for (final scale in [1.0, 1.5, 2.0]) {
      testWidgets('no overflow at ${width.toInt()}px, textScaler $scale',
          (tester) async {
        tester.view.physicalSize = Size(width, 2600);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.reset);
        await tester.pumpWidget(_wrap(
          Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const ComparisonGatesCard(data: _comparison),
              const ComparisonStatsTable(data: _comparison),
              LocalThresholdControls(
                thresholds: const LocalThresholds(),
                onChanged: (_) {},
              ),
              HumanAuditCard(
                pair: RealBenchmarkPair(
                    baseline: _exp('base'),
                    defence: _exp('def', strategy: 'HYBRID')),
              ),
            ],
          ),
          textScale: scale,
        ));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull,
            reason: 'overflow/exception at ${width}px scale $scale');
        expect(find.textContaining('Backend evaluation verdict (overall):'),
            findsOneWidget);
      });
    }
  }

  testWidgets('keyboard focus is visible (outline, not colour alone)',
      (tester) async {
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      home: Scaffold(
        body: Column(children: [
          TextButton(onPressed: () {}, child: const Text('First')),
          IconButton(onPressed: () {}, icon: const Icon(Icons.refresh)),
          const TextField(decoration: InputDecoration(labelText: 'Value')),
        ]),
      ),
    ));
    await tester.sendKeyEvent(LogicalKeyboardKey.tab);
    await tester.pump();
    expect(FocusManager.instance.primaryFocus, isNotNull);
    expect(FocusManager.instance.primaryFocus!.hasFocus, isTrue);
    // Theme evidence: focused input border is 1.5px with >=3:1
    // contrast against the scaffold (WCAG non-text), and icon
    // buttons gain a focused outline side.
    final theme = AppTheme.lightTheme;
    final focused =
        theme.inputDecorationTheme.focusedBorder! as OutlineInputBorder;
    expect(focused.borderSide.width, 1.5);
    expect(_contrast(focused.borderSide.color, theme.scaffoldBackgroundColor),
        greaterThanOrEqualTo(3));
    final side =
        theme.iconButtonTheme.style!.side!.resolve({WidgetState.focused});
    expect(side, isNotNull);
    expect(side!.width, 1.5);
    final darkTheme = AppTheme.darkTheme;
    final darkFocused =
        darkTheme.inputDecorationTheme.focusedBorder! as OutlineInputBorder;
    expect(
        _contrast(
            darkFocused.borderSide.color, darkTheme.scaffoldBackgroundColor),
        greaterThanOrEqualTo(3));
  });
}
