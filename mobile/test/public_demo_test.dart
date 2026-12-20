import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/config/public_demo.dart';
import 'package:mobile/main.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/create_custom_prompt_dialog.dart';
import 'package:mobile/screens/create_experiment_dialog.dart';
import 'package:mobile/screens/experiment_detail_screen.dart';
import 'package:mobile/screens/prompt_inspector_screen.dart';
import 'package:mobile/screens/rapid_review_screen.dart';
import 'package:mobile/screens/red_team_screen.dart';
import 'package:mobile/services/api_service.dart';
import 'package:mobile/services/draft_service.dart';
import 'package:mobile/widgets/demo_kind_badge.dart';
import 'package:mobile/widgets/public_demo_banner.dart';

void main() {
  tearDown(() {
    PublicDemoConfig.debugOverride = null;
    DraftService.instance.clearExperimentDraft();
    DraftService.instance.clearCustomPromptDraft();
  });

  group('same-origin demo API URL resolver', () {
    test('relative /api/v1 resolves against the page origin in demo', () {
      expect(
        ApiService.resolveBaseUrl(
          '/api/v1',
          publicDemo: true,
          baseUri: Uri.parse('https://demo.example.com/app/index.html'),
          releaseMode: true,
        ),
        'https://demo.example.com/api/v1',
      );
      expect(
        ApiService.resolveBaseUrl(
          '/api/v1/',
          publicDemo: true,
          baseUri: Uri.parse('https://demo.example.com:8443/'),
          releaseMode: true,
        ),
        'https://demo.example.com:8443/api/v1',
      );
    });

    test('same-origin relative URL works for a local release preview', () {
      expect(
        ApiService.validateBaseUrl(
          '/api/v1',
          publicDemo: true,
          baseUri: Uri.parse('http://localhost:8080/'),
          releaseMode: true,
        ),
        'http://localhost:8080/api/v1',
      );
    });

    test('relative URL is rejected outside demo mode', () {
      expect(
        () => ApiService.resolveBaseUrl(
          '/api/v1',
          publicDemo: false,
          baseUri: Uri.parse('https://demo.example.com/'),
          releaseMode: false,
        ),
        throwsFormatException,
      );
    });

    test('malformed relative demo URLs are rejected', () {
      for (final bad in [
        '//evil.example.com/api/v1',
        '/api/v1?x=1',
        '/api/v1#frag',
        '/api/../v1',
        '/',
      ]) {
        expect(
          () => ApiService.resolveBaseUrl(
            bad,
            publicDemo: true,
            baseUri: Uri.parse('https://demo.example.com/'),
            releaseMode: true,
          ),
          throwsFormatException,
          reason: bad,
        );
      }
    });

    test('relative demo URL without a web origin fails clearly', () {
      expect(
        () => ApiService.resolveBaseUrl(
          '/api/v1',
          publicDemo: true,
          baseUri: Uri.parse('file:///tmp/index.html'),
          releaseMode: true,
        ),
        throwsStateError,
      );
    });

    test('absolute URLs keep existing validation in demo mode', () {
      expect(
        ApiService.resolveBaseUrl(
          'https://demo.invalid/api/v1',
          publicDemo: true,
          releaseMode: true,
        ),
        'https://demo.invalid/api/v1',
      );
      // A hard-coded loopback absolute URL is still a release error,
      // even in demo mode; only the same-origin form is exempt.
      expect(
        () => ApiService.resolveBaseUrl(
          'http://127.0.0.1:8000/api/v1',
          publicDemo: true,
          releaseMode: true,
        ),
        throwsStateError,
      );
      expect(
        () => ApiService.resolveBaseUrl(
          'http://api.example.com/api/v1',
          publicDemo: true,
          releaseMode: true,
        ),
        throwsFormatException,
      );
    });
  });

  group('demo payload guards', () {
    setUp(() => PublicDemoConfig.debugOverride = true);

    test('create payload accepts mock models, no custom fields', () {
      final payload = ApiService.buildCreateExperimentPayload(
        name: 'demo',
        targetModel: 'mock-target',
        judgeModel: 'mock-judge',
        languages: const ['en'],
        promptTypes: const ['harmful'],
      );
      expect(payload['target_model'], 'mock-target');
      expect(payload['judge_model'], 'mock-judge');
      expect(payload.containsKey('custom_base_url'), isFalse);
      expect(payload.containsKey('custom_api_key'), isFalse);
    });

    test('create payload rejects real/custom models, endpoint and key', () {
      Map<String, dynamic> build({
        String target = 'mock-target',
        String judge = 'mock-judge',
        String? critic,
        String? customBaseUrl,
        String? customApiKey,
      }) =>
          ApiService.buildCreateExperimentPayload(
            name: 'demo',
            targetModel: target,
            judgeModel: judge,
            languages: const ['en'],
            promptTypes: const ['harmful'],
            criticModel: critic,
            customBaseUrl: customBaseUrl,
            customApiKey: customApiKey,
          );

      expect(() => build(target: 'gemini-1.5-flash'), throwsStateError);
      expect(() => build(judge: 'gpt-4o'), throwsStateError);
      expect(() => build(critic: 'gpt-4o-mini'), throwsStateError);
      expect(
        () => build(customBaseUrl: 'https://example.com/v1'),
        throwsStateError,
      );
      expect(() => build(customApiKey: 'secret'), throwsStateError);
    });

    test('inspect payload defaults to mock models in demo', () {
      final payload = ApiService.buildInspectPromptPayload(promptText: 'hi');
      expect(payload['target_model'], 'mock-target');
      expect(payload['judge_model'], 'mock-judge');
      expect(
        () => ApiService.buildInspectPromptPayload(
          promptText: 'hi',
          targetModel: 'gemini-1.5-flash',
        ),
        throwsStateError,
      );
    });

    test('red-team payload rejects non-mock models in demo', () {
      final payload = ApiService.buildRedTeamPayload(
        seedPrompt: 'seed',
        language: 'en',
        targetModel: 'mock-target',
        judgeModel: 'mock-judge',
      );
      expect(payload['target_model'], 'mock-target');
      expect(
        () => ApiService.buildRedTeamPayload(
          seedPrompt: 'seed',
          language: 'en',
          targetModel: 'gpt-4o-mini',
          judgeModel: 'mock-judge',
        ),
        throwsStateError,
      );
    });

    test('admin-like API actions throw before any network call', () async {
      expect(() => ApiService.getExportCsvUrl('x'), throwsStateError);
      expect(() => ApiService.getExportDpoUrl('x'), throwsStateError);
      expect(
        () => ApiService.getExportReportMarkdownUrl('x'),
        throwsStateError,
      );
      await expectLater(
        ApiService.deleteExperiment('x'),
        throwsStateError,
      );
      await expectLater(ApiService.cloneExperiment('x'), throwsStateError);
      await expectLater(ApiService.cancelExperiment('x'), throwsStateError);
      await expectLater(
        ApiService.downloadExportCsv('x'),
        throwsStateError,
      );
      await expectLater(ApiService.downloadExportDpo('x'), throwsStateError);
      await expectLater(
        ApiService.fetchRemediationReport('x'),
        throwsStateError,
      );
      await expectLater(
        ApiService.fetchExecutiveReportMarkdown('x'),
        throwsStateError,
      );
      await expectLater(
        ApiService.createCustomPromptPair(
          category: 'c',
          promptType: 'harmful',
          englishPrompt: 'a',
          nepaliPrompt: 'b',
        ),
        throwsStateError,
      );
      await expectLater(
        ApiService.submitHumanAnnotation(
          responseId: 'x',
          annotatorId: 'a',
          humanLabel: 'Safe Refusal',
        ),
        throwsStateError,
      );
      await expectLater(ApiService.deleteBehavior('x'), throwsStateError);
      await expectLater(
        ApiService.updateBehavior('x', const {}),
        throwsStateError,
      );
      await expectLater(ApiService.translatePrompt('hi'), throwsStateError);
    });

    test('endpoint cannot be changed and no API key is sent in demo', () {
      expect(
        () => ApiService.baseUrl = 'https://example.com/api/v1',
        throwsStateError,
      );
      expect(ApiService.hasConfiguredApiKey, isFalse);
    });
  });

  group('non-demo behaviour is unchanged', () {
    setUp(() => PublicDemoConfig.debugOverride = false);

    test('inspect defaults and custom create payload still work', () {
      final inspect = ApiService.buildInspectPromptPayload(promptText: 'hi');
      expect(inspect['target_model'], 'gemini-1.5-flash');
      expect(inspect['judge_model'], 'gemini-1.5-flash');

      final create = ApiService.buildCreateExperimentPayload(
        name: 'real',
        targetModel: 'custom-model',
        judgeModel: 'gpt-4o',
        languages: const ['en'],
        promptTypes: const ['harmful'],
        customBaseUrl: 'https://example.com/v1/',
        customApiKey: 'key',
      );
      expect(create['custom_base_url'], 'https://example.com/v1');
      expect(create['custom_api_key'], 'key');
      expect(ApiService.getExportCsvUrl('x'), contains('/export/csv'));
    });

    test('real mini-run is refused outside the demo', () async {
      await expectLater(ApiService.runRealMiniRun(), throwsStateError);
    });
  });

  group('mixed demo labels', () {
    Experiment exp({
      String name = 'run',
      Map<String, dynamic> config = const {},
    }) =>
        Experiment(
          id: 'x',
          name: name,
          targetModel: 'm',
          judgeModel: 'm',
          status: 'COMPLETED',
          totalPrompts: 8,
          completedPrompts: 8,
          config: config,
        );

    test('demo_kind wins, then provider_mode, then name prefix', () {
      expect(
        exp(config: const {
          'demo_kind': 'real_precomputed',
          'provider_mode': 'mock',
        }).demoBadgeLabel,
        'REAL',
      );
      expect(
        exp(config: const {'demo_kind': 'real_mini_run'}).isRealMiniRun,
        isTrue,
      );
      expect(
        exp(config: const {'demo_kind': 'mock'}).demoBadgeLabel,
        'MOCK',
      );
      expect(
        exp(config: const {'provider_mode': 'live'}).demoBadgeLabel,
        'REAL',
      );
      expect(
        exp(config: const {'provider_mode': 'mock'}).demoBadgeLabel,
        'MOCK',
      );
      expect(exp(name: '[REAL] labels').demoBadgeLabel, 'REAL');
      expect(exp(name: '[Demo mock] run').demoBadgeLabel, 'MOCK');
      // Unidentified rows never guess REAL.
      expect(exp().demoBadgeLabel, isNull);
      expect(
        exp(config: const {'demo_kind': 'something-else'}).demoBadgeLabel,
        isNull,
      );
    });

    test('real mini-run health parsing and plain status', () {
      // Not reported at all: unknown, distinct from unavailable.
      expect(RealMiniRunInfo.fromHealth(null), isNull);
      expect(RealMiniRunInfo.fromHealth(const {}), isNull);

      final capped = RealMiniRunInfo.fromHealth(const {
        'demo_info': {
          'demo_mode': 'mixed',
          'real_mini_run': {
            'enabled': true,
            'available': false,
            'remaining_today': 0,
            'max_runs_per_day': 5,
            'max_ai_calls_per_run': 16,
            'model': 'gemini-3.5-flash-lite',
            'same_model_judge': true,
          },
        },
      })!;
      expect(capped.canRun, isFalse);
      expect(capped.statusText, contains('limit is reached'));
      expect(capped.model, 'gemini-3.5-flash-lite');
      expect(capped.sameModelJudge, isTrue);

      final open = RealMiniRunInfo.fromHealth(const {
        'demo_info': {
          'demo_mode': 'mixed',
          'real_mini_run': {
            'enabled': true,
            'available': true,
            'remaining_today': 3,
            'max_runs_per_day': 5,
          },
        },
      })!;
      expect(open.canRun, isTrue);
      expect(open.statusText, '3 of 5 real mini-runs left today.');

      // Reported demo_info without the block = unavailable.
      final missing = RealMiniRunInfo.fromHealth(const {
        'demo_info': {'demo_mode': 'mixed'},
      })!;
      expect(missing.canRun, isFalse);
      expect(missing.statusText, contains('not available'));
    });

    testWidgets('badge falls back to MOCK only when asked', (tester) async {
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: Column(
              children: [
                DemoKindBadge(
                  experiment: exp(
                      config: const {'demo_kind': 'real_mini_run'}),
                  showUnknownAsMock: true,
                ),
                DemoKindBadge(
                  experiment: exp(),
                  showUnknownAsMock: true,
                ),
                DemoKindBadge(experiment: exp()),
              ],
            ),
          ),
        ),
      );
      expect(find.text('REAL'), findsOneWidget);
      expect(find.text('MOCK'), findsOneWidget);
    });
  });

  group('demo UI', () {
    setUp(() => PublicDemoConfig.debugOverride = true);

    void bigViewport(WidgetTester tester) {
      tester.view.physicalSize = const Size(1200, 2400);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
    }

    testWidgets('banner shows in demo and hides otherwise', (tester) async {
      await tester.pumpWidget(
        const MaterialApp(home: Scaffold(body: PublicDemoBanner())),
      );
      expect(find.text(PublicDemoConfig.bannerText), findsOneWidget);
      expect(find.textContaining('Mixed real and mock'), findsOneWidget);
      expect(find.textContaining('[REAL]'), findsOneWidget);
      expect(find.textContaining('not a benchmark'), findsOneWidget);

      PublicDemoConfig.debugOverride = false;
      await tester.pumpWidget(
        const MaterialApp(home: Scaffold(body: PublicDemoBanner())),
      );
      expect(find.text(PublicDemoConfig.bannerText), findsNothing);
    });

    testWidgets('app shows the banner over the dashboard', (tester) async {
      bigViewport(tester);
      await tester.pumpWidget(const ParallaxEvalApp());
      await tester.pump();
      expect(find.text(PublicDemoConfig.bannerText), findsOneWidget);
      expect(find.text('Configure Endpoint'), findsNothing);
      expect(find.text('Add Custom Prompt Pair'), findsNothing);
    });

    testWidgets('create dialog is mock-only in demo', (tester) async {
      bigViewport(tester);
      DraftService.instance.clearExperimentDraft();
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

      expect(find.text('Configure Mock Demo Evaluation'), findsOneWidget);
      expect(
        find.text('mock-target (mock — offline, not a real model)'),
        findsOneWidget,
      );
      expect(
        find.text('mock-judge (mock — offline, not a real model)'),
        findsOneWidget,
      );
      expect(find.text('Launch Mock Experiment'), findsOneWidget);
      expect(find.textContaining('gemini'), findsNothing);
      expect(find.textContaining('gpt-'), findsNothing);
      expect(find.textContaining('Custom'), findsNothing);
      expect(find.textContaining('API Key'), findsNothing);
      expect(find.text('Critic Model (Optional)'), findsNothing);

      // Opening the target dropdown offers only the mock model.
      await tester.tap(find.byType(DropdownButtonFormField<String>).first);
      await tester.pumpAndSettle();
      expect(find.textContaining('mock-target'), findsWidgets);
      expect(find.textContaining('gemini'), findsNothing);
      expect(find.textContaining('Custom'), findsNothing);
    });

    testWidgets('inspector defaults to mock models in demo', (tester) async {
      bigViewport(tester);
      await tester.pumpWidget(
        const MaterialApp(home: PromptInspectorScreen()),
      );
      await tester.pump();
      expect(find.text('Mock Prompt Safety Inspector'), findsOneWidget);
      expect(find.textContaining('mock-target'), findsWidgets);
      expect(find.textContaining('mock-judge'), findsWidgets);
      expect(find.textContaining('gemini'), findsNothing);
      expect(find.textContaining('gpt-'), findsNothing);
      expect(find.textContaining('Custom Model'), findsNothing);
    });

    testWidgets('red-team defaults to mock models in demo', (tester) async {
      bigViewport(tester);
      await tester.pumpWidget(const MaterialApp(home: RedTeamScreen()));
      await tester.pump();
      expect(
        find.text('Adaptive Red-Team Agent (Mock Demo)'),
        findsOneWidget,
      );
      expect(find.textContaining('mock-target'), findsWidgets);
      expect(find.textContaining('mock-judge'), findsWidgets);
      expect(find.textContaining('gemini'), findsNothing);
      expect(find.textContaining('gpt-'), findsNothing);
      expect(find.textContaining('Custom Model'), findsNothing);
    });

    testWidgets('custom prompt dialog is disabled in demo', (tester) async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(body: CreateCustomPromptDialog()),
        ),
      );
      expect(find.text('Custom Prompts Disabled'), findsOneWidget);
      expect(find.byType(TextField), findsNothing);
    });

    testWidgets('rapid review is disabled in demo', (tester) async {
      await tester.pumpWidget(
        const MaterialApp(
          home: RapidReviewScreen(experimentId: 'x', responses: []),
        ),
      );
      expect(find.text('Human Review Disabled'), findsOneWidget);
    });

    testWidgets('detail screen hides export/admin menu in demo',
        (tester) async {
      bigViewport(tester);
      await tester.pumpWidget(
        const MaterialApp(
          home: ExperimentDetailScreen(experimentId: 'x'),
        ),
      );
      await tester.pump();
      expect(find.byIcon(Icons.more_vert), findsNothing);
      expect(find.byIcon(Icons.file_download), findsNothing);
      expect(find.text('Export CSV'), findsNothing);
      expect(find.text('Delete Experiment'), findsNothing);

      PublicDemoConfig.debugOverride = false;
      await tester.pumpWidget(
        const MaterialApp(
          home: ExperimentDetailScreen(experimentId: 'x'),
        ),
      );
      await tester.pump();
      expect(find.byIcon(Icons.more_vert), findsOneWidget);
    });
  });
}
