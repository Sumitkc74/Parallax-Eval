import 'dart:async' show unawaited;
import 'dart:convert';
import 'dart:typed_data' show Uint8List;

import 'package:flutter/foundation.dart' show ValueNotifier, kReleaseMode;
import 'package:http/http.dart' as http;

import '../config/public_demo.dart';
import '../models/experiment.dart';
import '../models/analytics.dart';
import '../utils/api_resilience.dart';

class ApiService {
  // Configure trusted/private deployments with:
  // --dart-define=PARALLAX_API_URL=https://example.com/api/v1
  // --dart-define=PARALLAX_API_KEY=...
  // A key embedded in a distributed app is not a public-client secret.
  // Public demo (no key; mixed real/mock, mock flows mock-only):
  // --dart-define=PARALLAX_PUBLIC_DEMO=true
  // --dart-define=PARALLAX_API_URL=/api/v1   (same-origin, web)
  // The loopback default is for local debug/profile runs only: release
  // builds must be given a real API URL (see validateBaseUrl). In demo
  // mode the default is the same-origin relative path instead.
  static const String _configuredBaseUrl = String.fromEnvironment(
    'PARALLAX_API_URL',
    defaultValue: PublicDemoConfig.compileTimeEnabled
        ? '/api/v1'
        : 'http://127.0.0.1:8000/api/v1',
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

  /// Loopback, emulator, link-local, or RFC1918 private-LAN host.
  /// Plain HTTP is only ever acceptable to one of these; public hosts
  /// must use HTTPS so prompts/API keys are not sent in cleartext.
  static bool isPrivateOrLoopbackHost(String host) {
    final h = host.toLowerCase();
    if (_loopbackHosts.contains(h) ||
        h.endsWith('.localhost') ||
        h.endsWith('.local')) {
      return true;
    }
    if (h == '::1' ||
        h.startsWith('fe80:') ||
        h.startsWith('fc') ||
        h.startsWith('fd')) {
      // IPv6 loopback / link-local / unique-local (prefix check is
      // sufficient here; a public hostname cannot contain ':').
      if (h.contains(':')) return true;
    }
    final parts = h.split('.');
    if (parts.length == 4) {
      final nums = parts.map(int.tryParse).toList();
      if (nums.every((n) => n != null && n >= 0 && n <= 255)) {
        final a = nums[0]!, b = nums[1]!;
        return a == 10 ||
            a == 127 ||
            (a == 172 && b >= 16 && b <= 31) ||
            (a == 192 && b == 168);
        // 169.254.0.0/16 link-local (cloud metadata range) is NOT
        // treated as a private LAN host.
      }
    }
    return false;
  }

  /// Normalises an endpoint/base URL or throws [FormatException] with a
  /// user-readable reason: requires http(s) scheme and a host, rejects
  /// embedded credentials, query strings and fragments (which would
  /// corrupt every derived request URL), and strips trailing slashes
  /// so `$baseUrl/health` never becomes `//health`.
  static String normalizeEndpointUrl(String url, {int maxLength = 2048}) {
    final trimmed = url.trim();
    if (trimmed.isEmpty) {
      throw const FormatException('URL must not be empty.');
    }
    if (trimmed.length > maxLength) {
      throw FormatException('URL must be $maxLength characters or fewer.');
    }
    if (trimmed.contains(RegExp(r'\s'))) {
      throw const FormatException('URL must not contain spaces.');
    }
    final uri = Uri.tryParse(trimmed);
    if (uri == null || !uri.hasScheme || uri.host.isEmpty) {
      throw const FormatException(
          'Enter a full URL including scheme and host, e.g. https://api.example.com/api/v1.');
    }
    final scheme = uri.scheme.toLowerCase();
    if (scheme != 'http' && scheme != 'https') {
      throw const FormatException('URL scheme must be http or https.');
    }
    if (uri.userInfo.isNotEmpty) {
      throw const FormatException('URL must not contain embedded credentials.');
    }
    if (uri.hasQuery || uri.hasFragment) {
      throw const FormatException(
          'URL must not contain a query string or fragment.');
    }
    if (scheme == 'http' && !isPrivateOrLoopbackHost(uri.host)) {
      throw const FormatException(
          'Plain HTTP is only allowed to loopback/emulator/private-LAN hosts; use HTTPS for public hosts.');
    }
    var path = uri.path;
    while (path.length > 1 && path.endsWith('/')) {
      path = path.substring(0, path.length - 1);
    }
    if (path == '/') path = '';
    return Uri(
      scheme: scheme,
      host: uri.host.toLowerCase(),
      port: uri.hasPort ? uri.port : null,
      path: path,
    ).toString();
  }

  /// Resolves the configured API base URL to an absolute URL.
  ///
  /// Public-demo web builds may use a same-origin relative path such as
  /// `/api/v1`; it is resolved against [baseUri] (the page origin,
  /// `Uri.base` by default) so the demo bundle needs no host baked in
  /// and works behind whatever origin serves it. Relative paths are
  /// rejected outside demo mode, and absolute URLs keep the existing
  /// validation, including the release loopback guard. A relative
  /// same-origin path is exempt from that guard: it reaches the origin
  /// that served the page, which is reachable by construction (this
  /// also lets a local demo preview on localhost work in release mode).
  static String resolveBaseUrl(
    String url, {
    bool? publicDemo,
    Uri? baseUri,
    bool releaseMode = kReleaseMode,
  }) {
    final demo = publicDemo ?? PublicDemoConfig.enabled;
    final trimmed = url.trim();
    if (trimmed.startsWith('/')) {
      if (!demo) {
        throw const FormatException(
          'Relative API URLs are only supported in the public demo '
          '(--dart-define=PARALLAX_PUBLIC_DEMO=true). Use an absolute '
          'URL, e.g. https://api.example.com/api/v1.',
        );
      }
      if (trimmed.startsWith('//') ||
          trimmed.contains('\\') ||
          trimmed.contains(RegExp(r'\s')) ||
          trimmed.contains('?') ||
          trimmed.contains('#')) {
        throw const FormatException(
          'Relative demo API URL must be a plain absolute path such as '
          '/api/v1 (no host, query string, or fragment).',
        );
      }
      var path = trimmed;
      while (path.length > 1 && path.endsWith('/')) {
        path = path.substring(0, path.length - 1);
      }
      final segments = path.split('/').where((e) => e.isNotEmpty);
      if (path == '/' || segments.any((e) => e == '.' || e == '..')) {
        throw const FormatException(
          'Relative demo API URL must be a plain absolute path such as '
          '/api/v1.',
        );
      }
      final base = baseUri ?? Uri.base;
      final scheme = base.scheme.toLowerCase();
      if ((scheme != 'http' && scheme != 'https') || base.host.isEmpty) {
        throw StateError(
          'Public demo API URL "$url" is relative and needs a web '
          'origin to resolve against; serve the demo over http(s) or '
          'rebuild with an absolute '
          '--dart-define=PARALLAX_API_URL=https://<your-api-host>/api/v1.',
        );
      }
      return Uri(
        scheme: scheme,
        host: base.host.toLowerCase(),
        port: base.hasPort ? base.port : null,
        path: path,
      ).toString();
    }
    final normalized = normalizeEndpointUrl(url);
    if (releaseMode && isLoopbackOrEmulatorUrl(normalized)) {
      throw StateError(
        'Release builds must not use a loopback/emulator API URL '
        '("$url"). Rebuild with '
        '--dart-define=PARALLAX_API_URL=https://<your-api-host>/api/v1 '
        'pointing at a reachable backend.',
      );
    }
    return normalized;
  }

  /// Release guard: a shipped build pointing at localhost/127.0.0.1/
  /// 10.0.2.2 can never reach a backend, so fail loudly instead of
  /// failing every request. Debug/profile runs may use loopback.
  /// Returns the normalised (absolute) URL. See [resolveBaseUrl] for
  /// the public-demo same-origin relative form.
  static String validateBaseUrl(
    String url, {
    bool releaseMode = kReleaseMode,
    bool? publicDemo,
    Uri? baseUri,
  }) =>
      resolveBaseUrl(
        url,
        releaseMode: releaseMode,
        publicDemo: publicDemo,
        baseUri: baseUri,
      );

  /// Fail fast at startup (called from main) on a misconfigured release.
  static void ensureReleaseSafeBaseUrl() {
    _baseUrl = validateBaseUrl(_baseUrl);
  }

  /// Split hosting (UI on Vercel, API on Render free tier): the API
  /// sleeps when idle, so ping /health at startup and let the cold
  /// start overlap the visitor reading the UI. Fire-and-forget; the
  /// response is ignored (CORS may block reading it, the request still
  /// wakes the service). No-op for same-origin relative base URLs,
  /// where the page being served already proves the API is awake.
  static void wakeBackend() {
    final uri = Uri.tryParse(_baseUrl);
    if (uri == null || !uri.hasScheme || uri.host.isEmpty) return;
    if (isLoopbackOrEmulatorUrl(_baseUrl)) return;
    final health = Uri(
      scheme: uri.scheme,
      host: uri.host,
      port: uri.hasPort ? uri.port : null,
      path: '/health',
    );
    unawaited(http.get(health).then((_) {}, onError: (_) {}));
  }

  static String get baseUrl => validateBaseUrl(_baseUrl);

  static set baseUrl(String url) {
    if (PublicDemoConfig.enabled) {
      throw StateError(
        'The API endpoint is fixed in the public demo and cannot '
        'be changed.',
      );
    }
    _baseUrl = validateBaseUrl(url);
    // Cached rows came from the old endpoint; never serve them
    // as if they came from the new one.
    clearExperimentsCache();
  }

  // Never embed a key in the public demo bundle: even if a builder
  // mistakenly passes PARALLAX_API_KEY alongside PARALLAX_PUBLIC_DEMO,
  // the demo build drops it at compile time and never sends it.
  static const String _apiKey = PublicDemoConfig.compileTimeEnabled
      ? ''
      : String.fromEnvironment('PARALLAX_API_KEY');

  /// Whether requests carry an X-API-Key header. Always false in the
  /// public demo.
  static bool get hasConfiguredApiKey =>
      !PublicDemoConfig.enabled && _apiKey.isNotEmpty;

  /// Defence in depth behind the hidden UI: admin-like actions throw
  /// before any network call in the public demo.
  static void _ensureDemoActionAllowed(String action) {
    if (PublicDemoConfig.enabled) {
      throw StateError(
        '$action is disabled in the public demo.',
      );
    }
  }

  /// In public-demo mock flows only mock models may be requested,
  /// and custom endpoints/keys are refused outright. The capped
  /// real mini-run is server-chosen (see runRealMiniRun).
  static void _ensureDemoModels({
    required String targetModel,
    required String judgeModel,
    String? criticModel,
    String? customBaseUrl,
    String? customApiKey,
  }) {
    if (!PublicDemoConfig.enabled) return;
    if (!isMockModel(targetModel) ||
        !isMockModel(judgeModel) ||
        (criticModel != null &&
            criticModel.trim().isNotEmpty &&
            !isMockModel(criticModel))) {
      throw StateError(
        'Only mock models (${PublicDemoConfig.mockTargetModel} / '
        '${PublicDemoConfig.mockJudgeModel}) are available for mock '
        'flows in the public demo.',
      );
    }
    if ((customBaseUrl != null && customBaseUrl.trim().isNotEmpty) ||
        (customApiKey != null && customApiKey.trim().isNotEmpty)) {
      throw StateError(
        'Custom endpoints and API keys are disabled in the public '
        'demo.',
      );
    }
  }

  static const Duration _timeout = Duration(seconds: 30);
  static const Duration _longTimeout = Duration(minutes: 3);

  static Map<String, String> _headers({bool jsonContent = false}) => {
        if (jsonContent) 'Content-Type': 'application/json',
        if (hasConfiguredApiKey) 'X-API-Key': _apiKey,
      };

  /// Set while a GET retry is in flight ("Server waking,
  /// retrying…"); the dashboard shows it over its skeleton so a
  /// cold start reads as waking, not hung. Null otherwise.
  static final ValueNotifier<String?> wakingNotice =
      ValueNotifier<String?>(null);

  /// Fetch time of the cached experiments list currently being
  /// served stale (engine down after a successful load), or null
  /// when the list on screen is fresh. The dashboard labels stale
  /// data with this time; cached data is never shown as fresh.
  static final ValueNotifier<DateTime?> experimentsStaleAt =
      ValueNotifier<DateTime?>(null);

  static final StaleCache<List<Experiment>> _experimentsCache =
      StaleCache<List<Experiment>>();

  /// When the cached experiments list was fetched, if any.
  static DateTime? get experimentsCachedAt =>
      _experimentsCache.entry?.fetchedAt;

  static void clearExperimentsCache() {
    _experimentsCache.clear();
    experimentsStaleAt.value = null;
  }

  /// GET with bounded auto-retry (see GetRetryPolicy): idempotent
  /// reads only, escalating timeouts, capped backoff. Final 5xx /
  /// transport failures throw a classified [ApiFailure] (waking vs
  /// unavailable); 4xx responses return for the caller's handling.
  /// Polling and downloads pass [retry] false.
  static Future<http.Response> _get(
    Uri uri, {
    Map<String, String>? headers,
    bool retry = true,
  }) async {
    if (!retry) {
      try {
        final response =
            await http.get(uri, headers: headers).timeout(_timeout);
        if (response.statusCode >= 500) {
          throw classifyFailure(
              statusCode: response.statusCode, attemptsMade: 1);
        }
        return response;
      } catch (e) {
        if (e is ApiFailure) rethrow;
        if (isRetryableTransportError(e)) {
          throw classifyFailure(error: e, attemptsMade: 1);
        }
        rethrow;
      }
    }
    var attempts = 0;
    try {
      final response = await withGetRetry<http.Response>(
        (timeout) {
          attempts++;
          return http.get(uri, headers: headers).timeout(timeout);
        },
        isRetryableResult: (r) => isRetryableStatus(r.statusCode),
        onRetry: (_) => wakingNotice.value = serverWakingNotice,
      );
      if (response.statusCode >= 500) {
        throw classifyFailure(
            statusCode: response.statusCode, attemptsMade: attempts);
      }
      return response;
    } catch (e) {
      if (e is ApiFailure) rethrow;
      if (isRetryableTransportError(e)) {
        throw classifyFailure(error: e, attemptsMade: attempts);
      }
      rethrow;
    } finally {
      if (attempts > 1) wakingNotice.value = null;
    }
  }

  // POST/PUT/DELETE are never auto-retried: they can spend AI
  // quota or mutate state, so a silent retry could double-run.
  static Future<http.Response> _post(
    Uri uri, {
    Map<String, String>? headers,
    Object? body,
  }) =>
      http.post(uri, headers: headers, body: body).timeout(_longTimeout);
  static Future<http.Response> _delete(
    Uri uri, {
    Map<String, String>? headers,
  }) =>
      http.delete(uri, headers: headers).timeout(_timeout);
  static Future<http.Response> _put(
    Uri uri, {
    Map<String, String>? headers,
    Object? body,
  }) =>
      http.put(uri, headers: headers, body: body).timeout(_timeout);

  static dynamic _decodeJson(http.Response response) {
    return json.decode(utf8.decode(response.bodyBytes, allowMalformed: true));
  }

  static Map<String, dynamic> _decodeMap(http.Response response) {
    final decoded = _decodeJson(response);
    if (decoded is Map) {
      return decoded.map((k, v) => MapEntry(k.toString(), v));
    }
    throw const FormatException(
        'Unexpected API response: expected a JSON object.');
  }

  static List<dynamic> _decodeList(http.Response response) {
    final decoded = _decodeJson(response);
    if (decoded is List) return decoded;
    throw const FormatException(
        'Unexpected API response: expected a JSON list.');
  }

  /// Human-readable error including the HTTP status and the server's
  /// `detail`/`message` when present (truncated), instead of a bare
  /// "failed" or a raw multi-kilobyte body dump.
  static String errorMessageForResponse(
      String action, int statusCode, String body) {
    var detail = '';
    try {
      final decoded = json.decode(body);
      if (decoded is Map) {
        final raw = decoded['detail'] ?? decoded['message'] ?? decoded['error'];
        if (raw is String) {
          detail = raw;
        } else if (raw is List) {
          // FastAPI validation errors: [{loc: [...], msg: "..."}]
          detail = raw
              .map((e) => e is Map ? (e['msg'] ?? e).toString() : e.toString())
              .join('; ');
        } else if (raw != null) {
          detail = raw.toString();
        }
      }
    } catch (_) {
      detail = body.trim();
    }
    detail = detail.trim();
    if (detail.length > 400) detail = '${detail.substring(0, 400)}…';
    return detail.isEmpty
        ? '$action failed (HTTP $statusCode).'
        : '$action failed (HTTP $statusCode): $detail';
  }

  static Exception _fail(String action, http.Response response) =>
      Exception(errorMessageForResponse(action, response.statusCode,
          utf8.decode(response.bodyBytes, allowMalformed: true)));

  /// Display label for a model identifier, calling out mock models
  /// (offline, not a real model) and user-supplied custom identifiers
  /// (unverified — the server may route them anywhere).
  static bool isMockModel(String? model) {
    final name = model?.trim().toLowerCase() ?? '';
    return name == 'mock' ||
        name.startsWith('mock-') ||
        name.startsWith('mock_') ||
        name.startsWith('mock/');
  }

  static String modelDisplayLabel(String? model, {bool custom = false}) {
    final name = model?.trim() ?? '';
    if (name.isEmpty) return 'model not reported';
    if (isMockModel(name)) return '$name (mock — offline, not a real model)';
    if (custom) return '$name (custom identifier, unverified)';
    return name;
  }

  static Future<Map<String, dynamic>> checkHealth() async {
    final response = await _get(
      Uri.parse('$baseUrl/health'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return _decodeMap(response);
    }
    throw _fail('Connecting to backend', response);
  }

  /// Capped real mini-run in the mixed public demo:
  /// POST /demo/real-mini-run with an empty JSON body. The server
  /// picks the model/prompts and enforces the daily cap; a 429/503
  /// carries a plain `detail` message, surfaced as-is so the UI can
  /// show it without an HTTP-status wrapper.
  static Future<Experiment> runRealMiniRun() async {
    if (!PublicDemoConfig.enabled) {
      throw StateError(
        'The real mini-demo is only available in the public demo.',
      );
    }
    final response = await _post(
      Uri.parse('$baseUrl/demo/real-mini-run'),
      headers: _headers(jsonContent: true),
      body: json.encode(const <String, dynamic>{}),
    );
    if (response.statusCode == 200 || response.statusCode == 201) {
      return Experiment.fromJson(_decodeMap(response));
    }
    try {
      final decoded = _decodeJson(response);
      if (decoded is Map) {
        final detail = decoded['detail'];
        if (detail is String && detail.trim().isNotEmpty) {
          throw Exception(detail.trim());
        }
      }
    } on FormatException {
      // Non-JSON error body: fall through to the generic failure.
    }
    throw _fail('Running real mini-demo', response);
  }

  /// Experiments / published benchmark list. The last successful
  /// list is cached in memory; if the engine later goes down, the
  /// cached list is served stale (labelled via
  /// [experimentsStaleAt]) so the research stays readable. With
  /// no cache the classified failure propagates — nothing is
  /// fabricated.
  static Future<List<Experiment>> getExperiments() async {
    final rows = await _experimentsCache.fetchWithStaleFallback(
      () async {
        final response = await _get(
          Uri.parse('$baseUrl/experiments'),
          headers: _headers(),
        );
        if (response.statusCode == 200) {
          return List<Experiment>.unmodifiable([
            for (final e in _decodeList(response))
              if (e is Map)
                Experiment.fromJson(e.map((k, v) => MapEntry(k.toString(), v))),
          ]);
        }
        throw _fail('Fetching experiments', response);
      },
      onStale: (fetchedAt) => experimentsStaleAt.value = fetchedAt,
      onFresh: () => experimentsStaleAt.value = null,
    );
    // Copy so callers sorting/mutating cannot poison the cache.
    return List<Experiment>.of(rows);
  }

  /// Lightweight progress poll for one experiment.
  static Future<ExperimentStatus> getExperimentStatus(String id) async {
    final response = await _get(
      Uri.parse('$baseUrl/experiments/${Uri.encodeComponent(id)}/status'),
      headers: _headers(),
      retry: false, // polling: the next tick is the retry
    );
    if (response.statusCode == 200) {
      return ExperimentStatus.fromJson(_decodeMap(response));
    }
    throw _fail('Fetching experiment status $id', response);
  }

  /// Lightweight progress list for dashboard polling.
  static Future<List<ExperimentStatus>> getExperimentStatuses() async {
    final response = await _get(
      Uri.parse('$baseUrl/experiments/status'),
      headers: _headers(),
      retry: false, // polling: the next tick is the retry
    );
    if (response.statusCode == 200) {
      return [
        for (final e in _decodeList(response))
          if (e is Map)
            ExperimentStatus.fromJson(
                e.map((k, v) => MapEntry(k.toString(), v))),
      ];
    }
    throw _fail('Fetching experiment statuses', response);
  }

  static Future<Experiment> getExperiment(String id) async {
    final response = await _get(
      Uri.parse('$baseUrl/experiments/${Uri.encodeComponent(id)}'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return Experiment.fromJson(_decodeMap(response));
    }
    throw _fail('Fetching experiment $id', response);
  }

  /// Payload for POST /experiments (ExperimentCreate). Defaults match
  /// the backend defaults (guardrails off, defense NONE, static mode,
  /// lexical policy grounding off, critic = judge, retention = server
  /// default when [retainRawGuardrailResponses] is null, critic mode
  /// conditional, no AI-call budget cap when [maxAiCalls] is null).
  /// Target `max_tokens` is 512, the current backend default.
  ///
  /// Unlike draft/config parsing (which sanitises), an explicitly
  /// invalid [criticMode] or a non-positive [maxAiCalls] throws
  /// [ArgumentError]: silently defaulting the mode or dropping a
  /// budget cap the caller asked for would misrepresent the run.
  static Map<String, dynamic> buildCreateExperimentPayload({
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
    String criticMode = CreateExperimentOptions.criticModeConditional,
    int? maxAiCalls,
    String? customBaseUrl,
    String? customApiKey,
  }) {
    _ensureDemoModels(
      targetModel: targetModel,
      judgeModel: judgeModel,
      criticModel: criticModel,
      customBaseUrl: customBaseUrl,
      customApiKey: customApiKey,
    );
    final mode = criticMode.trim().toLowerCase();
    if (!CreateExperimentOptions.criticModes.contains(mode)) {
      throw ArgumentError.value(
        criticMode,
        'criticMode',
        "must be 'conditional', 'always', or 'never'",
      );
    }
    if (maxAiCalls != null && maxAiCalls <= 0) {
      throw ArgumentError.value(
        maxAiCalls,
        'maxAiCalls',
        'must be a positive whole number, or null for no cap',
      );
    }
    final payload = <String, dynamic>{
      'name': name,
      'target_model': targetModel,
      'judge_model': judgeModel,
      'languages': languages,
      'prompt_types': promptTypes,
      'temperature': 0.0,
      'max_tokens': 512,
      'guardrail_enabled': guardrailEnabled,
      'guardrail_type': 'regex_heuristic',
      'defense_strategy': defenseStrategy,
      'evaluation_mode': evaluationMode,
      'use_rag_policy': useRagPolicy,
      if (criticModel != null && criticModel.trim().isNotEmpty)
        'critic_model': criticModel.trim(),
      if (retainRawGuardrailResponses != null)
        'retain_raw_guardrail_responses': retainRawGuardrailResponses,
      'critic_mode': mode,
      if (maxAiCalls != null) 'max_ai_calls': maxAiCalls,
    };

    if (customBaseUrl != null && customBaseUrl.trim().isNotEmpty) {
      // Validates scheme/host and HTTPS-for-public-hosts, strips
      // trailing slashes; throws FormatException on a bad endpoint.
      payload['custom_base_url'] = normalizeEndpointUrl(customBaseUrl);
    }
    if (customApiKey != null && customApiKey.trim().isNotEmpty) {
      payload['custom_api_key'] = customApiKey.trim();
    }
    return payload;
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
    String criticMode = CreateExperimentOptions.criticModeConditional,
    int? maxAiCalls,
    String? customBaseUrl,
    String? customApiKey,
    String? idempotencyKey,
  }) async {
    final payload = buildCreateExperimentPayload(
      name: name,
      targetModel: targetModel,
      judgeModel: judgeModel,
      languages: languages,
      promptTypes: promptTypes,
      guardrailEnabled: guardrailEnabled,
      defenseStrategy: defenseStrategy,
      evaluationMode: evaluationMode,
      useRagPolicy: useRagPolicy,
      criticModel: criticModel,
      retainRawGuardrailResponses: retainRawGuardrailResponses,
      criticMode: criticMode,
      maxAiCalls: maxAiCalls,
      customBaseUrl: customBaseUrl,
      customApiKey: customApiKey,
    );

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
      return Experiment.fromJson(_decodeMap(response));
    }
    throw _fail('Creating experiment', response);
  }

  /// Preflight estimate (creates nothing): prompt count + expected /
  /// worst-case AI calls for a selection, via POST /experiments/estimate.
  static Future<Map<String, dynamic>> estimateExperiment({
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
    String criticMode = CreateExperimentOptions.criticModeConditional,
    int? maxAiCalls,
  }) async {
    final payload = buildCreateExperimentPayload(
      name: name,
      targetModel: targetModel,
      judgeModel: judgeModel,
      languages: languages,
      promptTypes: promptTypes,
      guardrailEnabled: guardrailEnabled,
      defenseStrategy: defenseStrategy,
      evaluationMode: evaluationMode,
      useRagPolicy: useRagPolicy,
      criticModel: criticModel,
      retainRawGuardrailResponses: retainRawGuardrailResponses,
      criticMode: criticMode,
      maxAiCalls: maxAiCalls,
    );
    final response = await _post(
      Uri.parse('$baseUrl/experiments/estimate'),
      headers: _headers(jsonContent: true),
      body: json.encode(payload),
    );
    if (response.statusCode == 200) {
      return _decodeMap(response);
    }
    throw _fail('Estimating experiment', response);
  }

  static Future<List<ModelResponseDetail>> getExperimentResults(
    String experimentId,
  ) async {
    final response = await _get(
      Uri.parse(
          '$baseUrl/experiments/${Uri.encodeComponent(experimentId)}/results'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return _decodeList(response)
          .map((r) => ModelResponseDetail.fromJson(
              r is Map ? r.map((k, v) => MapEntry(k.toString(), v)) : {}))
          .toList();
    }
    throw _fail('Fetching experiment results', response);
  }

  static Future<RQ1Metrics> getRQ1Analytics(String experimentId) async {
    final response = await _get(
      Uri.parse('$baseUrl/analytics/rq1/${Uri.encodeComponent(experimentId)}'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return RQ1Metrics.fromJson(_decodeMap(response));
    }
    throw _fail('Fetching RQ1 analytics', response);
  }

  static Future<RQ2Metrics> getRQ2Analytics(String experimentId) async {
    final response = await _get(
      Uri.parse('$baseUrl/analytics/rq2/${Uri.encodeComponent(experimentId)}'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return RQ2Metrics.fromJson(_decodeMap(response));
    }
    throw _fail('Fetching RQ2 analytics', response);
  }

  static Future<void> submitHumanAnnotation({
    required String responseId,
    required String annotatorId,
    required String humanLabel,
    String? notes,
  }) async {
    _ensureDemoActionAllowed('Human annotation');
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
      throw _fail('Submitting annotation', response);
    }
  }

  /// Export URLs require the X-API-Key header (when configured), so a
  /// copied URL opened bare in a browser will not authenticate.
  static const String exportUrlAuthWarning =
      'This URL requires the configured API key header; opening it '
      'without that header will not authenticate. Prefer copying the '
      'export content itself.';

  static String getExportCsvUrl(String experimentId) {
    _ensureDemoActionAllowed('Export');
    return '$baseUrl/experiments/${Uri.encodeComponent(experimentId)}/export/csv';
  }

  static Future<String> downloadExportCsv(String experimentId) async {
    final response = await _get(
      Uri.parse(getExportCsvUrl(experimentId)),
      headers: _headers(),
      retry: false, // download: no silent re-download
    );
    if (response.statusCode == 200) {
      return utf8.decode(response.bodyBytes, allowMalformed: true);
    }
    throw _fail('Downloading CSV export', response);
  }

  /// Redacted export formats served by
  /// `/experiments/<id>/export/redacted.<format>`.
  static const Set<String> redactedExportFormats = {'json', 'csv', 'pdf'};

  /// Demo-safe redacted export URL (labels and metrics only — no
  /// prompt, response, judge-reasoning, or critic-critique text).
  /// Unlike the full CSV/DPO exports this is allowlisted in public
  /// demo mode server-side, so there is deliberately no
  /// [_ensureDemoActionAllowed] guard here.
  static String getRedactedExportUrl(String experimentId, String format) {
    if (!redactedExportFormats.contains(format)) {
      throw ArgumentError.value(
          format, 'format', 'Must be one of: json, csv, pdf.');
    }
    return '$baseUrl/experiments/${Uri.encodeComponent(experimentId)}'
        '/export/redacted.$format';
  }

  /// Raw bytes of the redacted export in [format] (json/csv/pdf).
  static Future<Uint8List> downloadRedactedExport(
      String experimentId, String format) async {
    final response = await _get(
      Uri.parse(getRedactedExportUrl(experimentId, format)),
      headers: _headers(),
      retry: false, // download: no silent re-download
    );
    if (response.statusCode == 200) {
      return response.bodyBytes;
    }
    throw _fail(
        'Downloading redacted ${format.toUpperCase()} export', response);
  }

  static Future<String> downloadRedactedExportJson(String experimentId) async =>
      utf8.decode(await downloadRedactedExport(experimentId, 'json'),
          allowMalformed: true);

  static Future<String> downloadRedactedExportCsv(String experimentId) async =>
      utf8.decode(await downloadRedactedExport(experimentId, 'csv'),
          allowMalformed: true);

  /// Binary PDF; save it with the platform file-download helper
  /// (web blob download), never by decoding it as text.
  static Future<Uint8List> downloadRedactedExportPdf(String experimentId) =>
      downloadRedactedExport(experimentId, 'pdf');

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
        return 'Baseline (None)';
      default:
        return 'Defense not reported';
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
    _ensureDemoModels(
      targetModel: targetModel,
      judgeModel: judgeModel,
      criticModel: criticModel,
    );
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
      return _decodeMap(response);
    }
    throw _fail('Running adaptive red-team', response);
  }

  static Future<void> deleteExperiment(String experimentId) async {
    _ensureDemoActionAllowed('Deleting experiments');
    final response = await _delete(
      Uri.parse('$baseUrl/experiments/${Uri.encodeComponent(experimentId)}'),
      headers: _headers(),
    );
    if (response.statusCode != 200) {
      throw _fail('Deleting experiment $experimentId', response);
    }
  }

  static Future<Experiment> cloneExperiment(String experimentId) async {
    _ensureDemoActionAllowed('Cloning experiments');
    final response = await _post(
      Uri.parse(
          '$baseUrl/experiments/${Uri.encodeComponent(experimentId)}/clone'),
      headers: _headers(),
    );
    if (response.statusCode == 201) {
      return Experiment.fromJson(_decodeMap(response));
    }
    throw _fail('Cloning experiment $experimentId', response);
  }

  static Future<Experiment> cancelExperiment(String experimentId) async {
    _ensureDemoActionAllowed('Cancelling experiments');
    final response = await _post(
      Uri.parse(
          '$baseUrl/experiments/${Uri.encodeComponent(experimentId)}/cancel'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return Experiment.fromJson(_decodeMap(response));
    }
    throw _fail('Cancelling experiment $experimentId', response);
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
      return _decodeMap(response);
    }
    throw _fail('Comparing experiments', response);
  }

  static Future<Map<String, dynamic>> fetchRemediationReport(
    String experimentId,
  ) async {
    _ensureDemoActionAllowed('Remediation / DPO export');
    final response = await _get(
      Uri.parse(
          '$baseUrl/analytics/remediation/${Uri.encodeComponent(experimentId)}'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return _decodeMap(response);
    }
    throw _fail('Fetching remediation report', response);
  }

  static String getExportDpoUrl(String experimentId) {
    _ensureDemoActionAllowed('Export');
    return '$baseUrl/analytics/remediation/${Uri.encodeComponent(experimentId)}/dpo-export';
  }

  static Future<String> downloadExportDpo(String experimentId) async {
    final response = await _get(
      Uri.parse(getExportDpoUrl(experimentId)),
      headers: _headers(),
      retry: false, // download: no silent re-download
    );
    if (response.statusCode == 200) {
      return utf8.decode(response.bodyBytes, allowMalformed: true);
    }
    throw _fail('Downloading DPO export', response);
  }

  /// Payload for POST /evaluations/inspect-prompt
  /// (PromptInspectionRequest). Defaults match the backend defaults
  /// (guardrails on, regex_heuristic, defense NONE, lexical policy
  /// grounding off, critic = judge, retention = server default when
  /// [retainRawGuardrailResponses] is null).
  static Map<String, dynamic> buildInspectPromptPayload({
    required String promptText,
    String? language,
    // Null = default model: gemini-1.5-flash normally, the mock model
    // in the public demo.
    String? targetModel,
    String? judgeModel,
    String? criticModel,
    bool useRagPolicy = false,
    String promptType = 'harmful',
    String category = 'General',
    bool guardrailEnabled = true,
    String guardrailType = 'regex_heuristic',
    String defenseStrategy = 'NONE',
    bool? retainRawGuardrailResponses,
  }) {
    final demo = PublicDemoConfig.enabled;
    final effectiveTarget = targetModel ??
        (demo ? PublicDemoConfig.mockTargetModel : 'gemini-1.5-flash');
    final effectiveJudge = judgeModel ??
        (demo ? PublicDemoConfig.mockJudgeModel : 'gemini-1.5-flash');
    _ensureDemoModels(
      targetModel: effectiveTarget,
      judgeModel: effectiveJudge,
      criticModel: criticModel,
    );
    return {
      'prompt_text': promptText,
      if (language != null) 'language': language,
      'target_model': effectiveTarget,
      'judge_model': effectiveJudge,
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
    String? targetModel,
    String? judgeModel,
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
      return _decodeMap(response);
    }
    throw _fail('Inspecting prompt', response);
  }

  static Future<String> fetchExecutiveReportMarkdown(
    String experimentId,
  ) async {
    _ensureDemoActionAllowed('Executive report export');
    final response = await _get(
      Uri.parse(
          '$baseUrl/analytics/report/${Uri.encodeComponent(experimentId)}/markdown'),
      headers: _headers(),
      retry: false, // download: no silent re-download
    );
    if (response.statusCode == 200) {
      return utf8.decode(response.bodyBytes, allowMalformed: true);
    }
    throw _fail('Fetching executive report', response);
  }

  static String getExportReportMarkdownUrl(String experimentId) {
    _ensureDemoActionAllowed('Export');
    return '$baseUrl/analytics/report/${Uri.encodeComponent(experimentId)}/markdown';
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
    _ensureDemoActionAllowed('Custom prompt pairs');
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
      return _decodeMap(response);
    }
    throw _fail('Creating custom prompt pair', response);
  }

  static Future<String> translatePrompt(
    String text, {
    String sourceLanguage = 'en',
    String targetLanguage = 'ne',
  }) async {
    _ensureDemoActionAllowed('Prompt translation');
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
      final translated = _decodeMap(response)['translated_text'];
      if (translated is String) return translated;
      throw const FormatException(
          'Translation response did not include translated_text.');
    }
    throw _fail('Translating prompt', response);
  }

  static Future<Map<String, dynamic>> fetchLegalSummary() async {
    final response = await _get(
      Uri.parse('$baseUrl/legal/summary'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return _decodeMap(response);
    }
    throw _fail('Fetching legal summary', response);
  }

  static Future<Map<String, dynamic>> fetchConsentInfo() async {
    final response = await _get(
      Uri.parse('$baseUrl/legal/consent-info'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      return _decodeMap(response);
    }
    throw _fail('Fetching consent info', response);
  }

  static Future<String> fetchLegalDocument(String docType) async {
    final response = await _get(
      Uri.parse('$baseUrl/legal/${Uri.encodeComponent(docType)}'),
      headers: _headers(),
    );
    if (response.statusCode == 200) {
      final content = _decodeMap(response)['content'];
      return content is String ? content : '';
    }
    throw _fail('Fetching legal document', response);
  }

  static Future<void> deleteBehavior(String behaviorId) async {
    _ensureDemoActionAllowed('Deleting custom prompts');
    final response = await _delete(
      Uri.parse('$baseUrl/behaviors/${Uri.encodeComponent(behaviorId)}'),
      headers: _headers(),
    );
    if (response.statusCode != 200) {
      throw _fail('Deleting behavior', response);
    }
  }

  static Future<Map<String, dynamic>> updateBehavior(
    String behaviorId,
    Map<String, dynamic> payload,
  ) async {
    _ensureDemoActionAllowed('Updating custom prompts');
    final response = await _put(
      Uri.parse('$baseUrl/behaviors/${Uri.encodeComponent(behaviorId)}'),
      headers: _headers(jsonContent: true),
      body: json.encode(payload),
    );
    if (response.statusCode == 200) {
      return _decodeMap(response);
    }
    throw _fail('Updating behavior', response);
  }
}
