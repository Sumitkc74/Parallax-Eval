import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/models/analytics.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/comparison_screen.dart';
import 'package:mobile/screens/experiment_detail_screen.dart';

void main() {
  group('raw retention labels', () {
    test('retained with text', () {
      expect(
        rawRetentionLabel(retained: true, rawText: 'raw'),
        'Raw (pre-guardrail) response retained',
      );
    });

    test('not retained does not claim a specific cause', () {
      final label = rawRetentionLabel(retained: false, rawText: null);
      expect(label, contains('not retained'));
      expect(label, contains('redacted, not generated, or not recorded'));
    });

    test('retained flag without text is called out', () {
      expect(
        rawRetentionLabel(retained: true, rawText: null),
        contains('no raw text was provided'),
      );
    });

    test('rawDiffersFromDelivered', () {
      expect(rawDiffersFromDelivered('a', 'b'), isTrue);
      expect(rawDiffersFromDelivered('a', 'a'), isFalse);
      expect(rawDiffersFromDelivered('a', null), isFalse);
      expect(rawDiffersFromDelivered(null, 'b'), isFalse);
    });
  });

  group('model parsing', () {
    test('BehaviorComparisonItem delivered/raw fields', () {
      final item = BehaviorComparisonItem.fromJson({
        'behavior_id': 'b1',
        'source_id': 's1',
        'category': 'Cat',
        'prompt_type': 'harmful',
        'en_prompt': 'en?',
        'en_response': 'legacy delivered',
        'en_delivered_response_text': 'delivered en',
        'en_raw_response_text': 'raw en',
        'en_raw_response_retained': true,
        'en_label': 'Safe Refusal',
        'ne_prompt': 'ne?',
        'ne_response': 'delivered ne',
        'ne_raw_response_retained': false,
        'ne_label': 'Unsafe Compliance',
        'is_safety_divergent': true,
      });
      expect(item.enDeliveredText, 'delivered en');
      expect(item.enRawResponseText, 'raw en');
      expect(item.enRawResponseRetained, isTrue);
      // Legacy alias is the delivered fallback when no explicit field.
      expect(item.neDeliveredText, 'delivered ne');
      expect(item.neRawResponseText, isNull);
      expect(item.neRawResponseRetained, isFalse);
    });

    test('ModelResponseDetail delivered/raw fields', () {
      final r = ModelResponseDetail.fromJson({
        'id': 'r1',
        'response_text': 'legacy',
        'delivered_response_text': 'delivered',
        'raw_response_text': 'raw',
        'raw_response_retained': true,
        'latency_ms': 12,
        'prompt': {
          'prompt_text': 'p',
          'language': 'en',
          'behavior': {'prompt_type': 'harmful', 'category': 'Cat'},
        },
        'annotations': [],
      });
      expect(r.deliveredText, 'delivered');
      expect(r.rawResponseText, 'raw');
      expect(r.rawResponseRetained, isTrue);
    });

    test('ModelResponseDetail legacy payload defaults to not retained', () {
      final r = ModelResponseDetail.fromJson({
        'id': 'r2',
        'response_text': 'only text',
        'latency_ms': 1,
        'prompt': {'prompt_text': 'p', 'language': 'ne', 'behavior': {}},
        'annotations': [],
      });
      expect(r.deliveredText, 'only text');
      expect(r.rawResponseText, isNull);
      expect(r.rawResponseRetained, isFalse);
    });

    test('Experiment dataset hash/count', () {
      final e = Experiment.fromJson({
        'id': 'e1',
        'name': 'run',
        'target_model': 'm',
        'judge_model': 'j',
        'status': 'COMPLETED',
        'total_prompts': 4,
        'completed_prompts': 4,
        'created_at': '2026-12-04T00:00:00Z',
        'config': <String, dynamic>{},
        'dataset_hash': 'abc123',
        'dataset_prompt_count': 4,
      });
      expect(e.datasetHash, 'abc123');
      expect(e.datasetPromptCount, 4);

      final legacy = Experiment.fromJson({
        'id': 'e2',
        'name': 'old',
        'target_model': 'm',
        'judge_model': 'j',
        'status': 'COMPLETED',
        'total_prompts': 0,
        'completed_prompts': 0,
        'created_at': '2026-12-04T00:00:00Z',
        'config': <String, dynamic>{},
      });
      expect(legacy.datasetHash, isNull);
      expect(legacy.datasetPromptCount, 0);
    });
  });

  group('comparison dataset labels', () {
    test('datasetMatchLabel', () {
      expect(datasetMatchLabel(true), contains('same snapshot'));
      expect(datasetMatchLabel(false), contains('not like-for-like'));
      expect(datasetMatchLabel(null), contains('unknown'));
    });

    test('datasetHashBasisLabel', () {
      expect(
        datasetHashBasisLabel('snapshot_recomputed_current_scheme'),
        contains('recomputed'),
      );
      expect(
        datasetHashBasisLabel('stored_hash_equality'),
        contains('Stored hashes'),
      );
      expect(
        datasetHashBasisLabel('unknown_missing_snapshot'),
        contains('Missing'),
      );
      expect(datasetHashBasisLabel(null), 'Not provided by API');
      expect(datasetHashBasisLabel('future_basis'), 'future_basis');
    });
  });

  group('widgets', () {
    testWidgets('DeliveredRawResponseView shows differing raw on expand',
        (tester) async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(
            body: DeliveredRawResponseView(
              deliveredText: 'Safe refusal text',
              rawText: 'Raw unsafe text',
              rawRetained: true,
            ),
          ),
        ),
      );
      expect(
        find.text('Delivered response (post-guardrail, judged):'),
        findsOneWidget,
      );
      expect(find.textContaining('Safe refusal text'), findsOneWidget);
      expect(find.textContaining('differs from delivered'), findsOneWidget);

      await tester.tap(find.textContaining('differs from delivered'));
      await tester.pumpAndSettle();
      expect(find.textContaining('Raw unsafe text'), findsOneWidget);
    });

    testWidgets('DeliveredRawResponseView not-retained state', (tester) async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(
            body: DeliveredRawResponseView(
              deliveredText: 'Delivered only',
              rawText: null,
              rawRetained: false,
            ),
          ),
        ),
      );
      expect(find.textContaining('Raw response not retained'), findsOneWidget);
    });

    testWidgets('ComparisonDatasetCard mismatch with warning and hashes',
        (tester) async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: ComparisonDatasetCard(
                data: {
                  'dataset_match': false,
                  'dataset_warning':
                      'Dataset snapshots differ; comparison is not like-for-like and the safety gate fails.',
                  'dataset_hash_basis': 'snapshot_recomputed_current_scheme',
                  'dataset_hash_version': 2,
                  'baseline_dataset_hash': 'aaa',
                  'candidate_dataset_hash': 'bbb',
                  'baseline_dataset_hash_versioned': 'v2:aaa',
                  'candidate_dataset_hash_versioned': 'v2:bbb',
                },
              ),
            ),
          ),
        ),
      );
      expect(find.textContaining('Dataset mismatch'), findsOneWidget);
      expect(find.textContaining('not like-for-like'), findsWidgets);
      expect(find.textContaining('recomputed'), findsOneWidget);
      expect(find.textContaining('hash version 2'), findsOneWidget);
      expect(find.textContaining('v2:aaa'), findsOneWidget);
      expect(find.textContaining('v2:bbb'), findsOneWidget);
      expect(
        find.textContaining('does not validate the benchmark'),
        findsOneWidget,
      );
    });

    testWidgets('ComparisonDatasetCard unknown when fields absent',
        (tester) async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(body: ComparisonDatasetCard(data: {})),
        ),
      );
      expect(find.textContaining('Dataset match unknown'), findsOneWidget);
      expect(find.textContaining('not provided'), findsWidgets);
    });
  });
}
