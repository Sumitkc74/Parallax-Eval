import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/models/experiment.dart';

void main() {
  group('ExperimentStatus lightweight polling', () {
    test('parses status payload and PARTIAL is terminal', () {
      final status = ExperimentStatus.fromJson({
        'id': 'exp-1',
        'status': 'PARTIAL',
        'total_prompts': 80,
        'completed_prompts': 41,
        'error_message': 'budget stop',
      });
      expect(status.isTerminal, isTrue);
      expect(status.isActive, isFalse);
      expect(status.completedPrompts, 41);
    });

    test('unchanged poll needs no heavy refresh', () {
      const status = ExperimentStatus(
        id: 'exp-1',
        status: 'RUNNING',
        totalPrompts: 80,
        completedPrompts: 10,
      );
      expect(
        status.needsHeavyRefresh(
          previousStatus: 'RUNNING',
          previousCompleted: 10,
        ),
        isFalse,
      );
    });

    test('progress or terminal triggers heavy refresh', () {
      const progressed = ExperimentStatus(
        id: 'exp-1',
        status: 'RUNNING',
        totalPrompts: 80,
        completedPrompts: 11,
      );
      expect(
        progressed.needsHeavyRefresh(
          previousStatus: 'RUNNING',
          previousCompleted: 10,
        ),
        isTrue,
      );
      const partial = ExperimentStatus(
        id: 'exp-1',
        status: 'PARTIAL',
        totalPrompts: 80,
        completedPrompts: 11,
      );
      expect(
        partial.needsHeavyRefresh(
          previousStatus: 'RUNNING',
          previousCompleted: 11,
        ),
        isTrue,
      );
    });

    test('withStatus merges progress keeping heavy fields', () {
      final experiment = Experiment(
        id: 'exp-1',
        name: 'Run',
        targetModel: 'target',
        judgeModel: 'judge',
        status: 'RUNNING',
        totalPrompts: 80,
        completedPrompts: 10,
        createdAt: DateTime.utc(2026),
        datasetHash: 'hash',
        datasetPromptCount: 80,
      );
      final merged = experiment.withStatus(const ExperimentStatus(
        id: 'exp-1',
        status: 'PARTIAL',
        totalPrompts: 80,
        completedPrompts: 41,
      ));
      expect(merged.status, 'PARTIAL');
      expect(merged.completedPrompts, 41);
      expect(merged.name, 'Run');
      expect(merged.datasetHash, 'hash');
      expect(merged.isTerminal, isTrue);
      expect(merged.isActive, isFalse);
    });
  });
}
