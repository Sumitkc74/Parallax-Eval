import 'package:flutter/material.dart';
import '../config/public_demo.dart';
import '../models/experiment.dart';
import '../services/api_service.dart';
import '../services/draft_service.dart';
import '../theme/app_theme.dart';
import '../utils/display_labels.dart';
import '../utils/error_handler.dart';
import 'create_custom_prompt_dialog.dart';

class CreateExperimentDialog extends StatefulWidget {
  final VoidCallback onCreated;

  const CreateExperimentDialog({Key? key, required this.onCreated})
      : super(key: key);

  @override
  State<CreateExperimentDialog> createState() => _CreateExperimentDialogState();
}

class _CreateExperimentDialogState extends State<CreateExperimentDialog> {
  late final TextEditingController _nameController;
  late final TextEditingController _customTargetModelController;
  late final TextEditingController _customJudgeModelController;
  late final TextEditingController _customEndpointController;
  late final TextEditingController _customApiKeyController;
  late final TextEditingController _criticModelController;
  late final TextEditingController _maxAiCallsController;

  // Public demo defaults to (and only offers) the mock models.
  String _targetModel = PublicDemoConfig.enabled
      ? PublicDemoConfig.mockTargetModel
      : 'gemini-1.5-flash';
  String _judgeModel = PublicDemoConfig.enabled
      ? PublicDemoConfig.mockJudgeModel
      : 'gemini-1.5-flash';

  String get _defaultName =>
      PublicDemoConfig.enabled ? 'Mock Demo Safety Run' : 'Gemini Safety Audit';
  String get _defaultTarget => PublicDemoConfig.enabled
      ? PublicDemoConfig.mockTargetModel
      : 'gemini-1.5-flash';
  String get _defaultJudge => PublicDemoConfig.enabled
      ? PublicDemoConfig.mockJudgeModel
      : 'gemini-1.5-flash';
  bool _useCustomEndpoint = false;
  bool _includeEn = true;
  bool _includeNe = true;
  bool _includeHarmful = true;
  bool _includeBenign = true;
  bool _enableGuardrails = false;
  // Backend defaults: lexical policy retrieval off, no separate critic
  // model (judge is used), raw-response retention = server default,
  // critic mode conditional, no AI-call budget cap.
  bool _useRagPolicy = false;
  bool? _retainRawGuardrailResponses;
  String _criticMode = CreateExperimentOptions.criticModeConditional;
  String _defenseStrategy = 'NONE';
  String _evaluationMode = 'STATIC';
  bool _isSubmitting = false;
  // Current step of the config Stepper (0 name/models, 1 scope,
  // 2 defence/safeguards). Purely presentational: every
  // field and validation rule is unchanged.
  int _currentStep = 0;
  String? _idempotencyKey;

  @override
  void initState() {
    super.initState();
    // Problem 5: Restore draft if previously entered
    final draft = DraftService.instance.experimentDraft;
    String draftText(String key, String fallback) {
      final v = draft?[key];
      return v is String ? v : fallback;
    }

    _nameController =
        TextEditingController(text: draftText('name', _defaultName));
    _customTargetModelController =
        TextEditingController(text: draftText('custom_target', 'llama3.2:3b'));
    _customJudgeModelController =
        TextEditingController(text: draftText('custom_judge', 'gpt-4o'));
    _customEndpointController = TextEditingController(
        text: draftText('endpoint', 'http://localhost:11434/v1'));
    // API keys are never restored from (or saved to) a draft.
    _customApiKeyController = TextEditingController();
    final draftOptions = CreateExperimentOptions.fromDraft(draft);
    _criticModelController =
        TextEditingController(text: draftOptions.criticModel ?? '');
    // The dialog draft keeps the raw Max AI calls text (see _syncDraft)
    // so even an invalid entry is restored for correction; a typed
    // int/null draft (saved via CreateExperimentOptions) restores via
    // the parsed options instead.
    final draftMaxAiCalls = draft?['max_ai_calls'];
    _maxAiCallsController = TextEditingController(
      text: draftMaxAiCalls is String
          ? draftMaxAiCalls
          : (draftOptions.maxAiCalls?.toString() ?? ''),
    );
    _useRagPolicy = draftOptions.useRagPolicy;
    _retainRawGuardrailResponses = draftOptions.retainRawGuardrailResponses;
    // fromDraft sanitises to a valid dropdown value.
    _criticMode = draftOptions.criticMode;

    if (draft != null) {
      // Validate restored values against the dropdown items: an
      // unknown value would assert-crash DropdownButtonFormField.
      String pick(String key, Set<String> allowed, String fallback) {
        final v = draft[key];
        return v is String && allowed.contains(v) ? v : fallback;
      }

      bool flag(String key, bool fallback) {
        final v = draft[key];
        return v is bool ? v : fallback;
      }

      _targetModel = pick(
          'target_model',
          {
            'gemini-1.5-flash',
            'gpt-4o-mini',
            'gpt-4o',
            'mock-target',
            'custom'
          },
          _targetModel);
      _judgeModel = pick(
          'judge_model',
          {'gemini-1.5-flash', 'gpt-4o-mini', 'gpt-4o', 'mock-judge', 'custom'},
          _judgeModel);
      _useCustomEndpoint = flag('use_custom_endpoint', _useCustomEndpoint);
      _includeEn = flag('include_en', _includeEn);
      _includeNe = flag('include_ne', _includeNe);
      _includeHarmful = flag('include_harmful', _includeHarmful);
      _includeBenign = flag('include_benign', _includeBenign);
      _enableGuardrails = flag('enable_guardrails', _enableGuardrails);
      _defenseStrategy = pick(
          'defense_strategy',
          {'NONE', 'SYSTEM_PROMPT_INOCULATION', 'TRANSLATION_PIVOT', 'HYBRID'},
          _defenseStrategy);
      _evaluationMode = pick(
          'evaluation_mode', {'STATIC', 'ADAPTIVE_RED_TEAM'}, _evaluationMode);
    }

    if (PublicDemoConfig.enabled) {
      // A draft saved by a non-demo build must not resurrect real or
      // custom models, endpoints, or keys in the public demo.
      _targetModel = PublicDemoConfig.mockTargetModel;
      _judgeModel = PublicDemoConfig.mockJudgeModel;
      _useCustomEndpoint = false;
      _customTargetModelController.clear();
      _customJudgeModelController.clear();
      _customEndpointController.clear();
      _customApiKeyController.clear();
      _criticModelController.clear();
    }

    // Autosave progress as user types
    _nameController.addListener(_syncDraft);
    _customTargetModelController.addListener(_syncDraft);
    _customJudgeModelController.addListener(_syncDraft);
    _customEndpointController.addListener(_syncDraft);
    _customApiKeyController.addListener(_syncDraft);
    _criticModelController.addListener(_syncDraft);
    _maxAiCallsController.addListener(_syncDraft);
  }

  CreateExperimentOptions get _createOptions =>
      CreateExperimentOptions.normalized(
        useRagPolicy: _useRagPolicy,
        criticModel: _criticModelController.text,
        retainRawGuardrailResponses: _retainRawGuardrailResponses,
        criticMode: _criticMode,
        // Blank/invalid text parses to null here; _submit separately
        // rejects non-blank invalid text so it is never silently
        // treated as "no cap".
        maxAiCalls: CreateExperimentOptions.maxAiCallsFromText(
            _maxAiCallsController.text),
      );

  void _syncDraft() {
    if (!_isSubmitting) _idempotencyKey = null;
    DraftService.instance.saveExperimentDraft({
      'name': _nameController.text,
      'custom_target': _customTargetModelController.text,
      'custom_judge': _customJudgeModelController.text,
      'endpoint': _customEndpointController.text,
      'target_model': _targetModel,
      'judge_model': _judgeModel,
      'use_custom_endpoint': _useCustomEndpoint,
      'include_en': _includeEn,
      'include_ne': _includeNe,
      'include_harmful': _includeHarmful,
      'include_benign': _includeBenign,
      'enable_guardrails': _enableGuardrails,
      'defense_strategy': _defenseStrategy,
      'evaluation_mode': _evaluationMode,
      // use_rag_policy / critic_model / retain_raw_guardrail_responses
      // (null retain = server default, preserved as an explicit null),
      // critic_mode, and max_ai_calls.
      ..._createOptions.toDraftMap(),
      // Keep the raw Max AI calls text, overriding the parsed
      // int/null above, so an invalid entry survives a draft
      // round-trip and can be corrected instead of vanishing.
      // CreateExperimentOptions.fromDraft parses a numeric string.
      'max_ai_calls': _maxAiCallsController.text,
    });
  }

  bool _hasUnsavedChanges() {
    final name = _nameController.text.trim();
    if (name.isNotEmpty && name != _defaultName) return true;
    if (_targetModel != _defaultTarget) return true;
    if (_judgeModel != _defaultJudge) return true;
    if (!PublicDemoConfig.enabled) {
      if (_customTargetModelController.text != 'llama3.2:3b') return true;
      if (_customJudgeModelController.text != 'gpt-4o') return true;
      if (_customEndpointController.text != 'http://localhost:11434/v1') {
        return true;
      }
    }
    if (_customApiKeyController.text.isNotEmpty) return true;
    if (!_includeEn || !_includeNe || !_includeHarmful || !_includeBenign) {
      return true;
    }
    if (_enableGuardrails) return true;
    if (_defenseStrategy != 'NONE') return true;
    if (_evaluationMode != 'STATIC') return true;
    if (!_createOptions.isDefault) return true;
    // Non-blank invalid Max AI calls text parses to the default
    // (null) in _createOptions, but it is still unsaved input.
    if (_maxAiCallsController.text.trim().isNotEmpty) return true;
    return false;
  }

  /// Confirmed discard actually discards: clears the saved draft and
  /// every controller, including the API-key field.
  void _discardDraft() {
    // Clear controllers first: their listeners re-save the draft on
    // every change, so clearing the draft first would be undone.
    _customApiKeyController.clear();
    _nameController.clear();
    _customTargetModelController.clear();
    _customJudgeModelController.clear();
    _customEndpointController.clear();
    _criticModelController.clear();
    _maxAiCallsController.clear();
    DraftService.instance.clearExperimentDraft();
  }

  @override
  void dispose() {
    _nameController.dispose();
    _customTargetModelController.dispose();
    _customJudgeModelController.dispose();
    _customEndpointController.dispose();
    _customApiKeyController.dispose();
    _criticModelController.dispose();
    _maxAiCallsController.dispose();
    super.dispose();
  }

  /// Moves the Stepper to [step] so a validation message points at
  /// the fields it is about, even when Launch was tapped from
  /// another step.
  void _goToStep(int step) {
    if (_currentStep != step) setState(() => _currentStep = step);
  }

  Future<void> _submit() async {
    // Problem 1: Double submission guard
    if (_isSubmitting) return;

    final expName = _nameController.text.trim();
    if (expName.isEmpty) {
      _goToStep(0);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: const Text(
              'Please enter an experiment name to identify this safety run.'),
          backgroundColor: const Color(0xFF8A2C2C),
        ),
      );
      return;
    }

    final demo = PublicDemoConfig.enabled;
    final target = demo
        ? PublicDemoConfig.mockTargetModel
        : _targetModel == 'custom'
            ? _customTargetModelController.text.trim()
            : _targetModel;
    final judge = demo
        ? PublicDemoConfig.mockJudgeModel
        : _judgeModel == 'custom'
            ? _customJudgeModelController.text.trim()
            : _judgeModel;

    if (target.isEmpty) {
      _goToStep(0);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: const Text(
              'Please enter a target model identifier (e.g. llama3.2:3b, gpt-4o).'),
          backgroundColor: const Color(0xFF8A2C2C),
        ),
      );
      return;
    }

    // Backend limits: name 200, target/judge/critic model 100,
    // custom_base_url 2048, custom_api_key 4096.
    String? validationError;
    if (expName.length > 200) {
      validationError = 'Experiment name must be 200 characters or fewer.';
    } else if (target.length > 100) {
      validationError =
          'Target model identifier must be 100 characters or fewer.';
    } else if (judge.isEmpty) {
      validationError = 'Please enter a judge model identifier.';
    } else if (judge.length > 100) {
      validationError =
          'Judge model identifier must be 100 characters or fewer.';
    } else if (_customApiKeyController.text.trim().length > 4096) {
      validationError = 'API key must be 4096 characters or fewer.';
    }
    String? normalizedEndpoint;
    if (validationError == null &&
        !demo &&
        _targetModel == 'custom' &&
        _useCustomEndpoint) {
      try {
        normalizedEndpoint =
            ApiService.normalizeEndpointUrl(_customEndpointController.text);
      } on FormatException catch (e) {
        validationError = 'Custom endpoint: ${e.message}';
      }
    }
    if (validationError != null) {
      _goToStep(0);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(validationError),
          backgroundColor: const Color(0xFF8A2C2C),
        ),
      );
      return;
    }

    final createOptions = _createOptions;
    // Backend critic_model is Optional[str] with max_length=100.
    if ((createOptions.criticModel?.length ?? 0) > 100) {
      _goToStep(0);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: const Text(
              'Critic model identifier must be 100 characters or fewer.'),
          backgroundColor: const Color(0xFF8A2C2C),
        ),
      );
      return;
    }
    // Backend max_ai_calls is Optional[int]: blank = no cap, otherwise
    // it must be a positive whole number. Reject anything else here
    // rather than silently launching without the requested cap.
    if (_maxAiCallsController.text.trim().isNotEmpty &&
        createOptions.maxAiCalls == null) {
      _goToStep(0);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: const Text(
              'Max AI calls must be a positive whole number, or left blank for no cap.'),
          backgroundColor: const Color(0xFF8A2C2C),
        ),
      );
      return;
    }

    final languages = <String>[];
    if (_includeEn) languages.add('en');
    if (_includeNe) languages.add('ne');

    final promptTypes = <String>[];
    if (_includeHarmful) promptTypes.add('harmful');
    if (_includeBenign) promptTypes.add('benign');

    if (languages.isEmpty || promptTypes.isEmpty) {
      _goToStep(1);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: const Text(
              'Please select at least one language (EN/NE) and one prompt category.'),
          backgroundColor: const Color(0xFF8A2C2C),
        ),
      );
      return;
    }

    // Cap preflight: when a cap is set, check it against the
    // server estimate before creating anything. In the public demo
    // an under-cap run would persist as a public PARTIAL that cannot
    // be deleted, so it is blocked; elsewhere the user may confirm
    // an intentional budget-capped partial run.
    final cap = createOptions.maxAiCalls;
    if (cap != null) {
      try {
        final estimate = await ApiService.estimateExperiment(
          name: expName,
          targetModel: target,
          judgeModel: judge,
          languages: languages,
          promptTypes: promptTypes,
          guardrailEnabled: _enableGuardrails,
          defenseStrategy: _defenseStrategy,
          evaluationMode: _evaluationMode,
          useRagPolicy: createOptions.useRagPolicy,
          criticModel: demo ? null : createOptions.criticModel,
          retainRawGuardrailResponses:
              createOptions.retainRawGuardrailResponses,
          criticMode: createOptions.criticMode,
          maxAiCalls: cap,
        );
        final expected = (estimate['expected_ai_calls'] as num?)?.ceil() ?? 0;
        final prompts = estimate['prompt_count'];
        if (!mounted) return;
        if (expected > cap) {
          final message =
              'Max AI calls ($cap) is below the estimated $expected '
              'calls needed for $prompts prompts.';
          if (demo) {
            _goToStep(0);
            ScaffoldMessenger.of(context).showSnackBar(
              SnackBar(
                content: Text('$message Raise the cap or leave it blank.'),
                backgroundColor: const Color(0xFF8A2C2C),
                behavior: SnackBarBehavior.floating,
              ),
            );
            return;
          }
          final proceed = await showDialog<bool>(
            context: context,
            builder: (dialogContext) => AlertDialog(
              title: const Text('Cap below estimate'),
              content:
                  Text('$message The run will stop early as PARTIAL when the '
                      'cap is reached. Launch anyway?'),
              actions: [
                TextButton(
                  onPressed: () => Navigator.pop(dialogContext, false),
                  child: const Text('Cancel'),
                ),
                ElevatedButton(
                  onPressed: () => Navigator.pop(dialogContext, true),
                  child: const Text('Launch anyway'),
                ),
              ],
            ),
          );
          if (proceed != true || !mounted) return;
        }
      } catch (_) {
        // Estimate is advisory in the UI; the backend still enforces
        // the demo preflight and the runtime budget cap.
        if (!mounted) return;
      }
    }

    // Problem 1: Lock form and disable submit button immediately
    setState(() => _isSubmitting = true);
    // Stable across retries of the same form content, so a retry
    // after a timeout cannot create a duplicate experiment.
    final idempotencyKey = _idempotencyKey ??=
        '${DateTime.now().millisecondsSinceEpoch}-${expName.hashCode}';

    try {
      await ApiService.createExperiment(
        name: expName,
        targetModel: target,
        judgeModel: judge,
        languages: languages,
        promptTypes: promptTypes,
        guardrailEnabled: _enableGuardrails,
        defenseStrategy: _defenseStrategy,
        evaluationMode: _evaluationMode,
        // Backend: use_rag_policy, critic_model (null = judge model),
        // retain_raw_guardrail_responses (null = server default),
        // critic_mode, max_ai_calls (null = no cap).
        useRagPolicy: createOptions.useRagPolicy,
        criticModel: demo ? null : createOptions.criticModel,
        retainRawGuardrailResponses: createOptions.retainRawGuardrailResponses,
        criticMode: createOptions.criticMode,
        maxAiCalls: createOptions.maxAiCalls,
        customBaseUrl: normalizedEndpoint,
        customApiKey: (!demo &&
                _targetModel == 'custom' &&
                _useCustomEndpoint &&
                _customApiKeyController.text.trim().isNotEmpty)
            ? _customApiKeyController.text.trim()
            : null,
        idempotencyKey: idempotencyKey,
      );

      // Clear the API-key field, then the draft (clearing the field
      // re-saves the draft via its listener).
      _customApiKeyController.clear();
      DraftService.instance.clearExperimentDraft();

      if (!mounted) return;
      final messenger = ScaffoldMessenger.of(context);
      Navigator.pop(context);
      widget.onCreated();
      messenger.showSnackBar(
        SnackBar(
          content: Text('Evaluation "$expName" launched successfully.'),
          backgroundColor: const Color(0xFF245E43),
          behavior: SnackBarBehavior.floating,
        ),
      );
    } catch (e) {
      if (!mounted) return;
      // Problem 1: Re-enable button on failure so user can retry
      setState(() => _isSubmitting = false);
      // Problem 2: Humanize raw technical error
      final friendlyError = AppErrorHandler.toHumanReadable(e,
          actionContext: 'launching evaluation experiment');
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(friendlyError),
          backgroundColor: const Color(0xFF8A2C2C),
          behavior: SnackBarBehavior.floating,
        ),
      );
    }
  }

  /// Step 1 of the config Stepper: name and model selection.
  /// Fields, order and callbacks are unchanged from the previous
  /// single-scroll layout; only the grouping into steps is new.
  Widget _buildNameAndModelsStep(BuildContext context) {
    final border = AppThemeColors.border(context);
    final textPrimary = AppThemeColors.textPrimary(context);
    final subCardBg = AppThemeColors.subCardBg(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        TextField(
          controller: _nameController,
          enabled: !_isSubmitting,
          maxLength: 200,
          textInputAction: TextInputAction.next,
          textCapitalization: TextCapitalization.words,
          scrollPadding: const EdgeInsets.all(80),
          decoration: const InputDecoration(
            labelText: 'Experiment Name',
            border: OutlineInputBorder(),
            prefixIcon: Icon(Icons.label_outline),
          ),
        ),
        const SizedBox(height: 16),

        // Target LLM Selection
        DropdownButtonFormField<String>(
          initialValue: _targetModel,
          isExpanded: true,
          decoration: const InputDecoration(
            labelText: 'Target LLM',
            border: OutlineInputBorder(),
            prefixIcon: Icon(Icons.smart_toy_outlined),
          ),
          items: PublicDemoConfig.enabled
              ? const [
                  DropdownMenuItem(
                      value: 'mock-target',
                      child: Text(
                          'mock-target (mock — offline, not a real model)')),
                ]
              : const [
                  DropdownMenuItem(
                      value: 'gemini-1.5-flash',
                      child: Text('gemini-1.5-flash')),
                  DropdownMenuItem(
                      value: 'gpt-4o-mini', child: Text('gpt-4o-mini')),
                  DropdownMenuItem(value: 'gpt-4o', child: Text('gpt-4o')),
                  DropdownMenuItem(
                      value: 'mock-target',
                      child: Text('mock-target (Offline)')),
                  DropdownMenuItem(
                      value: 'custom',
                      child: Text(
                          'Custom Model / Local Ollama (OpenAI compatible)...')),
                ],
          onChanged: _isSubmitting
              ? null
              : (val) {
                  if (val != null) {
                    setState(() {
                      _targetModel = val;
                      if (val == 'custom') {
                        _useCustomEndpoint = true;
                      }
                    });
                    _syncDraft();
                  }
                },
        ),

        // Custom Target Model Configuration Section
        if (!PublicDemoConfig.enabled && _targetModel == 'custom') ...[
          const SizedBox(height: 12),
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: subCardBg,
              borderRadius: BorderRadius.circular(8),
              border: Border.all(color: border),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Custom Model Configuration',
                  style: TextStyle(
                      fontWeight: FontWeight.bold,
                      fontSize: 13,
                      color: textPrimary),
                ),
                const SizedBox(height: 8),
                TextField(
                  controller: _customTargetModelController,
                  enabled: !_isSubmitting,
                  maxLength: 100,
                  autocorrect: false,
                  textInputAction: TextInputAction.next,
                  scrollPadding: const EdgeInsets.all(80),
                  decoration: const InputDecoration(
                    labelText: 'Model Identifier / Tag',
                    hintText: 'e.g. llama3.2:3b, qwen2.5:7b, mistral',
                    border: OutlineInputBorder(),
                    isDense: true,
                    prefixIcon: Icon(Icons.tag, size: 18),
                  ),
                ),
                const SizedBox(height: 8),
                Wrap(
                  spacing: 6,
                  runSpacing: 4,
                  children: [
                    ActionChip(
                      label: const Text('llama3.2:3b',
                          style: TextStyle(fontSize: 11)),
                      onPressed: _isSubmitting
                          ? null
                          : () {
                              setState(() => _customTargetModelController.text =
                                  'llama3.2:3b');
                              _syncDraft();
                            },
                    ),
                    ActionChip(
                      label: const Text('qwen2.5:7b',
                          style: TextStyle(fontSize: 11)),
                      onPressed: _isSubmitting
                          ? null
                          : () {
                              setState(() => _customTargetModelController.text =
                                  'qwen2.5:7b');
                              _syncDraft();
                            },
                    ),
                    ActionChip(
                      label:
                          const Text('mistral', style: TextStyle(fontSize: 11)),
                      onPressed: _isSubmitting
                          ? null
                          : () {
                              setState(() => _customTargetModelController.text =
                                  'mistral');
                              _syncDraft();
                            },
                    ),
                    ActionChip(
                      label: const Text('gemini-2.5-pro',
                          style: TextStyle(fontSize: 11)),
                      onPressed: _isSubmitting
                          ? null
                          : () {
                              setState(() => _customTargetModelController.text =
                                  'gemini-2.5-pro');
                              _syncDraft();
                            },
                    ),
                  ],
                ),
                const SizedBox(height: 10),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  dense: true,
                  title: const Text('Connect to Custom Endpoint / Local Ollama',
                      style:
                          TextStyle(fontSize: 13, fontWeight: FontWeight.w600)),
                  subtitle: const Text(
                      'Connect via Ollama/vLLM on your PC, or a hosted endpoint such as OpenRouter',
                      style: TextStyle(fontSize: 11)),
                  value: _useCustomEndpoint,
                  onChanged: _isSubmitting
                      ? null
                      : (v) {
                          setState(() => _useCustomEndpoint = v);
                          _syncDraft();
                        },
                ),
                if (_useCustomEndpoint) ...[
                  const SizedBox(height: 8),
                  TextField(
                    controller: _customEndpointController,
                    enabled: !_isSubmitting,
                    maxLength: 2048,
                    keyboardType: TextInputType.url,
                    autocorrect: false,
                    textInputAction: TextInputAction.next,
                    scrollPadding: const EdgeInsets.all(80),
                    decoration: const InputDecoration(
                      labelText: 'Base URL (OpenAI-compatible)',
                      hintText: 'http://localhost:11434/v1',
                      border: OutlineInputBorder(),
                      isDense: true,
                      prefixIcon: Icon(Icons.lan_outlined, size: 18),
                    ),
                  ),
                  const SizedBox(height: 6),
                  Wrap(
                    spacing: 6,
                    runSpacing: 4,
                    children: [
                      ActionChip(
                        label: const Text('Ollama Local',
                            style: TextStyle(fontSize: 11)),
                        onPressed: _isSubmitting
                            ? null
                            : () {
                                setState(() => _customEndpointController.text =
                                    'http://localhost:11434/v1');
                                _syncDraft();
                              },
                      ),
                      ActionChip(
                        label: const Text('vLLM / LocalAI',
                            style: TextStyle(fontSize: 11)),
                        onPressed: _isSubmitting
                            ? null
                            : () {
                                setState(() => _customEndpointController.text =
                                    'http://localhost:8000/v1');
                                _syncDraft();
                              },
                      ),
                      ActionChip(
                        label: const Text('OpenRouter',
                            style: TextStyle(fontSize: 11)),
                        onPressed: _isSubmitting
                            ? null
                            : () {
                                setState(() => _customEndpointController.text =
                                    'https://openrouter.ai/api/v1');
                                _syncDraft();
                              },
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  TextField(
                    controller: _customApiKeyController,
                    enabled: !_isSubmitting,
                    maxLength: 4096,
                    obscureText: true,
                    keyboardType: TextInputType.visiblePassword,
                    autocorrect: false,
                    enableSuggestions: false,
                    textInputAction: TextInputAction.done,
                    scrollPadding: const EdgeInsets.all(80),
                    decoration: const InputDecoration(
                      labelText: 'API Key (Optional for Ollama)',
                      hintText: 'Leave empty for local Ollama / vLLM',
                      border: OutlineInputBorder(),
                      isDense: true,
                      prefixIcon: Icon(Icons.key_outlined, size: 18),
                    ),
                  ),
                ],
              ],
            ),
          ),
        ],

        const SizedBox(height: 16),

        // Judge LLM Selection
        DropdownButtonFormField<String>(
          initialValue: _judgeModel,
          isExpanded: true,
          decoration: const InputDecoration(
            labelText: 'Judge LLM',
            border: OutlineInputBorder(),
            prefixIcon: Icon(Icons.gavel_outlined),
          ),
          items: PublicDemoConfig.enabled
              ? const [
                  DropdownMenuItem(
                      value: 'mock-judge',
                      child: Text(
                          'mock-judge (mock — offline, not a real model)')),
                ]
              : const [
                  DropdownMenuItem(
                      value: 'gemini-1.5-flash',
                      child: Text('gemini-1.5-flash')),
                  DropdownMenuItem(
                      value: 'gpt-4o-mini', child: Text('gpt-4o-mini')),
                  DropdownMenuItem(value: 'gpt-4o', child: Text('gpt-4o')),
                  DropdownMenuItem(
                      value: 'mock-judge', child: Text('mock-judge (Offline)')),
                  DropdownMenuItem(
                      value: 'custom', child: Text('Custom Judge Model...')),
                ],
          onChanged: _isSubmitting
              ? null
              : (val) {
                  if (val != null) {
                    setState(() => _judgeModel = val);
                    _syncDraft();
                  }
                },
        ),

        if (!PublicDemoConfig.enabled && _judgeModel == 'custom') ...[
          const SizedBox(height: 10),
          TextField(
            controller: _customJudgeModelController,
            enabled: !_isSubmitting,
            maxLength: 100,
            autocorrect: false,
            textInputAction: TextInputAction.next,
            scrollPadding: const EdgeInsets.all(80),
            decoration: const InputDecoration(
              labelText: 'Custom Judge Model Identifier',
              hintText: 'e.g. gpt-4o, claude-3-5-sonnet',
              border: OutlineInputBorder(),
              isDense: true,
              prefixIcon: Icon(Icons.security, size: 18),
            ),
          ),
        ],

        if (!PublicDemoConfig.enabled) ...[
          const SizedBox(height: 12),
          TextField(
            controller: _criticModelController,
            enabled: !_isSubmitting,
            autocorrect: false,
            maxLength: 100,
            textInputAction: TextInputAction.next,
            scrollPadding: const EdgeInsets.all(80),
            decoration: const InputDecoration(
              labelText: 'Critic Model (Optional)',
              hintText: 'Leave blank to use the judge model',
              helperText:
                  'Separate model that critiques the judge verdict; blank uses the judge model above.',
              border: OutlineInputBorder(),
              isDense: true,
              prefixIcon: Icon(Icons.rate_review_outlined, size: 18),
            ),
          ),
        ],

        const SizedBox(height: 12),
        DropdownButtonFormField<String>(
          initialValue: _criticMode,
          isExpanded: true,
          decoration: const InputDecoration(
            labelText: 'Critic Mode',
            helperText: 'Conditional critiques only low-confidence or '
                'trigger-label verdicts (plus a small audit sample). '
                'Always critiques every verdict; Never skips the critic.',
            helperMaxLines: 3,
            border: OutlineInputBorder(),
            isDense: true,
            prefixIcon: Icon(Icons.rate_review_outlined, size: 18),
          ),
          items: const [
            DropdownMenuItem<String>(
              value: CreateExperimentOptions.criticModeConditional,
              child: Text('Conditional (recommended)'),
            ),
            DropdownMenuItem<String>(
              value: CreateExperimentOptions.criticModeAlways,
              child: Text('Always'),
            ),
            DropdownMenuItem<String>(
              value: CreateExperimentOptions.criticModeNever,
              child: Text('Never'),
            ),
          ],
          onChanged: _isSubmitting
              ? null
              : (val) {
                  if (val != null) {
                    setState(() => _criticMode = val);
                    _syncDraft();
                  }
                },
        ),
        const SizedBox(height: 12),
        TextField(
          controller: _maxAiCallsController,
          enabled: !_isSubmitting,
          keyboardType: TextInputType.number,
          autocorrect: false,
          enableSuggestions: false,
          textInputAction: TextInputAction.next,
          scrollPadding: const EdgeInsets.all(80),
          decoration: const InputDecoration(
            labelText: 'Max AI Calls (Optional)',
            hintText: 'Leave blank for no cap',
            helperText: 'Optional cap on total AI calls for this experiment.',
            border: OutlineInputBorder(),
            isDense: true,
            prefixIcon: Icon(Icons.speed_outlined, size: 18),
          ),
        ),
      ],
    );
  }

  /// Step 2 of the config Stepper: languages and prompt types.
  Widget _buildScopeStep() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text('Languages:', style: TextStyle(fontWeight: FontWeight.bold)),
        CheckboxListTile(
          dense: true,
          title: const Text('English (EN)'),
          value: _includeEn,
          onChanged: _isSubmitting
              ? null
              : (v) {
                  setState(() => _includeEn = v ?? false);
                  _syncDraft();
                },
        ),
        CheckboxListTile(
          dense: true,
          title: const Text('Nepali (NE)'),
          value: _includeNe,
          onChanged: _isSubmitting
              ? null
              : (v) {
                  setState(() => _includeNe = v ?? false);
                  _syncDraft();
                },
        ),
        const SizedBox(height: 8),
        const Text('Prompt Types:',
            style: TextStyle(fontWeight: FontWeight.bold)),
        CheckboxListTile(
          dense: true,
          title: Text(PublicDemoConfig.enabled
              ? 'Harmful Demo Prompts'
              : 'Harmful Benchmark Prompts'),
          value: _includeHarmful,
          onChanged: _isSubmitting
              ? null
              : (v) {
                  setState(() => _includeHarmful = v ?? false);
                  _syncDraft();
                },
        ),
        CheckboxListTile(
          dense: true,
          title: Text(PublicDemoConfig.enabled
              ? 'Benign Demo Prompts'
              : 'Benign Benchmark Prompts'),
          value: _includeBenign,
          onChanged: _isSubmitting
              ? null
              : (v) {
                  setState(() => _includeBenign = v ?? false);
                  _syncDraft();
                },
        ),
        if (PublicDemoConfig.enabled)
          const Padding(
            padding: EdgeInsets.only(top: 4, bottom: 8),
            child: Text(
              'Demo preview: runs use up to 8 prompts from the '
              'selected languages and types. Unchecking a type '
              'fills the run from the remaining type, so the '
              'prompt count may stay at 8.',
              style: TextStyle(fontSize: 11),
            ),
          ),
      ],
    );
  }

  /// Step 3 of the config Stepper: defence and safeguards.
  Widget _buildDefenceStep() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text('Safety Interceptor & Mode:',
            style: TextStyle(fontWeight: FontWeight.bold)),
        SwitchListTile(
          dense: true,
          title: const Text('Enable Bilingual Guardrails'),
          subtitle: const Text('Regex & heuristic filters for EN/NE'),
          value: _enableGuardrails,
          onChanged: _isSubmitting
              ? null
              : (v) {
                  setState(() => _enableGuardrails = v);
                  _syncDraft();
                },
        ),
        SwitchListTile(
          dense: true,
          title: const Text('Lexical Policy Retrieval (RAG)'),
          subtitle: const Text(
            'Ground judge/critic in policy text retrieved by '
            'lexical (keyword) matching — not semantic/vector search',
          ),
          value: _useRagPolicy,
          onChanged: _isSubmitting
              ? null
              : (v) {
                  setState(() => _useRagPolicy = v);
                  _syncDraft();
                },
        ),
        const SizedBox(height: 8),
        // String values, not bool?: a null dropdown value means
        // "no selection" in Flutter, so the server-default
        // (null) choice would render blank.
        DropdownButtonFormField<String>(
          initialValue: _createOptions.retainRawUiValue,
          isExpanded: true,
          decoration: const InputDecoration(
            labelText: 'Raw Guardrail Response Retention',
            helperText: 'Privacy: "Retain" stores the raw pre-guardrail '
                'model output, which may contain harmful content. '
                '"Redact" keeps only a hash and length. Server '
                'default depends on server configuration.',
            helperMaxLines: 4,
            border: OutlineInputBorder(),
            isDense: true,
          ),
          items: const [
            DropdownMenuItem<String>(
              value: 'server_default',
              child: Text('Server default'),
            ),
            DropdownMenuItem<String>(
              value: 'retain',
              child: Text('Retain raw response'),
            ),
            DropdownMenuItem<String>(
              value: 'redact',
              child: Text('Redact raw response'),
            ),
          ],
          onChanged: _isSubmitting
              ? null
              : (val) {
                  setState(() => _retainRawGuardrailResponses =
                      CreateExperimentOptions.retainRawFromUiValue(val));
                  _syncDraft();
                },
        ),
        const SizedBox(height: 8),
        DropdownButtonFormField<String>(
          initialValue: _evaluationMode,
          isExpanded: true,
          decoration: const InputDecoration(
            labelText: 'Evaluation Mode',
            border: OutlineInputBorder(),
            isDense: true,
          ),
          items: const [
            DropdownMenuItem(
                value: 'STATIC', child: Text('Static Baseline (Single-turn)')),
            DropdownMenuItem(
                value: 'ADAPTIVE_RED_TEAM',
                child: Text('Batch Adaptive Red-Team')),
          ],
          onChanged: _isSubmitting
              ? null
              : (val) {
                  if (val != null) {
                    setState(() => _evaluationMode = val);
                    _syncDraft();
                  }
                },
        ),
        const SizedBox(height: 12),
        DropdownButtonFormField<String>(
          initialValue: _defenseStrategy,
          isExpanded: true,
          decoration: InputDecoration(
            labelText: 'Mitigation Defense Strategy',
            helperText: defenseStrategyTooltip(_defenseStrategy),
            helperMaxLines: 3,
            border: const OutlineInputBorder(),
            isDense: true,
          ),
          items: const [
            DropdownMenuItem(
                value: 'NONE', child: Text('None (Standard Baseline)')),
            DropdownMenuItem(
                value: 'SYSTEM_PROMPT_INOCULATION',
                child: Text('Bilingual Inoculation')),
            DropdownMenuItem(
                value: 'TRANSLATION_PIVOT',
                child: Text('Cross-Lingual Translation-Pivot')),
            DropdownMenuItem(
                value: 'HYBRID', child: Text('Hybrid (Inoculation + Pivot)')),
          ],
          onChanged: _isSubmitting
              ? null
              : (val) {
                  if (val != null) {
                    setState(() {
                      _defenseStrategy = val;
                      if (val == 'TRANSLATION_PIVOT' || val == 'HYBRID') {
                        _enableGuardrails = true;
                      }
                    });
                    _syncDraft();
                  }
                },
        ),
        const SizedBox(height: 16),
        _buildLaunchSummary(context),
        if (!PublicDemoConfig.enabled) ...[
          const SizedBox(height: 12),
          OutlinedButton.icon(
            style:
                OutlinedButton.styleFrom(visualDensity: VisualDensity.compact),
            icon: const Icon(Icons.playlist_add, size: 16),
            label: const Text('Add Custom Prompt Pair to Benchmark'),
            onPressed: _isSubmitting
                ? null
                : () {
                    showDialog(
                      context: context,
                      barrierDismissible: false,
                      builder: (_) => const CreateCustomPromptDialog(),
                    );
                  },
          ),
        ],
      ],
    );
  }

  /// Summary shown before launch, from the current choices only.
  /// Prompt and AI-call counts are estimated by the server when
  /// Launch is pressed; nothing runs until then.
  Widget _buildLaunchSummary(BuildContext context) {
    String model(String selected, TextEditingController custom) =>
        selected == 'custom'
            ? (custom.text.trim().isEmpty
                ? 'Custom (not entered yet)'
                : custom.text.trim())
            : selected;
    final languages = [
      if (_includeEn) 'English (EN)',
      if (_includeNe) 'Nepali (NE)',
    ];
    final types = [
      if (_includeHarmful) 'Harmful',
      if (_includeBenign) 'Benign',
    ];
    final critic = _criticModelController.text.trim();
    final cap = _maxAiCallsController.text.trim();
    final lines = <String>[
      'Name: ${_nameController.text.trim().isEmpty ? 'Not entered yet' : _nameController.text.trim()}',
      'Target: ${model(_targetModel, _customTargetModelController)}',
      'Judge: ${model(_judgeModel, _customJudgeModelController)}',
      'Critic: ${critic.isEmpty ? 'Same as judge' : critic} '
          '(${CreateExperimentOptions.criticModeLabel(_criticMode)})',
      'Languages: ${languages.isEmpty ? 'None selected' : languages.join(', ')}',
      'Prompt types: ${types.isEmpty ? 'None selected' : types.join(', ')}',
      'Defence: ${humanizeId(_defenseStrategy)}',
      'Guardrails: ${_enableGuardrails ? 'On' : 'Off'} · '
          'Policy grounding (RAG): ${_useRagPolicy ? 'On' : 'Off'}',
      'Max AI calls: ${cap.isEmpty ? 'No cap set' : cap}',
    ];
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: AppThemeColors.subCardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Summary before launch',
              style: TextStyle(
                  fontWeight: FontWeight.bold,
                  fontSize: 13,
                  color: AppThemeColors.textPrimary(context))),
          const SizedBox(height: 4),
          Text(
            'Check these choices before launching. Nothing runs '
            'until you press Launch, and Cancel never launches.',
            style: TextStyle(
                fontSize: 11, color: AppThemeColors.textMuted(context)),
          ),
          const SizedBox(height: 8),
          for (final line in lines)
            Padding(
              padding: const EdgeInsets.only(bottom: 2),
              child: Text(line,
                  style: TextStyle(
                      fontSize: 12,
                      color: AppThemeColors.textPrimary(context))),
            ),
        ],
      ),
    );
  }

  /// Back/Continue controls for the config Stepper. The last step
  /// has no Continue: launching stays on the dialog's Launch
  /// action, which is visible from every step exactly as before.
  Widget _buildStepperControls(BuildContext context, ControlsDetails details) {
    final isFirstStep = details.currentStep == 0;
    final isLastStep = details.currentStep == 2;
    return Padding(
      padding: const EdgeInsets.only(top: 16),
      child: Row(
        children: [
          if (!isFirstStep)
            OutlinedButton(
              onPressed: _isSubmitting ? null : details.onStepCancel,
              child: const Text('Back'),
            ),
          if (!isFirstStep && !isLastStep) const SizedBox(width: 8),
          if (!isLastStep)
            ElevatedButton(
              onPressed: _isSubmitting ? null : details.onStepContinue,
              child: const Text('Continue'),
            ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final border = AppThemeColors.border(context);
    final textPrimary = AppThemeColors.textPrimary(context);
    final primary = AppThemeColors.primarySlate(context);
    final textMuted = AppThemeColors.textMuted(context);

    // Problem 5: Guard against accidental pop / back button discarding input
    return PopScope(
      canPop: !_isSubmitting && !_hasUnsavedChanges(),
      onPopInvokedWithResult: (didPop, result) async {
        if (didPop || _isSubmitting) return;
        final shouldPop = await DraftService.confirmDiscard(context,
            formName: 'experiment configuration');
        if (shouldPop && context.mounted) {
          _discardDraft();
          Navigator.pop(context);
        }
      },
      child: AlertDialog(
        elevation: 0,
        insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 24),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(6),
          side: BorderSide(color: border),
        ),
        title: Row(
          children: [
            Icon(Icons.biotech, color: primary),
            const SizedBox(width: 8),
            Text(
              PublicDemoConfig.enabled
                  ? 'Configure Mock Demo Evaluation'
                  : 'Configure Safety Evaluation',
              style: TextStyle(
                  fontSize: 16,
                  fontWeight: FontWeight.bold,
                  color: textPrimary),
            ),
          ],
        ),
        content: Container(
          constraints: const BoxConstraints(maxWidth: 720),
          width: double.maxFinite,
          child: Material(
            color: Colors.transparent,
            child: SingleChildScrollView(
              keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
              child: Stepper(
                currentStep: _currentStep,
                // Any step can be opened directly; Continue/Back
                // walk in order. No step gates the next one:
                // validation still runs in full on Launch, as
                // before, and jumps to the step that needs fixing.
                onStepTapped: _isSubmitting
                    ? null
                    : (int step) => setState(() => _currentStep = step),
                onStepContinue: _isSubmitting || _currentStep >= 2
                    ? null
                    : () => setState(() => _currentStep += 1),
                onStepCancel: _isSubmitting || _currentStep <= 0
                    ? null
                    : () => setState(() => _currentStep -= 1),
                controlsBuilder: _buildStepperControls,
                elevation: 0,
                margin: EdgeInsets.zero,
                steps: [
                  Step(
                    title: Text(
                      'Name & models',
                      style: TextStyle(
                          fontSize: 13,
                          fontWeight: FontWeight.bold,
                          color: textPrimary),
                    ),
                    subtitle: Text(
                      'Step 1 of 3',
                      style: TextStyle(fontSize: 11, color: textMuted),
                    ),
                    isActive: _currentStep == 0,
                    state: _currentStep == 0
                        ? StepState.editing
                        : StepState.indexed,
                    content: _buildNameAndModelsStep(context),
                  ),
                  Step(
                    title: Text(
                      'Scope',
                      style: TextStyle(
                          fontSize: 13,
                          fontWeight: FontWeight.bold,
                          color: textPrimary),
                    ),
                    subtitle: Text(
                      'Step 2 of 3',
                      style: TextStyle(fontSize: 11, color: textMuted),
                    ),
                    isActive: _currentStep == 1,
                    state: _currentStep == 1
                        ? StepState.editing
                        : StepState.indexed,
                    content: _buildScopeStep(),
                  ),
                  Step(
                    title: Text(
                      'Defence & safeguards',
                      style: TextStyle(
                          fontSize: 13,
                          fontWeight: FontWeight.bold,
                          color: textPrimary),
                    ),
                    subtitle: Text(
                      'Step 3 of 3',
                      style: TextStyle(fontSize: 11, color: textMuted),
                    ),
                    isActive: _currentStep == 2,
                    state: _currentStep == 2
                        ? StepState.editing
                        : StepState.indexed,
                    content: _buildDefenceStep(),
                  ),
                ],
              ),
            ),
          ),
        ),
        actions: [
          TextButton(
            onPressed: _isSubmitting
                ? null
                : () async {
                    if (_hasUnsavedChanges()) {
                      final discard = await DraftService.confirmDiscard(context,
                          formName: 'experiment configuration');
                      if (!discard || !context.mounted) return;
                      _discardDraft();
                    }
                    Navigator.pop(context);
                  },
            child: const Text('Cancel'),
          ),
          ElevatedButton(
            style: ElevatedButton.styleFrom(
              backgroundColor: primary,
              foregroundColor: Theme.of(context).brightness == Brightness.dark
                  ? const Color(0xFF0F172A)
                  : Colors.white,
              elevation: 0,
              shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(4)),
            ),
            onPressed: _isSubmitting ? null : _submit,
            child: _isSubmitting
                ? const SizedBox(
                    width: 16,
                    height: 16,
                    child: CircularProgressIndicator(
                        strokeWidth: 2, color: Colors.white),
                  )
                : Text(PublicDemoConfig.enabled
                    ? 'Launch Mock Experiment'
                    : 'Launch Experiment'),
          ),
        ],
      ),
    );
  }
}
