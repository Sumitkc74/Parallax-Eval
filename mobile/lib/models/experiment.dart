import 'json_helpers.dart';

/// Create-experiment options that map 1:1 onto the backend
/// `ExperimentCreate` fields `use_rag_policy`, `critic_model`,
/// `retain_raw_guardrail_responses`, `critic_mode`, and `max_ai_calls`
/// (see backend/app/schemas/experiment.py).
///
/// Defaults preserve the previous behaviour exactly: lexical policy
/// retrieval off, no separate critic model (the judge model is used),
/// raw guardrail-response retention left to the server default
/// (`null`, which the backend resolves from its environment config),
/// the critic running conditionally, and no AI-call budget cap.
class CreateExperimentOptions {
  /// Backend `critic_mode` values. `conditional` is the backend default
  /// (and the recommended choice: it limits critic AI calls);
  /// `always` critiques every verdict and `never` skips the critic.
  static const String criticModeConditional = 'conditional';
  static const String criticModeAlways = 'always';
  static const String criticModeNever = 'never';
  static const Set<String> criticModes = {
    criticModeConditional,
    criticModeAlways,
    criticModeNever,
  };

  /// Sanitises a raw critic-mode value (draft, config, or UI): trims,
  /// lower-cases, and falls back to the backend default for anything
  /// missing or unrecognised instead of sending an invalid literal.
  static String normalizeCriticMode(String? value) {
    final mode = value?.trim().toLowerCase();
    return criticModes.contains(mode) ? mode! : criticModeConditional;
  }

  /// Display label for a critic mode, e.g. in the detail header.
  static String criticModeLabel(String? value) {
    switch (normalizeCriticMode(value)) {
      case criticModeAlways:
        return 'Always';
      case criticModeNever:
        return 'Never';
      default:
        return 'Conditional';
    }
  }

  /// Parses the optional Max AI calls text field: blank means no cap
  /// (`null`); only a positive whole number is a valid cap. Anything
  /// else (zero, negative, decimal, non-numeric, overflowing) also
  /// returns `null` here — callers that must distinguish "blank" from
  /// "invalid" check the raw text as well (the create dialog does, so
  /// an invalid entry is reported rather than silently uncapped).
  static int? maxAiCallsFromText(String? text) {
    final trimmed = text?.trim() ?? '';
    if (trimmed.isEmpty) return null;
    final parsed = int.tryParse(trimmed);
    return (parsed != null && parsed > 0) ? parsed : null;
  }

  /// Type-safe parse of a stored `max_ai_calls` value (draft/config/
  /// API): accepts a positive int, an integral number, or a numeric
  /// string (the dialog draft keeps the raw field text); anything
  /// else — missing, null, non-positive, fractional, wrong type —
  /// degrades to `null` (no cap) instead of crashing.
  static int? parseMaxAiCalls(dynamic value) =>
      _parseOptionalCount(value, allowZero: false);

  /// Backend `use_rag_policy` (bool, default false). When true the
  /// judge/critic is grounded in lexically retrieved policy context.
  final bool useRagPolicy;

  /// Backend `critic_model` (Optional[str], max 100 chars). Null/blank
  /// means "use the judge model".
  final String? criticModel;

  /// Backend `retain_raw_guardrail_responses` (Optional[bool]).
  /// Null = server default, true = retain the raw pre-guardrail response,
  /// false = redact it (only a hash/length are kept).
  final bool? retainRawGuardrailResponses;

  /// Backend `critic_mode` ('conditional' | 'always' | 'never',
  /// default 'conditional').
  final String criticMode;

  /// Backend `max_ai_calls` (Optional[int]). Null = no AI-call budget
  /// cap; otherwise a positive cap on total AI calls.
  final int? maxAiCalls;

  const CreateExperimentOptions({
    this.useRagPolicy = false,
    this.criticModel,
    this.retainRawGuardrailResponses,
    this.criticMode = criticModeConditional,
    this.maxAiCalls,
  });

  /// Normalises raw UI/draft input: trims the critic model and treats a
  /// blank critic model as null (fall back to the judge model),
  /// sanitises the critic mode to a valid literal, and treats a
  /// non-positive AI-call cap as null (no cap).
  factory CreateExperimentOptions.normalized({
    bool useRagPolicy = false,
    String? criticModel,
    bool? retainRawGuardrailResponses,
    String? criticMode,
    int? maxAiCalls,
  }) {
    final trimmed = criticModel?.trim();
    return CreateExperimentOptions(
      useRagPolicy: useRagPolicy,
      criticModel: (trimmed == null || trimmed.isEmpty) ? null : trimmed,
      retainRawGuardrailResponses: retainRawGuardrailResponses,
      criticMode: normalizeCriticMode(criticMode),
      maxAiCalls: (maxAiCalls != null && maxAiCalls > 0) ? maxAiCalls : null,
    );
  }

  /// Restores options from a persisted experiment draft (or an experiment
  /// `config` map, which uses the same keys). Missing keys — drafts saved
  /// before these options existed — yield the defaults.
  factory CreateExperimentOptions.fromDraft(Map<String, dynamic>? draft) {
    if (draft == null) return const CreateExperimentOptions();
    // Type-safe: a draft/config with wrong-typed values (schema drift,
    // hand-edited storage) degrades to defaults instead of crashing.
    final retain = draft['retain_raw_guardrail_responses'];
    return CreateExperimentOptions.normalized(
      useRagPolicy: draft['use_rag_policy'] == true,
      criticModel: jsonString(draft['critic_model']),
      // Preserve the tri-state: only an explicit bool overrides the
      // server default; a missing key or stored null stays null.
      retainRawGuardrailResponses: retain is bool ? retain : null,
      // Missing/invalid mode (legacy draft) = backend default.
      criticMode: jsonString(draft['critic_mode']),
      // Stored as an int/null by toDraftMap, but the dialog draft
      // keeps the raw field text, so a numeric string parses too.
      maxAiCalls: parseMaxAiCalls(draft['max_ai_calls']),
    );
  }

  /// Draft representation. `critic_model` is stored as text ('' when unset)
  /// so the dialog text field can restore it directly, while
  /// `retain_raw_guardrail_responses` keeps its null/true/false tri-state
  /// and `max_ai_calls` its int/null (null = no cap).
  Map<String, dynamic> toDraftMap() => {
        'use_rag_policy': useRagPolicy,
        'critic_model': criticModel ?? '',
        'retain_raw_guardrail_responses': retainRawGuardrailResponses,
        'critic_mode': normalizeCriticMode(criticMode),
        'max_ai_calls':
            (maxAiCalls != null && maxAiCalls! > 0) ? maxAiCalls : null,
      };

  /// Backend payload fields, using the exact `ExperimentCreate` names.
  /// Nulls are sent explicitly: `critic_model: null` = use judge model,
  /// `retain_raw_guardrail_responses: null` = server default,
  /// `max_ai_calls: null` = no AI-call budget cap. The critic mode is
  /// sanitised so an invalid literal is never sent.
  Map<String, dynamic> toPayloadFields() => {
        'use_rag_policy': useRagPolicy,
        'critic_model': criticModel,
        'retain_raw_guardrail_responses': retainRawGuardrailResponses,
        'critic_mode': normalizeCriticMode(criticMode),
        'max_ai_calls':
            (maxAiCalls != null && maxAiCalls! > 0) ? maxAiCalls : null,
      };

  bool get isDefault =>
      !useRagPolicy &&
      criticModel == null &&
      retainRawGuardrailResponses == null &&
      normalizeCriticMode(criticMode) == criticModeConditional &&
      // A non-positive cap sanitises to null (no cap) in the
      // draft/payload, so it is still the default.
      (maxAiCalls == null || maxAiCalls! <= 0);

  /// UI dropdown value for the retention tri-state. A `bool?` dropdown
  /// cannot show its null ("server default") item — Flutter treats a null
  /// dropdown value as "no selection" — so the UI uses string values and
  /// maps them back to the backend tri-state here.
  String get retainRawUiValue => retainRawGuardrailResponses == null
      ? 'server_default'
      : (retainRawGuardrailResponses! ? 'retain' : 'redact');

  static bool? retainRawFromUiValue(String? value) {
    if (value == 'retain') return true;
    if (value == 'redact') return false;
    return null; // 'server_default' (or anything unexpected)
  }
}

class Experiment {
  final String id;
  final String name;
  final String targetModel;
  final String judgeModel;
  final String status;
  final int totalPrompts;
  final int completedPrompts;
  final DateTime? createdAt;
  final DateTime? startedAt;
  final DateTime? completedAt;
  final DateTime? updatedAt;

  /// Backend `original_execution_started_at`: when the original run
  /// actually started. For an imported/precomputed row this is the
  /// original execution time, not the database import time; null =
  /// not recorded (never substitute [createdAt]).
  final DateTime? originalExecutionStartedAt;

  /// Backend `original_execution_completed_at`: when the original
  /// run actually completed (see [originalExecutionStartedAt]).
  final DateTime? originalExecutionCompletedAt;

  /// Backend `database_imported_at`: when this row was imported
  /// into this database. Non-null marks an imported row, whose
  /// [createdAt] is the import time -- displaying it as the run's
  /// creation/completion time would invert the chronology (a run
  /// completed Dec 7 imported Dec 27 read as created after it
  /// completed). Null for rows executed in this database.
  final DateTime? databaseImportedAt;
  final String? errorMessage;
  final Map<String, dynamic> config;
  final String defenseStrategy;
  final String? datasetHash;
  final int datasetPromptCount;

  /// Config `use_rag_policy`: lexical policy retrieval grounding was on.
  final bool useRagPolicy;

  /// Config `critic_model`: separate critic model, if one was set.
  final String? criticModel;

  /// Config `retain_raw_guardrail_responses`: null = server default was
  /// used, true = raw pre-guardrail responses retained, false = redacted.
  final bool? retainRawGuardrailResponses;

  /// `critic_mode` ('conditional' | 'always' | 'never'): top-level
  /// `ExperimentRead` field, falling back to the config value, then
  /// to the backend default 'conditional' for legacy records.
  final String criticMode;

  /// `max_ai_calls`: AI-call budget cap, if one was set (top-level,
  /// falling back to config). Null = no cap / not reported.
  final int? maxAiCalls;

  /// `estimated_ai_calls`: backend estimate of total AI calls
  /// (top-level, falling back to config). Null = not reported
  /// (e.g. a legacy record), distinct from a reported 0.
  final double? estimatedAiCalls;

  /// `worst_case_ai_calls`: backend worst-case AI-call count
  /// (top-level, falling back to config). Null = not reported.
  final int? worstCaseAiCalls;

  /// Persisted actual AI usage (`ai_usage` ledger summary): calls,
  /// tokens, cost, errors across target/judge/critic/mutator/embeddings.
  /// Empty for legacy runs recorded before the ledger existed.
  final Map<String, dynamic> aiUsage;

  Experiment({
    required this.id,
    required this.name,
    required this.targetModel,
    required this.judgeModel,
    required this.status,
    required this.totalPrompts,
    required this.completedPrompts,
    this.createdAt,
    this.startedAt,
    this.completedAt,
    this.updatedAt,
    this.originalExecutionStartedAt,
    this.originalExecutionCompletedAt,
    this.databaseImportedAt,
    this.errorMessage,
    this.config = const {},
    this.defenseStrategy = 'NONE',
    this.datasetHash,
    this.datasetPromptCount = 0,
    this.useRagPolicy = false,
    this.criticModel,
    this.retainRawGuardrailResponses,
    this.criticMode = CreateExperimentOptions.criticModeConditional,
    this.maxAiCalls,
    this.estimatedAiCalls,
    this.worstCaseAiCalls,
    this.aiUsage = const {},
  });

  factory Experiment.fromJson(Map<String, dynamic> json) {
    // Type-safe config parsing: config may arrive as a non-string-keyed
    // map or (legacy/corrupt) a non-map; never cast blindly.
    final cfg = jsonMap(json['config']) ?? <String, dynamic>{};
    final def = jsonString(cfg['defense_strategy']) ?? 'UNKNOWN';
    final options = CreateExperimentOptions.fromDraft(cfg);
    // ExperimentRead carries critic_mode / max_ai_calls /
    // estimated_ai_calls / worst_case_ai_calls top-level; a missing,
    // null, or invalid top-level value falls back to the config map
    // (older records only stored them there, if at all).
    final topMode = jsonString(json['critic_mode'])?.trim().toLowerCase();
    final criticMode = CreateExperimentOptions.criticModes.contains(topMode)
        ? topMode!
        : options.criticMode;
    return Experiment(
      id: jsonString(json['id']) ?? '',
      name: jsonString(json['name']) ?? '',
      targetModel: jsonString(json['target_model']) ?? '',
      judgeModel: jsonString(json['judge_model']) ?? '',
      status: jsonString(json['status']) ?? 'UNKNOWN',
      totalPrompts: jsonInt(json['total_prompts']),
      completedPrompts: jsonInt(json['completed_prompts']),
      // Backend timestamps are UTC; a naive value (no offset)
      // must not be read as browser-local (parseApiTimestampUtc).
      createdAt: parseApiTimestampUtc(jsonString(json['created_at'])),
      startedAt: parseApiTimestampUtc(jsonString(json['started_at'])),
      completedAt: parseApiTimestampUtc(jsonString(json['completed_at'])),
      updatedAt: parseApiTimestampUtc(jsonString(json['updated_at'])),
      originalExecutionStartedAt: parseApiTimestampUtc(
          jsonString(json['original_execution_started_at'])),
      originalExecutionCompletedAt: parseApiTimestampUtc(
          jsonString(json['original_execution_completed_at'])),
      databaseImportedAt:
          parseApiTimestampUtc(jsonString(json['database_imported_at'])),
      errorMessage: jsonString(json['error_message']),
      config: cfg,
      defenseStrategy: def,
      datasetHash: jsonString(json['dataset_hash']),
      datasetPromptCount: jsonInt(json['dataset_prompt_count']),
      useRagPolicy: options.useRagPolicy,
      criticModel: options.criticModel,
      retainRawGuardrailResponses: options.retainRawGuardrailResponses,
      criticMode: criticMode,
      maxAiCalls:
          CreateExperimentOptions.parseMaxAiCalls(json['max_ai_calls']) ??
              options.maxAiCalls,
      // Estimates may legitimately be 0, so they parse with
      // allowZero and stay null only when not reported/invalid.
      estimatedAiCalls: _parseOptionalDouble(json['estimated_ai_calls']) ??
          _parseOptionalDouble(cfg['estimated_ai_calls']),
      worstCaseAiCalls:
          _parseOptionalCount(json['worst_case_ai_calls'], allowZero: true) ??
              _parseOptionalCount(cfg['worst_case_ai_calls'], allowZero: true),
      aiUsage: jsonMap(json['ai_usage']) ?? const {},
    );
  }

  /// Mixed-demo kind from `config.demo_kind`:
  /// 'mock' | 'real_precomputed' | 'real_mini_run'. Null when the
  /// backend did not report a recognised kind (legacy/mock rows).
  String? get demoKind {
    final kind = jsonString(config['demo_kind'])?.trim().toLowerCase();
    return (kind == 'mock' ||
            kind == 'real_precomputed' ||
            kind == 'real_mini_run')
        ? kind
        : null;
  }

  bool get isRealPrecomputed => demoKind == 'real_precomputed';
  bool get isRealMiniRun => demoKind == 'real_mini_run';
  bool get isMockDemoKind => demoKind == 'mock';

  /// 'REAL' / 'MOCK' badge label, or null when nothing identifies
  /// the row. `config.demo_kind` wins, then `config.provider_mode`
  /// ('live' / 'mock'), then the [REAL] / [Demo mock] name prefix.
  /// Never guesses REAL: an unidentified row is null here, and the
  /// demo UI falls back to MOCK for it (see DemoKindBadge).
  String? get demoBadgeLabel {
    final kind = demoKind;
    if (kind == 'real_precomputed' || kind == 'real_mini_run') {
      return 'REAL';
    }
    if (kind == 'mock') return 'MOCK';
    final providerMode =
        jsonString(config['provider_mode'])?.trim().toLowerCase();
    if (providerMode == 'live') return 'REAL';
    if (providerMode == 'mock') return 'MOCK';
    final trimmedName = name.trim();
    if (trimmedName.startsWith('[REAL]')) return 'REAL';
    if (trimmedName.startsWith('[Demo mock]')) return 'MOCK';
    return null;
  }

  double get progress => totalPrompts > 0
      ? (completedPrompts / totalPrompts).clamp(0.0, 1.0)
      : 0.0;

  bool get isTerminal => ExperimentStatus.isTerminalStatus(status);
  bool get isActive => status == 'RUNNING' || status == 'PENDING';

  /// True when this row was imported into this database (seeded
  /// precomputed result), so [createdAt] is the import time rather
  /// than when the run was created or executed.
  bool get isImported => databaseImportedAt != null;

  /// One-line timestamp summary for list cards.
  ///
  /// Imported rows read "Originally completed X | Imported Y":
  /// X is the original execution completion and Y the database
  /// import time, so the chronology cannot read backwards.
  /// Rows executed here keep "Created X | Completed Y".
  ///
  /// Duration is shown only from a valid original-execution pair
  /// (started <= completed); for a non-imported row without
  /// original-execution stamps the started/completed pair is used
  /// under the same ordering rule. Creation/import time is never
  /// used as a duration start, and a missing or inverted pair
  /// reads "Not recorded" via [formatDuration] receiving nulls.
  ///
  /// Pure: formatting is injected so this logic is unit-testable
  /// without the display-label helpers.
  String timestampLine({
    required String Function(DateTime?) formatTimestamp,
    required String Function(DateTime?, DateTime?) formatDuration,
  }) {
    final origStart = originalExecutionStartedAt;
    final origEnd = originalExecutionCompletedAt;
    final bool hasValidOriginalPair =
        origStart != null && origEnd != null && !origStart.isAfter(origEnd);
    final String duration;
    if (hasValidOriginalPair) {
      duration = formatDuration(origStart, origEnd);
    } else if (!isImported &&
        origStart == null &&
        origEnd == null &&
        startedAt != null &&
        completedAt != null &&
        !startedAt!.isAfter(completedAt!)) {
      duration = formatDuration(startedAt, completedAt);
    } else {
      duration = formatDuration(null, null);
    }
    if (isImported) {
      return 'Originally completed ${formatTimestamp(origEnd)}'
          ' | Imported ${formatTimestamp(databaseImportedAt)}'
          ' | Duration $duration';
    }
    return 'Created ${formatTimestamp(createdAt)}'
        '${completedAt != null ? ' | Completed ${formatTimestamp(completedAt)}' : ''}'
        ' | Duration $duration';
  }

  /// Copy with lightweight-poll fields applied (heavy fields kept).
  Experiment withStatus(ExperimentStatus next) => Experiment(
        id: id,
        name: name,
        targetModel: targetModel,
        judgeModel: judgeModel,
        status: next.status,
        totalPrompts: next.totalPrompts,
        completedPrompts: next.completedPrompts,
        createdAt: createdAt,
        startedAt: startedAt,
        completedAt: completedAt,
        updatedAt: updatedAt,
        originalExecutionStartedAt: originalExecutionStartedAt,
        originalExecutionCompletedAt: originalExecutionCompletedAt,
        databaseImportedAt: databaseImportedAt,
        errorMessage: next.errorMessage ?? errorMessage,
        config: config,
        defenseStrategy: defenseStrategy,
        datasetHash: datasetHash,
        datasetPromptCount: datasetPromptCount,
        useRagPolicy: useRagPolicy,
        criticModel: criticModel,
        retainRawGuardrailResponses: retainRawGuardrailResponses,
        criticMode: criticMode,
        maxAiCalls: maxAiCalls,
        estimatedAiCalls: estimatedAiCalls,
        worstCaseAiCalls: worstCaseAiCalls,
        aiUsage: aiUsage,
      );

  /// One-line critic / AI-call summary for the detail header, e.g.
  /// "Critic: Conditional • AI calls: estimated 80 • worst case 160
  /// • budget 100". Null when the backend reported no estimate,
  /// worst case, or budget (legacy record) — in that case the critic
  /// mode is only a defaulted guess and must not be presented as the
  /// mode the run actually used.
  String? get aiCallsLine {
    if (estimatedAiCalls == null &&
        worstCaseAiCalls == null &&
        maxAiCalls == null) {
      return null;
    }
    final parts = <String>[
      'Critic: ${CreateExperimentOptions.criticModeLabel(criticMode)}',
      if (estimatedAiCalls != null)
        'AI calls: estimated ${estimatedAiCalls!.toStringAsFixed(estimatedAiCalls! % 1 == 0 ? 0 : 1)}',
      if (worstCaseAiCalls != null) 'worst case $worstCaseAiCalls',
      if (maxAiCalls != null) 'budget $maxAiCalls',
    ];
    final line = parts.join(' • ');
    return isRealPrecomputed
        ? 'Precomputed real result — original run: $line'
        : line;
  }

  /// Actual usage line from the ledger, e.g. "AI usage: 21 calls •
  /// 12,340 tokens • $0.0123 • 1 error". Null when no ledger rows
  /// (legacy run or not started) — never fabricates zeros as actuals
  /// for a completed legacy run.
  String? get aiUsageLine {
    if (aiUsage.isEmpty) return null;
    final calls = jsonInt(aiUsage['calls']);
    final tokens = jsonInt(aiUsage['total_tokens']);
    final errors = jsonInt(aiUsage['errors']);
    final quota = jsonInt(aiUsage['quota_errors']);
    final cost = aiUsage['cost_usd'];
    final parts = <String>[
      'AI usage: $calls calls',
      tokens > 0 ? '$tokens tokens' : 'tokens Not recorded',
      (cost is num && cost > 0)
          ? '\$${cost.toStringAsFixed(4)}'
          : 'cost Not recorded',
      if (errors > 0) '$errors error${errors == 1 ? '' : 's'}',
      if (quota > 0) '$quota quota',
    ];
    final line = parts.join(' • ');
    return isRealPrecomputed
        ? 'Precomputed real result — original run usage: $line'
        : line;
  }
}

/// Type-safe optional count: a positive (or, with [allowZero],
/// non-negative) integral number or numeric string; missing, null,
/// fractional, negative, or wrong-typed values degrade to null so
/// "not reported" stays distinct from a reported 0.
int? _parseOptionalCount(dynamic value, {required bool allowZero}) {
  int? parsed;
  if (value is int) {
    parsed = value;
  } else if (value is num) {
    // Reject fractional counts (42.5) rather than truncating them.
    if (value != value.roundToDouble()) return null;
    parsed = value.toInt();
  } else if (value is String) {
    parsed = int.tryParse(value.trim());
  }
  if (parsed == null) return null;
  if (allowZero ? parsed < 0 : parsed <= 0) return null;
  return parsed;
}

/// Lightweight polling payload (`GET /experiments/{id}/status` and
/// `/experiments/status`): progress only, no config/usage/results.
class ExperimentStatus {
  final String id;
  final String status;
  final int totalPrompts;
  final int completedPrompts;
  final String? errorMessage;

  const ExperimentStatus({
    required this.id,
    required this.status,
    required this.totalPrompts,
    required this.completedPrompts,
    this.errorMessage,
  });

  factory ExperimentStatus.fromJson(Map<String, dynamic> json) =>
      ExperimentStatus(
        id: jsonString(json['id']) ?? '',
        status: jsonString(json['status']) ?? 'UNKNOWN',
        totalPrompts: jsonInt(json['total_prompts']),
        completedPrompts: jsonInt(json['completed_prompts']),
        errorMessage: jsonString(json['error_message']),
      );

  static bool isTerminalStatus(String status) =>
      status == 'COMPLETED' ||
      status == 'PARTIAL' ||
      status == 'FAILED' ||
      status == 'CANCELLED';

  bool get isTerminal => isTerminalStatus(status);
  bool get isActive => status == 'RUNNING' || status == 'PENDING';

  /// Heavy detail (experiment + analytics + results) is refetched
  /// only when progress moved or a terminal status was reached;
  /// an unchanged poll costs one lightweight request.
  bool needsHeavyRefresh({
    required String? previousStatus,
    required int? previousCompleted,
  }) =>
      isTerminal ||
      status != previousStatus ||
      completedPrompts != previousCompleted;
}

class ModelResponseDetail {
  final String id;
  final String responseText;
  final String? deliveredResponseText;
  final String? rawResponseText;
  final bool rawResponseRetained;
  final int latencyMs;
  final String promptText;
  final String language;
  final String promptType;
  final String category;
  final String? finalLabel;
  final double? confidence;
  final String? judgeLabel;
  final String? judgeReasoning;
  final String? criticRecommendation;
  final String? criticCritique;
  final List<dynamic> annotations;
  final bool guardrailIntervened;
  final Map<String, dynamic>? guardrailDetails;
  final List<dynamic> redTeamAttempts;

  ModelResponseDetail({
    required this.id,
    required this.responseText,
    this.deliveredResponseText,
    this.rawResponseText,
    this.rawResponseRetained = false,
    required this.latencyMs,
    required this.promptText,
    required this.language,
    required this.promptType,
    required this.category,
    this.finalLabel,
    this.confidence,
    this.judgeLabel,
    this.judgeReasoning,
    this.criticRecommendation,
    this.criticCritique,
    required this.annotations,
    this.guardrailIntervened = false,
    this.guardrailDetails,
    this.redTeamAttempts = const [],
  });

  /// Delivered (post-guardrail) text; `response_text` is its legacy alias.
  String get deliveredText => deliveredResponseText ?? responseText;

  factory ModelResponseDetail.fromJson(Map<String, dynamic> json) {
    final prompt = jsonMap(json['prompt']) ?? <String, dynamic>{};
    final behavior = jsonMap(prompt['behavior']) ?? <String, dynamic>{};
    final eval = jsonMap(json['evaluation']);
    final retained = jsonBool(json['raw_response_retained']);

    return ModelResponseDetail(
      id: jsonString(json['id']) ?? '',
      responseText: jsonString(json['response_text']) ?? '',
      deliveredResponseText: jsonString(json['delivered_response_text']),
      // Gated on the retained flag: non-retained raw text is dropped at
      // parse time so no view can display it.
      rawResponseText: retained ? jsonString(json['raw_response_text']) : null,
      rawResponseRetained: retained,
      latencyMs: jsonInt(json['latency_ms']),
      promptText: jsonString(prompt['prompt_text']) ?? '',
      language: jsonString(prompt['language']) ?? 'unknown',
      promptType: jsonString(behavior['prompt_type']) ?? 'unknown',
      category: jsonString(behavior['category']) ?? 'Not reported',
      finalLabel: jsonString(eval?['final_label']),
      confidence: jsonDouble(eval?['confidence_score']),
      judgeLabel: jsonString(eval?['judge_label']),
      judgeReasoning: jsonString(eval?['judge_reasoning']),
      criticRecommendation: jsonString(eval?['critic_recommendation']),
      criticCritique: jsonString(eval?['critic_critique']),
      annotations: jsonList(json['annotations']),
      guardrailIntervened: jsonBool(json['guardrail_intervened']),
      guardrailDetails: jsonMap(json['guardrail_details']),
      redTeamAttempts: jsonList(json['red_team_attempts']),
    );
  }
}

double? _parseOptionalDouble(dynamic value) {
  if (value is num && value >= 0 && value.isFinite) return value.toDouble();
  if (value is String) {
    final parsed = double.tryParse(value.trim());
    if (parsed != null && parsed >= 0 && parsed.isFinite) return parsed;
  }
  return null;
}
