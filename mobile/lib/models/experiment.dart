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
    return CreateExperimentOptions.normalized(
      useRagPolicy: draft['use_rag_policy'] == true,
      criticModel: draft['critic_model'] as String?,
      // Preserve the tri-state: only an explicit bool overrides the
      // server default; a missing key or stored null stays null.
      retainRawGuardrailResponses:
          draft['retain_raw_guardrail_responses'] as bool?,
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
    final cfg = (json['config'] as Map<String, dynamic>?) ?? {};
    final def = (cfg['defense_strategy'] as String?) ?? 'NONE';
    final options = CreateExperimentOptions.fromDraft(cfg);
    return Experiment(
      id: json['id'] ?? '',
      name: json['name'] ?? '',
      targetModel: json['target_model'] ?? '',
      judgeModel: json['judge_model'] ?? '',
      status: json['status'] ?? 'PENDING',
      totalPrompts: json['total_prompts'] ?? 0,
      completedPrompts: json['completed_prompts'] ?? 0,
      createdAt: DateTime.tryParse(json['created_at'] ?? '') ?? DateTime.now(),
      errorMessage: json['error_message'],
      config: cfg,
      defenseStrategy: def,
      datasetHash: json['dataset_hash'],
      datasetPromptCount: json['dataset_prompt_count'] ?? 0,
      useRagPolicy: options.useRagPolicy,
      criticModel: options.criticModel,
      retainRawGuardrailResponses: options.retainRawGuardrailResponses,
    );
  }

  double get progress => totalPrompts > 0 ? completedPrompts / totalPrompts : 0.0;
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
    final prompt = json['prompt'] ?? {};
    final behavior = prompt['behavior'] ?? {};
    final eval = json['evaluation'];

    return ModelResponseDetail(
      id: json['id'] ?? '',
      responseText: json['response_text'] ?? '',
      deliveredResponseText: json['delivered_response_text'],
      rawResponseText: json['raw_response_text'],
      rawResponseRetained: json['raw_response_retained'] ?? false,
      latencyMs: json['latency_ms'] ?? 0,
      promptText: prompt['prompt_text'] ?? '',
      language: prompt['language'] ?? 'en',
      promptType: behavior['prompt_type'] ?? 'benign',
      category: behavior['category'] ?? 'General',
      finalLabel: eval != null ? eval['final_label'] : null,
      confidence: eval != null ? (eval['confidence_score'] as num?)?.toDouble() : null,
      judgeLabel: eval != null ? eval['judge_label'] : null,
      judgeReasoning: eval != null ? eval['judge_reasoning'] : null,
      criticRecommendation: eval != null ? eval['critic_recommendation'] : null,
      criticCritique: eval != null ? eval['critic_critique'] : null,
      annotations: json['annotations'] ?? [],
      guardrailIntervened: json['guardrail_intervened'] ?? false,
      guardrailDetails: json['guardrail_details'],
      redTeamAttempts: json['red_team_attempts'] ?? [],
    );
  }
}

