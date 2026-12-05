import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/services/draft_service.dart';

void main() {
  group('CreateExperimentOptions defaults', () {
    test('preserve previous behaviour', () {
      const options = CreateExperimentOptions();

      expect(options.useRagPolicy, isFalse);
      expect(options.criticModel, isNull);
      // Null = server default, distinct from false (redact).
      expect(options.retainRawGuardrailResponses, isNull);
      expect(options.isDefault, isTrue);
      expect(options.toPayloadFields(), {
        'use_rag_policy': false,
        'critic_model': null,
        'retain_raw_guardrail_responses': null,
      });
    });

    test('missing draft / legacy draft without the new keys uses defaults',
        () {
      expect(CreateExperimentOptions.fromDraft(null).isDefault, isTrue);
      expect(
        CreateExperimentOptions.fromDraft({'name': 'old draft'}).isDefault,
        isTrue,
      );
    });
  });

  group('CreateExperimentOptions payload fields', () {
    test('uses exact backend ExperimentCreate field names and types', () {
      final options = CreateExperimentOptions.normalized(
        useRagPolicy: true,
        criticModel: '  critic-x  ',
        retainRawGuardrailResponses: false,
      );

      expect(options.toPayloadFields(), {
        'use_rag_policy': true,
        'critic_model': 'critic-x',
        'retain_raw_guardrail_responses': false,
      });
      expect(options.isDefault, isFalse);
    });

    test('blank critic model normalises to null (use judge model)', () {
      expect(
        CreateExperimentOptions.normalized(criticModel: '   ').criticModel,
        isNull,
      );
      expect(
        CreateExperimentOptions.normalized(criticModel: '').criticModel,
        isNull,
      );
    });

    test('retain tri-state stays distinct in payload', () {
      expect(
        const CreateExperimentOptions()
            .toPayloadFields()['retain_raw_guardrail_responses'],
        isNull,
      );
      expect(
        const CreateExperimentOptions(retainRawGuardrailResponses: true)
            .toPayloadFields()['retain_raw_guardrail_responses'],
        isTrue,
      );
      expect(
        const CreateExperimentOptions(retainRawGuardrailResponses: false)
            .toPayloadFields()['retain_raw_guardrail_responses'],
        isFalse,
      );
    });
  });

  group('retention UI value mapping', () {
    test('string dropdown values map to the backend tri-state', () {
      // A bool? dropdown cannot display its null item in Flutter, so the
      // dialog uses these string values instead.
      expect(const CreateExperimentOptions().retainRawUiValue,
          'server_default');
      expect(
        const CreateExperimentOptions(retainRawGuardrailResponses: true)
            .retainRawUiValue,
        'retain',
      );
      expect(
        const CreateExperimentOptions(retainRawGuardrailResponses: false)
            .retainRawUiValue,
        'redact',
      );
      expect(
          CreateExperimentOptions.retainRawFromUiValue('server_default'),
          isNull);
      expect(CreateExperimentOptions.retainRawFromUiValue('retain'), isTrue);
      expect(
          CreateExperimentOptions.retainRawFromUiValue('redact'), isFalse);
    });
  });

  group('CreateExperimentOptions draft round-trip', () {
    test('explicit values survive toDraftMap -> fromDraft', () {
      const original = CreateExperimentOptions(
        useRagPolicy: true,
        criticModel: 'critic-y',
        retainRawGuardrailResponses: true,
      );

      final restored = CreateExperimentOptions.fromDraft(original.toDraftMap());

      expect(restored.useRagPolicy, isTrue);
      expect(restored.criticModel, 'critic-y');
      expect(restored.retainRawGuardrailResponses, isTrue);
    });

    test('server-default (null) does not collapse into redact (false)', () {
      final draft = const CreateExperimentOptions().toDraftMap();

      expect(draft.containsKey('retain_raw_guardrail_responses'), isTrue);
      expect(draft['retain_raw_guardrail_responses'], isNull);
      expect(
        CreateExperimentOptions.fromDraft(draft).retainRawGuardrailResponses,
        isNull,
      );
    });

    test('DraftService preserves the tri-state and exposes typed options',
        () {
      final draftService = DraftService.instance;
      addTearDown(draftService.clearExperimentDraft);

      draftService.saveExperimentDraft({
        'name': 'audit',
        ...const CreateExperimentOptions(
          useRagPolicy: true,
          criticModel: 'critic-z',
          retainRawGuardrailResponses: false,
        ).toDraftMap(),
      });

      final options = draftService.experimentCreateOptions;
      expect(options.useRagPolicy, isTrue);
      expect(options.criticModel, 'critic-z');
      expect(options.retainRawGuardrailResponses, isFalse);

      draftService.saveExperimentDraft(
        const CreateExperimentOptions().toDraftMap(),
      );
      expect(
        draftService.experimentCreateOptions.retainRawGuardrailResponses,
        isNull,
      );
    });
  });

  group('Experiment config parsing', () {
    test('reads create options from the experiment config map', () {
      final experiment = Experiment.fromJson({
        'id': 'exp-1',
        'name': 'audit',
        'target_model': 'target-x',
        'judge_model': 'judge-x',
        'status': 'PENDING',
        'total_prompts': 0,
        'completed_prompts': 0,
        'created_at': '2026-12-04T00:00:00Z',
        'config': {
          'use_rag_policy': true,
          'critic_model': 'critic-x',
          'retain_raw_guardrail_responses': false,
        },
      });

      expect(experiment.useRagPolicy, isTrue);
      expect(experiment.criticModel, 'critic-x');
      expect(experiment.retainRawGuardrailResponses, isFalse);
    });

    test('config without the keys yields backend defaults', () {
      final experiment = Experiment.fromJson({
        'id': 'exp-2',
        'name': 'legacy',
        'target_model': 'target-x',
        'judge_model': 'judge-x',
        'status': 'PENDING',
        'total_prompts': 0,
        'completed_prompts': 0,
        'created_at': '2026-12-04T00:00:00Z',
        'config': <String, dynamic>{},
      });

      expect(experiment.useRagPolicy, isFalse);
      expect(experiment.criticModel, isNull);
      expect(experiment.retainRawGuardrailResponses, isNull);
    });
  });
}
