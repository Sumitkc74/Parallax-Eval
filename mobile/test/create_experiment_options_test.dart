import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/create_experiment_dialog.dart';
import 'package:mobile/services/api_service.dart';
import 'package:mobile/services/draft_service.dart';

Future<void> pumpCreateDialog(WidgetTester tester) async {
  tester.view.physicalSize = const Size(900, 1600);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      home: Builder(
        builder: (context) => Scaffold(
          body: ElevatedButton(
            onPressed: () => showDialog<void>(
              context: context,
              builder: (_) => CreateExperimentDialog(onCreated: () {}),
            ),
            child: const Text('open'),
          ),
        ),
      ),
    ),
  );
  await tester.tap(find.text('open'));
  await tester.pumpAndSettle();
}

void main() {
  group('CreateExperimentOptions defaults', () {
    test('preserve previous behaviour', () {
      const options = CreateExperimentOptions();

      expect(options.useRagPolicy, isFalse);
      expect(options.criticModel, isNull);
      // Null = server default, distinct from false (redact).
      expect(options.retainRawGuardrailResponses, isNull);
      expect(options.criticMode, 'conditional');
      // Null = no AI-call budget cap.
      expect(options.maxAiCalls, isNull);
      expect(options.isDefault, isTrue);
      expect(options.toPayloadFields(), {
        'use_rag_policy': false,
        'critic_model': null,
        'retain_raw_guardrail_responses': null,
        'critic_mode': 'conditional',
        'max_ai_calls': null,
      });
    });

    test('missing draft / legacy draft without the new keys uses defaults', () {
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
        criticMode: 'always',
        maxAiCalls: 250,
      );

      expect(options.toPayloadFields(), {
        'use_rag_policy': true,
        'critic_model': 'critic-x',
        'retain_raw_guardrail_responses': false,
        'critic_mode': 'always',
        'max_ai_calls': 250,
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
      expect(
          const CreateExperimentOptions().retainRawUiValue, 'server_default');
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
      expect(CreateExperimentOptions.retainRawFromUiValue('server_default'),
          isNull);
      expect(CreateExperimentOptions.retainRawFromUiValue('retain'), isTrue);
      expect(CreateExperimentOptions.retainRawFromUiValue('redact'), isFalse);
    });
  });

  group('CreateExperimentOptions draft round-trip', () {
    test('explicit values survive toDraftMap -> fromDraft', () {
      const original = CreateExperimentOptions(
        useRagPolicy: true,
        criticModel: 'critic-y',
        retainRawGuardrailResponses: true,
        criticMode: 'never',
        maxAiCalls: 120,
      );

      final restored = CreateExperimentOptions.fromDraft(original.toDraftMap());

      expect(restored.useRagPolicy, isTrue);
      expect(restored.criticModel, 'critic-y');
      expect(restored.retainRawGuardrailResponses, isTrue);
      expect(restored.criticMode, 'never');
      expect(restored.maxAiCalls, 120);
      expect(restored.isDefault, isFalse);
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

    test('DraftService preserves the tri-state and exposes typed options', () {
      final draftService = DraftService.instance;
      addTearDown(draftService.clearExperimentDraft);

      draftService.saveExperimentDraft({
        'name': 'audit',
        ...const CreateExperimentOptions(
          useRagPolicy: true,
          criticModel: 'critic-z',
          retainRawGuardrailResponses: false,
          criticMode: 'always',
          maxAiCalls: 90,
        ).toDraftMap(),
      });

      final options = draftService.experimentCreateOptions;
      expect(options.useRagPolicy, isTrue);
      expect(options.criticModel, 'critic-z');
      expect(options.retainRawGuardrailResponses, isFalse);
      expect(options.criticMode, 'always');
      expect(options.maxAiCalls, 90);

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

  group('critic mode / max AI calls normalisation', () {
    test('valid modes pass, case/whitespace normalised', () {
      for (final mode in ['conditional', 'always', 'never']) {
        expect(
          CreateExperimentOptions.normalized(criticMode: mode).criticMode,
          mode,
        );
      }
      expect(
        CreateExperimentOptions.normalized(criticMode: ' ALWAYS ').criticMode,
        'always',
      );
      expect(
        const CreateExperimentOptions(criticMode: 'never').isDefault,
        isFalse,
      );
    });

    test('missing/invalid mode falls back to conditional default', () {
      expect(CreateExperimentOptions.normalized().criticMode, 'conditional');
      expect(
        CreateExperimentOptions.normalized(criticMode: 'sometimes').criticMode,
        'conditional',
      );
      expect(
        CreateExperimentOptions.fromDraft({'critic_mode': 42}).criticMode,
        'conditional',
      );
      expect(
        CreateExperimentOptions.fromDraft({'critic_mode': null}).isDefault,
        isTrue,
      );
      // Even a directly constructed invalid mode never reaches the wire.
      expect(
        const CreateExperimentOptions(criticMode: 'bogus')
            .toPayloadFields()['critic_mode'],
        'conditional',
      );
    });

    test('max AI calls: positive cap kept, non-positive becomes no cap', () {
      expect(
        CreateExperimentOptions.normalized(maxAiCalls: 1).maxAiCalls,
        1,
      );
      expect(
        CreateExperimentOptions.normalized(maxAiCalls: 0).maxAiCalls,
        isNull,
      );
      expect(
        CreateExperimentOptions.normalized(maxAiCalls: -5).maxAiCalls,
        isNull,
      );
      expect(
        const CreateExperimentOptions(maxAiCalls: 10).isDefault,
        isFalse,
      );
      expect(
        const CreateExperimentOptions(maxAiCalls: 0).isDefault,
        isTrue,
      );
    });

    test('draft max_ai_calls accepts int and numeric string, rejects junk', () {
      expect(
        CreateExperimentOptions.fromDraft({'max_ai_calls': 42}).maxAiCalls,
        42,
      );
      // Dialog draft keeps the raw field text.
      expect(
        CreateExperimentOptions.fromDraft({'max_ai_calls': '42'}).maxAiCalls,
        42,
      );
      expect(
        CreateExperimentOptions.fromDraft({'max_ai_calls': 42.0}).maxAiCalls,
        42,
      );
      for (final junk in ['abc', '', '0', '-3', '1.5', 0, -3, 1.5, true]) {
        expect(
          CreateExperimentOptions.fromDraft({'max_ai_calls': junk}).maxAiCalls,
          isNull,
          reason: '$junk',
        );
      }
    });

    test('maxAiCallsFromText distinguishes blank from a valid cap', () {
      expect(CreateExperimentOptions.maxAiCallsFromText(null), isNull);
      expect(CreateExperimentOptions.maxAiCallsFromText('  '), isNull);
      expect(CreateExperimentOptions.maxAiCallsFromText(' 250 '), 250);
      // Invalid text also parses to null; the dialog checks the raw
      // text so these are rejected instead of silently uncapped.
      for (final junk in ['0', '-1', '1.5', 'abc', '99999999999999999999']) {
        expect(
          CreateExperimentOptions.maxAiCallsFromText(junk),
          isNull,
          reason: junk,
        );
      }
    });

    test('default draft stores conditional / null explicitly', () {
      final draft = const CreateExperimentOptions().toDraftMap();
      expect(draft['critic_mode'], 'conditional');
      expect(draft.containsKey('max_ai_calls'), isTrue);
      expect(draft['max_ai_calls'], isNull);
      expect(CreateExperimentOptions.fromDraft(draft).isDefault, isTrue);
    });
  });

  group('Experiment critic mode / AI-call parsing', () {
    Map<String, dynamic> baseJson() => {
          'id': 'exp-1',
          'name': 'audit',
          'target_model': 'target-x',
          'judge_model': 'judge-x',
          'status': 'PENDING',
          'total_prompts': 0,
          'completed_prompts': 0,
          'created_at': '2026-12-04T00:00:00Z',
          'config': <String, dynamic>{},
        };

    test('top-level ExperimentRead fields win over config', () {
      final experiment = Experiment.fromJson({
        ...baseJson(),
        'critic_mode': 'never',
        'max_ai_calls': 100,
        'estimated_ai_calls': 80,
        'worst_case_ai_calls': 160,
        'config': {
          'critic_mode': 'always',
          'max_ai_calls': 999,
          'estimated_ai_calls': 1,
          'worst_case_ai_calls': 2,
        },
      });

      expect(experiment.criticMode, 'never');
      expect(experiment.maxAiCalls, 100);
      expect(experiment.estimatedAiCalls, 80);
      expect(experiment.worstCaseAiCalls, 160);
      expect(
        experiment.aiCallsLine,
        'Critic: Never • AI calls: estimated 80 • worst case 160 '
        '• budget 100',
      );
    });

    test('missing/null/invalid top-level fields fall back to config', () {
      final experiment = Experiment.fromJson({
        ...baseJson(),
        'critic_mode': 'bogus',
        'max_ai_calls': null,
        // estimated/worst absent top-level entirely.
        'config': {
          'critic_mode': 'always',
          'max_ai_calls': 90,
          'estimated_ai_calls': 70,
          'worst_case_ai_calls': 140,
        },
      });

      expect(experiment.criticMode, 'always');
      expect(experiment.maxAiCalls, 90);
      expect(experiment.estimatedAiCalls, 70);
      expect(experiment.worstCaseAiCalls, 140);
    });

    test('legacy record defaults mode and reports no estimate/budget', () {
      final experiment = Experiment.fromJson(baseJson());

      expect(experiment.criticMode, 'conditional');
      expect(experiment.maxAiCalls, isNull);
      expect(experiment.estimatedAiCalls, isNull);
      expect(experiment.worstCaseAiCalls, isNull);
      // No fabricated header line for a run that reported none of it.
      expect(experiment.aiCallsLine, isNull);
    });

    test('reported zero estimate is kept, wrong types degrade to null', () {
      final experiment = Experiment.fromJson({
        ...baseJson(),
        'estimated_ai_calls': 0,
        'worst_case_ai_calls': 'many',
        'max_ai_calls': -1,
      });

      expect(experiment.estimatedAiCalls, 0);
      expect(experiment.worstCaseAiCalls, isNull);
      expect(experiment.maxAiCalls, isNull);
      expect(
        experiment.aiCallsLine,
        'Critic: Conditional • AI calls: estimated 0',
      );
    });

    test('budget-only line still shows critic mode and cap', () {
      final experiment = Experiment.fromJson({
        ...baseJson(),
        'critic_mode': 'always',
        'max_ai_calls': 50,
      });

      expect(experiment.aiCallsLine, 'Critic: Always • budget 50');
    });
  });

  group('create experiment API payload', () {
    test('defaults: max_tokens 512, conditional critic, no cap sent', () {
      final payload = ApiService.buildCreateExperimentPayload(
        name: 'audit',
        targetModel: 'target-x',
        judgeModel: 'judge-x',
        languages: ['en'],
        promptTypes: ['benign'],
      );

      expect(payload['max_tokens'], 512);
      expect(payload['critic_mode'], 'conditional');
      expect(payload.containsKey('max_ai_calls'), isFalse);
    });

    test('explicit critic mode and budget are sent verbatim', () {
      final payload = ApiService.buildCreateExperimentPayload(
        name: 'audit',
        targetModel: 'target-x',
        judgeModel: 'judge-x',
        languages: ['en', 'ne'],
        promptTypes: ['harmful'],
        criticMode: 'never',
        maxAiCalls: 250,
      );

      expect(payload['max_tokens'], 512);
      expect(payload['critic_mode'], 'never');
      expect(payload['max_ai_calls'], 250);
    });

    test('invalid mode / non-positive cap throw instead of being dropped', () {
      expect(
        () => ApiService.buildCreateExperimentPayload(
          name: 'audit',
          targetModel: 'target-x',
          judgeModel: 'judge-x',
          languages: ['en'],
          promptTypes: ['benign'],
          criticMode: 'sometimes',
        ),
        throwsArgumentError,
      );
      expect(
        () => ApiService.buildCreateExperimentPayload(
          name: 'audit',
          targetModel: 'target-x',
          judgeModel: 'judge-x',
          languages: ['en'],
          promptTypes: ['benign'],
          maxAiCalls: 0,
        ),
        throwsArgumentError,
      );
    });
  });

  group('create dialog critic mode / max AI calls', () {
    setUp(() => DraftService.instance.clearExperimentDraft());
    tearDown(() => DraftService.instance.clearExperimentDraft());

    testWidgets('defaults shown; invalid cap rejected on launch',
        (tester) async {
      await pumpCreateDialog(tester);

      expect(find.text('Conditional (recommended)'), findsOneWidget);
      final maxField =
          find.widgetWithText(TextField, 'Max AI Calls (Optional)');
      expect(maxField, findsOneWidget);

      await tester.ensureVisible(maxField);
      await tester.enterText(maxField, '0');
      await tester.pump();
      // Raw invalid text is kept in the draft for correction, while
      // the typed options parse it as no cap.
      expect(DraftService.instance.experimentDraft?['max_ai_calls'], '0');
      expect(
        DraftService.instance.experimentCreateOptions.maxAiCalls,
        isNull,
      );

      await tester.tap(find.text('Launch Experiment'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));
      expect(
        find.text(
          'Max AI calls must be a positive whole number, '
          'or left blank for no cap.',
        ),
        findsOneWidget,
      );
      // Still in the dialog: nothing was launched.
      expect(find.text('Configure Safety Evaluation'), findsOneWidget);
      // Let the SnackBar expire so no timer is left pending.
      await tester.pump(const Duration(seconds: 5));
      await tester.pump();
    });

    testWidgets('mode + cap persist to draft and discard clears them',
        (tester) async {
      await pumpCreateDialog(tester);

      final modeDropdown = find.widgetWithText(
        DropdownButtonFormField<String>,
        'Conditional (recommended)',
      );
      await tester.ensureVisible(modeDropdown);
      await tester.tap(modeDropdown);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Always').last);
      await tester.pumpAndSettle();

      final maxField =
          find.widgetWithText(TextField, 'Max AI Calls (Optional)');
      await tester.ensureVisible(maxField);
      await tester.enterText(maxField, '250');
      await tester.pump();

      final draft = DraftService.instance.experimentDraft;
      expect(draft?['critic_mode'], 'always');
      expect(draft?['max_ai_calls'], '250');
      final options = DraftService.instance.experimentCreateOptions;
      expect(options.criticMode, 'always');
      expect(options.maxAiCalls, 250);
      expect(options.isDefault, isFalse);

      // Unsaved-changes guard: Cancel asks, Discard actually clears.
      await tester.tap(find.text('Cancel'));
      await tester.pumpAndSettle();
      expect(find.text('Unsaved Changes'), findsOneWidget);
      await tester.tap(find.text('Discard'));
      await tester.pumpAndSettle();
      expect(DraftService.instance.experimentDraft, isNull);
      expect(find.text('Configure Safety Evaluation'), findsNothing);
    });
  });
}
