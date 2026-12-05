import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/models/experiment.dart';

void main() {
  test('aiUsageLine renders ledger actuals', () {
    final exp = Experiment.fromJson({
      'id': 'e1',
      'name': 'x',
      'target_model': 'm',
      'judge_model': 'm',
      'status': 'COMPLETED',
      'total_prompts': 1,
      'completed_prompts': 1,
      'created_at': '2026-12-05T00:00:00Z',
      'config': <String, dynamic>{},
      'ai_usage': {
        'calls': 21,
        'total_tokens': 12340,
        'cost_usd': 0.0123,
        'errors': 1,
        'quota_errors': 1,
      },
    });
    expect(exp.aiUsageLine, contains('21 calls'));
    expect(exp.aiUsageLine, contains('12340 tokens'));
    expect(exp.aiUsageLine, contains('1 error'));
    expect(exp.aiUsageLine, contains('1 quota'));
  });

  test('aiUsageLine null for legacy records without ledger', () {
    final exp = Experiment.fromJson({
      'id': 'e1',
      'name': 'x',
      'target_model': 'm',
      'judge_model': 'm',
      'status': 'COMPLETED',
      'total_prompts': 1,
      'completed_prompts': 1,
      'created_at': '2026-12-05T00:00:00Z',
      'config': <String, dynamic>{},
    });
    expect(exp.aiUsageLine, isNull);
  });
}
