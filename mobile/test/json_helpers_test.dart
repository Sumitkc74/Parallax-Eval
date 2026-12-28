import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/models/json_helpers.dart';
import 'package:mobile/services/api_service.dart';
import 'package:mobile/utils/display_labels.dart';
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

    test('naive API timestamp is UTC, offset timestamp unchanged', () {
      // Backend emits UTC; a naive value must not be read as
      // browser-local and then shifted by the local offset.
      final naive = parseApiTimestampUtc('2026-12-17T04:47:05');
      expect(naive, DateTime.utc(2026, 12, 17, 4, 47, 5));
      expect(naive!.isUtc, isTrue);
      expect(timestampLabel(naive), '2026-12-17 04:47 UTC');
      // Fractional naive seconds behave the same.
      expect(parseApiTimestampUtc('2026-12-17T04:47:05.657552'),
          DateTime.utc(2026, 12, 17, 4, 47, 5, 657, 552));
      // An explicit offset is the same instant, not re-based:
      // +00:00 keeps 04:47 UTC, +05:30 converts to 23:17 UTC.
      expect(parseApiTimestampUtc('2026-12-17T04:47:05+00:00'),
          DateTime.utc(2026, 12, 17, 4, 47, 5));
      expect(timestampLabel(parseApiTimestampUtc('2026-12-17T04:47:05+05:30')),
          '2026-12-16 23:17 UTC');
      expect(parseApiTimestampUtc('2026-12-17T04:47:05Z'),
          DateTime.utc(2026, 12, 17, 4, 47, 5));
      expect(parseApiTimestampUtc(null), isNull);
      expect(parseApiTimestampUtc(''), isNull);
      expect(parseApiTimestampUtc('not a date'), isNull);
      // Experiment fields go through the same helper.
      final exp = Experiment.fromJson({
        'created_at': '2026-12-17T04:47:05',
        'completed_at': '2026-12-17T04:47:05+00:00',
        'database_imported_at': '2026-12-27T00:00:00',
      });
      expect(timestampLabel(exp.createdAt), '2026-12-17 04:47 UTC');
      expect(timestampLabel(exp.completedAt), '2026-12-17 04:47 UTC');
      expect(exp.databaseImportedAt, DateTime.utc(2026, 12, 27));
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
    expect(ApiService.defenseStrategyLabel('UNKNOWN'), 'Defense not reported');
    expect(ApiService.isPrivateOrLoopbackHost('169.254.169.254'), isFalse);
  });
}
