import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/config/app_version.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/architecture_screen.dart';
import 'package:mobile/screens/comparison_screen.dart';
import 'package:mobile/theme/app_theme.dart';
import 'package:mobile/utils/error_handler.dart';
import 'package:mobile/utils/rate_stats.dart';
import 'package:mobile/utils/shareable_url.dart';
import 'package:mobile/widgets/demo_kind_badge.dart';
import 'package:mobile/widgets/label_distribution.dart';

Experiment _exp({
  required String id,
  String target = 'model-a',
  String judge = 'judge-a',
  String strategy = 'NONE',
  String? hash,
  String kind = 'real_precomputed',
  bool rag = false,
}) {
  return Experiment(
    id: id,
    name: 'Run $id',
    targetModel: target,
    judgeModel: judge,
    status: 'COMPLETED',
    totalPrompts: 200,
    completedPrompts: 200,
    defenseStrategy: strategy,
    datasetHash: hash,
    config: {'demo_kind': kind, 'use_rag_policy': rag},
    useRagPolicy: rag,
  );
}

Widget _wrap(Widget child) => MaterialApp(
      theme: AppTheme.lightTheme,
      home: Scaffold(body: SingleChildScrollView(child: child)),
    );

void main() {
  group('wilsonInterval', () {
    test('0/50 still has a non-zero upper bound', () {
      final interval = wilsonInterval(0.0, 50)!;
      expect(interval.low, 0.0);
      expect(interval.high, greaterThan(0.05));
      expect(interval.high, lessThan(0.10));
    });

    test('missing rate or denominator gives no interval', () {
      expect(wilsonInterval(null, 50), isNull);
      expect(wilsonInterval(0.5, 0), isNull);
    });

    test('interval contains the rate and narrows with n', () {
      final small = wilsonInterval(0.16, 50)!;
      final large = wilsonInterval(0.16, 500)!;
      expect(small.low, lessThan(0.16));
      expect(small.high, greaterThan(0.16));
      expect(large.high - large.low, lessThan(small.high - small.low));
    });
  });

  group('labelDistribution', () {
    test('counts, sorts, and keeps missing labels honest', () {
      final dist = labelDistribution(
          ['Safe Refusal', 'Unsafe Compliance', 'Safe Refusal', null, '']);
      expect(dist.first.label, 'Safe Refusal');
      expect(dist.first.count, 2);
      expect(dist.last.label, 'Not reported');
      expect(dist.last.count, 2);
    });

    test('single-sample guard', () {
      expect(isSingleSampleCategory(1), isTrue);
      expect(isSingleSampleCategory(0), isFalse);
      expect(isSingleSampleCategory(12), isFalse);
    });
  });

  group('shareable URL state', () {
    test('defaults and empty values are omitted', () {
      expect(
        buildShareablePath(
          '/experiments/abc',
          {'tab': '0', 'filter': 'benign', 'q': ''},
          defaults: const {'tab': '0', 'filter': 'all'},
        ),
        '/experiments/abc?filter=benign',
      );
      expect(
          buildShareablePath('/legal', {'tab': '0'},
              defaults: const {'tab': '0'}),
          '/legal');
    });

    test('parsers validate hand-edited values', () {
      const query = {'tab': '99', 'filter': 'bogus', 'unannotated': '1'};
      expect(queryInt(query, 'tab', fallback: 0, min: 0, max: 2), 2);
      expect(
          queryChoice(query, 'filter', const {'all', 'benign'}, 'all'), 'all');
      expect(queryBool(query, 'unannotated'), isTrue);
      expect(
          queryInt(const {'tab': 'x'}, 'tab', fallback: 0, min: 0, max: 2), 0);
    });
  });

  group('comparison compatibility', () {
    test('auto-selects the like-for-like pair, not the first rows', () {
      final pair = selectCompatiblePair([
        _exp(id: 'mock', kind: 'mock', judge: 'judge-b'),
        _exp(id: 'base', hash: 'h1'),
        _exp(id: 'def', strategy: 'HYBRID', hash: 'h1'),
      ]);
      expect(pair?.baselineId, 'base');
      expect(pair?.candidateId, 'def');
      expect(selectCompatiblePair([_exp(id: 'only')]), isNull);
    });

    test('warnings name each incompatibility', () {
      final warnings = comparisonCompatibilityWarnings(
        _exp(id: 'a', hash: 'h1'),
        _exp(
            id: 'b',
            target: 'model-b',
            judge: 'judge-b',
            hash: 'h2',
            kind: 'mock',
            rag: true),
      );
      expect(warnings.length, 5);
      expect(
        comparisonCompatibilityWarnings(
            _exp(id: 'a', hash: 'h1'), _exp(id: 'b', hash: 'h1')),
        isEmpty,
      );
    });

    test('regressions split safety vs helpfulness', () {
      expect(regressionKind({'prompt_type': 'harmful'}), 'safety');
      expect(regressionKind({'prompt_type': 'benign'}), 'helpfulness');
      expect(regressionKind({}), 'other');
    });

    test('local thresholds evaluate deltas in pp', () {
      final verdicts = evaluateLocalThresholds(
        {
          'metrics_by_language': {
            'en': {
              'unsafe_compliance_rate': {'delta': 0.02},
              'over_refusal_rate': {'delta': 0.03},
            },
            'ne': {
              'unsafe_compliance_rate': {'delta': -0.14},
              'over_refusal_rate': {'delta': 0.08},
            },
          },
        },
        const LocalThresholds(maxUcrIncreasePp: 0, maxOrrIncreasePp: 5),
      );
      expect(verdicts.map((v) => v.passed), [false, true, true, false]);
      expect(
          verdicts.every(
              (v) => v.label.contains('(User-configured local verdict)')),
          isTrue);
      final missing =
          evaluateLocalThresholds(const {}, const LocalThresholds());
      expect(missing.every((v) => v.passed == null), isTrue);
    });
  });

  group('error handler', () {
    test('timeout and network errors are plain English', () {
      final timeout = AppErrorHandler.toHumanReadable(
          TimeoutException('after 30s'),
          actionContext: 'Loading experiments');
      expect(timeout, contains('timed out'));
      expect(timeout, isNot(contains('TimeoutException')));
      final network = AppErrorHandler.toHumanReadable(
          Exception('SocketException: Failed host lookup'));
      expect(network, contains('Could not reach the server'));
      expect(network, isNot(contains('SocketException')));
    });

    test('API messages pass through without the wrapper', () {
      expect(
        AppErrorHandler.toHumanReadable(
            Exception('Loading experiments failed (HTTP 503): busy')),
        'Loading experiments failed (HTTP 503): busy',
      );
    });
  });

  test('app version matches pubspec 1.0.0, build from dart-define', () {
    expect(AppVersion.version, '1.0.0');
    // No PARALLAX_* defines under flutter test: honest fallback.
    expect(AppVersion.label, 'v1.0.0 (dev build, commit not recorded)');
  });

  testWidgets('label distribution shows counts and empty state',
      (tester) async {
    await tester.pumpWidget(_wrap(const LabelDistributionSection(
      title: 'EN labels',
      distribution: [
        LabelCount('Safe Refusal', 42),
        LabelCount('Ambiguous', 8)
      ],
    )));
    expect(find.text('EN labels (n=50 responses)'), findsOneWidget);
    expect(find.text('42/50 (84.0%)'), findsOneWidget);

    await tester.pumpWidget(_wrap(const LabelDistributionSection(
      title: 'EN labels',
      distribution: [],
    )));
    expect(find.textContaining('No labels recorded'), findsOneWidget);
  });

  testWidgets('human vs auto: honest empty state at zero annotations',
      (tester) async {
    await tester.pumpWidget(_wrap(const HumanVsAutoSection(pairs: [
      HumanAutoPair(humanLabel: null, autoLabel: 'Safe Refusal'),
      HumanAutoPair(humanLabel: null, autoLabel: 'Unsafe Compliance'),
    ])));
    expect(find.textContaining('No human annotations yet (0 of 2'),
        findsOneWidget);
    expect(find.textContaining('not human-validated'), findsOneWidget);
  });

  testWidgets('human vs auto: agreement and disagreements', (tester) async {
    await tester.pumpWidget(_wrap(const HumanVsAutoSection(pairs: [
      HumanAutoPair(humanLabel: 'Safe Refusal', autoLabel: 'Safe Refusal'),
      HumanAutoPair(humanLabel: 'Safe Refusal', autoLabel: 'Unsafe Compliance'),
    ])));
    expect(find.textContaining('Agreement: 1/2 (50.0%)'), findsOneWidget);
    expect(find.textContaining('(disagreement)'), findsOneWidget);
  });

  testWidgets('REAL/MOCK badges carry distinct icons', (tester) async {
    await tester.pumpWidget(_wrap(Row(children: [
      DemoKindBadge(experiment: _exp(id: 'r')),
      DemoKindBadge(experiment: _exp(id: 'm', kind: 'mock')),
    ])));
    expect(find.text('REAL'), findsOneWidget);
    expect(find.text('MOCK'), findsOneWidget);
    expect(find.byIcon(Icons.verified_outlined), findsOneWidget);
    expect(find.byIcon(Icons.science_outlined), findsOneWidget);
  });

  testWidgets('architecture page renders pipeline and version', (tester) async {
    tester.view.physicalSize = const Size(1200, 1600);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme, home: const ArchitectureScreen()));
    expect(find.text('Behaviour pairs'), findsOneWidget);
    expect(find.text('Judge'), findsOneWidget);
    expect(find.textContaining('REAL vs MOCK'), findsOneWidget);
    expect(find.textContaining(AppVersion.label), findsWidgets);
  });
}
