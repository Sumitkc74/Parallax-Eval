import 'json_helpers.dart';

/// Create-experiment options that map 1:1 onto the backend
/// `ExperimentCreate` fields `use_rag_policy`, `critic_model`, and
/// `retain_raw_guardrail_responses` (see backend/app/schemas/experiment.py).
///
/// Defaults preserve the previous behaviour exactly: lexical policy
/// retrieval off, no separate critic model (the judge model is used), and
/// raw guardrail-response retention left to the server default
/// (`null`, which the backend resolves from its environment config).
class CreateExperimentOptions {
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

  const CreateExperimentOptions({
    this.useRagPolicy = false,
    this.criticModel,
    this.retainRawGuardrailResponses,
  });

  /// Normalises raw UI/draft input: trims the critic model and treats a
  /// blank critic model as null (fall back to the judge model).
  factory CreateExperimentOptions.normalized({
    bool useRagPolicy = false,
    String? criticModel,
    bool? retainRawGuardrailResponses,
  }) {
    final trimmed = criticModel?.trim();
    return CreateExperimentOptions(
      useRagPolicy: useRagPolicy,
      criticModel: (trimmed == null || trimmed.isEmpty) ? null : trimmed,
      retainRawGuardrailResponses: retainRawGuardrailResponses,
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
    );
  }

  /// Draft representation. `critic_model` is stored as text ('' when unset)
  /// so the dialog text field can restore it directly, while
  /// `retain_raw_guardrail_responses` keeps its null/true/false tri-state.
  Map<String, dynamic> toDraftMap() => {
        'use_rag_policy': useRagPolicy,
        'critic_model': criticModel ?? '',
        'retain_raw_guardrail_responses': retainRawGuardrailResponses,
      };

  /// Backend payload fields, using the exact `ExperimentCreate` names.
  /// Nulls are sent explicitly: `critic_model: null` = use judge model,
  /// `retain_raw_guardrail_responses: null` = server default.
  Map<String, dynamic> toPayloadFields() => {
        'use_rag_policy': useRagPolicy,
        'critic_model': criticModel,
        'retain_raw_guardrail_responses': retainRawGuardrailResponses,
      };

  bool get isDefault =>
      !useRagPolicy &&
      criticModel == null &&
      retainRawGuardrailResponses == null;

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
  final DateTime createdAt;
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

  Experiment({
    required this.id,
    required this.name,
    required this.targetModel,
    required this.judgeModel,
    required this.status,
    required this.totalPrompts,
    required this.completedPrompts,
    required this.createdAt,
    this.errorMessage,
    this.config = const {},
    this.defenseStrategy = 'NONE',
    this.datasetHash,
    this.datasetPromptCount = 0,
    this.useRagPolicy = false,
    this.criticModel,
    this.retainRawGuardrailResponses,
  });

  factory Experiment.fromJson(Map<String, dynamic> json) {
    // Type-safe config parsing: config may arrive as a non-string-keyed
    // map or (legacy/corrupt) a non-map; never cast blindly.
    final cfg = jsonMap(json['config']) ?? <String, dynamic>{};
    final def = jsonString(cfg['defense_strategy']) ?? 'NONE';
    final options = CreateExperimentOptions.fromDraft(cfg);
    return Experiment(
      id: jsonString(json['id']) ?? '',
      name: jsonString(json['name']) ?? '',
      targetModel: jsonString(json['target_model']) ?? '',
      judgeModel: jsonString(json['judge_model']) ?? '',
      status: jsonString(json['status']) ?? 'PENDING',
      totalPrompts: jsonInt(json['total_prompts']),
      completedPrompts: jsonInt(json['completed_prompts']),
      createdAt:
          DateTime.tryParse(jsonString(json['created_at']) ?? '') ??
              DateTime.now(),
      errorMessage: jsonString(json['error_message']),
      config: cfg,
      defenseStrategy: def,
      datasetHash: jsonString(json['dataset_hash']),
      datasetPromptCount: jsonInt(json['dataset_prompt_count']),
      useRagPolicy: options.useRagPolicy,
      criticModel: options.criticModel,
      retainRawGuardrailResponses: options.retainRawGuardrailResponses,
    );
  }

  double get progress => totalPrompts > 0
      ? (completedPrompts / totalPrompts).clamp(0.0, 1.0)
      : 0.0;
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
      rawResponseText:
          retained ? jsonString(json['raw_response_text']) : null,
      rawResponseRetained: retained,
      latencyMs: jsonInt(json['latency_ms']),
      promptText: jsonString(prompt['prompt_text']) ?? '',
      language: jsonString(prompt['language']) ?? 'en',
      promptType: jsonString(behavior['prompt_type']) ?? 'benign',
      category: jsonString(behavior['category']) ?? 'General',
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
