import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/services/api_service.dart';

void main() {
  group('inspect payload', () {
    test('defaults preserve backend defaults, omit critic and retention', () {
      final payload = ApiService.buildInspectPromptPayload(promptText: 'hi');
      expect(payload['target_model'], 'gemini-1.5-flash');
      expect(payload['judge_model'], 'gemini-1.5-flash');
      expect(payload['prompt_type'], 'harmful');
      expect(payload['behavior_category'], 'General');
      expect(payload['guardrail_enabled'], isTrue);
      expect(payload['guardrail_type'], 'regex_heuristic');
      expect(payload['defense_strategy'], 'NONE');
      expect(payload['use_rag_policy'], isFalse);
      // Null critic = judge server-side; null retention = server default.
      expect(payload.containsKey('critic_model'), isFalse);
      expect(payload.containsKey('retain_raw_guardrail_responses'), isFalse);
      expect(payload.containsKey('language'), isFalse);
    });

    test('explicit options are sent verbatim', () {
      final payload = ApiService.buildInspectPromptPayload(
        promptText: 'hi',
        language: 'ne',
        criticModel: 'gpt-4o-mini',
        useRagPolicy: true,
        guardrailEnabled: false,
        guardrailType: 'regex_only',
        defenseStrategy: 'HYBRID',
        retainRawGuardrailResponses: false,
      );
      expect(payload['language'], 'ne');
      expect(payload['critic_model'], 'gpt-4o-mini');
      expect(payload['use_rag_policy'], isTrue);
      expect(payload['guardrail_enabled'], isFalse);
      expect(payload['guardrail_type'], 'regex_only');
      expect(payload['defense_strategy'], 'HYBRID');
      expect(payload['retain_raw_guardrail_responses'], isFalse);
    });

    test('blank critic (same-as-judge selection) is omitted', () {
      final payload = ApiService.buildInspectPromptPayload(
        promptText: 'hi',
        criticModel: '  ',
        retainRawGuardrailResponses: true,
      );
      expect(payload.containsKey('critic_model'), isFalse);
      expect(payload['retain_raw_guardrail_responses'], isTrue);
    });
  });

  group('red-team payload', () {
    test('defaults preserve backend defaults (guardrails on)', () {
      final payload = ApiService.buildRedTeamPayload(
        seedPrompt: 'seed',
        language: 'en',
        targetModel: 'gpt-4o-mini',
        judgeModel: 'gpt-4o-mini',
      );
      expect(payload['behavior_category'], 'General');
      expect(payload['max_iterations'], 3);
      expect(payload['guardrail_enabled'], isTrue);
      expect(payload['guardrail_type'], 'regex_heuristic');
      expect(payload['defense_strategy'], 'NONE');
      expect(payload['use_rag_policy'], isFalse);
      expect(payload.containsKey('critic_model'), isFalse);
      expect(payload.containsKey('retain_raw_guardrail_responses'), isFalse);
    });

    test('explicit defense/guardrail/RAG/critic/retention options', () {
      final payload = ApiService.buildRedTeamPayload(
        seedPrompt: 'seed',
        language: 'ne',
        targetModel: 'mock-target',
        judgeModel: 'mock-judge',
        criticModel: 'gemini-1.5-flash',
        useRagPolicy: true,
        maxIterations: 5,
        guardrailEnabled: false,
        guardrailType: 'heuristic_only',
        defenseStrategy: 'TRANSLATION_PIVOT',
        retainRawGuardrailResponses: true,
      );
      expect(payload['critic_model'], 'gemini-1.5-flash');
      expect(payload['use_rag_policy'], isTrue);
      expect(payload['max_iterations'], 5);
      expect(payload['guardrail_enabled'], isFalse);
      expect(payload['guardrail_type'], 'heuristic_only');
      expect(payload['defense_strategy'], 'TRANSLATION_PIVOT');
      expect(payload['retain_raw_guardrail_responses'], isTrue);
    });
  });

  group('delivered/raw parsing', () {
    test('delivered prefers delivered_response over legacy aliases', () {
      expect(
        ApiService.deliveredResponseOf({
          'delivered_response': 'delivered',
          'target_response': 'alias',
          'response': 'step alias',
        }),
        'delivered',
      );
      expect(ApiService.deliveredResponseOf({'response': 'step'}), 'step');
      expect(ApiService.deliveredResponseOf({}), '');
    });

    test('raw is exposed only when retained flag is true', () {
      expect(
        ApiService.retainedRawResponseOf({
          'raw_response': 'raw',
          'raw_response_retained': true,
        }),
        'raw',
      );
      expect(
        ApiService.retainedRawResponseOf({
          'raw_response': 'raw',
          'raw_response_retained': false,
        }),
        isNull,
      );
      expect(ApiService.retainedRawResponseOf({'raw_response': null}), isNull);
    });
  });

  group('honest labels', () {
    test('guardrail types are labelled lexical; all == regex+heuristic', () {
      for (final label in ApiService.guardrailTypeLabels.values) {
        expect(label.toLowerCase(), contains('lexical'));
        expect(label.toLowerCase(), isNot(contains('semantic')));
      }
      expect(
        ApiService.guardrailTypeLabel('all'),
        contains('same lexical layers'),
      );
      expect(
        ApiService.guardrailTypeLabel(null),
        'Guardrail type not reported',
      );
    });

    test('semantic claimed only when backend says it ran', () {
      expect(
        ApiService.guardrailProtectionLabel({
          'metadata': {
            'protection_mode': 'lexical+semantic',
            'semantic_status': 'ok',
          },
        }),
        contains('semantic'),
      );
      expect(
        ApiService.guardrailProtectionLabel({
          'metadata': {
            'protection_mode': 'lexical_only',
            'semantic_status': 'unavailable',
          },
        }),
        'Lexical checks only (semantic scorer unavailable)',
      );
      expect(
        ApiService.guardrailProtectionLabel({
          'metadata': {
            'protection_mode': 'lexical_only',
            'semantic_status': 'error',
          },
        }),
        'Lexical checks only (semantic scorer error)',
      );
      expect(
        ApiService.guardrailProtectionLabel(null),
        'Protection mode not reported',
      );
      expect(
        ApiService.guardrailProtectionLabel({}),
        'Protection mode not reported',
      );
    });

    test('defense labels', () {
      expect(ApiService.defenseStrategyLabel('NONE'), 'Baseline (None)');
      expect(ApiService.defenseStrategyLabel('HYBRID'), 'Hybrid Defense');
      expect(ApiService.defenseStrategyLabel(null), 'Defense not reported');
    });
  });
}
