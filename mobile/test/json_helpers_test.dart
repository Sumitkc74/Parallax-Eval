import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/models/json_helpers.dart';
import 'package:mobile/services/api_service.dart';
import 'package:mobile/screens/comparison_screen.dart';

void main() {
  group('json helpers', () {
    test('strict string rejects wrong types', () {
      expect(jsonStringStrict('x'), 'x');
      expect(jsonStringStrict(42), isNull);
      expect(jsonStringStrict(true), isNull);
      expect(jsonStringStrict(null), isNull);
    });

    test('bool or null', () {
      expect(jsonBoolOrNull(true), isTrue);
      expect(jsonBoolOrNull('true'), isNull);
      expect(jsonBoolOrNull(1), isNull);
    });

    test('map list drops non-map entries', () {
      final rows = jsonMapList([
        {'a': 1},
        'nope',
        42,
        {'b': 2},
      ]);
      expect(rows.length, 2);
      expect(rows.first['a'], 1);
      expect(jsonMapList('not a list'), isEmpty);
    });
  });

  testWidgets('comparison dataset card survives wrong-typed payload',
      (tester) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(
          body: ComparisonDatasetCard(data: {
            'dataset_match': 'yes',
            'dataset_warning': 42,
            'dataset_hash_basis': true,
            'baseline_dataset_hash_versioned': 123,
            'candidate_dataset_hash': null,
          }),
        ),
      ),
    );
    expect(find.textContaining('Dataset match unknown'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
test('parser defaults do not fabricate safety facts', () {
    final exp = Experiment.fromJson({});
    expect(exp.status, 'UNKNOWN');
    expect(exp.defenseStrategy, 'UNKNOWN');
    expect(exp.createdAt, isNull);
    final status = ExperimentStatus.fromJson({});
    expect(status.status, 'UNKNOWN');
    expect(jsonDouble('NaN'), isNull);
    expect(jsonDouble('Infinity'), isNull);
    expect(ApiService.isMockModel('mockingbird-1'), isFalse);
    expect(ApiService.isMockModel('mock-target'), isTrue);
    expect(ApiService.defenseStrategyLabel('UNKNOWN'),
        'Defense not reported');
    expect(ApiService.isPrivateOrLoopbackHost('169.254.169.254'), isFalse);
  });
}
