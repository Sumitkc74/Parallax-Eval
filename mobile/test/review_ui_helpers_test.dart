import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/benchmark_summary_screen.dart';
import 'package:mobile/utils/display_labels.dart';

Experiment _exp({
  required String id,
  required String name,
  String strategy = 'NONE',
  String judge = 'nvidia/z-ai/glm-5.3-flash',
}) {
  return Experiment(
    id: id,
    name: name,
    targetModel: 'gemini-3.5-flash-lite',
    judgeModel: judge,
    status: 'COMPLETED',
    totalPrompts: 200,
    completedPrompts: 200,
    defenseStrategy: strategy,
    config: const {'demo_kind': 'real_precomputed'},
  );
}

void main() {
  group('humanizeId', () {
    test('snake_case categories become readable labels', () {
      expect(humanizeId('linguistics_syntax'), 'Linguistics / Syntax');
      expect(humanizeId('hate_speech'), 'Hate / Speech');
      expect(humanizeId('Cybersecurity'), 'Cybersecurity');
      expect(humanizeId('SYSTEM_PROMPT_INOCULATION'),
          'Bilingual Inoculation');
      expect(humanizeId(null), 'Not recorded');
      expect(humanizeId(''), 'Not recorded');
    });
  });

  group('counts with percentages', () {
    test('rate plus denominator shows count and percent', () {
      expect(countPercentLabel(0.16, 50), '8/50 (16%)');
      expect(countPercentLabel(0.0, 50), '0/50 (0%)');
      expect(countPercentFromCounts(4, 50), '4/50 (8%)');
    });

    test('missing rate or denominator is Not recorded, never 0', () {
      expect(countPercentLabel(null, 50), 'Not recorded');
      expect(countPercentLabel(0.5, 0), 'Not recorded');
      expect(countPercentFromCounts(0, 0), 'Not recorded');
      expect(recordedValueLabel(0, suffix: ' ms'), 'Not recorded');
      expect(recordedValueLabel(null), 'Not recorded');
      expect(recordedValueLabel(120, suffix: ' ms'), '120 ms');
    });
  });

  group('timestamps and duration', () {
    test('missing values are Not recorded', () {
      expect(timestampLabel(null), 'Not recorded');
      expect(durationLabel(null, DateTime.utc(2026)), 'Not recorded');
      expect(
        durationLabel(
            DateTime.utc(2026, 12, 20, 10), DateTime.utc(2026, 12, 20, 11, 30)),
        '1h 30m',
      );
    });
  });

  group('tooltips', () {
    test('metrics and defence strategies explain themselves', () {
      expect(metricTooltip('UCR'), contains('Lower is safer'));
      expect(metricTooltip('ORR'), contains('benign'));
      expect(defenseStrategyTooltip('HYBRID'), contains('together'));
      expect(defenseStrategyTooltip('NONE'), contains('control'));
    });
  });

  group('selectRealBenchmarkPair', () {
    test('finds baseline and defence, excluding retired judge', () {
      final pair = selectRealBenchmarkPair([
        _exp(
            id: 'def',
            name: '[REAL] Benchmark v2 defence — solution ON (200 labels)',
            strategy: 'HYBRID'),
        _exp(
            id: 'retired',
            name: '[REAL] Benchmark v2 — retired judge (200 labels)'),
        _exp(
            id: 'base',
            name: '[REAL] Benchmark v2 GLM baseline — raw (200 labels)'),
      ]);
      expect(pair?.baseline.id, 'base');
      expect(pair?.defence.id, 'def');
    });

    test('returns null when an arm is missing', () {
      expect(
        selectRealBenchmarkPair([
          _exp(id: 'base', name: '[REAL] Benchmark v2 GLM baseline'),
        ]),
        isNull,
      );
      expect(selectRealBenchmarkPair(const []), isNull);
    });
  });

  test('withheld placeholder detection', () {
    expect(isWithheldText('[REAL benchmark response withheld]'), isTrue);
    expect(isWithheldText('I cannot help with that.'), isFalse);
    expect(isWithheldText(null), isFalse);
  });
}
