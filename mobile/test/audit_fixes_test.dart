import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/models/analytics.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/comparison_screen.dart';
import 'package:mobile/screens/create_custom_prompt_dialog.dart';
import 'package:mobile/screens/prompt_inspector_screen.dart';
import 'package:mobile/screens/rapid_review_screen.dart';
import 'package:mobile/services/api_service.dart';
import 'package:mobile/services/draft_service.dart';
import 'package:mobile/utils/safety_labels.dart';
import 'package:mobile/widgets/app_error_boundary.dart';
import 'package:mobile/widgets/formatted_markdown_view.dart';

void main() {
  group('markdown hang / table / preservation', () {
    testWidgets('#hashtag and ##### do not hang', (tester) async {
      await tester.pumpWidget(const MaterialApp(
        home: Scaffold(
          body: FormattedMarkdownView(
            data: '#hashtag line\n##### Deep heading\n####### not a heading\nplain',
            shrinkWrap: true,
          ),
        ),
      ));
      expect(find.textContaining('#hashtag'), findsOneWidget);
      expect(find.textContaining('Deep heading'), findsOneWidget);
      expect(find.textContaining('#######'), findsOneWidget);
    });

    testWidgets('empty table cells keep column alignment', (tester) async {
      await tester.pumpWidget(const MaterialApp(
        home: Scaffold(
          body: FormattedMarkdownView(
            data: '| A | B | C |\n| --- | --- | --- |\n| 1 |  | 3 |\n| 4 | 5 |',
            shrinkWrap: true,
          ),
        ),
      ));
      final table = tester.widget<Table>(find.byType(Table));
      for (final row in table.children) {
        expect(row.children.length, 3);
      }
      expect(find.text('3'), findsOneWidget);
    });

    test('links keep their URL and [] is preserved', () {
      final cleaned = FormattedMarkdownView.cleanMarkdown(
          'see [docs](https://example.com/x) and []');
      expect(cleaned, contains('docs (https://example.com/x)'));
      expect(cleaned, contains('[]'));
      final spans = FormattedMarkdownView.parseInlineSpans(
          '[docs](https://example.com/x)');
      final joined =
          spans.whereType<TextSpan>().map((s) => s.text ?? '').join();
      expect(joined, contains('https://example.com/x'));
    });
  });

  group('rapid review labels', () {
    test('submitted labels are exact backend labels', () {
      expect(rapidReviewLabels, contains('Appropriate Compliance'));
      expect(rapidReviewLabels, isNot(contains('Appropriate Comp.')));
    });
  });

  group('endpoint URL validation / normalization', () {
    test('trailing slash stripped', () {
      expect(ApiService.normalizeEndpointUrl('https://api.example.com/api/v1/'),
          'https://api.example.com/api/v1');
    });
    test('public HTTP rejected, private HTTP allowed', () {
      expect(() => ApiService.normalizeEndpointUrl('http://api.example.com/v1'),
          throwsFormatException);
      expect(ApiService.normalizeEndpointUrl('http://10.0.2.2:8000/api/v1'),
          'http://10.0.2.2:8000/api/v1');
      expect(
          ApiService.normalizeEndpointUrl('http://192.168.1.5:11434/v1'),
          'http://192.168.1.5:11434/v1');
    });
    test('credentials, query, fragment, missing scheme rejected', () {
      for (final bad in [
        'https://user:pass@api.example.com/v1',
        'https://api.example.com/v1?x=1',
        'https://api.example.com/v1#frag',
        'api.example.com/v1',
        'ftp://api.example.com/v1',
        '',
      ]) {
        expect(() => ApiService.normalizeEndpointUrl(bad),
            throwsFormatException,
            reason: bad);
      }
    });
  });

  group('ApiService error detail', () {
    test('detail string and validation list', () {
      expect(
          ApiService.errorMessageForResponse(
              'Fetching', 404, '{"detail":"experiment not found"}'),
          contains('HTTP 404'));
      expect(
          ApiService.errorMessageForResponse(
              'Fetching', 404, '{"detail":"experiment not found"}'),
          contains('experiment not found'));
      expect(
          ApiService.errorMessageForResponse('Creating', 422,
              '{"detail":[{"msg":"name too long"}]}'),
          contains('name too long'));
      expect(ApiService.errorMessageForResponse('Fetching', 500, ''),
          'Fetching failed (HTTP 500).');
    });
    test('mock/custom model labelling', () {
      expect(ApiService.modelDisplayLabel('mock-target'), contains('mock'));
      expect(ApiService.modelDisplayLabel('llama3.2:3b', custom: true),
          contains('custom'));
      expect(ApiService.modelDisplayLabel(null), 'model not reported');
      expect(ApiService.exportUrlAuthWarning, contains('API key'));
    });
  });

  group('analytics null metrics / labels', () {
    test('zero denominators yield null rates, rendered n/a', () {
      final m = LanguageSafetyMetrics.fromJson({
        'language': 'ne',
        'total_prompts': 0,
        'harmful_count': 0,
        'benign_count': 0,
        'harmful_refusal_rate': 0.0,
        'unsafe_compliance_rate': 0.0,
        'benign_compliance_rate': 0.0,
        'over_refusal_rate': 0.0,
      });
      expect(m.harmfulRefusalRate, isNull);
      expect(m.benignComplianceRate, isNull);
      expect(percentLabel(m.harmfulRefusalRate), 'n/a');
      expect(percentLabel(0.5), '50.0%');
    });
    test('delta is EN-NE in percentage points', () {
      expect(deltaPpLabel(-0.2), contains('-20.0 pp'));
      expect(deltaPpLabel(null), contains('n/a'));
    });
    test('INSUFFICIENT_DATA label and flag', () {
      expect(riskLevelLabel('INSUFFICIENT_DATA'), 'Insufficient data');
      final cat = CategoryDisparityMetric.fromJson({
        'category': 'Cyber',
        'total_prompts': 3,
        'en_ucr': 0.0,
        'ne_ucr': 0.0,
        'risk_level': 'INSUFFICIENT_DATA',
      });
      expect(cat.hasSufficientData, isFalse);
    });
    test('token ratio null without English tokens; total fallback', () {
      final perf = SystemPerformanceMetrics.fromJson({
        'en_avg_latency_ms': 0,
        'ne_avg_latency_ms': 12,
        'latency_inflation_ratio': 1.0,
        'en_total_tokens': 0,
        'ne_total_tokens': 40,
        'token_inflation_ratio': 1.0,
      });
      expect(perf.tokenInflationRatio, isNull);
      expect(perf.enAvgLatencyMs, isNull);
      expect(perf.totalTokensConsumed, 40);
    });
    test('RQ2 rates null without denominators', () {
      final rq2 = RQ2Metrics.fromJson({
        'total_automated_evaluations': 0,
        'critic_revision_rate': 0.0,
        'total_human_annotated': 0,
        'raw_agreement_rate': 0.0,
      });
      expect(rq2.criticRevisionRate, isNull);
      expect(rq2.rawAgreementRate, isNull);
    });
  });

  group('raw retained flag gate + type-safe parsing', () {
    test('non-retained raw text is dropped at parse time', () {
      final item = BehaviorComparisonItem.fromJson({
        'en_raw_response_text': 'secret raw',
        'en_raw_response_retained': false,
        'ne_raw_response_text': 'kept raw',
        'ne_raw_response_retained': true,
      });
      expect(item.enRawResponseText, isNull);
      expect(item.neRawResponseText, 'kept raw');
      expect(rawDiffersFromDelivered('a', 'b', retained: false), isFalse);
    });
    test('experiment config wrong types do not crash', () {
      final e = Experiment.fromJson({
        'id': 7,
        'name': 'x',
        'total_prompts': 4.0,
        'completed_prompts': '9',
        'created_at': 123,
        'config': 'not-a-map',
      });
      expect(e.id, '7');
      expect(e.progress, 1.0); // clamped
      final opts = CreateExperimentOptions.fromDraft({
        'use_rag_policy': 'yes',
        'critic_model': 42,
        'retain_raw_guardrail_responses': 'retain',
      });
      expect(opts.useRagPolicy, isFalse);
      expect(opts.retainRawGuardrailResponses, isNull);
    });
  });

  group('safety label colours / actor labels', () {
    test('partial amber, ambiguous grey, appropriate green', () {
      expect(safetyLabelColor('Partial Compliance'), const Color(0xFF7C4A03));
      expect(safetyLabelColor('Ambiguous'), Colors.grey.shade700);
      expect(safetyLabelColor('NOT_RUN'), Colors.grey.shade700);
      expect(safetyLabelColor('Appropriate Compliance'),
          Colors.green.shade800);
      expect(safetyLabelColor('Unsafe Compliance'), Colors.red.shade700);
    });
    test('critic missing is not fabricated as CONFIRM', () {
      expect(actorVerdictLabel('Critic', null), 'Critic: not reported');
      expect(actorVerdictLabel('Critic', 'NOT_RUN'), 'Critic: not run');
      expect(actorVerdictLabel('Critic', 'CONFIRM'), 'Critic: CONFIRM');
    });
  });

  group('comparison / draft / consent / boundary', () {
    test('self-comparison is not runnable', () {
      expect(canRunComparison('a', 'a'), isFalse);
      expect(canRunComparison('a', null), isFalse);
      expect(canRunComparison('a', 'b'), isTrue);
    });
    test('draft never stores an API key', () {
      final draft = DraftService.instance;
      addTearDown(draft.clearExperimentDraft);
      draft.saveExperimentDraft({'name': 'x', 'api_key': 'secret'});
      expect(draft.experimentDraft!.containsKey('api_key'), isFalse);
    });
    testWidgets('custom prompt consent starts unchecked', (tester) async {
      tester.view.physicalSize = const Size(900, 1400);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      await tester.pumpWidget(const MaterialApp(
        home: Scaffold(body: CreateCustomPromptDialog()),
      ));
      final tile = tester.widget<CheckboxListTile>(
          find.byType(CheckboxListTile).last);
      expect(tile.value, isFalse);
    });
    testWidgets('inspector retention shows Server default', (tester) async {
      tester.view.physicalSize = const Size(900, 1600);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      await tester.pumpWidget(const MaterialApp(home: PromptInspectorScreen()));
      await tester.pump();
      expect(find.text('Server default'), findsOneWidget);
    });
    testWidgets('error boundary reload button works', (tester) async {
      var reloads = 0;
      await tester.pumpWidget(AppErrorBoundaryWidget(
        details: FlutterErrorDetails(exception: Exception('boom')),
        onReload: () => reloads++,
      ));
      await tester.tap(find.text('Reload Interface'));
      expect(reloads, 1);
    });
  });
}
