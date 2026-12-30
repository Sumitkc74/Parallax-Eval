import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/config/app_version.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/benchmark_summary_screen.dart';
import 'package:mobile/screens/comparison_screen.dart';
import 'package:mobile/utils/display_labels.dart';

Experiment _exp({
  DateTime? createdAt,
  DateTime? startedAt,
  DateTime? completedAt,
  DateTime? originalStartedAt,
  DateTime? originalCompletedAt,
  DateTime? importedAt,
}) =>
    Experiment(
      id: 'e1',
      name: 'run',
      targetModel: 'm',
      judgeModel: 'j',
      status: 'COMPLETED',
      totalPrompts: 10,
      completedPrompts: 10,
      createdAt: createdAt,
      startedAt: startedAt,
      completedAt: completedAt,
      originalExecutionStartedAt: originalStartedAt,
      originalExecutionCompletedAt: originalCompletedAt,
      databaseImportedAt: importedAt,
    );

String _line(Experiment e) => e.timestampLine(
      formatTimestamp: timestampLabel,
      formatDuration: durationLabel,
    );

void main() {
  group('experiment timestamps', () {
    test('fromJson parses original-execution and import stamps', () {
      final e = Experiment.fromJson({
        'id': 'x',
        'name': 'seeded',
        'target_model': 'm',
        'judge_model': 'j',
        'status': 'COMPLETED',
        'total_prompts': 1,
        'completed_prompts': 1,
        'created_at': '2026-12-27T00:00:00Z',
        'completed_at': '2026-12-07T01:00:00Z',
        'original_execution_started_at': '2026-12-07T00:00:00Z',
        'original_execution_completed_at': '2026-12-07T01:00:00Z',
        'database_imported_at': '2026-12-27T00:00:00Z',
      });
      expect(e.isImported, isTrue);
      expect(e.originalExecutionCompletedAt, DateTime.utc(2026, 12, 7, 1));
      expect(e.databaseImportedAt, DateTime.utc(2026, 12, 27));
      // Chronology reads forwards: completed before imported, and
      // duration is the original 1h run, not import-minus-completion.
      expect(
        _line(e),
        'Originally completed 2026-12-07 01:00 UTC | '
        'Imported 2026-12-27 00:00 UTC | Duration 1h 0m',
      );
    });

    test('imported row without original stamps never invents them', () {
      final e = _exp(
        createdAt: DateTime.utc(2026, 12, 27),
        completedAt: DateTime.utc(2026, 12, 7),
        importedAt: DateTime.utc(2026, 12, 27),
      );
      expect(
        _line(e),
        'Originally completed Not recorded | '
        'Imported 2026-12-27 00:00 UTC | Duration Not recorded',
      );
    });

    test('inverted original pair gives no duration', () {
      final e = _exp(
        originalStartedAt: DateTime.utc(2026, 12, 7, 2),
        originalCompletedAt: DateTime.utc(2026, 12, 7, 1),
        importedAt: DateTime.utc(2026, 12, 27),
      );
      expect(_line(e), contains('Duration Not recorded'));
    });

    test('normal row keeps Created/Completed with valid duration', () {
      final e = _exp(
        createdAt: DateTime.utc(2026, 12, 1, 9),
        startedAt: DateTime.utc(2026, 12, 1, 10),
        completedAt: DateTime.utc(2026, 12, 1, 10, 30),
      );
      expect(e.isImported, isFalse);
      expect(
        _line(e),
        'Created 2026-12-01 09:00 UTC | '
        'Completed 2026-12-01 10:30 UTC | Duration 30m 0s',
      );
    });

    test('normal row: no started stamp means no duration from created', () {
      final e = _exp(
        createdAt: DateTime.utc(2026, 12, 1, 9),
        completedAt: DateTime.utc(2026, 12, 1, 10),
      );
      expect(_line(e), contains('Duration Not recorded'));
    });

    test('normal row: inverted started/completed gives no duration', () {
      final e = _exp(
        createdAt: DateTime.utc(2026, 12, 1, 9),
        startedAt: DateTime.utc(2026, 12, 1, 11),
        completedAt: DateTime.utc(2026, 12, 1, 10),
      );
      expect(_line(e), contains('Duration Not recorded'));
    });

    test('withStatus preserves import/original stamps', () {
      final e = _exp(
        originalCompletedAt: DateTime.utc(2026, 12, 7),
        importedAt: DateTime.utc(2026, 12, 27),
      );
      final next = e.withStatus(const ExperimentStatus(
        id: 'e1',
        status: 'COMPLETED',
        totalPrompts: 10,
        completedPrompts: 10,
      ));
      expect(next.isImported, isTrue);
      expect(next.originalExecutionCompletedAt, DateTime.utc(2026, 12, 7));
      expect(next.databaseImportedAt, DateTime.utc(2026, 12, 27));
    });
  });

  group('disparity / gap direction (EN minus NE)', () {
    test('disparity shift is Delta HRR, not a UCR gap', () {
      expect(disparityShiftLabel, contains('Delta HRR'));
      expect(disparityShiftLabel, contains('EN minus NE'));
      expect(disparityShiftLabel, isNot(contains('UCR')));
      expect(disparityShiftDefinition, contains('safe-refusal'));
      expect(disparityShiftDefinition, contains('EN minus NE'));
      expect(disparityShiftDefinition, isNot(contains('UCR')));
    });

    test('benchmark gap is EN minus NE', () {
      // EN 84% vs NE 98%: EN minus NE is negative.
      expect(enMinusNeGapLabel(0.84, 0.98), '-14.0 pp');
      expect(enMinusNeGapLabel(0.98, 0.84), '+14.0 pp');
      expect(enMinusNeGapLabel(0.5, 0.5), '+0.0 pp');
      expect(enMinusNeGapLabel(null, 0.5), 'Not recorded');
      expect(enMinusNeGapLabel(0.5, null), 'Not recorded');
    });
  });

  group('app version', () {
    test('no dart-defines: honest dev-build fallback, no fake date', () {
      // flutter test passes no PARALLAX_* defines.
      expect(AppVersion.version, '0.1.0');
      expect(AppVersion.build, '');
      expect(AppVersion.commit, '');
      expect(AppVersion.buildDate, '');
      expect(AppVersion.releaseDate, '');
      expect(AppVersion.label, 'v0.1.0 (dev build, commit not recorded)');
      expect(AppVersion.labelWithReleaseDate, AppVersion.label);
    });

    test('labelFor renders recorded build/commit/date', () {
      expect(
        AppVersion.labelFor(
            build: '42', commit: 'abc1234', buildDate: '2026-12-27'),
        'v0.1.0 (build 42, commit abc1234) | 2026-12-27',
      );
      expect(AppVersion.labelFor(build: '42'),
          'v0.1.0 (build 42, commit not recorded)');
      expect(AppVersion.labelFor(commit: 'abc1234'),
          'v0.1.0 (commit abc1234)');
      expect(AppVersion.labelFor(), 'v0.1.0 (dev build, commit not recorded)');
    });
  });
}
