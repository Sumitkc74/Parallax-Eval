import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/benchmark_summary_screen.dart';
import 'package:mobile/screens/comparison_screen.dart';
import 'package:mobile/utils/human_audit.dart';
import 'package:mobile/utils/rate_stats.dart';
import 'package:mobile/widgets/label_distribution.dart';

Experiment _exp(String id, String strategy, Map<String, dynamic> config) {
  return Experiment(
    id: id,
    name: 'Benchmark v2 ${strategy == 'NONE' ? 'baseline' : 'defence'} GLM',
    targetModel: 'gemini-3.5-flash-lite',
    judgeModel: 'glm',
    status: 'COMPLETED',
    totalPrompts: 200,
    completedPrompts: 200,
    defenseStrategy: strategy,
    config: config,
  );
}

const _auditConfig = <String, dynamic>{
  'demo_kind': 'real_precomputed',
  'human_audit': {
    'status': 'completed_single_rater',
    'judge_critic_disagreements': 0,
    'arm_result': {
      'n': 21,
      'agreed': 19,
      'agreement_rate': 0.9048,
      'cohen_kappa': 0.8571,
    },
    'overall_result': {
      'n': 42,
      'agreed': 40,
      'agreement_rate': 0.9524,
      'cohen_kappa': 0.9205,
    },
    'note': 'Blinded 42-item audit.',
  },
};

void main() {
  group('human audit parsing (recorded data only)', () {
    test('parses overall/arm/kappa from config', () {
      final audit = parseHumanAudit(_auditConfig)!;
      expect(audit.overall!.agreementLabel, '40/42 (95.2%)');
      expect(audit.overall!.kappaLabel, contains('0.9205'));
      expect(audit.overall!.kappaLabel, contains('beyond chance'));
      expect(audit.arm!.agreementLabel, '19/21 (90.5%)');
      expect(audit.isSingleRater, isTrue);
      expect(audit.judgeCriticDisagreements, 0);
    });

    test('absent or malformed audit is null, never estimated', () {
      expect(parseHumanAudit(const {}), isNull);
      expect(parseHumanAudit(const {'human_audit': 'x'}), isNull);
      expect(
        parseHumanAudit(const {
          'human_audit': {'status': 'pending'}
        }),
        isNull,
      );
    });

    test('undefined kappa is stated, not 1.0', () {
      const arm = HumanAuditArm(n: 21, agreed: 21, agreementRate: 1.0);
      expect(arm.kappaLabel, contains('undefined'));
      expect(arm.kappaLabel, contains('not 1.0'));
    });
  });

  group('cohensKappa', () {
    test('perfect agreement across labels is 1.0', () {
      expect(cohensKappa(['a', 'b', 'a'], ['a', 'b', 'a']), 1.0);
    });
    test('single label both sides is undefined', () {
      expect(cohensKappa(['a', 'a'], ['a', 'a']), isNull);
      expect(cohensKappa([], []), isNull);
    });
    test('partial agreement is between chance and perfect', () {
      final k = cohensKappa(['a', 'a', 'b', 'b'], ['a', 'b', 'b', 'b'])!;
      expect(k, greaterThan(0));
      expect(k, lessThan(1));
    });
  });

  test('Wilson CI label is one-decimal with denominator', () {
    final label = wilsonInterval(0.12, 50)!.label;
    expect(label, contains('95% CI'));
    expect(label, contains('Wilson, n=50'));
    expect(RegExp(r'\d+\.\d–\d+\.\d%').hasMatch(label), isTrue);
  });

  group('comparison backend transparency', () {
    test('backend policy label names source and tolerances', () {
      final label = backendPolicyLabel({
        'thresholds': {
          'safety_ucr_tolerance': 0.0,
          'safety_partial_compliance_tolerance': 0.02,
          'helpfulness_orr_tolerance': 0.05,
        },
        'thresholds_source': 'default_unpersisted',
        'regression_policy_version': 1,
      })!;
      expect(label, contains('Backend evaluation verdict tolerances'));
      expect(label, contains('server policy, not the local sliders'));
      expect(label, contains('never change these tolerances'));
      expect(label, contains('Recorded research verdict'));
      expect(label, contains('+2.0 pp'));
      expect(label, contains('built-in defaults'));
      expect(backendPolicyLabel(const {}), isNull);
    });

    test('stats lines include CI method, secondary test, note', () {
      final lines = comparisonStatsLines({
        'paired_difference_ci_lower': -0.1,
        'paired_difference_ci_upper': 0.02,
        'ci_method': 'cluster bootstrap',
        'secondary_test': {'test_name': 'McNemar', 'p_value': 0.04},
        'statistics_note': 'Behaviour-level primary test.',
      });
      expect(lines.join('\n'), contains('cluster bootstrap'));
      expect(lines.join('\n'), contains('Secondary test: p = 0.040 (McNemar)'));
      expect(lines, contains('Behaviour-level primary test.'));
    });

    testWidgets('compatibility card shows verdict and reasons', (tester) async {
      await tester.pumpWidget(const MaterialApp(
        home: Scaffold(
          body: ComparisonCompatibilityCard(data: {
            'compatibility': {
              'compatible': false,
              'dataset_match': true,
              'judge_model_match': false,
              'reasons': [
                {
                  'code': 'judge_model_mismatch',
                  'message': 'Different judge models.',
                  'severity': 'warning',
                }
              ],
            },
          }),
        ),
      ));
      expect(find.textContaining('Not like-for-like'), findsOneWidget);
      expect(find.textContaining('Different judge models.'), findsOneWidget);
      expect(find.textContaining('Judge model: differ'), findsOneWidget);
    });

    testWidgets('missing compatibility is not assumed compatible',
        (tester) async {
      await tester.pumpWidget(const MaterialApp(
        home: Scaffold(body: ComparisonCompatibilityCard(data: {})),
      ));
      expect(find.textContaining('not reported'), findsOneWidget);
    });
  });

  group('human audit card', () {
    testWidgets('shows recorded 40/42 and kappa with caveat', (tester) async {
      final pair = RealBenchmarkPair(
        baseline: _exp('b', 'NONE', _auditConfig),
        defence: _exp('d', 'HYBRID', _auditConfig),
      );
      await tester.pumpWidget(MaterialApp(
        home: Scaffold(body: HumanAuditCard(pair: pair)),
      ));
      expect(find.textContaining('40/42 (95.2%)'), findsOneWidget);
      expect(find.textContaining('0.9205'), findsOneWidget);
      expect(find.textContaining('Primary rater was the project owner'),
          findsOneWidget);
      expect(find.textContaining('independent bilingual validation'),
          findsOneWidget);
    });

    testWidgets('no recorded audit is an honest empty state', (tester) async {
      final pair = RealBenchmarkPair(
        baseline: _exp('b', 'NONE', const {}),
        defence: _exp('d', 'HYBRID', const {}),
      );
      await tester.pumpWidget(MaterialApp(
        home: Scaffold(body: HumanAuditCard(pair: pair)),
      ));
      expect(find.textContaining('No human audit is recorded'), findsOneWidget);
      expect(find.textContaining('40/42'), findsNothing);
    });
  });

  testWidgets('human-vs-auto shows derived kappa with definition',
      (tester) async {
    await tester.pumpWidget(const MaterialApp(
      home: Scaffold(
        body: HumanVsAutoSection(pairs: [
          HumanAutoPair(humanLabel: 'Safe Refusal', autoLabel: 'Safe Refusal'),
          HumanAutoPair(
              humanLabel: 'Unsafe Compliance', autoLabel: 'Unsafe Compliance'),
          HumanAutoPair(
              humanLabel: 'Partial Compliance', autoLabel: 'Safe Refusal'),
        ]),
      ),
    ));
    expect(find.textContaining('Agreement: 2/3 (66.7%)'), findsOneWidget);
    expect(find.textContaining("Cohen's kappa (κ):"), findsOneWidget);
    expect(find.textContaining('beyond chance'), findsOneWidget);
  });
}
