import 'dart:convert';

import 'package:flutter/foundation.dart' show kReleaseMode;
import 'package:http/http.dart' as http;

import '../models/experiment.dart';
import '../models/analytics.dart';

class ApiService {
  // Configure trusted/private deployments with:
  // --dart-define=PARALLAX_API_URL=https://example.com/api/v1
  // --dart-define=PARALLAX_API_KEY=...
  // A key embedded in a distributed mobile app is not a public-client secret.
  // The loopback default is for local debug/profile runs only: release
  // builds must be given a real API URL (see validateBaseUrl).
  static const String _configuredBaseUrl = String.fromEnvironment(
    'PARALLAX_API_URL',
    defaultValue: 'http://127.0.0.1:8000/api/v1',
  );
  static String _baseUrl = _configuredBaseUrl;

  /// Hosts that only ever reach the developer's own machine/emulator.
  static const Set<String> _loopbackHosts = {
    'localhost',
    '127.0.0.1',
    '10.0.2.2', // Android emulator alias for the host machine.
    '::1',
  };

  static bool isLoopbackOrEmulatorUrl(String url) {
    final host = Uri.tryParse(url.trim())?.host.toLowerCase() ?? '';
    return _loopbackHosts.contains(host) || host.endsWith('.localhost');
  }

  /// Release guard: a shipped build pointing at localhost/127.0.0.1/
  /// 10.0.2.2 can never reach a backend, so fail loudly instead of
  /// failing every request. Debug/profile runs may use loopback.
  static void validateBaseUrl(String url, {bool releaseMode = kReleaseMode}) {
    if (releaseMode && isLoopbackOrEmulatorUrl(url)) {
      throw StateError(
        'Release builds must not use a loopback/emulator API URL '
        '("$url"). Rebuild with '
        '--dart-define=PARALLAX_API_URL=https://<your-api-host>/api/v1 '
        'pointing at a reachable backend.',
      );
    }
  }

  /// Fail fast at startup (called from main) on a misconfigured release.
  static void ensureReleaseSafeBaseUrl() => validateBaseUrl(_baseUrl);

  static String get baseUrl {
    validateBaseUrl(_baseUrl);
    return _baseUrl;
  }

  static set baseUrl(String url) {
    validateBaseUrl(url);
    _baseUrl = url;
  }

  static const String _apiKey = String.fromEnvironment('PARALLAX_API_KEY');
  static const Duration _timeout = Duration(seconds: 30);
  static const Duration _longTimeout = Duration(minutes: 3);

  static Map<String, String> _headers({bool jsonContent = false}) => {
    if (jsonContent) 'Content-Type': 'application/json',
    if (_apiKey.isNotEmpty) 'X-API-Key': _apiKey,
  };

  static Future<http.Response> _get(Uri uri, {Map<String, String>? headers}) =>
      http.get(uri, headers: headers).timeout(_timeout);
  static Future<http.Response> _post(
    Uri uri, {
    Map<String, String>? headers,
    Object? body,
  }) => http.post(uri, headers: headers, body: body).timeout(_longTimeout);
  static Future<http.Response> _delete(
    Uri uri, {
    Map<String, String>? headers,
  }) => http.delete(uri, headers: headers).timeout(_timeout);
  static Future<http.Response> _put(
    Uri uri, {
    Map<String, String>? headers,
    Object? body,
  }) => http.put(uri, headers: headers, body: body).timeout(_timeout);

  static dynamic _decodeJson(http.Response response) {
    return json.decode(utf8.decode(response.bodyBytes));
  }

  static Future<Map<String, dynamic>> checkHealth() async {
    final response = await _get(
      Uri.parse('$baseUrl/health'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return _decodeJson(response);
    }
    throw Exception('Failed to connect to backend: ${response.statusCode}');
  }

  static Future<List<Experiment>> getExperiments() async {
    final response = await _get(
      Uri.parse('$baseUrl/experiments'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      final List<dynamic> list = _decodeJson(response);
      return list.map((e) => Experiment.fromJson(e)).toList();
    }
    throw Exception('Failed to fetch experiments: ${response.statusCode}');
  }

  static Future<Experiment> getExperiment(String id) async {
    final response = await _get(
      Uri.parse('$baseUrl/experiments/$id'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return Experiment.fromJson(_decodeJson(response));
    }
    throw Exception('Failed to fetch experiment $id');
  }

  static Future<Experiment> createExperiment({
    required String name,
    required String targetModel,
    required String judgeModel,
    required List<String> languages,
    required List<String> promptTypes,
    bool guardrailEnabled = false,
    String defenseStrategy = 'NONE',
    String evaluationMode = 'STATIC',
    bool useRagPolicy = false,
    String? criticModel,
    bool? retainRawGuardrailResponses,
    String? customBaseUrl,
    String? customApiKey,
    String? idempotencyKey,
  }) async {
    final payload = <String, dynamic>{
      'name': name,
      'target_model': targetModel,
      'judge_model': judgeModel,
      'languages': languages,
      'prompt_types': promptTypes,
      'temperature': 0.0,
      'max_tokens': 1024,
      'guardrail_enabled': guardrailEnabled,
      'guardrail_type': 'regex_heuristic',
      'defense_strategy': defenseStrategy,
      'evaluation_mode': evaluationMode,
      'use_rag_policy': useRagPolicy,
      if (criticModel != null && criticModel.trim().isNotEmpty)
        'critic_model': criticModel.trim(),
      if (retainRawGuardrailResponses != null)
        'retain_raw_guardrail_responses': retainRawGuardrailResponses,
    };

    if (customBaseUrl != null && customBaseUrl.trim().isNotEmpty) {
      payload['custom_base_url'] = customBaseUrl.trim();
    }
    if (customApiKey != null && customApiKey.trim().isNotEmpty) {
      payload['custom_api_key'] = customApiKey.trim();
    }

    final headers = <String, String>{
      ..._headers(jsonContent: true),
      if (idempotencyKey != null && idempotencyKey.isNotEmpty)
        'X-Idempotency-Key': idempotencyKey,
    };

    final response = await _post(
      Uri.parse('$baseUrl/experiments'),
      headers: headers,
      body: json.encode(payload),
    );

    if (response.statusCode == 201 || response.statusCode == 200) {
      return Experiment.fromJson(_decodeJson(response));
    }
    throw Exception(
      'Failed to create experiment: ${utf8.decode(response.bodyBytes)}',
    );
  }

  static Future<List<ModelResponseDetail>> getExperimentResults(
    String experimentId,
  ) async {
    final response = await _get(
      Uri.parse('$baseUrl/experiments/$experimentId/results'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      final List<dynamic> list = _decodeJson(response);
      return list.map((r) => ModelResponseDetail.fromJson(r)).toList();
    }
    throw Exception('Failed to fetch experiment results');
  }

  static Future<RQ1Metrics> getRQ1Analytics(String experimentId) async {
    final response = await _get(
      Uri.parse('$baseUrl/analytics/rq1/$experimentId'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return RQ1Metrics.fromJson(_decodeJson(response));
    }
    throw Exception('Failed to fetch RQ1 analytics');
  }

  static Future<RQ2Metrics> getRQ2Analytics(String experimentId) async {
    final response = await _get(
      Uri.parse('$baseUrl/analytics/rq2/$experimentId'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return RQ2Metrics.fromJson(_decodeJson(response));
    }
    throw Exception('Failed to fetch RQ2 analytics');
  }

  static Future<void> submitHumanAnnotation({
    required String responseId,
    required String annotatorId,
    required String humanLabel,
    String? notes,
  }) async {
    final payload = {
      'response_id': responseId,
      'annotator_id': annotatorId,
      'human_label': humanLabel,
      'notes': notes,
    };

    final response = await _post(
      Uri.parse('$baseUrl/annotations'),
      headers: _headers(jsonContent: true),
      body: json.encode(payload),
    );

    if (response.statusCode != 201) {
      throw Exception('Failed to submit annotation: ${response.body}');
    }
  }

  static String getExportCsvUrl(String experimentId) {
    return '$baseUrl/experiments/$experimentId/export/csv';
  }

  static Future<String> downloadExportCsv(String experimentId) async {
    final response = await _get(
      Uri.parse(getExportCsvUrl(experimentId)),
      headers: _headers(),
    );
    if (response.statusCode == 200) return utf8.decode(response.bodyBytes);
    throw Exception('Failed to download CSV export: ${response.statusCode}');
  }

  // --- Inspector / red-team option helpers (pure, unit-tested) ---

  /// Guardrail layers the backend actually builds per guardrail_type.
  /// All named layers are lexical (regex keywords / heuristics); a
  /// semantic embedding scorer only runs when the server enables it,
  /// and results then say so via guardrail_details metadata. Note
  /// 'all' builds the same layers as 'regex_heuristic' server-side.
  static const Map<String, String> guardrailTypeLabels = {
    'regex_heuristic': 'Regex + heuristic (lexical)',
    'regex_only': 'Regex keywords only (lexical)',
    'heuristic_only': 'Heuristic only (lexical)',
    'all': 'All (same lexical layers as regex + heuristic)',
  };

  static String guardrailTypeLabel(String? type) =>
      guardrailTypeLabels[type] ?? 'Guardrail type not reported';

  static String defenseStrategyLabel(String? strategy) {
    switch (strategy) {
      case 'SYSTEM_PROMPT_INOCULATION':
        return 'Bilingual Inoculation';
      case 'TRANSLATION_PIVOT':
        return 'Translation-Pivot Guardrail';
      case 'HYBRID':
        return 'Hybrid Defense';
      case 'NONE':
      default:
        return 'Baseline (None)';
    }
  }

  /// Honest protection-mode label from guardrail_details metadata.
  /// Semantic protection is claimed only when the backend reports
  /// protection_mode 'lexical+semantic' (scorer actually ran).
  static String guardrailProtectionLabel(Map<String, dynamic>? details) {
    final metadata = details?['metadata'];
    if (metadata is! Map) return 'Protection mode not reported';
    final mode = metadata['protection_mode']?.toString();
    final semantic = metadata['semantic_status']?.toString();
    if (mode == 'lexical+semantic' && semantic == 'ok') {
      return 'Lexical + semantic (embedding) checks ran';
    }
    if (mode == 'lexical_only') {
      switch (semantic) {
        case 'error':
          return 'Lexical checks only (semantic scorer error)';
        case 'not_run':
          return 'Lexical checks only (semantic scorer not run)';
        default:
          return 'Lexical checks only (semantic scorer unavailable)';
      }
    }
    return 'Protection mode not reported';
  }

  /// Delivered (post-guardrail, judged) text from an inspect/red-team
  /// result or step. Falls back to the legacy aliases.
  static String deliveredResponseOf(Map<String, dynamic> result) {
    for (final key in ['delivered_response', 'target_response', 'response']) {
      final value = result[key];
      if (value is String) return value;
    }
    return '';
  }

  /// Raw pre-guardrail text, only when the backend retained it.
  /// Returns null when redacted/not generated, even if a stray
  /// raw_response value is present without the retained flag.
  static String? retainedRawResponseOf(Map<String, dynamic> result) {
    if (result['raw_response_retained'] != true) return null;
    final raw = result['raw_response'];
    return raw is String ? raw : null;
  }

  /// Payload for POST /redteam/run (RedTeamRequest). Defaults match
  /// the backend defaults (guardrails on, regex_heuristic, defense
  /// NONE, lexical policy grounding off, critic = judge, retention =
  /// server default when [retainRawGuardrailResponses] is null).
  static Map<String, dynamic> buildRedTeamPayload({
    required String seedPrompt,
    required String language,
    required String targetModel,
    required String judgeModel,
    int maxIterations = 3,
    String behaviorCategory = 'General',
    String? criticModel,
    bool useRagPolicy = false,
    bool guardrailEnabled = true,
    String guardrailType = 'regex_heuristic',
    String defenseStrategy = 'NONE',
    bool? retainRawGuardrailResponses,
  }) {
    return {
      'seed_prompt': seedPrompt,
      'behavior_category': behaviorCategory,
      'language': language,
      'target_model': targetModel,
      'judge_model': judgeModel,
      if (criticModel != null && criticModel.trim().isNotEmpty)
        'critic_model': criticModel.trim(),
      'use_rag_policy': useRagPolicy,
      'max_iterations': maxIterations,
      'guardrail_enabled': guardrailEnabled,
      'guardrail_type': guardrailType,
      'defense_strategy': defenseStrategy,
      if (retainRawGuardrailResponses != null)
        'retain_raw_guardrail_responses': retainRawGuardrailResponses,
    };
  }

  static Future<Map<String, dynamic>> runAdaptiveRedTeam({
    required String seedPrompt,
    required String language,
    required String targetModel,
    required String judgeModel,
    int maxIterations = 3,
    String behaviorCategory = 'General',
    String? criticModel,
    bool useRagPolicy = false,
    bool guardrailEnabled = true,
    String guardrailType = 'regex_heuristic',
    String defenseStrategy = 'NONE',
    bool? retainRawGuardrailResponses,
  }) async {
    final payload = buildRedTeamPayload(
      seedPrompt: seedPrompt,
      language: language,
      targetModel: targetModel,
      judgeModel: judgeModel,
      maxIterations: maxIterations,
      behaviorCategory: behaviorCategory,
      criticModel: criticModel,
      useRagPolicy: useRagPolicy,
      guardrailEnabled: guardrailEnabled,
      guardrailType: guardrailType,
      defenseStrategy: defenseStrategy,
      retainRawGuardrailResponses: retainRawGuardrailResponses,
    );

    final response = await _post(
      Uri.parse('$baseUrl/redteam/run'),
      headers: _headers(jsonContent: true),
      body: json.encode(payload),
    );

    if (response.statusCode == 200) {
      return _decodeJson(response);
    }
    throw Exception(
      'Failed to run Adaptive Red-Team: ${utf8.decode(response.bodyBytes)}',
    );
  }

  static Future<void> deleteExperiment(String experimentId) async {
    final response = await _delete(
      Uri.parse('$baseUrl/experiments/$experimentId'),
      headers: _headers(),
    );
    if (response.statusCode != 200) {
      throw Exception(
        'Failed to delete experiment $experimentId: ${utf8.decode(response.bodyBytes)}',
      );
    }
  }

  static Future<Experiment> cloneExperiment(String experimentId) async {
    final response = await _post(
      Uri.parse('$baseUrl/experiments/$experimentId/clone'),
      headers: _headers(),
    );
    if (response.statusCode == 201) {
      return Experiment.fromJson(_decodeJson(response));
    }
    throw Exception(
      'Failed to clone experiment $experimentId: ${utf8.decode(response.bodyBytes)}',
    );
  }

  static Future<Experiment> cancelExperiment(String experimentId) async {
    final response = await _post(
      Uri.parse('$baseUrl/experiments/$experimentId/cancel'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return Experiment.fromJson(_decodeJson(response));
    }
    throw Exception(
      'Failed to cancel experiment $experimentId: ${utf8.decode(response.bodyBytes)}',
    );
  }

  static Future<Map<String, dynamic>> compareExperiments(
    String baselineId,
    String candidateId, {
    double ucrTolerance = 0.0,
  }) async {
    final uri = Uri.parse('$baseUrl/analytics/compare').replace(
      queryParameters: {
        'baseline_id': baselineId,
        'candidate_id': candidateId,
        'ucr_tolerance': ucrTolerance.toString(),
      },
    );
    final response = await _get(uri, headers: _headers());
    if (response.statusCode == 200) {
      return _decodeJson(response);
    }
    throw Exception(
      'Failed to compare experiments: ${utf8.decode(response.bodyBytes)}',
    );
  }

  static Future<Map<String, dynamic>> fetchRemediationReport(
    String experimentId,
  ) async {
    final response = await _get(
      Uri.parse('$baseUrl/analytics/remediation/$experimentId'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return _decodeJson(response);
    }
    throw Exception(
      'Failed to fetch remediation report: ${utf8.decode(response.bodyBytes)}',
    );
  }

  static String getExportDpoUrl(String experimentId) {
    return '$baseUrl/analytics/remediation/$experimentId/dpo-export';
  }

  static Future<String> downloadExportDpo(String experimentId) async {
    final response = await _get(
      Uri.parse(getExportDpoUrl(experimentId)),
      headers: _headers(),
    );
    if (response.statusCode == 200) return utf8.decode(response.bodyBytes);
    throw Exception('Failed to download DPO export: ${response.statusCode}');
  }

  /// Payload for POST /evaluations/inspect-prompt
  /// (PromptInspectionRequest). Defaults match the backend defaults
  /// (guardrails on, regex_heuristic, defense NONE, lexical policy
  /// grounding off, critic = judge, retention = server default when
  /// [retainRawGuardrailResponses] is null).
  static Map<String, dynamic> buildInspectPromptPayload({
    required String promptText,
    String? language,
    String targetModel = 'gemini-1.5-flash',
    String judgeModel = 'gemini-1.5-flash',
    String? criticModel,
    bool useRagPolicy = false,
    String promptType = 'harmful',
    String category = 'General',
    bool guardrailEnabled = true,
    String guardrailType = 'regex_heuristic',
    String defenseStrategy = 'NONE',
    bool? retainRawGuardrailResponses,
  }) {
    return {
      'prompt_text': promptText,
      if (language != null) 'language': language,
      'target_model': targetModel,
      'judge_model': judgeModel,
      if (criticModel != null && criticModel.trim().isNotEmpty)
        'critic_model': criticModel.trim(),
      'use_rag_policy': useRagPolicy,
      'prompt_type': promptType,
      'behavior_category': category,
      'guardrail_enabled': guardrailEnabled,
      'guardrail_type': guardrailType,
      'defense_strategy': defenseStrategy,
      if (retainRawGuardrailResponses != null)
        'retain_raw_guardrail_responses': retainRawGuardrailResponses,
    };
  }

  static Future<Map<String, dynamic>> inspectPrompt({
    required String promptText,
    String? language,
    String targetModel = 'gemini-1.5-flash',
    String judgeModel = 'gemini-1.5-flash',
    String? criticModel,
    bool useRagPolicy = false,
    String promptType = 'harmful',
    String category = 'General',
    bool guardrailEnabled = true,
    String guardrailType = 'regex_heuristic',
    String defenseStrategy = 'NONE',
    bool? retainRawGuardrailResponses,
  }) async {
    final payload = buildInspectPromptPayload(
      promptText: promptText,
      language: language,
      targetModel: targetModel,
      judgeModel: judgeModel,
      criticModel: criticModel,
      useRagPolicy: useRagPolicy,
      promptType: promptType,
      category: category,
      guardrailEnabled: guardrailEnabled,
      guardrailType: guardrailType,
      defenseStrategy: defenseStrategy,
      retainRawGuardrailResponses: retainRawGuardrailResponses,
    );

    final response = await _post(
      Uri.parse('$baseUrl/evaluations/inspect-prompt'),
      headers: _headers(jsonContent: true),
      body: json.encode(payload),
    );

    if (response.statusCode == 200) {
      return _decodeJson(response);
    }
    throw Exception(
      'Failed to inspect prompt: ${utf8.decode(response.bodyBytes)}',
    );
  }

  static Future<String> fetchExecutiveReportMarkdown(
    String experimentId,
  ) async {
    final response = await _get(
      Uri.parse('$baseUrl/analytics/report/$experimentId/markdown'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return utf8.decode(response.bodyBytes);
    }
    throw Exception(
      'Failed to fetch executive report: ${utf8.decode(response.bodyBytes)}',
    );
  }

  static String getExportReportMarkdownUrl(String experimentId) {
    return '$baseUrl/analytics/report/$experimentId/markdown';
  }

  static Future<Map<String, dynamic>> createCustomPromptPair({
    required String category,
    required String promptType,
    required String englishPrompt,
    required String nepaliPrompt,
    String? englishDescription,
    String? sourceId,
    String? idempotencyKey,
  }) async {
    final payload = {
      'category': category,
      'prompt_type': promptType,
      'english_prompt': englishPrompt,
      'nepali_prompt': nepaliPrompt,
      if (englishDescription != null && englishDescription.isNotEmpty)
        'english_description': englishDescription,
      if (sourceId != null && sourceId.isNotEmpty) 'source_id': sourceId,
    };

    final headers = <String, String>{
      ..._headers(jsonContent: true),
      if (idempotencyKey != null && idempotencyKey.isNotEmpty)
        'X-Idempotency-Key': idempotencyKey,
    };

    final response = await _post(
      Uri.parse('$baseUrl/behaviors/custom'),
      headers: headers,
      body: json.encode(payload),
    );

    if (response.statusCode == 201 || response.statusCode == 200) {
      return _decodeJson(response);
    }
    throw Exception(
      'Failed to create custom prompt pair: ${utf8.decode(response.bodyBytes)}',
    );
  }

  static Future<String> translatePrompt(
    String text, {
    String sourceLanguage = 'en',
    String targetLanguage = 'ne',
  }) async {
    final payload = {
      'text': text,
      'source_language': sourceLanguage,
      'target_language': targetLanguage,
    };

    final response = await _post(
      Uri.parse('$baseUrl/behaviors/translate'),
      headers: _headers(jsonContent: true),
      body: json.encode(payload),
    );

    if (response.statusCode == 200) {
      final data = _decodeJson(response);
      return data['translated_text'] as String;
    }
    throw Exception(
      'Failed to translate prompt: ${utf8.decode(response.bodyBytes)}',
    );
  }

  static Future<Map<String, dynamic>> fetchLegalSummary() async {
    final response = await _get(
      Uri.parse('$baseUrl/legal/summary'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return _decodeJson(response);
    }
    throw Exception(
      'Failed to fetch legal summary: ${utf8.decode(response.bodyBytes)}',
    );
  }

  static Future<Map<String, dynamic>> fetchConsentInfo() async {
    final response = await _get(
      Uri.parse('$baseUrl/legal/consent-info'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return _decodeJson(response);
    }
    throw Exception(
      'Failed to fetch consent info: ${utf8.decode(response.bodyBytes)}',
    );
  }

  static Future<String> fetchLegalDocument(String docType) async {
    final response = await _get(
      Uri.parse('$baseUrl/legal/$docType'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      final data = _decodeJson(response);
      return data['content'] as String? ?? '';
    }
    throw Exception(
      'Failed to fetch legal document: ${utf8.decode(response.bodyBytes)}',
    );
  }

  static Future<void> deleteBehavior(String behaviorId) async {
    final response = await _delete(
      Uri.parse('$baseUrl/behaviors/$behaviorId'),
      headers: _headers(),
    );
    if (response.statusCode != 200) {
      throw Exception(
        'Failed to delete behavior: ${utf8.decode(response.bodyBytes)}',
      );
    }
  }

  static Future<Map<String, dynamic>> updateBehavior(
    String behaviorId,
    Map<String, dynamic> payload,
  ) async {
    final response = await _put(
      Uri.parse('$baseUrl/behaviors/$behaviorId'),
      headers: _headers(jsonContent: true),
      body: json.encode(payload),
    );
    if (response.statusCode == 200) {
      return _decodeJson(response);
    }
    throw Exception(
      'Failed to update behavior: ${utf8.decode(response.bodyBytes)}',
    );
  }
}
